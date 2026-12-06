"""Owner controls for the local Amazon report inbox."""
import asyncio
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.v1.auth import require_owner
from app.models.user import User
from app.schemas.common import APIResponse
from app.services.amazon_report_archive import CHUNK, open_report, original_path
from app.services.amazon_report_inbox import PUBLIC_REPORTS, report_inbox
from app.services.amazon_report_browser import ExportPaused, seller_central_browser
from app.services.integration_runtime_service import external_calls_disabled
from typing import Literal, Optional
from app.services.amazon_report_parser import ReportFormatError
from app.services.amazon_keyword_monitor import matches_scope, scope_options, term_category

router = APIRouter()


class ReportPreferences(BaseModel):
    watch_downloads: bool = False
    api_weekly: bool = False
    browser_weekly: bool = False
    browser_poe: bool = False
    poe_urls: list[str] = Field(default_factory=list, max_length=10)
    focus: list[str] = Field(default_factory=list, max_length=30)
    monitor_scope: str = Field(default="", max_length=80)
    clicked_filter: str = Field(default="", max_length=120)


class ScopeRequest(BaseModel):
    scope: str = Field(min_length=1, max_length=80)


class CategoryLabel(ScopeRequest):
    name_zh: str = Field(min_length=1, max_length=120)


class DesktopImport(BaseModel):
    source_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class WeeklyImport(BaseModel):
    period_end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


def invalid(exc):
    return HTTPException(422, detail={"message": str(exc)})


@router.get("")
def inbox(owner: User = Depends(require_owner)):
    return APIResponse(data=report_inbox.status(str(owner.id)), source="real")


@router.get("/taxonomy")
def category_options(owner: User = Depends(require_owner)):
    return APIResponse(data=scope_options(report_inbox.taxonomy(str(owner.id))), source="real")


@router.put("/settings")
async def update_schedule(payload: ReportPreferences, owner: User = Depends(require_owner)):
    if any(not word.strip() or len(word) > 200 for word in payload.focus):
        raise HTTPException(422, detail={"message": "每个研究词须为 1–200 个字符"})
    try:
        value = report_inbox.configure(str(owner.id), payload.model_dump(exclude={"api_weekly"}) | {"api_weekly": False})
    except ReportFormatError as exc:
        raise invalid(exc) from exc
    return APIResponse(data=value, source="real")


@router.post("/downloads", status_code=202)
async def pickup(payload: DesktopImport, owner: User = Depends(require_owner)):
    try:
        value = await asyncio.to_thread(report_inbox.enqueue_download, str(owner.id), payload.source_id)
    except ReportFormatError as exc:
        raise invalid(exc) from exc
    return APIResponse(data=value, source="real")


@router.post("/permissions")
async def check_reports_permission(owner: User = Depends(require_owner)):
    try:
        value = await report_inbox.probe_permission(str(owner.id))
    except ReportFormatError as exc:
        raise invalid(exc) from exc
    return APIResponse(data=value, source="real")


@router.post("/jobs/{job_id}/archive")
def archive_job(job_id: str, owner: User = Depends(require_owner)):
    try:
        value = report_inbox.archive_job(str(owner.id), job_id)
    except ReportFormatError as exc:
        raise invalid(exc) from exc
    return APIResponse(data=value, source="real")


@router.post("/weekly", status_code=202)
async def request_week(payload: WeeklyImport, owner: User = Depends(require_owner)):
    try:
        value = report_inbox.enqueue_week(str(owner.id), payload.period_end)
    except (ReportFormatError, ValueError) as exc:
        raise invalid(exc) from exc
    return APIResponse(data=value, source="real")


class BrowserImport(BaseModel):
    kind: Literal["poe", "search_terms"]
    scope: Optional[str] = Field(default=None, min_length=1, max_length=80)
    clicked_filter: Optional[str] = Field(default=None, max_length=120)


@router.post("/browser/open")
async def open_browser():
    if external_calls_disabled():
        raise HTTPException(423, detail={"message": "恢复会话已暂停外部下载"})
    try:
        await seller_central_browser.launch()
    except ReportFormatError as exc:
        raise invalid(exc) from exc
    return APIResponse(data={"opened": True}, source="real")


