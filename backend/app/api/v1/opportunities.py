"""Opportunity workspace; network research and candidate conversion are separate routes."""
from typing import Annotated, Literal, Optional
import re
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.routing import APIRoute
from pydantic import Field, model_validator
from app.core.selection_db import RevisionConflict, SelectionDatabaseError
from app.schemas.common import APIResponse
from app.schemas.opportunity import (
    ASIN, DiscoveryId, CatalogSelectionBinding, OpportunityCreate, OpportunityModel, OpportunityUpdate, ReferenceCreate, ReferenceUpdate, ConceptCreate, DiscoverCatalog, CoverBatch,
    SourcingMatchCreate, SourcingMatchUpdate, OpportunityQuoteCreate, OpportunityDemandCreate, HistoricalReferenceReuse,
)
from app.services.market_opportunity_service import market_opportunity_store, OpportunityError
from app.services.opportunity_discovery import opportunity_discovery, preview_price, preview_prices
from app.services.catalog_market_metrics import catalog_market_metrics
from app.services.amazon_catalog_tracking import amazon_catalog_tracking, authorization
from app.services.market_import_service import market_import_store
from app.services.integration_runtime_service import AMAZON_SP, RuntimeDenied
from app.services.opportunity_profit_screen import ProfitScreenInputs, ProfitScreenWrite, ProfitThresholdWrite, preview_cost_threshold
from app.services.opportunity_demand_series import DemandSeriesWrite
from app.services.amazon_research_jobs import ResearchJobError
from app.services.opportunity_discovery_jobs import opportunity_discovery_jobs
from app.services.opportunity_pool_service import read_pool
from app.services.keyword_inspiration import keyword_inspiration
from app.services.amazon_report_inbox import report_inbox
from app.services.amazon_keyword_monitor import matches_scope, scope_options, term_category
from app.services.amazon_official_evidence_service import amazon_official_evidence_service
from app.api.v1.auth import require_owner
from app.models.user import User
from app.services.opportunity_follow_up import FollowUpWrite
from app.schemas.opportunity import RequestIdentity


class OpportunityRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def handle(request):
            try:
                return await handler(request)
            except RuntimeDenied as exc:
                raise HTTPException(exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc
            except ResearchJobError as exc:
                raise HTTPException(exc.status_code, detail={"code": exc.code}) from exc
            except OpportunityError as exc:
                raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc), **exc.details}) from exc
            except RevisionConflict as exc:
                raise HTTPException(status_code=409, detail={"code": "REVISION_CONFLICT", "message": "资料已更新，请读取最新版本后核对",
                    "expected_revision": exc.expected_revision, "current_revision": exc.current_revision}) from exc
            except SelectionDatabaseError as exc:
                raise HTTPException(status_code=503, detail={"code": "OPPORTUNITY_STORAGE_UNAVAILABLE", "message": "机会资料暂时不可用"}) from exc
        return handle


router = APIRouter(route_class=OpportunityRoute)
IfMatch = Annotated[Optional[list[str]], Header(alias="If-Match")]


def _revision(values):
    if values is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "读取资料版本后再保存"})
    value = values[0].strip() if len(values) == 1 else ""
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if not re.fullmatch(r"[0-9]{1,19}", value):
        raise HTTPException(status_code=422, detail={"code": "INVALID_REVISION"})
    return int(value)


def _body(payload):
    return payload.model_dump(mode="json", exclude={"request_id"})


class DiscoveryJobCreate(DiscoverCatalog, RequestIdentity):
    expand_from: Optional[DiscoveryId] = None


@router.get("/discover/inspiration")
def discover_keyword_inspiration(
    category: Literal["storage_organization", "recent"] = "storage_organization",
    keyword: str = Query(default="", max_length=200), owner: User = Depends(require_owner),
    category_scope: str = Query(default="", max_length=80),
    trend: Literal["", "rising", "falling", "stable", "insufficient"] = "",
):
    value = keyword_inspiration(opportunity_discovery_jobs.db, str(owner.id), category, keyword,
                                feedback_loader=amazon_official_evidence_service.historical_us_topics)
    nodes = report_inbox.taxonomy(str(owner.id))
    report_groups = report_inbox.source_groups(str(owner.id), keyword, category_scope=category_scope, trend=trend)
    catalog_groups = []
    if not trend:
        for group in value["groups"]:
            terms = [{**term, "category": term_category(term, nodes=nodes)} for term in group["terms"]]
            terms = [term for term in terms if matches_scope(term["category"], category_scope)]
            if terms:
                catalog_groups.append({**group, "terms": terms})
    value["groups"] = report_groups + catalog_groups
    value["scopes"] = scope_options(nodes)
    return APIResponse(data=value, source="real")


