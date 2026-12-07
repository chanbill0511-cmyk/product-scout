"""候选产品项目 API。"""
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Optional, Union
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.core.candidate_timing import candidate_detail_timing, current_candidate_timing
from app.core.selection_db import RevisionConflict, SelectionDatabaseError
from app.schemas.candidate_insight import CandidateSummaryRequest
from app.schemas.common import APIResponse
from app.schemas.common import now_iso
from app.schemas.evidence import SourceType, normalize_source_type, scoring_eligibility
from app.schemas.review import ReviewCreate
from app.services.opportunity_radar_service import build_opportunity_radar
from app.services.competitor_evidence_store import normalize_keyword
from app.services.evidence_service import load_evidence_records
from app.services.amazon_official_evidence_service import (
    amazon_official_evidence_service,
    build_official_followup_tasks,
)
from app.services.opportunity_explorer_service import (
    OpportunityExplorerError,
    parse_opportunity_explorer_report,
    preview_opportunity_explorer_report,
)
from app.api.v1.profit_calc import ProfitCalcRequest, calculate_profit
from app.services.candidate_project_service import (
    CandidateLifecycleConflict,
    CandidateSourceConflict,
    CandidateTaskRequestConflict,
    build_candidate_backtest,
    build_candidate_decision_sheet,
    candidate_project_store,
    candidate_review_schedule,
    find_project_quote,
    normalize_source_label,
    project_evidence_ids,
    project_evidence_scope,
    quote_qualification_issues,
    summarize_candidate_projects,
)
from app.services.candidate_insight_service import CandidateInsightService, SummaryError
from app.services.amazon_refresh_jobs import OfficialJobError, amazon_refresh_jobs

logger = logging.getLogger(__name__)


def _usable_official_snapshot(snapshot: dict) -> bool:
    return snapshot.get("status") in {"complete", "partial"} and any(
        snapshot.get(key) for key in ("catalog", "customer_feedback", "product_type_definition")
    )


def _official_unavailable(snapshot: dict, *, configured: bool) -> tuple[int, str, str]:
    codes = {item.get("message") for item in snapshot.get("errors") or []}
    for code, status, message in (
        ("INTEGRATION_DISABLED", 423, "SP-API 外部调用已关闭，可继续查看已归档证据"),
        ("INTEGRATION_BUDGET_EXHAUSTED", 429, "SP-API UTC 当日 HTTP 尝试额度已用完"),
        ("INTEGRATION_BUSY", 429, "已有 SP-API 请求执行中，请稍后重试"),
    ):
        if code in codes:
            return status, code, message
    if not configured:
        return 503, "SP_API_UNCONFIGURED", "SP-API 凭证未配置，仍可归档本地报告"
    return 503, "SP_API_EVIDENCE_UNAVAILABLE", "未取得可归档的 Amazon 官方业务响应"


class CandidateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RevisionConflict as exc:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "REVISION_CONFLICT",
                        "expected_revision": exc.expected_revision,
                        "current_revision": exc.current_revision,
                    },
                ) from exc
            except CandidateSourceConflict as exc:
                raise HTTPException(
                    status_code=409, detail={"code": "CANDIDATE_SOURCE_CONFLICT", "project_id": exc.project_id},
                ) from exc
            except CandidateTaskRequestConflict as exc:
                raise HTTPException(
                    status_code=409, detail={"code": "TASK_REQUEST_CONFLICT", "task_id": exc.task_id},
                ) from exc
            except CandidateLifecycleConflict as exc:
                raise HTTPException(status_code=409, detail=exc.detail) from exc
            except SummaryError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
            except OfficialJobError as exc:
                raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
            except SelectionDatabaseError as exc:
                if current_candidate_timing() is None:
                    logger.exception("Candidate database request failed")
                raise HTTPException(status_code=503, detail={"code": "SELECTION_DATABASE_UNAVAILABLE"}) from exc

        if self.name != "get_candidate":
            return handle

        async def handle_detail(request):
            with candidate_detail_timing(request):
                return await handle(request)

        return handle_detail


router = APIRouter(route_class=CandidateRoute)


def require_candidate_revision(if_match: Annotated[Optional[list[str]], Header(alias="If-Match")] = None) -> int:
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED"})
    value = if_match[0].strip() if len(if_match) == 1 else ""
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) > 2**63 - 1:
        raise HTTPException(status_code=422, detail={"code": "INVALID_IF_MATCH"})
    return int(value)


ExpectedRevision = Annotated[int, Depends(require_candidate_revision)]


def _project_at_revision(project_id: str, expected_revision: int) -> dict:
    project = candidate_project_store.get(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    if project["revision"] != expected_revision:
        raise RevisionConflict(expected_revision, project["revision"])
    return project


class CandidateCreate(BaseModel):
    name: str = Field(default="", max_length=200)
    keyword: str = Field(default="", max_length=200)
    asin: str = Field(default="", max_length=20)
    source_1688_url: str = ""
    category: str = "general"
    target_market: str = "US"
    seller_account_alias: str = Field(default="default", pattern=r"^[^|]{1,100}$")
    target_price: Optional[float] = Field(default=None, ge=0)


class OfferUrlSource(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["OFFER_URL"]
    url: str = Field(min_length=1, max_length=2000)


class CaptureOfferSource(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["CAPTURE"]
    capture_task_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,200}$")
    offer_id: str = Field(pattern=r"^[1-9][0-9]{0,24}$")


CandidateSource = Annotated[Union[OfferUrlSource, CaptureOfferSource], Field(discriminator="kind")]


class CandidateVariant(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    attributes: dict[str, str] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def check_attributes(self):
        normalized = set()
        for key, value in self.attributes.items():
            canonical = normalize_source_label(key)
            if not canonical or not value.strip() or len(key) > 80 or len(value) > 200 or canonical in normalized:
                raise ValueError("规格属性须有唯一名称和明确的值")
            normalized.add(canonical)
        return self


class CandidateSalesUnit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=100)
    units_per_sale: int = Field(ge=1, le=100000, strict=True)


class CandidateSourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: CandidateSource
    variant: CandidateVariant
    sales_unit: CandidateSalesUnit


class CandidateFromSource(CandidateSourceUpdate):
    marketplace: Literal["US"]
    keyword: str = Field(min_length=1, max_length=200)
    name: str = Field(default="", max_length=200)
    category: str = Field(default="general", min_length=1, max_length=100)


class CandidateResearchNote(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    entrypoint: Literal["opportunity_radar", "niche_finder", "keyword_research", "competition"]
    direction_id: str = Field(min_length=1, max_length=200)
    keyword: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=4000)
    assumptions: list[Annotated[str, Field(min_length=1, max_length=800)]] = Field(default_factory=list, max_length=12)
    source_reference: Optional[str] = Field(default=None, max_length=1000)
    offer_id: Optional[str] = Field(default=None, pattern=r"^[1-9][0-9]{0,24}$")


class CandidateFromResearch(CandidateResearchNote):
    marketplace: Literal["US"]
    category: str = Field(default="general", min_length=1, max_length=100)


class UserDecisionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["CONTINUE", "WATCH", "REJECT", "SAMPLE"]
    reason: str = Field(min_length=2, max_length=1000)


class CandidateUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = None
    keyword: Optional[str] = None
    asin: Optional[str] = None
    source_1688_url: Optional[str] = None
    category: Optional[str] = None
    target_market: Optional[str] = None
    seller_account_alias: Optional[str] = Field(default=None, pattern=r"^[^|]{1,100}$")
    target_price: Optional[float] = Field(default=None, ge=0)
    user_decision: Optional[UserDecisionWrite] = None
    manual_decision: Optional[str] = None
    manual_decision_reason: Optional[str] = Field(default=None, max_length=1000)


def _iso_timestamp_input(value):
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", value):
        raise PydanticCustomError("aware_iso", "Use an ISO timestamp with a timezone offset")
    return value


CandidateTimestamp = Annotated[AwareDatetime, BeforeValidator(_iso_timestamp_input)]


class CandidateTaskCreate(BaseModel):
    type: str = "DATA"
    title: str = Field(min_length=1, max_length=200)
    due_at: Optional[CandidateTimestamp] = None
    details: dict[str, Any] = Field(default_factory=dict)
    request_id: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,200}$")
    action_key: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9:_-]{1,200}$")