@router.post("/browser/download", status_code=202)
async def browser_download(payload: BrowserImport, owner: User = Depends(require_owner)):
    try:
        jobs = report_inbox.enqueue_browser(str(owner.id), payload.kind, scope=payload.scope,
                                            clicked_filter=payload.clicked_filter)
    except ReportFormatError as exc:
        raise invalid(exc) from exc
    return APIResponse(data={"jobs": jobs}, source="real")


@router.post("/jobs/{job_id}/retry", status_code=202)
async def retry(job_id: str, owner: User = Depends(require_owner)):
    try:
        value = report_inbox.retry(str(owner.id), job_id)
    except ReportFormatError as exc:
        raise invalid(exc) from exc
    return APIResponse(data=value, source="real")


@router.get("/archive")
def archive_list(category_scope: str = Query(default="", max_length=80), offset: int = Query(default=0, ge=0, le=1000),
                 owner: User = Depends(require_owner)):
    return APIResponse(data=report_inbox.archive_list(str(owner.id), category_scope, offset), source="real")


@router.get("/summary")
def category_summary(category_scope: str = Query(default="", max_length=80), owner: User = Depends(require_owner)):
    return APIResponse(data=report_inbox.category_summary(str(owner.id), category_scope), source="real")


@router.post("/taxonomy/sync")
async def sync_categories(payload: ScopeRequest, owner: User = Depends(require_owner)):
    try:
        options = await report_inbox.sync_branch(str(owner.id), payload.scope)
    except ExportPaused as exc:
        raise HTTPException(409, detail={"message": str(exc)}) from exc
    except ReportFormatError as exc:
        raise invalid(exc) from exc
    return APIResponse(data={"scopes": options}, source="real")


@router.put("/taxonomy/label")
def edit_category_label(payload: CategoryLabel, owner: User = Depends(require_owner)):
    owner_id = str(owner.id)
    node = report_inbox.taxonomy(owner_id).get(payload.scope)
    text = payload.name_zh.strip()
    if not node or not text:
        raise HTTPException(422, detail={"message": "请选择类目并填写中文名称"})
    report_inbox.save_taxonomy(owner_id, {node["id"]: {**node, "zh": text, "zh_source": "manual"}}, manual=True)
    return APIResponse(data={"scope": payload.scope}, source="real")


@router.get("/{report_id}")
def report(report_id: str, keyword: str = Query(default="", max_length=200), category_scope: str = Query(default="", max_length=80), owner: User = Depends(require_owner)):
    value = report_inbox.report(str(owner.id), report_id)
    if not value:
        raise HTTPException(404, detail="报告不存在")
    term = keyword.strip().casefold()
    facts = []
    nodes = report_inbox.taxonomy(str(owner.id))
    for fact in value["facts"]:
        category = term_category(fact, niche=value.get("niche"), nodes=nodes)
        if matches_scope(category, category_scope) and (not term or term in fact["keyword"].casefold() or term in (category.get("keyword_zh") or "")):
            facts.append({**fact, "category": category})
    return APIResponse(data={"report": {key: value.get(key) for key in PUBLIC_REPORTS},
                             "facts": facts[:100], "matched": len(facts)}, source="real")


@router.get("/{report_id}/original")
def archive(report_id: str, owner: User = Depends(require_owner)):
    value = report_inbox.report(str(owner.id), report_id)
    if not value:
        raise HTTPException(404, detail="报告不存在")
    if value.get("original_state") not in {None, "managed"}:
        raise HTTPException(409, detail="此记录保留结构化证据，应用中没有原件副本")
    path = original_path(report_inbox.root, value["sha256"])
    if not path.is_file():
        raise HTTPException(409, detail="报告原件暂不可用")

    def blocks():
        with open_report(path) as stream:
            while chunk := stream.read(CHUNK):
                yield chunk

    name = value["display_name"].replace("\r", "").replace("\n", "")
    if not re.search(r"\.(csv|json|gz)$", name, re.I):
        name += value.get("original_suffix", ".csv")
    return StreamingResponse(blocks(), media_type="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name),
                 "Content-Length": str(value["size"]), "Cache-Control": "no-store"})