@router.post("/discover/jobs", status_code=202)
async def submit_catalog_job(payload: DiscoveryJobCreate, owner: User = Depends(require_owner)):
    return APIResponse(data=opportunity_discovery_jobs.submit_discovery(str(owner.id), payload.keyword,
        payload.asins, payload.request_id, expand_from=payload.expand_from), source="real")


@router.get("/discover/jobs/{job_id}")
async def get_catalog_job(job_id: str, owner: User = Depends(require_owner)):
    return APIResponse(data=opportunity_discovery_jobs.get(str(owner.id), job_id), source="real")


@router.post("/discover/jobs/{job_id}/asins/{asin}/price")
async def get_catalog_preview_price(job_id: DiscoveryId, asin: ASIN, owner: User = Depends(require_owner)):
    return APIResponse(data=await preview_price(opportunity_discovery_jobs, str(owner.id), job_id, asin.upper(),
                                                tracker=amazon_catalog_tracking), source="real")


class PreviewPricesCreate(OpportunityModel):
    asins: list[ASIN] = Field(min_length=2, max_length=4)


@router.post("/discover/jobs/{job_id}/preview-prices")
async def get_catalog_preview_prices(job_id: DiscoveryId, payload: PreviewPricesCreate, owner: User = Depends(require_owner)):
    asins = list(dict.fromkeys(asin.upper() for asin in payload.asins))
    if len(asins) < 2:
        raise ResearchJobError("POOL_RESEARCH_SAMPLE_LIMIT", 422)
    return APIResponse(data=await preview_prices(opportunity_discovery_jobs, str(owner.id), job_id, asins,
                                                 tracker=amazon_catalog_tracking), source="real")


@router.post("/discover/jobs/{job_id}/asins/{asin}/market-metrics")
async def get_catalog_market_metrics(job_id: DiscoveryId, asin: ASIN, owner: User = Depends(require_owner)):
    _, row = opportunity_discovery_jobs.catalog_reference(str(owner.id), job_id, asin.upper())
    data = await catalog_market_metrics.lookup(row)
    opportunity_discovery_jobs.catalog_reference(str(owner.id), job_id, asin.upper())
    return APIResponse(data=data, source="real")


class CatalogPageReview(OpportunityModel):
    rating: Optional[float] = Field(default=None, ge=1, le=5, strict=True)
    rating_count: Optional[int] = Field(default=None, ge=0, le=1_000_000_000, strict=True)
    review_count: Optional[int] = Field(default=None, ge=0, le=1_000_000_000, strict=True)
    scope: Literal["page", "variation", "child"] = "page"

    @model_validator(mode="after")
    def require_observation(self):
        if all(value is None for value in (self.rating, self.rating_count, self.review_count)):
            raise ValueError("至少填写一项 Amazon 页面数据")
        return self


class CatalogTrackingWrite(OpportunityModel):
    enabled: bool = Field(strict=True)


@router.get("/discover/jobs/{job_id}/asins/{asin}/observations")
async def get_catalog_observations(job_id: DiscoveryId, asin: ASIN, owner: User = Depends(require_owner)):
    _, row = opportunity_discovery_jobs.catalog_reference(str(owner.id), job_id, asin.upper())
    return APIResponse(data=amazon_catalog_tracking.get(str(owner.id), row["asin"]), source="real")


@router.put("/discover/jobs/{job_id}/asins/{asin}/observations/review")
async def save_catalog_review(job_id: DiscoveryId, asin: ASIN, payload: CatalogPageReview,
                              owner: User = Depends(require_owner)):
    _, row = opportunity_discovery_jobs.catalog_reference(str(owner.id), job_id, asin.upper())
    if payload.scope == "child" and row.get("variation_role") != "child":
        raise OpportunityError("CATALOG_CHILD_REQUIRED", "请选择目录已确认的子 ASIN", 422)
    return APIResponse(data=amazon_catalog_tracking.record_review(str(owner.id), row, _body(payload)), source="manual")