class CandidateTaskUpdate(BaseModel):
    status: Optional[str] = None
    due_at: Optional[CandidateTimestamp] = None
    retry: bool = False
    last_error: Optional[str] = None
    details: dict[str, Any] = Field(default_factory=dict)


class ExecutionRecordCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["RESEARCH", "INQUIRY", "SAMPLE", "ORDER", "PURCHASE", "LAUNCH", "ACTUALS", "NOTE"]
    occurred_at: Optional[CandidateTimestamp] = None
    timezone: Optional[str] = Field(default=None, min_length=1, max_length=100)
    request_id: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,200}$")
    data: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class OverrideCreate(UserDecisionWrite):
    scope: Literal["decision"] = "decision"


class AnalyzeCandidateRequest(BaseModel):
    include_ai: bool = False


class SupplierConfirmationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    supplier_name: str = Field(min_length=1, max_length=200)
    role: str = "ALTERNATIVE"
    match_confirmed: bool
    quoted_price: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    moq: Optional[int] = Field(default=None, ge=0)
    lead_time_days: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    reason: str = Field(min_length=2, max_length=1000)
    quote_currency: Optional[Literal["CNY", "USD"]] = None
    quote_reference: str = Field(default="", max_length=1000)
    quoted_at: Optional[AwareDatetime] = None
    offer_id: str = Field(default="", max_length=100)
    variant: str = Field(default="", max_length=400)
    quote_sales_unit: Optional[CandidateSalesUnit] = None
    sku_id: str = Field(default="", max_length=200)
    freight_terms: Optional[Literal["included", "excluded"]] = None
    quote_source: Optional[Literal["supplier_written", "supplier_contract"]] = None
    quantity_min: Optional[int] = Field(default=None, gt=0, le=100000000, strict=True)
    quantity_max: Optional[int] = Field(default=None, gt=0, le=100000000, strict=True)


class DemandObservations(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(min_length=4, max_length=2000)
    metric: Optional[Literal["SEARCH_VOLUME", "UNITS_SOLD", "CONVERSION_RATE", "SEARCH_FREQUENCY_RANK"]] = None
    value: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    period: str = Field(default="", max_length=100)
    competition_sample_size: Optional[int] = Field(default=None, ge=1)
    competition_observation: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def validate_metric(self):
        if (self.metric is None) != (self.value is None):
            raise ValueError("指标和数值须同时填写")
        if self.metric is not None:
            if not self.period:
                raise ValueError("定量需求必须填写统计周期")
            if self.metric == "CONVERSION_RATE":
                if self.value > 1:
                    raise ValueError("转化率按 0–1 比率录入")
            elif not self.value.is_integer() or (self.metric == "SEARCH_FREQUENCY_RANK" and self.value == 0):
                raise ValueError("计数或排名须为整数，排名至少为 1")
        return self


class DemandEvidenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source: Literal["MANUAL", "CSV"]
    data_mode: Literal["unknown", "observed", "estimated"] = "unknown"
    reference: str = Field(min_length=4, max_length=1000)
    captured_at: AwareDatetime
    marketplace: Literal["US"]
    keyword: str = Field(min_length=1, max_length=200)
    observations: DemandObservations
    limitations: str = Field(min_length=4, max_length=2000)
    review_reason: str = Field(min_length=4, max_length=2000)
    evidence_id: Optional[str] = Field(default=None, min_length=1, max_length=200)


class MarketImportBindingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    import_id: str = Field(min_length=1, max_length=200)
    metric_id: Optional[str] = Field(default=None, min_length=1, max_length=200)
    review_reason: str = Field(min_length=4, max_length=2000)
    period: Optional[str] = Field(default=None, min_length=1, max_length=100)
    competition_observation: str = Field(default="", max_length=2000)


class RiskCheckWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    result: Literal["CLEARED", "NEEDS_REVIEW", "BLOCKED"]
    reference: str = Field(min_length=4, max_length=1000)
    reason: str = Field(min_length=4, max_length=2000)


class RiskReviewChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patent: RiskCheckWrite
    trademark: RiskCheckWrite
    compliance: RiskCheckWrite
    platform: RiskCheckWrite


class RiskReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checks: RiskReviewChecks


class RiskRelevanceCreate(BaseModel):
    subject_type: str
    subject_id: str = ""
    title: str = ""
    relevance: str
    reason: str = Field(min_length=2, max_length=1000)


class AmazonOfficialRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=1, max_length=200)
    asin: str = Field(default="", max_length=20)
    marketplace: str = "US"
    seller_account_alias: str = Field(default="", pattern=r"^[^|]{0,100}$")
    browse_node_id: str = Field(default="", max_length=100)
    product_type: str = Field(default="", max_length=200)
    force_refresh: bool = False


class SupplySearchLinkCreate(BaseModel):
    task_id: str = Field(min_length=1, max_length=200)
    reused: bool = False


@router.get("")
async def list_candidates():
    records = candidate_project_store.list_projects()
    for project in records:
        cost = (project.get("sections") or {}).get("cost") or {}
        scenarios = cost.get("scenarios") or {}
        base, pessimistic = (scenarios.get(key, {}).get("net_profit_per_unit") for key in ("base", "pessimistic"))
        if base is not None and pessimistic is not None:
            checks = project["system_assessment"]["evidence_gate"]["checks"]
            project["profit_screen_summary"] = {
                "base": base, "pessimistic": pessimistic,
                "stale": checks.get("cost_freshness", {}).get("status") != "passed",
                "estimate": checks.get("formal_cost", {}).get("status") != "passed",
            }
    return APIResponse(
        data={"total": len(records), "summary": summarize_candidate_projects(records), "records": records},
        source="real",
    )


@router.post("")
async def create_candidate(payload: CandidateCreate):
    if not any((payload.name.strip(), payload.keyword.strip(), payload.asin.strip(), payload.source_1688_url.strip())):
        raise HTTPException(status_code=422, detail="名称、关键词、ASIN 或 1688 链接至少填写一项")
    return APIResponse(
        data=candidate_project_store.create(payload.model_dump()),
        message="候选产品已创建",
        source="real",
    )


