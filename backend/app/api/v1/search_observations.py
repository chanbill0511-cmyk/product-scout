"""Owner-only immutable archives of manually supplied Amazon US result pages."""
import base64
from datetime import datetime, timezone
import gzip
import hashlib
import uuid

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import AwareDatetime, Field

from app.api.v1.opportunities import IfMatch, OpportunityRoute, _revision
from app.schemas.common import APIResponse
from app.schemas.opportunity import RequestIdentity
from app.services.amazon_search_observation import FILES, LIMIT, PAGES, archive
from app.services.market_import_service import normalize_keyword
from app.services.market_opportunity_service import market_opportunity_store, opportunity_research_scope, OpportunityError

router = APIRouter(route_class=OpportunityRoute)


@router.post("")
def import_page(keyword: str = Form(min_length=2, max_length=200), source_url: str = Form(max_length=4096),
                captured_at: AwareDatetime = Form(), file: UploadFile = File()):
    raw = file.file.read(LIMIT + 1)
    try:
        result = archive(market_opportunity_store.db, raw, keyword, source_url, captured_at)
    except (ValueError, AssertionError) as exc:
        reason = "请提供 UTF-8 编码的搜索结果 HTML" if isinstance(exc, UnicodeError) else str(exc)
        raise HTTPException(422, detail=reason or "页面格式无法识别") from exc
    return APIResponse(data=result, source="manual", data_timestamp=result["captured_at"])


@router.post("/capture")
async def capture_page(keyword: str = Query(min_length=2,max_length=200)):
    import asyncio
    import websockets
    from app.services.search_browser import collect_cards, ExportPaused
    try:
        raw, url, at = await asyncio.wait_for(collect_cards(keyword), 35)
        result = await asyncio.to_thread(archive,market_opportunity_store.db,raw,keyword,url,at,source_type="CHROME_CARDS")
    except (ExportPaused, OSError, asyncio.TimeoutError, websockets.WebSocketException) as exc:
        raise HTTPException(503, detail="专用 Chrome 暂不可用或页面需要验证。请检查浏览器，或手动导入 HTML") from exc
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    return APIResponse(data=result,source="real",data_timestamp=result["captured_at"])


@router.get("")
def history(keyword: str = Query(min_length=2, max_length=200)):
    fields = ("captured_at", "count", "signals", "source_url", "source_type")
    with market_opportunity_store.db.read() as tx:
        rows = tx.list_fields(PAGES, tuple("$."+k for k in fields), where={"$.keyword":normalize_keyword(keyword)}, limit=100)
    return APIResponse(data=[dict(snapshot_id=row[0], **dict(zip(fields, row[1:]))) for row in rows], source="manual")


@router.get("/{snapshot_id}")
def detail(snapshot_id: str):
    with market_opportunity_store.db.read() as tx:
        page = tx.get(PAGES, snapshot_id)
    if not page:
        raise HTTPException(404, detail="未找到搜索页记录")
    return APIResponse(data=page.payload, source="real" if page.payload.get("source_type") == "CHROME_CARDS" else "manual", data_timestamp=page.payload["captured_at"])


@router.get("/{snapshot_id}/raw")
def raw_file(snapshot_id: str):
    with market_opportunity_store.db.read() as tx:
        page, blob = tx.get(PAGES, snapshot_id), tx.get(FILES, snapshot_id)
    if not page or not blob:
        raise HTTPException(404, detail="未找到原始文件")
    raw = gzip.decompress(base64.b64decode(blob.payload["gzip_base64"]))
    if hashlib.sha256(raw).hexdigest() != snapshot_id:
        raise HTTPException(409, detail="原始文件校验失败")
    # Never execute HTML from an import in the application origin.
    return Response(raw, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="amazon-us-{snapshot_id[:12]}.html.txt"',
        "X-Content-Type-Options":"nosniff", "Content-Security-Policy":"sandbox; default-src 'none'",
        "Cache-Control":"private, no-store"})


class Attach(RequestIdentity):
    opportunity_id: str = Field(min_length=1, max_length=100)
    positions: list[int] = Field(min_length=1, max_length=50)


@router.post("/{snapshot_id}/references")
def link(snapshot_id: str, payload: Attach, if_match: IfMatch = None):
    def apply(value, data, tx):
        page = tx.get(PAGES, snapshot_id)
        scope = opportunity_research_scope(value)
        if not page or page.payload["keyword"] != scope["keyword"] or page.payload["marketplace"] != scope["marketplace"]:
            raise OpportunityError("OBSERVATION_SCOPE_MISMATCH", "只可加入相同关键词的美国站机会")
        if value["status"] == "archived":
            raise OpportunityError("ARCHIVED_OPPORTUNITY", "请先恢复已归档机会")
        choices = {r["position"]:r for r in page.payload["products"]}
        seen = set()
        changed = False
        for position in data["positions"]:
            item = choices.get(position)
            if not item or item["asin"] in seen:
                raise OpportunityError("INVALID_OBSERVATION", "请选择有效的商品位置，同一 ASIN 只选择一次")
            seen.add(item["asin"])
            ref = next((r for r in value["references"] if r["asin"] == item["asin"]), None)
            if ref and (ref["scope"] != scope or ref["role"] == "excluded"):
                raise OpportunityError("REFERENCE_SCOPE_MISMATCH", "已排除或属于历史范围的商品须在机会内单独核对")
            if not ref:
                ref = market_opportunity_store._reference_record(value, {"title":item["title"]}, item["asin"], scope, str(uuid.uuid4()))
                ref.update(brand=item["brand"], main_image_url=item["main_image_url"], marketplace="US",
                           source_type=page.payload["source_type"], note="美国站搜索页观察，仅供同类核对")
                value["references"].append(ref)
            observations = ref.setdefault("search_observations", [])
            if not any(o["snapshot_id"] == snapshot_id and o["position"] == position for o in observations):
                observations.append(dict(item, snapshot_id=snapshot_id, captured_at=page.payload["captured_at"],
                                         source_url=page.payload["source_url"], marketplace="US"))
                changed = True
        return snapshot_id, changed

    result = market_opportunity_store._change(payload.opportunity_id, _revision(if_match), "search_observation",
        {"snapshot_id":snapshot_id, "positions":payload.positions}, apply, request_id=payload.request_id)
    return APIResponse(data={"revision": result["opportunity"]["revision"], "reused":result["reused"]}, source="manual")