@router.put("/discover/jobs/{job_id}/asins/{asin}/observations/tracking")
async def change_catalog_tracking(job_id: DiscoveryId, asin: ASIN, payload: CatalogTrackingWrite,
                                  owner: User = Depends(require_owner)):
    _, row = opportunity_discovery_jobs.catalog_reference(str(owner.id), job_id, asin.upper())
    service = opportunity_discovery_jobs.service
    if payload.enabled:
        if row.get("variation_role") == "parent":
            raise OpportunityError("CATALOG_PARENT_TRACKING", "请选择具体子 ASIN 开始跟踪", 422)
        if not service.client.is_configured:
            raise OpportunityError("SP_API_UNCONFIGURED", "请先配置 Amazon SP-API", 503)
        amazon_catalog_tracking.runtime.check_enabled(AMAZON_SP)
    value = amazon_catalog_tracking.set_tracking(str(owner.id), row, payload.enabled, authorization(service))
    return APIResponse(data=value, source="real")


@router.get("/discover/jobs/{job_id}/pool")
async def get_opportunity_pool(
    job_id: str, owner: User = Depends(require_owner),
    pricing_job_id: Optional[str] = Query(default=None, max_length=100),
    pricing_jobs: list[DiscoveryId] = Query(default=[], max_length=6),
    feedback_job: Optional[DiscoveryId] = None,
    fees_job: Optional[DiscoveryId] = None,
    restrictions_job: Optional[DiscoveryId] = None,
    opportunity_id: Optional[str] = Query(default=None, max_length=100),
):
    return APIResponse(data=read_pool(
        str(owner.id), job_id, pricing_job_id=pricing_job_id, pricing_job_ids=pricing_jobs,
        opportunity_id=opportunity_id, evidence_jobs={
            "reference_enrichment": feedback_job, "fees": fees_job, "restrictions": restrictions_job,
        },
    ), source="real")


class PoolPricingCreate(RequestIdentity):
    asins: list[ASIN] = Field(min_length=1, max_length=20)


@router.post("/discover/jobs/{job_id}/pricing", status_code=202)
async def submit_pool_pricing(job_id: str, payload: PoolPricingCreate, owner: User = Depends(require_owner)):
    return APIResponse(data=opportunity_discovery_jobs.submit_pricing(str(owner.id), job_id,
        payload.asins, payload.request_id), source="real")


class PoolResearchCreate(RequestIdentity):
    operation: Literal["reference_enrichment", "fees", "restrictions"]
    asins: list[ASIN] = Field(min_length=1, max_length=3)
    selling_price: Optional[float] = Field(default=None, gt=0, le=1e7)
    shipping_price: Optional[float] = Field(default=None, ge=0, le=1e7)
    fulfillment: Optional[Literal["FBA", "FBM"]] = None
    include_review_impact: bool = False


@router.post("/discover/jobs/{job_id}/evidence", status_code=202)
async def submit_pool_evidence(job_id: str, payload: PoolResearchCreate, owner: User = Depends(require_owner)):
    fees = None
    if payload.operation == "fees":
        if payload.selling_price is None or payload.shipping_price is None or payload.fulfillment is None:
            raise ResearchJobError("POOL_FEE_SCENARIO_REQUIRED", 422)
        fees = {"selling_price": payload.selling_price, "shipping_price": payload.shipping_price,
                "fulfillment": payload.fulfillment}
    return APIResponse(data=opportunity_discovery_jobs.submit_pool_research(
        str(owner.id), job_id, payload.operation, payload.asins, payload.request_id, fee_inputs=fees,
        include_review_impact=payload.include_review_impact,
    ), source="real")


@router.post("/discover/jobs/{job_id}/cancel")
async def cancel_catalog_job(job_id: str, owner: User = Depends(require_owner)):
    return APIResponse(data=await opportunity_discovery_jobs.cancel(str(owner.id), job_id), source="real")


def compact_opportunity(item, fields):
    # Keep search and grouping independent: historical ASINs are searchable but never merge groups.
    result = {field:item.get(field) for field in fields}
    result.update({k:item.get(k) for k in ("category","created_at","updated_at")})
    result["reference_asins"] = sorted({r["asin"] for r in item["references"]})
    result["group_asins"] = sorted({r["asin"] for r in item["references"]
                                    if r.get("role")=="direct" and r.get("scope")==item["research_scope"]})
    result["search_terms"] = list(dict.fromkeys(t for t in [
        item.get("name_zh"), *(c.get("name") for c in item["concepts"]),
        *(v.get("name") for c in item["concepts"] for v in c.get("versions",[]))
    ] if t))
    return result