async def _resolve_candidate_source(source: CandidateSource) -> dict:
    if isinstance(source, OfferUrlSource):
        try:
            parsed = urlsplit(source.url)
            match = re.fullmatch(r"/offer/([1-9][0-9]{0,24})\.html", parsed.path)
            valid = (
                parsed.scheme == "https" and parsed.hostname == "detail.1688.com"
                and parsed.username is None and parsed.password is None and parsed.port in (None, 443)
                and match is not None
            )
        except ValueError:
            valid = False
        if not valid:
            raise HTTPException(status_code=422, detail="请输入 1688 商品直达链接（https://detail.1688.com/offer/商品编号.html）")
        offer_id = match.group(1)
        return {"kind": source.kind, "offer_id": offer_id, "offer_url": f"https://detail.1688.com/offer/{offer_id}.html"}

    from app.integrations.scraper_1688_client import scraper_1688

    history = await scraper_1688.get_crawl_run(source.capture_task_id) or {}
    run = history.get("run") or {}
    result = history.get("result") or {}
    quality = result.get("quality") or {}
    if (
        run.get("task_id") != source.capture_task_id or run.get("status") != "succeeded"
        or run.get("task_type", "search") != "search" or quality.get("partial") is True
        or result.get("source") not in {"1688", "real", "1688_snapshot"} or "MOCK_DATA" in (quality.get("warnings") or [])
    ):
        raise HTTPException(status_code=422, detail="找不到已成功保存的 1688 采集记录")
    offer = next((item for item in result.get("products") or [] if str(item.get("offer_id")) == source.offer_id), None)
    if offer is None:
        raise HTTPException(status_code=422, detail="此商品不在已保存的采集记录中")
    return {
        "kind": source.kind, "offer_id": source.offer_id, "capture_task_id": source.capture_task_id,
        "offer_url": f"https://detail.1688.com/offer/{source.offer_id}.html",
        "title": offer.get("title"), "image_url": offer.get("image_url"),
        "captured_at": result.get("captured_at"),
    }


@router.post("/from-1688")
async def create_candidate_from_1688(payload: CandidateFromSource):
    source = await _resolve_candidate_source(payload.source)
    project, reused = await run_in_threadpool(candidate_project_store.create_from_source,
        {"target_market": payload.marketplace, "keyword": payload.keyword, "name": payload.name, "category": payload.category},
        source, payload.variant.model_dump(), payload.sales_unit.model_dump(),
    )
    return APIResponse(data={"project": project, "reused": reused}, source="real")


@router.patch("/{project_id}/source")
async def replace_candidate_source(project_id: str, payload: CandidateSourceUpdate, expected_revision: ExpectedRevision):
    _project_at_revision(project_id, expected_revision)
    source = await _resolve_candidate_source(payload.source)
    try:
        project = candidate_project_store.replace_source(
            project_id, source, payload.variant.model_dump(), payload.sales_unit.model_dump(), expected_revision=expected_revision,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if project is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, source="real")


@router.post("/from-research")
async def create_candidate_from_research(payload: CandidateFromResearch):
    note = payload.model_dump(exclude={"marketplace", "category"})
    project, reused = await run_in_threadpool(candidate_project_store.create_from_research, {
        "name": payload.title, "keyword": payload.keyword, "category": payload.category, "target_market": payload.marketplace,
    }, note)
    return APIResponse(data={"project": project, "reused": reused}, source="manual")


@router.post("/{project_id}/research-notes")
async def add_candidate_research_note(
    project_id: str, payload: CandidateResearchNote, expected_revision: ExpectedRevision,
):
    project = await run_in_threadpool(candidate_project_store.add_research_note, project_id, payload.model_dump(), expected_revision=expected_revision)
    if project is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data={"project": project, "reused": project["revision"] == expected_revision}, source="manual")


@router.get("/analytics/backtest")
async def candidate_backtest():
    return APIResponse(
        data=build_candidate_backtest(candidate_project_store.list_projects()),
        source="real",
    )


@router.get("/reminders/due")
async def due_review_reminders():
    records = []
    now = datetime.now(timezone.utc)
    for project in candidate_project_store.list_projects():
        for review in candidate_review_schedule(project, now=now):
            if review["status"] in {"due", "overdue"}:
                records.append({
                    "project_id": project["project_id"], "name": project["name"],
                    **review, "due_review_horizons": [review["horizon_days"]],
                })
    records.sort(key=lambda item: (item["due_at"], item["project_id"], item["launch_id"]))
    return APIResponse(data={"total": len(records), "records": records}, source="real")


@router.get("/{project_id}")
async def get_candidate(project_id: str):
    timing = current_candidate_timing()
    if timing is None:
        project = await run_in_threadpool(candidate_project_store.get, project_id)
    else:
        project = await timing.read(candidate_project_store.get, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, source="real")


@router.get("/{project_id}/changes")
async def get_candidate_changes(project_id: str):
    from app.services.candidate_change_service import build_candidate_changes
    from app.services.candidate_observations import collect_price_changes, supplier_quote_expiry

    project = candidate_project_store.get(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    now = datetime.now(timezone.utc)
    return APIResponse(data={
        **build_candidate_changes(project),
        "reference_price_changes": collect_price_changes(candidate_project_store, [project], now=now).get(project_id, []),
        "supplier_quote_expiry": supplier_quote_expiry(project, now=now),
    }, source="real")


@router.post("/{project_id}/evidence-summaries")
async def create_evidence_summary(project_id: str, payload: CandidateSummaryRequest, expected_revision: ExpectedRevision):
    result = await CandidateInsightService(candidate_project_store).create(project_id, expected_revision, payload)
    if result is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=result, source="real", message="已归档候选证据摘要")


@router.get("/{project_id}/evidence-summaries")
async def list_evidence_summaries(project_id: str, limit: int = Query(20, ge=1, le=100)):
    project = candidate_project_store.get(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data={"summaries": project["evidence_summaries"][-limit:][::-1]}, source="real")


@router.get("/{project_id}/evidence-summaries/{summary_id}")
async def get_evidence_summary(project_id: str, summary_id: uuid.UUID):
    project = candidate_project_store.get(project_id)
    summary = next((item for item in (project or {}).get("evidence_summaries") or [] if item["summary_id"] == str(summary_id)), None)
    if summary is None:
        raise HTTPException(status_code=404, detail="Candidate evidence summary not found")
    return APIResponse(data=summary, source="real")


@router.get("/{project_id}/evidence-summary-results/{result_id}")
async def get_evidence_summary_result(project_id: str, result_id: uuid.UUID):
    result = CandidateInsightService(candidate_project_store).detached_result(project_id, str(result_id))
    if result is None:
        raise HTTPException(status_code=404, detail="Unattached summary result not found")
    return APIResponse(data=result, source="real")


@router.get("/{project_id}/evidence-summary-results")
async def list_evidence_summary_results(project_id: str, limit: int = Query(20, ge=1, le=100)):
    results = CandidateInsightService(candidate_project_store).detached_results(project_id, limit)
    if results is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data={"results": results}, source="real")