@router.get("")
def list_opportunities(status: Optional[str] = Query(default=None, pattern="^(active|watch|archived)$"),
                       compact: bool = False):
    items = market_opportunity_store.list_opportunities(status=status)
    if compact:
        fields = ("opportunity_id", "revision", "keyword", "status", "follow_up", "presentation", "summary",
                  "readiness", "evidence_review", "decision_next_step", "profit_screen_summary", "profit_threshold_summary")
        items = [compact_opportunity(item,fields) for item in items]
    return APIResponse(data={"opportunities": items}, source="real")


@router.post("")
async def create_opportunity(payload: OpportunityCreate, owner: User = Depends(require_owner)):
    return APIResponse(data=market_opportunity_store.create(
        _body(payload), request_id=payload.request_id, catalog_owner=str(owner.id)), source="manual")


@router.post("/discover")
async def discover_catalog(payload: DiscoverCatalog):
    return APIResponse(data=await opportunity_discovery.discover(payload.keyword, payload.asins), source="real")


@router.get("/discover/reports")
async def discover_reports(keyword: str = Query(min_length=1, max_length=200)):
    return APIResponse(data={"reports": market_import_store.list("US", keyword)}, source="real")


@router.post("/covers/backfill")
async def backfill_covers(payload: CoverBatch):
    return APIResponse(data={"results": await opportunity_discovery.fill_covers(payload.opportunities)}, source="real")


@router.get("/review/candidates")
def review_candidate_history():
    from app.services.evidence_quality import candidate_review
    from app.services.candidate_project_service import candidate_project_store, CANDIDATE_NAMESPACE
    with candidate_project_store.db.read() as tx:
        rows = [dict(project_id=row.id, keyword=row.payload.get("keyword"), findings=issues)
                for row in tx.list(CANDIDATE_NAMESPACE) if (issues := candidate_review(row.payload))]
    return APIResponse(data={"candidates": rows}, source="real")


@router.get("/{opportunity_id}")
async def get_opportunity(opportunity_id: str):
    value = market_opportunity_store.get(opportunity_id)
    if value is None: raise HTTPException(status_code=404, detail={"code": "OPPORTUNITY_NOT_FOUND"})
    return APIResponse(data={"opportunity": value}, source="real")


@router.post("/{opportunity_id}/profit-screen")
async def profit_screen(opportunity_id: str, payload: ProfitScreenWrite, if_match: IfMatch = None):
    return APIResponse(data=market_opportunity_store.save_profit_screen(
        opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id), source="derived")


@router.post("/{opportunity_id}/profit-screen/threshold")
async def estimate_cost_threshold(opportunity_id: str, payload: ProfitScreenInputs):
    value = market_opportunity_store.get(opportunity_id)
    if value is None:
        raise OpportunityError("OPPORTUNITY_NOT_FOUND", "机会不存在", 404)
    return APIResponse(data=preview_cost_threshold(value, payload.model_dump(mode="json")), source="derived")


@router.post("/{opportunity_id}/profit-screen/threshold/save")
async def save_cost_threshold(opportunity_id: str, payload: ProfitThresholdWrite, if_match: IfMatch = None):
    return APIResponse(data=market_opportunity_store.save_profit_threshold(
        opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id), source="derived")


@router.post("/{opportunity_id}/follow-up")
def record_follow_up(opportunity_id: str, payload: FollowUpWrite, if_match: IfMatch = None):
    result = market_opportunity_store.follow_up(opportunity_id, _body(payload), expected_revision=_revision(if_match),
                                                request_id=payload.request_id)
    return APIResponse(data=result, source="manual")


@router.patch("/{opportunity_id}")
async def update_opportunity(opportunity_id: str, payload: OpportunityUpdate, if_match: IfMatch = None):
    result = market_opportunity_store.update(opportunity_id, payload.model_dump(mode="json", exclude_unset=True), expected_revision=_revision(if_match))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/catalog-selection")