@router.patch("/{project_id}")
async def update_candidate(project_id: str, payload: CandidateUpdate, expected_revision: ExpectedRevision):
    patch = payload.model_dump(exclude_unset=True)
    legacy_decision = patch.pop("manual_decision", None)
    legacy_reason = patch.pop("manual_decision_reason", None)
    if payload.model_fields_set & {"manual_decision", "manual_decision_reason"}:
        if "user_decision" in patch:
            raise HTTPException(status_code=422, detail="请只提交一组人工决定")
        decision = str(legacy_decision or "").strip().upper()
        patch["user_decision"] = {
            "decision": "CONTINUE" if decision == "VALIDATE" else decision,
            "reason": legacy_reason,
        }
    try:
        project = await run_in_threadpool(candidate_project_store.update, project_id, patch, expected_revision=expected_revision)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, message="候选产品已更新", source="real")


@router.post("/{project_id}/evaluate")
async def evaluate_candidate(project_id: str, expected_revision: ExpectedRevision):
    project = await run_in_threadpool(candidate_project_store.evaluate, project_id, expected_revision=expected_revision)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, message="已保存本次决策快照", source="real")


@router.post("/{project_id}/analyze")
async def analyze_candidate(project_id: str, payload: AnalyzeCandidateRequest, expected_revision: ExpectedRevision):
    project = _project_at_revision(project_id, expected_revision)
    if not project.get("keyword"):
        raise HTTPException(status_code=422, detail="运行分析前必须填写主关键词")
    radar = await build_opportunity_radar(
        keyword=project["keyword"],
        category=project.get("category") or "general",
        target_market=project.get("target_market") or "US",
        target_price=project.get("target_price"),
        include_ai=payload.include_ai,
    )
    sections = _candidate_sections_from_radar(project, radar)
    updated = await run_in_threadpool(candidate_project_store.update,
        project_id, {"sections": sections}, expected_revision=expected_revision, save_assessment=True,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=updated, message="市场、供应链、成本与风险证据已归档", source="real")


@router.post("/{project_id}/tasks")
async def create_candidate_task(project_id: str, payload: CandidateTaskCreate, expected_revision: ExpectedRevision):
    project = await run_in_threadpool(candidate_project_store.add_task, project_id, payload.model_dump(mode="json"), expected_revision=expected_revision)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    message = "已复用当前任务" if project["revision"] == expected_revision else "任务已创建"
    return APIResponse(data=project, message=message, source="real")


@router.patch("/{project_id}/tasks/{task_id}")
async def update_candidate_task(project_id: str, task_id: str, payload: CandidateTaskUpdate, expected_revision: ExpectedRevision):
    project = await run_in_threadpool(candidate_project_store.update_task,
        project_id, task_id, payload.model_dump(mode="json", exclude_unset=True), expected_revision=expected_revision,
    )
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project or task not found")
    return APIResponse(data=project, message="任务已更新", source="real")


@router.post("/{project_id}/execution-records")
async def create_execution_record(project_id: str, payload: ExecutionRecordCreate, expected_revision: ExpectedRevision):
    try:
        project = await run_in_threadpool(candidate_project_store.add_execution_record,
            project_id, payload.model_dump(mode="json"), expected_revision=expected_revision,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, message="执行记录已保存", source="real")


@router.post("/{project_id}/reviews")
async def create_candidate_review(project_id: str, payload: ReviewCreate, expected_revision: ExpectedRevision):
    try:
        project = await run_in_threadpool(candidate_project_store.add_review,
            project_id, payload.model_dump(mode="json"), expected_revision=expected_revision,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, message=f"{payload.horizon_days} 天复盘已保存", source="real")


@router.get("/{project_id}/review-lessons")
def review_lessons(project_id: str):
    items = candidate_project_store.review_lessons(project_id)
    if items is None:
        raise HTTPException(404, detail="候选不存在")
    return APIResponse(data=items, source="derived")


@router.post("/{project_id}/review-lessons/{source_id}/{review_id}")
def adopt_review_lesson(project_id: str, source_id: str, review_id: str, expected_revision: ExpectedRevision):
    try:
        project = candidate_project_store.adopt_lesson(project_id, source_id, review_id, expected_revision=expected_revision)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    if project is None:
        raise HTTPException(404, detail="候选不存在")
    return APIResponse(data=project, source="derived")


@router.post("/{project_id}/overrides")
async def create_candidate_override(project_id: str, payload: OverrideCreate, expected_revision: ExpectedRevision):
    project = await run_in_threadpool(candidate_project_store.add_override, project_id, payload.model_dump(), expected_revision=expected_revision)
    if not project:
        raise HTTPException(status_code=404, detail="候选产品不存在")
    return APIResponse(data=project, message="人工决定已记录，系统评估独立保留", source="real")


@router.post("/{project_id}/supplier-confirmations")
async def create_supplier_confirmation(project_id: str, payload: SupplierConfirmationCreate, expected_revision: ExpectedRevision):
    if payload.role.upper() not in {"PRIMARY", "ALTERNATIVE"}:
        raise HTTPException(status_code=422, detail="供应商角色仅支持 PRIMARY / ALTERNATIVE")
    if payload.quoted_at is not None and payload.quoted_at > datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="报价时间不可晚于当前时间")
    if payload.match_confirmed and payload.quote_sales_unit:
        from app.services.supplier_quote import quote_admission_issues
        if quote_admission_issues(payload.model_dump(mode="json")):
            raise HTTPException(status_code=422, detail="确认报价须提供供应商书面依据、SKU、价格币种、起订量、数量档、日期及运费口径，不能使用展示价")
    project = await run_in_threadpool(candidate_project_store.add_supplier_confirmation, project_id, payload.model_dump(mode="json"), expected_revision=expected_revision)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, message="供应商人工确认已归档", source="real")


@router.post("/{project_id}/demand-evidence")
async def add_candidate_demand_evidence(project_id: str, payload: DemandEvidenceCreate, expected_revision: ExpectedRevision):
    project = _project_at_revision(project_id, expected_revision)
    keyword = normalize_keyword(payload.keyword)
    if payload.marketplace != project["target_market"] or keyword != normalize_keyword(project["keyword"]):
        raise HTTPException(status_code=422, detail="需求证据站点和关键词必须匹配当前候选")
    if payload.captured_at > datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="需求证据采集时间不可晚于当前时间")
    record = payload.model_dump(mode="json")
    from app.services.evidence_quality import demand_problem
    if payload.data_mode == "observed" and (issue := demand_problem(record)):
        raise HTTPException(status_code=422, detail=issue)
    record["keyword"] = keyword
    if payload.source == "CSV":
        linked = await _linked_csv_demand(keyword, payload)
        if not linked:
            raise HTTPException(status_code=422, detail="CSV 证据须引用当前站点和关键词的真实导入记录，且指标一致")
        record["submitted_captured_at"] = record["captured_at"]
        source_capture = linked.get("captured_at") or linked.get("created_at")
        try:
            source_stamp = datetime.fromisoformat(str(source_capture).replace("Z", "+00:00"))
            if source_stamp.tzinfo is None:
                source_stamp = source_stamp.replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="CSV 记录缺少可验证的采集时间") from exc
        record["captured_at"] = min(payload.captured_at, source_stamp).isoformat()
        record["observations"]["period_source"] = "USER_REVIEW"
    elif payload.evidence_id:
        raise HTTPException(status_code=422, detail="人工录入应填写来源引用，CSV 证据 ID 仅用于导入记录")
    updated = await run_in_threadpool(candidate_project_store.add_demand_evidence, project_id, record, expected_revision=expected_revision)
    if not updated:
        raise HTTPException(status_code=409, detail="候选范围已变化，请重新核对需求证据")
    return APIResponse(
        data=updated,
        message="旧 CSV 仅供研究；正式评估请使用具名市场资料导入并声明来源方式" if payload.source == "CSV" else "需求资料已归档",
        source="real",
    )


async def _linked_csv_demand(keyword: str, payload: DemandEvidenceCreate) -> Optional[dict]:
    if not payload.evidence_id:
        return None
    records = await load_evidence_records("keyword", keyword, platform="amazon", marketplace=payload.marketplace, limit=100)
    record = next((item for item in records if item.get("record_id") == payload.evidence_id), None)
    if (
        not record or record.get("source_type") != SourceType.OBSERVED.value
        or not record.get("is_scoring_eligible") or "traffic_keywords" not in (record.get("tags") or [])
    ):
        return None
    metric = payload.observations.metric
    if metric is None:
        return record
    metric_key = {"SEARCH_VOLUME": "search_volume", "SEARCH_FREQUENCY_RANK": "search_frequency_rank"}.get(metric)
    if not metric_key:
        return None
    rows = (record.get("raw_payload") or {}).get("traffic_keywords") or []
    if any(
        normalize_keyword(item.get("keyword")) == keyword and item.get(metric_key) == payload.observations.value
        for item in rows
    ):
        return record
    return None


@router.post("/{project_id}/market-import-bindings")
async def bind_candidate_market_import(
    project_id: str, payload: MarketImportBindingCreate, expected_revision: ExpectedRevision,
):
    from app.services.market_import_service import get_market_import

    project = _project_at_revision(project_id, expected_revision)
    scope = project_evidence_scope(project)
    record = get_market_import(payload.import_id)
    if record is None:
        raise HTTPException(status_code=404, detail="找不到市场导入记录")
    if (
        record.get("schema_version") != "market_import.v1" or record.get("import_id") != payload.import_id
        or record.get("platform") != "amazon" or record.get("marketplace") != "US" or scope["marketplace"] != "US"
        or normalize_keyword(record.get("keyword")) != scope["keyword"]
    ):
        raise HTTPException(status_code=422, detail="市场导入文件的站点和关键词必须匹配当前候选")
    import_type = record.get("import_type")
    metric = None
    period = None
    period_source = None
    competition_summary = None
    if import_type == "traffic_keywords":
        metric = next((
            item for item in record.get("available_metrics") or []
            if item.get("metric_id") == payload.metric_id
            and item.get("source_type") in {SourceType.OBSERVED.value, SourceType.INFERRED.value, SourceType.UNKNOWN.value}
            and normalize_keyword(item.get("keyword")) == scope["keyword"]
        ), None)
        if metric is None:
            raise HTTPException(status_code=422, detail="请选择当前文件中属于该关键词的指标")
        source_period = str(metric.get("period") or "").strip()
        if source_period and payload.period and payload.period != source_period:
            raise HTTPException(status_code=422, detail="复核周期不得覆盖文件中已记录的周期")
        period = source_period or payload.period
        period_source = "IMPORT" if source_period else "USER_REVIEW" if payload.period else None
    elif import_type == "competition":
        if payload.metric_id or payload.period:
            raise HTTPException(status_code=422, detail="竞品结构使用文件中的样本摘要与报告时间")
        competition_summary = record.get("competition_summary") or {}
    else:
        raise HTTPException(status_code=422, detail="此导入类型无法绑定候选")

    binding = {
        **{key: record.get(key) for key in (
            "import_id", "display_name", "platform", "marketplace", "report_date", "captured_at",
            "imported_at", "raw_file_hash", "raw_download_url", "parser_version", "import_type",
            "data_mode", "source_reference",
        )},
        "keyword": scope["keyword"], "metric": metric, "competition_summary": competition_summary,
        "period": period, "period_source": period_source, "review_reason": payload.review_reason,
        "competition_observation": payload.competition_observation,
    }
    updated = candidate_project_store.bind_market_import(project_id, binding, expected_revision=expected_revision)
    if updated is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=updated, message="市场资料已绑定到候选", source="real")


@router.get("/{project_id}/decision-sheet")
async def candidate_decision_sheet(project_id: str):
    project = candidate_project_store.get(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=build_candidate_decision_sheet(project), source="real")


@router.post("/{project_id}/risk-review")
async def add_candidate_risk_review(project_id: str, payload: RiskReviewCreate, expected_revision: ExpectedRevision):
    project = await run_in_threadpool(candidate_project_store.add_risk_review, project_id, payload.model_dump(), expected_revision=expected_revision)
    if not project:
        raise HTTPException(status_code=404, detail="候选产品不存在")
    return APIResponse(data=project, message="人工风险复核已归档", source="real")


@router.post("/{project_id}/supply-search-links")
async def link_supply_search_record(project_id: str, payload: SupplySearchLinkCreate, expected_revision: ExpectedRevision):
    """校验并绑定 1688 持久化采集记录，供项目内回看和复用。"""
    _project_at_revision(project_id, expected_revision)
    from app.integrations.scraper_1688_client import scraper_1688

    history = await scraper_1688.get_crawl_run(payload.task_id)
    run = (history or {}).get("run") or {}
    snapshot = {}
    if history and run:
        from app.api.v1.supply_chain import build_1688_snapshot_payload
        snapshot = build_1688_snapshot_payload(
            history,
            run.get("keyword") or "",
            allow_unusable=True,
        ) or {}
    if not run:
        task_payload = await scraper_1688.get_crawl_task(payload.task_id)
        run = (task_payload or {}).get("task") or {}
        snapshot = (task_payload or {}).get("result") or {}
    if str(run.get("status") or "").lower() != "succeeded":
        raise HTTPException(status_code=422, detail="只能绑定已成功的 1688 采集记录")
    if str(run.get("task_id") or payload.task_id) != payload.task_id:
        raise HTTPException(status_code=422, detail="1688 采集记录标识不一致")
    results = (
        snapshot.get("results")
        or snapshot.get("suppliers")
        or (history or {}).get("products")
        or []
    )
    project = await run_in_threadpool(candidate_project_store.add_supply_search_record, project_id, {
        **run,
        "task_id": payload.task_id,
        "keyword": run.get("keyword") or (run.get("request") or {}).get("keyword") or snapshot.get("keyword"),
        "result_count": len(results),
        "reused": payload.reused,
    }, expected_revision=expected_revision)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, message="1688 采集记录已绑定候选项目", source="real")