async def bind_catalog_selection(
    opportunity_id: str, payload: CatalogSelectionBinding, if_match: IfMatch = None,
    owner: User = Depends(require_owner),
):
    result = market_opportunity_store.bind_catalog_selection(
        opportunity_id, _body(payload), owner=str(owner.id), expected_revision=_revision(if_match),
        request_id=payload.request_id,
    )
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/references")
async def add_reference(opportunity_id: str, payload: ReferenceCreate, if_match: IfMatch = None):
    result = market_opportunity_store.add_reference(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id)
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/references/reuse")
async def reuse_historical_reference(opportunity_id: str, payload: HistoricalReferenceReuse, if_match: IfMatch = None):
    result = market_opportunity_store.reuse_historical_reference(
        opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id)
    return APIResponse(data=result, source="manual")


@router.patch("/{opportunity_id}/references/{reference_id}")
async def update_reference(opportunity_id: str, reference_id: str, payload: ReferenceUpdate, if_match: IfMatch = None):
    result = market_opportunity_store.update_reference(opportunity_id, reference_id, payload.model_dump(mode="json", exclude_unset=True), expected_revision=_revision(if_match))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/concepts")
async def add_concept(opportunity_id: str, payload: ConceptCreate, if_match: IfMatch = None, owner: User = Depends(require_owner)):
    result = market_opportunity_store.add_concept(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id, owner_id=str(owner.id))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/concepts/{concept_id}/versions")
async def add_concept_version(opportunity_id: str, concept_id: str, payload: ConceptCreate, if_match: IfMatch = None, owner: User = Depends(require_owner)):
    result = market_opportunity_store.add_concept(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id, concept_id=concept_id, owner_id=str(owner.id))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/sourcing-matches")
async def add_sourcing_match(opportunity_id: str, payload: SourcingMatchCreate, if_match: IfMatch = None):
    revision, data = _revision(if_match), _body(payload)
    if payload.source.kind == "CAPTURE" and payload.source.detail_task_id is None:
        data["source"].pop("detail_task_id", None)
    replay = market_opportunity_store.request_replay(opportunity_id, "sourcing_match", payload.request_id, data)
    if replay is not None:
        return APIResponse(data=replay, source="manual")
    opportunity = market_opportunity_store.get(opportunity_id)
    if opportunity is None:
        raise OpportunityError("OPPORTUNITY_NOT_FOUND", "机会不存在", 404)
    if opportunity["revision"] != revision:
        raise RevisionConflict(revision, opportunity["revision"])
    from app.api.v1.candidates import _resolve_candidate_source, OfferUrlSource, CaptureOfferSource
    model = OfferUrlSource if payload.source.kind == "OFFER_URL" else CaptureOfferSource
    verified = await _resolve_candidate_source(model(**payload.source.model_dump(exclude={"detail_task_id"})))
    if payload.source.kind == "CAPTURE" and payload.source.detail_task_id:
        from app.integrations.scraper_1688_client import scraper_1688
        from app.services.sourcing_detail_observation import detail_observation
        proof = detail_observation(await scraper_1688.get_crawl_run(payload.source.detail_task_id),
            payload.source.detail_task_id, payload.source.capture_task_id, payload.source.offer_id)
        if proof is None:
            raise OpportunityError("DETAIL_SOURCE_UNVERIFIED", "商品详情与此列表采集及商品不匹配，或详情尚未完成", 422)
        verified["detail_observation"] = proof
    result = market_opportunity_store.add_sourcing_match(opportunity_id, data, expected_revision=revision,
                                                        request_id=payload.request_id, verified_source=verified)
    return APIResponse(data=result, source="manual")


@router.patch("/{opportunity_id}/sourcing-matches/{match_id}")
async def update_sourcing_match(opportunity_id: str, match_id: str, payload: SourcingMatchUpdate, if_match: IfMatch = None):
    result = market_opportunity_store.update_sourcing_match(opportunity_id, match_id, payload.model_dump(mode="json", exclude_unset=True), expected_revision=_revision(if_match))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/sourcing-matches/{match_id}/quotes")
async def add_quote(opportunity_id: str, match_id: str, payload: OpportunityQuoteCreate, if_match: IfMatch = None):
    result = market_opportunity_store.add_quote(opportunity_id, match_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id)
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/demand-evidence")
async def add_demand_evidence(opportunity_id: str, payload: OpportunityDemandCreate, if_match: IfMatch = None):
    result = market_opportunity_store.add_demand_evidence(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id)
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/demand-series")
async def bind_demand_series(opportunity_id: str, payload: DemandSeriesWrite, if_match: IfMatch = None):
    return APIResponse(data=market_opportunity_store.bind_demand_series(
        opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id), source="manual")