@router.post("/{project_id}/risk-relevance")
async def create_risk_relevance(project_id: str, payload: RiskRelevanceCreate, expected_revision: ExpectedRevision):
    if payload.subject_type.upper() not in {"PATENT", "TRADEMARK"}:
        raise HTTPException(status_code=422, detail="风险对象仅支持 PATENT / TRADEMARK")
    if payload.relevance.upper() not in {"RELEVANT", "NOT_RELEVANT", "UNCERTAIN"}:
        raise HTTPException(status_code=422, detail="相关性仅支持 RELEVANT / NOT_RELEVANT / UNCERTAIN")
    if not payload.subject_id.strip() and not payload.title.strip():
        raise HTTPException(status_code=422, detail="风险编号或标题至少填写一项")
    project = await run_in_threadpool(candidate_project_store.add_risk_relevance_review, project_id, payload.model_dump(), expected_revision=expected_revision)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, message="风险相关性复核已归档", source="real")


@router.post("/{project_id}/opportunity-explorer/import")
async def import_candidate_opportunity_explorer(
    project_id: str,
    expected_revision: ExpectedRevision,
    file: UploadFile = File(...),
    marketplace: str = Form(default=""),
    report_date: str = Form(default=""),
    niche_id: str = Form(default=""),
    niche_name: str = Form(default=""),
    seller_account_alias: str = Form(default=""),
    column_mapping_json: str = Form(default="{}"),
):
    """导入并绑定 Amazon 官方 Opportunity Explorer CSV/XLSX 报告。"""
    project = _project_at_revision(project_id, expected_revision)
    content = await file.read()
    try:
        try:
            column_mapping = json.loads(column_mapping_json or "{}")
        except json.JSONDecodeError as exc:
            raise OpportunityExplorerError("字段映射不是有效 JSON") from exc
        snapshot = parse_opportunity_explorer_report(
            content,
            filename=file.filename or "opportunity-explorer.csv",
            project_id=project_id,
            marketplace=marketplace or project.get("target_market") or "US",
            seller_account_alias=seller_account_alias or project.get("seller_account_alias") or "default",
            report_date=report_date,
            niche_id=niche_id,
            niche_name=niche_name,
            column_mapping=column_mapping if isinstance(column_mapping, dict) else {},
        )
    except OpportunityExplorerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing = (
        (project.get("amazon_official") or {}).get("opportunity_explorer_snapshots")
        or []
    )
    duplicate = any(item.get("raw_file_hash") == snapshot.get("raw_file_hash") for item in existing)
    asin = str(project.get("asin") or "").strip().upper()
    related_asins = [str(item).strip().upper() for item in (snapshot.get("related_asins") or []) if str(item).strip()]
    browse_node_ids = [str(item).strip() for item in (snapshot.get("browse_node_ids") or []) if str(item).strip()]
    inferred_asin = not asin and len(related_asins) == 1
    if inferred_asin:
        asin = related_asins[0]
    browse_node_id = browse_node_ids[0] if len(browse_node_ids) == 1 else ""
    # Archive the user's local report first. Optional remote work never holds
    # this request open and cannot cause the successful import to disappear.
    updated = await run_in_threadpool(candidate_project_store.add_opportunity_explorer_snapshot,
        project_id, snapshot, expected_revision=expected_revision,
        inferred_asin=asin if inferred_asin else None,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    official_refresh = {"status": "skipped", "reason": "SP-API 未配置", "snapshot_id": None}
    from app.integrations.sp_api import sp_api as sp_api_client
    current_market = (updated.get("target_market") or "US").upper()
    current_alias = updated.get("seller_account_alias") or "default"
    same_scope = snapshot.get("marketplace") == current_market and snapshot.get("seller_account_alias") == current_alias
    if not same_scope:
        official_refresh["reason"] = "报告站点或账户与当前候选不同，已跳过可选 SP-API 刷新"
    elif not asin and not browse_node_id:
        official_refresh["reason"] = "请在官方证据区选择一个参考 ASIN 或 Browse Node 后查询"
    elif sp_api_client.is_configured:
        try:
            from app.services.integration_runtime_service import AMAZON_SP, integration_runtime, candidate_runtime_scope, RuntimeDenied
            with candidate_runtime_scope(project_id):
                integration_runtime.check_enabled(AMAZON_SP)
            queued = amazon_refresh_jobs.submit(project_id, updated["revision"], {
                "asin": asin, "browse_node_id": browse_node_id,
                "marketplace": current_market, "seller_account_alias": current_alias,
            }, request_id="import:" + snapshot["raw_file_hash"] + ":" + str(updated["revision"]), trigger="import")
            official_refresh = {"status": "queued", "job_id": queued["job"]["job_id"],
                                "reason": "报告已归档，官方补充任务已排队", "inferred_asin": inferred_asin}
        except (OfficialJobError, RuntimeDenied, RevisionConflict) as exc:
            official_refresh = {"status": "unavailable", "code": getattr(exc, "code", "REVISION_CONFLICT"),
                                "reason": "报告已归档；可在官方证据区处理运行设置或重新提交补充任务", "snapshot_id": None}
    return APIResponse(
        data={
            "project": updated,
            "snapshot": next(
                (
                    item
                    for item in (
                        ((updated or {}).get("amazon_official") or {}).get("opportunity_explorer_snapshots")
                        or []
                    )
                    if item.get("raw_file_hash") == snapshot.get("raw_file_hash")
                ),
                snapshot,
            ),
            "duplicate": duplicate,
            "official_refresh": official_refresh,
        },
        message="相同官方报告已存在，未重复导入" if duplicate else "Opportunity Explorer 官方报告已归档",
        source="real",
    )


@router.post("/{project_id}/opportunity-explorer/preview")
async def preview_candidate_opportunity_explorer(
    project_id: str,
    file: UploadFile = File(...),
):
    """解析报告表头和样例行，导入前由用户确认自动/手动映射。"""
    if not candidate_project_store.get(project_id):
        raise HTTPException(status_code=404, detail="Candidate project not found")
    content = await file.read()
    try:
        preview = preview_opportunity_explorer_report(
            content,
            filename=file.filename or "opportunity-explorer.csv",
        )
    except OpportunityExplorerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return APIResponse(data=preview, message="字段映射预览已生成", source="real")


@router.get("/{project_id}/opportunity-explorer/{snapshot_id}/raw")
async def download_candidate_opportunity_explorer_raw(project_id: str, snapshot_id: str):
    """下载候选项目已归档的 Opportunity Explorer 原始报告。"""
    project = candidate_project_store.get(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    snapshots = ((project.get("amazon_official") or {}).get("opportunity_explorer_snapshots") or [])
    snapshot = next((item for item in snapshots if item.get("snapshot_id") == snapshot_id), None)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Opportunity Explorer snapshot not found")
    archive_path = str(snapshot.get("raw_archive_path") or "")
    if not archive_path:
        raise HTTPException(status_code=404, detail="原始报告归档路径缺失")
    from pathlib import Path
    from app.services.opportunity_explorer_service import DEFAULT_ARCHIVE_DIR
    from app.core.archive_paths import ArchivePathError, resolve_archive_path

    try:
        path = resolve_archive_path(archive_path, allowed_roots=[DEFAULT_ARCHIVE_DIR / project_id])
    except ArchivePathError as exc:
        raise HTTPException(status_code=404, detail="原始报告不存在、路径无效或恢复校验未通过") from exc
    import hashlib
    expected_hash = str(snapshot.get("raw_file_hash") or "").removeprefix("sha256:")
    if expected_hash and hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
        raise HTTPException(status_code=409, detail="原始报告校验未通过，请恢复原始文件")
    return FileResponse(path, filename=str(snapshot.get("filename") or path.name))


@router.post("/{project_id}/amazon-official/jobs", status_code=202)
@router.post("/{project_id}/amazon-official/refresh", status_code=202)
async def refresh_candidate_amazon_official(
    project_id: str,
    expected_revision: ExpectedRevision,
    payload: AmazonOfficialRefreshRequest,
):
    """Queue bounded official evidence work; a disconnected caller does not lose it."""
    queued = amazon_refresh_jobs.submit(project_id, expected_revision, payload.model_dump(), request_id=payload.request_id)
    return APIResponse(data=queued, message="官方证据任务已提交，可读取进度和已保存结果", source="real")


@router.get("/{project_id}/amazon-official/jobs")
async def list_candidate_amazon_jobs(project_id: str, limit: int = Query(default=20, ge=1, le=50)):
    if not candidate_project_store.get(project_id):
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data={"jobs": amazon_refresh_jobs.list(project_id, limit)}, source="real")


@router.get("/{project_id}/amazon-official/jobs/{job_id}")
async def get_candidate_amazon_job(project_id: str, job_id: str):
    if candidate_project_store.get(project_id) is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=amazon_refresh_jobs.get(project_id, job_id), source="real")


@router.post("/{project_id}/amazon-official/jobs/{job_id}/cancel")
async def cancel_candidate_amazon_job(project_id: str, job_id: str):
    if candidate_project_store.get(project_id) is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=await amazon_refresh_jobs.cancel(project_id, job_id), source="real")


@router.post("/{project_id}/amazon-official/jobs/{job_id}/bind")
async def bind_candidate_amazon_job(project_id: str, job_id: str, expected_revision: ExpectedRevision):
    return APIResponse(data=amazon_refresh_jobs.bind(project_id, job_id, expected_revision), source="real")


@router.get("/{project_id}/amazon-official/{snapshot_id}")
async def get_candidate_amazon_official_snapshot(project_id: str, snapshot_id: str):
    """读取不可变 Amazon 官方 API 原始快照。"""
    project = candidate_project_store.get(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    snapshots = ((project.get("amazon_official") or {}).get("api_snapshots") or [])
    snapshot = next((item for item in snapshots if item.get("snapshot_id") == snapshot_id), None)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Amazon official snapshot not found")
    return APIResponse(data=snapshot, source="real", data_timestamp=snapshot.get("captured_at"))


@router.post("/{project_id}/amazon-official/{snapshot_id}/followup-tasks")
async def generate_candidate_amazon_tasks(project_id: str, snapshot_id: str, expected_revision: ExpectedRevision):
    project = candidate_project_store.generate_amazon_followup_tasks(project_id, snapshot_id, expected_revision=expected_revision)
    if project is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(data=project, message="已按归档洞察生成核验任务；相同证据复用既有任务", source="real")


@router.post("/{project_id}/profit-scenarios")
async def calculate_candidate_profit_scenarios(
    project_id: str,
    expected_revision: ExpectedRevision,
    payload: ProfitCalcRequest,
):
    """在候选工作台内完成三情景利润测算并直接归档。"""
    project = _project_at_revision(project_id, expected_revision)
    scope = project_evidence_scope(project)
    if scope["marketplace"] != "US":
        raise HTTPException(status_code=422, detail="本批正式利润仅支持美国站（USD）")
    quote_id = getattr(payload, "quote_id", None)
    evidence_ids = list(dict.fromkeys(getattr(payload, "evidence_ids", [])))
    quote = find_project_quote(project, quote_id) if quote_id else None
    if quote_id and quote is None:
        raise HTTPException(status_code=422, detail="报价不属于当前候选及商品范围")
    if not set(evidence_ids) <= project_evidence_ids(project):
        raise HTTPException(status_code=422, detail="测算引用的证据不属于当前候选及商品范围")

    calculation = await calculate_profit(payload)
    if not calculation.success or not calculation.data:
        raise HTTPException(status_code=422, detail=calculation.message or "利润测算失败")
    result = calculation.data
    inputs = result.get("inputs_snapshot") or payload.model_dump(mode="json")
    quote_issues = quote_qualification_issues(quote, payload.product_cost, payload.moq, inputs.get("fx_context"), order_units=payload.order_units)
    policy = dict(result.get("data_policy") or {})
    scope_issues = [] if payload.category.strip().lower() == scope["category"].lower() else ["CANDIDATE_CATEGORY_MISMATCH"]
    qualification_issues = quote_issues + scope_issues
    formal = (
        policy.get("mode") == "confirmed_inputs" and policy.get("is_scoring_eligible") is True and not qualification_issues
    )
    policy["candidate_qualification"] = {
        "quote_id": quote_id, "evidence_ids": evidence_ids, "reason_codes": qualification_issues,
    }
    if not formal:
        policy.update(mode="scenario", is_scoring_eligible=False, summary="仅供情景试算，候选条件尚未全部核验")
    result["data_policy"] = policy

    base = (result.get("scenarios") or {}).get("base") or {}
    fees = result.get("fees") or {}
    fee_fields = ("referral_fee", "fba_fee", "storage_fee", "other_platform_fee")
    fee_values = [fees[key] for key in fee_fields if fees.get(key) is not None]
    from app.services.profit_scenarios import total
    fee_total = total(fee_values) if len(fee_values) == len(fee_fields) else None
    cost_section = {
        "selling_price": _profit_input_point(payload.selling_price, "ASSUMPTION"),
        "purchase_cost": (
            {**_point(payload.product_cost, "DERIVED", "confirmed_supplier_quote", 0.95),
             "fact_kind": "QUOTE_CONVERSION", "evidence_id": quote_id, "currency": "USD"}
            if not quote_issues else _profit_input_point(payload.product_cost, "ASSUMPTION")
        ),
        "shipping_cost": _profit_input_point(payload.shipping_cost, "ASSUMPTION"),
        "amazon_fees": (
            {**_point(fee_total, "DERIVED", "verified_fee_inputs", 0.9), "fact_kind": "CALCULATED_FEE"}
            if formal else _profit_input_point(fee_total, "SCENARIO_CALCULATION")
        ),
        "ad_ratio": _profit_input_point(payload.ad_spend_ratio, "ASSUMPTION"),
        "return_rate": _profit_input_point(payload.return_rate, "ASSUMPTION"),
        "tax_tariff": _profit_input_point(payload.duty_tax_ratio, "ASSUMPTION"),
        "monthly_units": _profit_input_point(payload.monthly_units, "ASSUMPTION"),
        "scenarios": result.get("scenarios") or {},
        "scenario_breakdowns": result.get("scenario_breakdowns") or {},
        "stress_test": result.get("stress_test") or {},
        "estimated_platform_breakdown": {key: fees[key] for key in ("referral_fee", "fba_fee") if key in fees},
        "first_order": result.get("first_order") or {},
        "fee_version_meta": result.get("fee_version") or {},
        "fee_version": (result.get("fee_version") or {}).get("fee_version"),
        "profit_margin_pct": base.get("profit_margin_pct"),
        "calculated_at": result.get("calculated_at") or now_iso(),
        "calculation_version": result.get("calculation_version"),
        "data_policy": policy,
        "inputs_snapshot": inputs,
        "quote_id": quote_id,
        "evidence_ids": evidence_ids,
        "scope": scope,
    }
    updated = await run_in_threadpool(candidate_project_store.update,
        project_id, {"sections": {"cost": cost_section}}, expected_revision=expected_revision, save_assessment=True,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Candidate project not found")
    return APIResponse(
        data={"project": updated, "calculation": result},
        message="三情景利润与首单资金压力已归档",
        source="real",
    )


def _profit_input_point(value: Any, fact_kind: str) -> dict:
    return {
        **_point(value, "INFERRED", "candidate_profit_input", 0.0),
        "fact_kind": fact_kind,
    }


def _candidate_sections_from_radar(project: dict, radar: dict) -> dict:
    market = radar.get("competition_evidence") or {}
    keyword_signal = radar.get("keyword_signal") or {}
    supply = radar.get("supply_chain") or {}
    selected = supply.get("selected_supplier") or {}
    risk = radar.get("risk") or {}
    report = market.get("report") or {}
    target_market = project.get("target_market")
    demand = (keyword_signal.get("field_evidence") or {}).get("search_volume") or {}
    market_section = {
        "target_market": _point(target_market, "OBSERVED", "candidate_input", 0.95),
        "keyword": _point(project.get("keyword"), "OBSERVED", "candidate_input", 0.95),
        "captured_at": _point(market.get("saved_at") or keyword_signal.get("traffic_captured_at"),
                              "OBSERVED", market.get("source") or "traffic_keywords", 0.85),
        "demand_evidence": None,
        "demand_score": None,
        "competition_intensity": market.get("competition_intensity"),
    }
    if demand.get("is_scoring_eligible") and demand.get("source_type") == SourceType.OBSERVED.value:
        market_section["demand_evidence"] = {
            **demand,
            "source_name": keyword_signal.get("traffic_keyword_source") or "traffic_keywords",
            "captured_at": keyword_signal.get("traffic_captured_at"),
            "marketplace": target_market,
        }
        market_section["demand_score"] = keyword_signal.get("demand_strength")
    gate = (project.get("system_assessment") or {}).get("evidence_gate") or {}
    if gate.get("active_traffic_binding_id") or gate.get("active_demand_bundle_id"):
        for field in ("demand_evidence", "demand_score", "captured_at"):
            market_section.pop(field, None)
    for field, key in (
        ("competitor_count", "total_competitors"),
        ("competitor_price", "avg_price"),
        ("competitor_rating", "avg_rating"),
        ("competitor_review_count", "avg_reviews"),
    ):
        if gate.get("active_competition_binding_id"):
            market_section.pop("competition_intensity", None)
            continue
        market_section[field] = None
        if market.get("status") == "present" and report.get(key) not in (None, "") and market.get("evidence_id"):
            market_section[field] = {
                **_point(report[key], "DERIVED", market.get("source") or "competition_import", 0.8),
                "captured_at": market.get("saved_at"),
                "evidence_id": market["evidence_id"],
                "marketplace": target_market,
            }

    supply_section = {"primary_supplier": None, "quality_score": None, "quality_gate": supply.get("quality_gate")}
    if supply.get("status") == "present" and supply.get("source") == "real":
        supply_section.update({
            "quality_score": selected.get("quality_score"),
            "primary_supplier": selected or None,
        })

    risk_section = {
        "category": _point(project.get("category"), "OBSERVED", "candidate_input", 0.95),
        "target_market": _point(project.get("target_market"), "OBSERVED", "candidate_input", 0.95),
        "compliance_status": _point(risk.get("risk_gate") or "NEEDS_REVIEW", "INFERRED", risk.get("source") or "risk_rules", risk.get("confidence") or 0.4),
        "patent_status": _point("NEEDS_REVIEW", "INFERRED", "risk_rules", 0.4),
        "trademark_status": _point("NEEDS_REVIEW", "INFERRED", "risk_rules", 0.4),
        "platform_restriction_status": _point(risk.get("risk_gate") or "NEEDS_REVIEW", "INFERRED", "risk_rules", 0.4),
        "risk_gate": risk.get("risk_gate"),
        "is_blocked": risk.get("risk_gate") == "BLOCKED",
        "block_reason": risk.get("summary") if risk.get("risk_gate") == "BLOCKED" else None,
        "knowledge_version": "risk-rules-v1.1",
        "searched_at": now_iso(),
    }
    return {
        "market": market_section,
        "supply_chain": supply_section,
        "risk": risk_section,
        "evidence": {
            "radar_evidence": radar.get("evidence_used") or {},
            "data_source": radar.get("data_source"),
            "captured_at": now_iso(),
        },
    }


def _point(value: Any, source_type: str, source_name: str, confidence: Any) -> dict:
    source_type = normalize_source_type(source_type) if value not in (None, "") else SourceType.UNKNOWN
    eligible, bounded = scoring_eligibility(source_type, confidence if value not in (None, "") else 0)
    return {
        "value": value,
        "source_type": source_type.value,
        "source_name": source_name,
        "captured_at": now_iso(),
        "confidence": bounded,
        "is_scoring_eligible": eligible,
    }


@router.post("/{project_id}/platform-fee-check")
async def platform_fee_check(project_id: str, expected_revision: ExpectedRevision):
    """A temporary benchmark only. Never overwrite the candidate or its fee version."""
    from app.integrations.sp_api import sp_api, sp_api_error_code
    from app.services.platform_fee_check import comparison_quote, compare_fees
    from app.services.integration_runtime_service import external_calls_disabled

    project = await run_in_threadpool(_project_at_revision, project_id, expected_revision)
    try:
        quote = comparison_quote(project)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    if external_calls_disabled():
        raise HTTPException(503, detail="隔离环境已关闭外部调用")
    try:
        rows = await sp_api.get_product_fees_official([quote])
    except Exception as exc:
        raise HTTPException(503, detail={"code": sp_api_error_code(exc), "message": "Amazon 费用查询未完成，未更改原试算"}) from exc
    await run_in_threadpool(_project_at_revision, project_id, expected_revision)
    try:
        result = compare_fees(project["sections"]["cost"], quote, rows, datetime.now(timezone.utc))
    except ValueError as exc:
        raise HTTPException(502, detail=str(exc)) from exc
    return APIResponse(data=result, source="derived")


class WriteCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["tasks", "execution-records", "reviews"]
    original_revision: int = Field(gt=0, strict=True)
    payload: dict[str, Any]


@router.post("/{project_id}/write-check")
def check_candidate_write(project_id: str, request: WriteCheck):
    from app.services.candidate_project_service import reconcile_write
    project = candidate_project_store.get(project_id)
    if not project:
        raise HTTPException(404, detail="候选不存在")
    model = {"tasks": CandidateTaskCreate, "execution-records": ExecutionRecordCreate, "reviews": ReviewCreate}[request.kind]
    try:
        payload = model.model_validate(request.payload).model_dump(mode="json")
        result = reconcile_write(project, request.kind, payload, request.original_revision)
    except ValueError as exc:
        raise HTTPException(422, detail="原始请求内容或编号无效，不能自动重试") from exc
    return APIResponse(data=result, source="derived")
