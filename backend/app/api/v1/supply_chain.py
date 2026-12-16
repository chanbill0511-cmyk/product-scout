"""供应链接口 — 1688/阿里国际站搜索，Redis 缓存 24 小时"""
import math
import json
import logging
import asyncio
import os
import re
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Query, HTTPException
from fastapi.responses import Response
import httpx
from pydantic import BaseModel, Field
from app.services.supply_chain_v2 import SupplyChainServiceV2, supplier_search_source
from app.integrations.alibaba_api import alibaba_api
from app.core.cache import cache
from app.schemas.common import APIResponse
from app.schemas.evidence import SourceType, field_evidence
from app.services.opportunity_input_builder import score_canonical_opportunity
from app.services.opportunity_evidence_context import (
    missing_evidence,
    sp_api_evidence_status,
    supply_chain_evidence,
)
from app.services.opportunity_audit import record_opportunity_decision
from app.services.ai_product_advisor import build_ai_product_brief, ai_advisor_history_store
from app.services.decision_run_service import (
    record_decision_run_from_ai_brief,
    record_decision_run_from_supply_chain,
)
from app.services.integration_runtime_service import SCRAPER_1688, RuntimeDenied, integration_runtime
from app.services.supplier_quote import listing_currency
from app.services.supplier_title_match import annotate_title_matches

logger = logging.getLogger(__name__)
router = APIRouter()
supply_service = SupplyChainServiceV2()
SCRAPER_HISTORY_REUSE_HOURS = 24
CDP_URL = "http://127.0.0.1:9222"
CHROME_BIN = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
SCRAPER_DIR = Path(os.getenv("PRODUCTSCOUT_SCRAPER_ROOT") or Path(__file__).resolve().parents[5] / "1688-scraper").expanduser().resolve()
CHROME_PROFILE_DIR = SCRAPER_DIR / "data" / "chrome_profile"
IMAGE_HOSTS = {"cbu01.alicdn.com", "img.1688.com", "img.alicdn.com"}
_image_slots = asyncio.Semaphore(3)
_scraper_service_lock = asyncio.Lock()
_scraper_browser_lock = asyncio.Lock()
_cdp_launch_lock = threading.Lock()
SCRAPER_STARTUP_SECONDS = 12
CDP_STARTUP_SECONDS = 9


class CrawlSearchRequest(BaseModel):
    keyword: str = Field(..., min_length=1)
    force_refresh: bool = False
    page: int = Field(default=1, ge=1, le=100)
    page_size: int = Field(default=20, ge=1, le=60)
    max_pages: int = Field(default=1, ge=1, le=3)
    target_results: int = Field(default=40, ge=1, le=180)
    sort: str = "default"
    price_min: Optional[float] = None
    price_max: Optional[float] = None
    net_type: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    prov: Optional[str] = None
    city: Optional[str] = None


class SupplyChainAIBriefRequest(BaseModel):
    mode: str = Field(default="supply_chain", description="supply_chain / full_chain")
    keyword: str = ""
    category: str = ""
    supplier_search: dict = Field(default_factory=dict)
    selected_supplier: dict = Field(default_factory=dict)
    supplier_scoring: list[dict] = Field(default_factory=list)
    cost_breakdown: dict = Field(default_factory=dict)
    final_opportunity: dict = Field(default_factory=dict)
    snapshot_diff: dict = Field(default_factory=dict)


def _parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _capture_at(run: dict, result: Optional[dict] = None) -> Optional[str]:
    if result is not None and "captured_at" in result:
        return result["captured_at"]
    return run.get("captured_at")


def _history_age_hours(run: dict, result: Optional[dict] = None) -> Optional[float]:
    captured_at = _parse_iso_datetime(_capture_at(run, result))
    if not captured_at:
        return None
    age = (datetime.now(timezone.utc) - captured_at).total_seconds() / 3600
    return age if age >= 0 else None


class SelectedEnrichmentRequest(BaseModel):
    source_task_id: str = Field(min_length=1, max_length=150)
    offer_id: str = Field(pattern=r"^\d{5,20}$")
    section: Literal["detail", "store"]
    request_id: str = Field(min_length=1, max_length=120)


def _normalized_request(payload: dict) -> dict:
    result = {}
    for key in ("keyword", "page", "page_size", "max_pages", "target_results", "sort", "price_min", "price_max", "net_type", "prov", "city"):
        value = payload.get(key)
        if value not in (None, "", []):
            result[key] = value
    tags = payload.get("tags") or []
    if isinstance(tags, str):
        tags = [item.strip() for item in tags.split(",") if item.strip()]
    if tags:
        result["tags"] = sorted(str(item) for item in tags)
    result.setdefault("page", 1)
    result.setdefault("page_size", 20)
    result.setdefault("sort", "default")
    result.setdefault("max_pages", 1)
    result.setdefault("target_results", 40)
    return result


def _same_crawl_request(run: dict, request: CrawlSearchRequest) -> bool:
    previous = dict(run.get("request") or {})
    previous.pop("force_refresh", None)
    current = request.model_dump()
    current.pop("force_refresh", None)
    return _normalized_request(previous) == _normalized_request(current)


def _cdp_is_ready() -> bool:
    try:
        with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=0.7) as response:
            metadata = json.load(response)
            return response.status == 200 and bool(metadata.get("webSocketDebuggerUrl"))
    except (OSError, ValueError, AttributeError):
        return False


def _ensure_persistent_cdp_browser() -> dict:
    """按用户操作准备固定 Profile；空白页不触发 1688 采集。"""
    # A cancelled HTTP caller cannot cancel an already-running worker thread.
    with _cdp_launch_lock:
        if _cdp_is_ready():
            return {"ready": True, "started": False, "message": "已复用 1688 固定 Chrome 会话"}
        if not CHROME_BIN.is_file():
            return {"ready": False, "started": False, "message": f"未找到 Google Chrome: {CHROME_BIN}"}
        try:
            CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(
                [
                    str(CHROME_BIN), "--remote-debugging-port=9222", "--remote-debugging-address=127.0.0.1",
                    f"--user-data-dir={CHROME_PROFILE_DIR}", "--no-first-run", "--no-default-browser-check", "about:blank",
                ],
                stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, start_new_session=True,
            )
        except OSError:
            logger.exception("Failed to start fixed Chrome session")
            return {"ready": False, "started": False, "message": "无法启动固定 Chrome 会话，请检查 Chrome 与本地目录权限"}
        deadline = time.monotonic() + CDP_STARTUP_SECONDS
        while time.monotonic() < deadline:
            if _cdp_is_ready():
                return {"ready": True, "started": True, "message": "固定 Chrome 会话已就绪"}
            time.sleep(0.25)
        return {"ready": False, "started": True, "message": "固定 Chrome 已启动，但本机调试端口 9222 未就绪"}


def _scraper_local_address(base_url: str) -> Optional[tuple[str, int]]:
    try:
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            return None
        return ("::1" if parsed.hostname == "::1" else "127.0.0.1", parsed.port or 8002)
    except ValueError:
        return None


async def _ensure_scraper_service(scraper_1688) -> dict:
    """启动或复用本地 HTTP 服务，保持浏览器和运行策略原样。"""
    if await scraper_1688.refresh_availability():
        return {"ready": True, "started": False, "message": "1688 本地数据服务已就绪"}
    async with _scraper_service_lock:
        if await scraper_1688.refresh_availability():
            return {"ready": True, "started": False, "message": "1688 本地数据服务已就绪"}
        address = _scraper_local_address(scraper_1688.base_url)
        if address is None:
            return {"ready": False, "started": False, "message": "只允许按需启动本机 HTTP 采集服务"}
        host, port = address
        if not SCRAPER_DIR.is_dir():
            return {"ready": False, "started": False, "message": f"1688-scraper 目录未找到: {SCRAPER_DIR}"}
        try:
            with socket.socket(socket.AF_INET6 if host == "::1" else socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.3)
                port_in_use = sock.connect_ex(address) == 0
        except OSError:
            return {"ready": False, "started": False, "message": f"无法检查本机采集端口 {port}"}
        if port_in_use:
            if await scraper_1688.refresh_availability():
                return {"ready": True, "started": False, "message": "1688 本地数据服务已就绪"}
            return {"ready": False, "started": False, "message": f"本机端口 {port} 已占用，未识别为 1688 数据服务"}

        venv_python = SCRAPER_DIR / "venv" / "bin" / "python"
        checkout = SCRAPER_DIR.resolve().parent / "product-scout"
        scraper_log = (checkout if checkout.is_dir() else Path(__file__).resolve().parents[4]) / "scraper.log"
        env = {**os.environ, "S1688_PORT": str(port), "S1688_HEADLESS": "true",
               "S1688_REDIS_URL": os.getenv("S1688_REDIS_URL", "redis://localhost:6379/2"), "S1688_CDP_URL": CDP_URL}
        try:
            with scraper_log.open("a") as log_file:
                process = subprocess.Popen(
                    [str(venv_python) if venv_python.is_file() else "python3", "-m", "uvicorn", "app.main:app",
                     "--host", host, "--port", str(port), "--no-access-log"],
                    cwd=SCRAPER_DIR, env=env, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True,
                )
        except OSError:
            logger.exception("Failed to start scraper data service")
            return {"ready": False, "started": False, "message": "无法启动 1688 本地数据服务，请查看爬虫日志"}
        logger.info("Scraper data service started on port %d, PID=%d", port, process.pid)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + SCRAPER_STARTUP_SECONDS
        while (remaining := deadline - loop.time()) > 0:
            if process.poll() is not None:
                return {"ready": False, "started": True, "message": "1688 本地数据服务启动后退出，请查看爬虫日志"}
            try:
                if await asyncio.wait_for(scraper_1688.refresh_availability(), timeout=remaining):
                    return {"ready": True, "started": True, "message": "1688 本地数据服务已启动"}
            except asyncio.TimeoutError:
                break
            await asyncio.sleep(min(0.25, max(0, deadline - loop.time())))
        return {"ready": False, "started": True, "message": f"1688 本地数据服务未在等待时间内就绪（端口 {port}）"}


def _scraper_state(service: Optional[dict] = None, *, browser_ready: Optional[bool] = None) -> dict:
    return {
        "service_ready": (service or {}).get("ready"), "started": bool((service or {}).get("started")),
        "browser_ready": browser_ready,
    }


def _scraper_denied(exc: RuntimeDenied, service: Optional[dict] = None) -> APIResponse:
    return APIResponse(success=False, error=exc.code, message=str(exc), data=_scraper_state(service), source="missing")


def _build_filter_dict(
    price_min=None,
    price_max=None,
    net_type=None,
    tags=None,
    prov=None,
    city=None,
    sort=None,
) -> dict:
    return {
        "price_min": price_min,
        "price_max": price_max,
        "net_type": net_type,
        "tags": tags,
        "prov": prov,
        "city": city,
        "sort": sort,
    }


def _parse_price_range(price_range) -> list[float]:
    """从价格区间字符串列表中提取有效数字价格

    处理字符串数组 ["6", "12"] 的数值转换，过滤 NaN/inf/非法值，
    返回排序后的有效价格列表。
    """
    if not isinstance(price_range, (list, tuple)) or len(price_range) == 0:
        return []

    valid: list[float] = []
    for v in price_range:
        try:
            n = float(v)
            if math.isfinite(n):
                valid.append(n)
        except (ValueError, TypeError):
            continue
    return valid


def normalize_supplier_item(item: dict) -> dict:
    """v4.9: 供应商对象字段级归一化 — 消灭 price_rmb 缺失导致的 NaN

    旧缓存中供应商可能只有 price_range_rmb 而没有 price_rmb，
    或只有 price_rmb 而没有 price_range_rmb。此函数确保两者都存在且合法。
    """
    if not isinstance(item, dict):
        return item

    # price_rmb: 取单一价格，缺失时从 price_range_rmb 区间最低价补
    if item.get("price_rmb") is None or not isinstance(item.get("price_rmb"), (int, float)):
        valid_prices = _parse_price_range(item.get("price_range_rmb"))
        item["price_rmb"] = round(min(valid_prices), 2) if valid_prices else None

    # price_range_rmb: 有 price_rmb 但缺 price_range_rmb 时，补 [price_rmb, price_rmb]
    if not item.get("price_range_rmb") or not isinstance(item.get("price_range_rmb"), (list, tuple)):
        p = item.get("price_rmb")
        if p is not None and isinstance(p, (int, float)):
            item["price_range_rmb"] = [round(p, 2), round(p, 2)]

    return item


def normalize_supplier_search_payload(payload: dict, platform: str) -> dict:
    """v4.9: 供应商搜索响应归一化 — 兼容旧缓存结构和新结构

    保证无论缓存存的是旧格式 {"suppliers": [...]} 还是新格式 {"results": [...]}，
    返回的数据都同时包含 results / suppliers / source 三个字段，
    且每个供应商对象都经过字段级归一化。
    """
    if not isinstance(payload, dict):
        return payload

    # 供应商列表归一化
    raw_suppliers = (
        payload.get("results")
        or payload.get("suppliers")
        or []
    )
    normalized = [normalize_supplier_item(s) for s in raw_suppliers]
    payload["results"] = normalized
    payload["suppliers"] = normalized
    payload["source"] = payload.get("source") or payload.get("platform") or platform
    payload["crawl_status"] = normalize_crawl_status(payload, platform)
    if platform == "1688":
        source = supplier_search_source(payload)
        payload["source"] = source
        payload["result_count"] = len(normalized)
        trusted = source in {"1688", "1688_snapshot"}
        if not trusted or "field_evidence" not in payload:
            payload["total_results"] = None
            payload["field_evidence"] = {
                "total_results": field_evidence(None, SourceType.UNKNOWN, missing_reason="TOTAL_COUNT_UNAVAILABLE"),
            }
        payload["crawl_status"]["total_results"] = payload.get("total_results")
        quality_gate = payload.setdefault("quality_gate", {})
        quality_gate["passed"] = trusted
        for supplier in normalized:
            if not isinstance(supplier, dict):
                continue
            supplier["monthly_sales"] = None
            supplier["price_currency"] = listing_currency(supplier)
            if supplier["price_currency"] != "CNY":
                if supplier.get("price_rmb") is not None:
                    payload.update(avg_price_rmb=None, price_range_rmb=[])
                supplier.update(price_rmb=None, price_range_rmb=[])
                if supplier.get("field_evidence"):
                    supplier["field_evidence"]["price_rmb"] = field_evidence(
                        None, SourceType.UNKNOWN, eligible=False, missing_reason="CURRENCY_UNVERIFIED")
            if supplier["price_currency"] == "BRL" or any(
                not isinstance(t, dict) or t.get("currency") != "CNY" for t in supplier.get("price_tiers") or []
            ):
                supplier.update(price_tiers=[], quote_evidence={"status": "unverified"})
            if not trusted or not supplier.get("field_evidence"):
                source_type = SourceType.SIMULATED if source == "mock" else SourceType.UNKNOWN
                supplier["field_evidence"] = {
                    field: field_evidence(supplier.get(field), source_type, eligible=False,
                                          missing_reason="SOURCE_NOT_VERIFIED")
                    for field in ("price_rmb", "moq", "monthly_sales")
                }
            if source == "mock":
                supplier["field_evidence"]["price_rmb"]["source_type"] = SourceType.SIMULATED.value
            for field in ("price_rmb", "moq"):
                point = supplier["field_evidence"].get(field)
                if isinstance(point, dict):
                    point.update(is_scoring_eligible=False, fact_kind="LISTING_OBSERVATION")
            proof = supplier.get("years_evidence") or {}
            value = supplier.get("years")
            established, as_of = proof.get("established_year"), proof.get("as_of_year")
            observed = proof.get("source_type") == "OBSERVED" and proof.get("basis") == "reported_years"
            derived = (proof.get("source_type") == "DERIVED" and proof.get("basis") == "established_year"
                       and type(established) is int and type(as_of) is int and 1800 <= established <= as_of <= 9999
                       and value == as_of - established)
            kind = SourceType.OBSERVED if observed else SourceType.DERIVED if derived else SourceType.UNKNOWN
            supplier.setdefault("field_evidence", {})["years"] = {
                **field_evidence(value, kind, eligible=trusted and (observed or derived),
                                 missing_reason=None if observed or derived else "YEARS_SOURCE_UNCONFIRMED"),
                "captured_at": proof.get("observed_at") or payload.get("captured_at"), "basis": proof,
            }
        diff = payload.get("snapshot_diff") or {}
        if diff and diff.get("price_currency") != "CNY":
            # Legacy comparisons mixed currencies. Keep non-price changes only.
            payload["snapshot_diff"] = {
                **diff, "summary": "旧快照缺少币种依据，价格变化不可比",
                "price_down_count": None, "price_up_count": None,
                "changes": [{**row, "old_price": None, "new_price": None} for row in diff.get("changes") or []
                            if isinstance(row, dict) and row.get("type") not in ("price_down", "price_up")],
            }
        annotate_title_matches(payload)
    return payload


def normalize_crawl_status(payload: dict, platform: str, overrides: Optional[dict] = None) -> dict:
    """统一补齐供应链采集状态，兼容旧缓存和快照响应。"""
    if not isinstance(payload, dict):
        return {}

    data_quality = payload.get("data_quality") or {}
    suppliers = payload.get("results") or payload.get("suppliers") or []
    status = dict(payload.get("crawl_status") or {})
    status.update(overrides or {})

    source = status.get("source") or payload.get("source") or payload.get("platform") or platform
    is_snapshot = bool(status.get("snapshot") or payload.get("snapshot"))
    is_mock = source == "mock" or "MOCK_DATA" in (data_quality.get("warnings") or [])
    inferred_status = (
        "snapshot" if is_snapshot
        else "mock_fallback" if is_mock
        else status.get("status") or ("success" if suppliers else "empty")
    )

    return {
        "status": inferred_status,
        "source": source,
        "mode": status.get("mode") or ("snapshot" if is_snapshot else "mock_fallback" if is_mock else "realtime"),
        "keyword": status.get("keyword") or payload.get("keyword"),
        "task_id": status.get("task_id") or payload.get("snapshot_task_id"),
        "attempts": status.get("attempts"),
        "max_attempts": status.get("max_attempts"),
        "started_at": status.get("started_at"),
        "finished_at": status.get("finished_at") or payload.get("snapshot_finished_at"),
        "captured_at": status.get("captured_at") if "captured_at" in status else payload.get("captured_at"),
        "error": status.get("error"),
        "quality_score": status.get("quality_score", data_quality.get("score")),
        "result_count": status.get("result_count", len(suppliers)),
        "total_results": status.get("total_results", payload.get("total_results")),
        "pages_fetched": status.get("pages_fetched", payload.get("pages_fetched")),
        "warnings": status.get("warnings", data_quality.get("warnings", [])),
        "field_coverage": status.get("field_coverage") or {
            "required": data_quality.get("required_coverage", {}),
            "useful": data_quality.get("useful_coverage", {}),
        },
        "usable_for_recommendation": status.get(
            "usable_for_recommendation",
            data_quality.get("usable_for_recommendation"),
        ),
        "recoverable": status.get("recoverable", inferred_status not in {"failed", "error"}),
        "cache_hit": bool(status.get("cache_hit", False)),
        "snapshot": is_snapshot,
        "stale": bool(status.get("stale") or payload.get("stale")),
    }


def build_1688_snapshot_payload(
    snapshot: dict,
    fallback_keyword: str,
    *,
    allow_unusable: bool = False,
) -> Optional[dict]:
    """将 1688-scraper 历史快照转换为供应链前端统一结构。"""
    if not isinstance(snapshot, dict):
        return None

    raw_result = snapshot.get("result") or {}
    if not raw_result:
        return None
    raw_products = raw_result.get("products") or []
    raw_quality = raw_result.get("quality") or {}
    if not raw_products or (
        not allow_unusable
        and raw_quality.get("usable_for_recommendation") is False
    ):
        return None

    run = snapshot.get("run") or {}
    raw_result = {**raw_result, "task": run}
    if run.get("status") != "succeeded" or raw_quality.get("partial") is True:
        raw_result["quality"] = {**raw_quality, "partial": True, "usable_for_recommendation": False}
    keyword = raw_result.get("keyword") or run.get("keyword") or fallback_keyword
    converted = supply_service.supplier_fetcher._convert_scraper_result(keyword, raw_result)
    payload = normalize_supplier_search_payload(
        supply_service.to_search_payload(converted, "1688"),
        "1688",
    )
    finished_at = run.get("finished_at") or run.get("updated_at") or run.get("created_at")
    captured_at = _capture_at(run, raw_result)
    payload.update({
        "snapshot": True,
        "stale": True,
        "source": "1688_snapshot" if payload.get("source") == "1688" else payload.get("source"),
        "snapshot_task_id": run.get("task_id"),
        "snapshot_finished_at": finished_at,
        "captured_at": captured_at,
        "snapshot_captured_at": captured_at,
        "snapshot_keyword": keyword,
    })
    payload["crawl_status"] = normalize_crawl_status(payload, "1688", {
        "status": "snapshot",
        "source": "1688_snapshot",
        "mode": "snapshot",
        "task_id": run.get("task_id"),
        "finished_at": finished_at,
        "captured_at": captured_at,
        "quality_score": run.get("quality_score") or (payload.get("data_quality") or {}).get("score"),
        "snapshot": True,
        "stale": True,
    })
    return payload


def _search_reply(response: Response | None, **payload):
    """Keep the same machine-readable error for API and browser clients."""
    if payload.get("success") is False:
        code = payload.get("error")
        if response is not None:
            if code in {"INTEGRATION_DISABLED", "SCRAPER_DISABLED", "AUTH_REQUIRED", "SCRAPER_BLOCKED", "COLLECTION_PAUSED"}:
                response.status_code = 423
            elif code in {"PAGE_BUDGET_EXCEEDED","TASK_PAGE_LIMIT","LISTING_PAGE_LIMIT","RATE_LIMITED"}:
                response.status_code = 429
            elif code in {"SCRAPER_EMPTY_RESULT","SCRAPER_LOW_QUALITY","SCRAPER_CACHE_UNUSABLE"}:
                response.status_code = 502
            else:
                response.status_code = 503
        payload.setdefault("source","missing")
    return APIResponse(**payload)


@router.get("/search/1688")
async def search_1688(
    keyword: Annotated[str, Query(..., min_length=1, description="搜索关键词")],
    force_refresh: Annotated[bool, Query(description="强制刷新，跳过缓存实时采集")] = False,
    # v5.5: 筛选参数
    price_min: Annotated[Optional[float], Query(description="最低价")] = None,
    price_max: Annotated[Optional[float], Query(description="最高价")] = None,
    net_type: Annotated[Optional[str], Query(description="1=现货 11=加工定制")] = None,
    tags: Annotated[Optional[str], Query(description="逗号分隔标签 new_product,yanxuan")] = None,
    prov: Annotated[Optional[str], Query(description="省份")] = None,
    city: Annotated[Optional[str], Query(description="城市")] = None,
    sort: Annotated[Optional[str], Query(description="排序: default/sales/price_asc")] = None,
    response: Response = None,
):
    """搜索 1688 供应商 — 支持筛选参数"""
    filters = _build_filter_dict(price_min, price_max, net_type, tags, prov, city, sort)
    cache_key = "1688:" + json.dumps([keyword, filters], sort_keys=True, ensure_ascii=False)

    cached = await cache.get_supplier(cache_key)
    previous = normalize_supplier_search_payload(cached, "1688") if cached else None
    if previous and (previous.get("source") != "1688" or not previous.get("results")):
        if not force_refresh:
            return _search_reply(response, success=False, error="SCRAPER_CACHE_UNUSABLE", source=previous["source"],
                               cache_hit=True, data=previous, data_timestamp=previous.get("captured_at"),
                               message="历史记录仅供查看，请重新采集")
        previous = None
    if previous and not force_refresh:
        previous["crawl_status"] = normalize_crawl_status(previous, "1688", {"cache_hit": True})
        return _search_reply(response, data=previous, source="1688", cache_hit=True, data_timestamp=previous.get("captured_at"))

    result = await supply_service.search_1688(keyword, filters=filters, force_refresh=force_refresh)
    result = normalize_supplier_search_payload(result, "1688")
    if result["source"] != "1688" or not result["results"]:
        if previous:
            result["historical_snapshot"] = {
                **previous, "source": "1688_snapshot", "snapshot": True, "stale": True,
                "crawl_status": normalize_crawl_status(previous, "1688", {
                    "cache_hit": True, "snapshot": True, "stale": True, "source": "1688_snapshot",
                }),
            }
        error = result["crawl_status"].get("error") or ("SCRAPER_EMPTY_RESULT" if not result["results"] else "SCRAPER_LOW_QUALITY")
        return _search_reply(response, success=False, error=str(error), source=result["source"], data=result,
                           message="1688 本次未取得可用结果，历史记录未被覆盖")
    await cache.set_supplier(cache_key, result)
    return _search_reply(response, data=result, source=result["source"],
                       cache_hit=result["crawl_status"]["cache_hit"], data_timestamp=result.get("captured_at"))


@router.get("/search/1688-latest")
async def latest_1688_snapshot(
    keyword: Annotated[str, Query(..., min_length=1, description="搜索关键词")],
):
    """读取最近成功的 1688 采集快照，供前端先展示历史结果。"""
    from app.integrations.scraper_1688_client import scraper_1688

    service = await _ensure_scraper_service(scraper_1688)
    if not service.get("ready"):
        return APIResponse(success=False, error="SCRAPER_UNAVAILABLE", message=service.get("message"))
    snapshot = await scraper_1688.get_latest_success(keyword=keyword)
    payload = build_1688_snapshot_payload(snapshot, keyword, allow_unusable=True) if snapshot else None
    if not payload:
        return APIResponse(
            data=None,
            source="real",
            message="暂无历史快照",
        )

    return APIResponse(
        data=payload,
        source="real",
        message="历史快照",
        data_timestamp=payload.get("snapshot_captured_at"),
    )


@router.get("/search/1688-history")
async def list_1688_search_history(
    keyword: Annotated[Optional[str], Query(description="按关键词模糊筛选")] = None,
    limit: Annotated[int, Query(ge=1, le=100, description="返回记录数")] = 30,
):
    """列出 1688 持久化采集记录，服务或电脑重启后仍可回看。"""
    from app.integrations.scraper_1688_client import scraper_1688

    service = await _ensure_scraper_service(scraper_1688)
    if not service.get("ready"):
        return APIResponse(
            success=False,
            error="SCRAPER_UNAVAILABLE",
            message=service.get("message") or "1688 数据服务未启动，暂时无法读取采集记录",
        )

    records = await scraper_1688.list_crawl_runs(keyword=keyword, limit=limit)
    enriched = []
    for record in records:
        age_hours = _history_age_hours(record)
        enriched.append({
            **record,
            "age_hours": round(age_hours, 2) if age_hours is not None else None,
            "reusable": bool(
                record.get("status") == "succeeded"
                and age_hours is not None
                and age_hours <= SCRAPER_HISTORY_REUSE_HOURS
            ),
        })
    return APIResponse(
        data={
            "records": enriched,
            "count": len(enriched),
            "reuse_window_hours": SCRAPER_HISTORY_REUSE_HOURS,
        },
        source="real",
        message="1688 采集记录",
    )


@router.get("/search/1688-history/{task_id}")
async def get_1688_search_history(task_id: str):
    """读取一次历史采集的条件和商品快照，不触发新的 1688 采集。"""
    from app.integrations.scraper_1688_client import scraper_1688

    service = await _ensure_scraper_service(scraper_1688)
    if not service.get("ready"):
        return APIResponse(success=False, error="SCRAPER_UNAVAILABLE", message=service.get("message"))
    history = await scraper_1688.get_crawl_run(task_id)
    if not history:
        raise HTTPException(status_code=404, detail="1688 采集记录不存在")
    run = history.get("run") or {}
    snapshot = build_1688_snapshot_payload(
        history,
        run.get("keyword") or "",
        allow_unusable=True,
    )
    age_hours = _history_age_hours(run, history.get("result"))
    return APIResponse(
        data={
            "run": {
                **run,
                "age_hours": round(age_hours, 2) if age_hours is not None else None,
            },
            "snapshot": snapshot,
        },
        source="real",
        message="已读取历史采集快照",
        data_timestamp=_capture_at(run, history.get("result")),
    )


@router.post("/search/1688-task")
async def submit_1688_search_task(request: CrawlSearchRequest, response: Response = None):
    """提交 1688 异步采集任务 — 前端优先使用，避免同步等待爬虫。"""
    from app.integrations.scraper_1688_client import scraper_1688

    if request.force_refresh:
        try:
            integration_runtime.check_enabled(SCRAPER_1688)
        except RuntimeDenied as exc:
            return _search_reply(response, **_scraper_denied(exc).model_dump())
    service = await _ensure_scraper_service(scraper_1688)
    if not service.get("ready"):
        return _search_reply(response,
            success=False,
            error="SCRAPER_UNAVAILABLE",
            message=service.get("message") or "1688 数据服务按需启动失败",
            data={"connected": False, **_scraper_state(service)},
        )

    if not request.force_refresh:
        latest = await scraper_1688.get_latest_success(keyword=request.keyword.strip())
        latest_run = (latest or {}).get("run") or {}
        age_hours = _history_age_hours(latest_run, (latest or {}).get("result"))
        if (
            latest_run.get("status") == "succeeded"
            and age_hours is not None
            and age_hours <= SCRAPER_HISTORY_REUSE_HOURS
            and _same_crawl_request(latest_run, request)
            and (((latest or {}).get("result") or {}).get("quality") or {}).get("pipeline_version") == "independent_search.v1"
        ):
            return _search_reply(response,
                data={
                    **latest_run,
                    "reused": True,
                    "reuse_source": "persistent_history",
                    "age_hours": round(age_hours, 2),
                },
                source="real",
                message=f"已复用最近 {SCRAPER_HISTORY_REUSE_HOURS} 小时内同条件采集记录",
            )

    filters = _build_filter_dict(
        request.price_min,
        request.price_max,
        request.net_type,
        request.tags,
        request.prov,
        request.city,
        request.sort,
    )
    try:
        integration_runtime.check_enabled(SCRAPER_1688)
        task = await scraper_1688.submit_search_task(
            request.keyword, page=request.page, page_size=request.page_size,
            sort=request.sort, filters=filters, force_refresh=request.force_refresh,
            max_pages=request.max_pages, target_results=request.target_results,
        )
    except RuntimeDenied as exc:
        return _search_reply(response, **_scraper_denied(exc, service).model_dump())
    if not task:
        return _search_reply(response,
            success=False,
            error="TASK_SUBMIT_FAILED",
            message="1688 采集任务提交失败，请检查爬虫服务日志",
        )

    if not task.get("task_id") or task.get("status") in {"failed", "error", "cancelled", "interrupted", "partial"}:
        return _search_reply(response, success=False, error=task.get("error_category") or "TASK_SUBMIT_FAILED",
                           source="missing", data=task, message="1688 任务未能正常启动，历史记录已保留")
    return _search_reply(response, data=task, source="real", message="采集任务已提交")


@router.post("/enrich/1688-task")
async def submit_selected_enrichment(request: SelectedEnrichmentRequest):
    from app.integrations.scraper_1688_client import scraper_1688
    try:
        integration_runtime.check_enabled(SCRAPER_1688)
        task = await scraper_1688.submit_enrichment(request.model_dump())
    except RuntimeDenied as exc:
        return _scraper_denied(exc)
    if not task:
        return APIResponse(success=False, error="ENRICHMENT_SUBMIT_FAILED", message="补全任务未提交；原列表仍可查看")
    return APIResponse(data=task, source="real", message="已提交选中商品补全；原快照保持不变")


@router.post("/search/1688-task/{task_id}/cancel")
async def cancel_1688_search_task(task_id: str):
    from app.integrations.scraper_1688_client import scraper_1688

    if not re.fullmatch(r"[A-Za-z0-9_:-]{1,100}", task_id):
        raise HTTPException(status_code=422, detail={"code": "INVALID_TASK_ID"})
    try:
        result = await scraper_1688.runtime_request("POST", f"/crawl/tasks/{task_id}/cancel")
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise HTTPException(status_code=status if status in {404, 409} else 503, detail={"code": "SCRAPER_CANCEL_FAILED"}) from exc
    except (httpx.RequestError, ValueError) as exc:
        raise HTTPException(status_code=503, detail={"code": "SCRAPER_CONTROL_UNAVAILABLE"}) from exc
    return APIResponse(data=result, source="real")


@router.get("/search/1688-task/{task_id}")
async def get_1688_search_task(task_id: str):
    """查询 1688 异步采集任务，并在成功后转换为供应链统一结构。"""
    from app.integrations.scraper_1688_client import scraper_1688

    task_payload = await scraper_1688.get_crawl_task(task_id)
    if not task_payload:
        return APIResponse(
            success=False,
            error="TASK_NOT_FOUND",
            message="采集任务不存在或爬虫服务不可用",
        )

    raw_result = task_payload.get("result")
    supplier_result = None
    if raw_result:
        keyword = raw_result.get("keyword") or task_payload.get("task", {}).get("request", {}).get("keyword", "")
        task_info = task_payload.get("task") or {}
        raw_result = {**raw_result, "task": task_info}
        if task_info.get("status") != "succeeded" or (raw_result.get("quality") or {}).get("partial") is True:
            raw_result["quality"] = {**(raw_result.get("quality") or {}), "partial": True, "usable_for_recommendation": False}

        converted = supply_service.supplier_fetcher._convert_scraper_result(keyword, raw_result)
        supplier_result = normalize_supplier_search_payload(
            supply_service.to_search_payload(converted, "1688"),
            "1688",
        )

    task = task_payload.get("task") or {}
    status = task.get("status")
    error = None
    if status == "succeeded":
        if not supplier_result or not supplier_result["results"]:
            error = "SCRAPER_EMPTY_RESULT"
        elif task.get("task_type") != "enrich" and supplier_result["source"] != "1688":
            error = "SCRAPER_LOW_QUALITY"
    elif status not in {"queued", "pending", "running", "retrying"}:
        error = task.get("error_category") or f"TASK_{str(status or 'INVALID').upper()}"
    message = "1688 任务未取得可用结果，已有记录仍可查看" if error else "ok"
    if error == "COLLECTION_PAUSED":
        message = "连续采集异常，已自动暂停，请到运行中心查看恢复时间"
    if error == "SCRAPER_LOW_QUALITY":
        message = "商品列表已取得，部分信息待核验，仅供找货参考"
    return APIResponse(
        success=not error, error=error,
        message=message,
        data={
            "task": task_payload.get("task"),
            "result": supplier_result,
            "raw_quality": (raw_result or {}).get("quality"),
        },
        source=supplier_search_source(supplier_result) if supplier_result else "missing",
        data_timestamp=(supplier_result or {}).get("captured_at"),
    )


@router.get("/proxy-image")
async def proxy_1688_image(url: Annotated[str, Query(..., description="1688 图片 URL")]):
    """代理白名单中的 1688 CDN 图片，受主应用 1688 开关控制。"""
    try:
        parsed = urllib.parse.urlsplit(url)
        allowed = (
            parsed.scheme == "https" and parsed.hostname in IMAGE_HOSTS and parsed.port in {None, 443}
            and not parsed.username and not parsed.password
        )
    except ValueError:
        allowed = False
    if not allowed:
        raise HTTPException(status_code=400, detail="仅支持指定 1688 HTTPS CDN 图片")

    try:
        integration_runtime.check_enabled(SCRAPER_1688)
        async with _image_slots:
            integration_runtime.check_enabled(SCRAPER_1688)
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0), follow_redirects=False) as client:
                resp = await asyncio.wait_for(client.get(
                    url, headers={"Referer": "https://www.1688.com/", "User-Agent": "Mozilla/5.0"},
                ), timeout=15)
        content_type = resp.headers.get("content-type", "")
        if resp.status_code != 200 or not content_type.startswith("image/"):
            raise HTTPException(status_code=502, detail="1688 CDN 未返回图片")
        return Response(content=resp.content, media_type=content_type, headers={"Cache-Control": "public, max-age=86400"})
    except RuntimeDenied as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc
    except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
        raise HTTPException(status_code=504, detail="CDN 请求超时") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="1688 CDN 请求失败") from exc


@router.get("/scraper-metrics")
async def scraper_metrics():
    """查询 1688 采集队列指标。"""
    from app.integrations.scraper_1688_client import scraper_1688

    metrics = await scraper_1688.get_crawl_metrics()
    if metrics is None:
        return APIResponse(success=False, error="SCRAPER_UNAVAILABLE", message="爬虫服务不可用")
    return APIResponse(data=metrics, source="real")


@router.get("/scraper-status")
async def scraper_status(include_recent: bool = False):
    """查询 1688 爬虫服务连接状态（强制刷新，不读缓存）"""
    from app.integrations.scraper_1688_client import scraper_1688
    available = await scraper_1688.refresh_availability()
    browser_ready = False
    profile_enrichment = None
    detail_enrichment = None
    site_session = {"state": "unknown"}
    blocked_until = None
    runtime = {}
    last_success = None
    recent = None
    main_enabled = integration_runtime.policy(SCRAPER_1688).get("enabled")
    if available:
        health = await scraper_1688.get_health()
        browser_ready = health.get("browser_ready", False) if health else False
        profile_enrichment = await scraper_1688.get_store_profile_status()
        detail_enrichment = await scraper_1688.get_product_detail_status()
        snapshot = await scraper_1688.get_latest_success()
        if snapshot and (snapshot.get("run") or {}).get("status") == "succeeded":
            run, result = snapshot["run"], snapshot.get("result") or {}
            last_success = {"at":result.get("captured_at") or run.get("finished_at"),
                "count":len(result["products"]) if isinstance(result.get("products"),list) else run.get("result_count")}
        try:
            runtime = await scraper_1688.runtime_request("GET", "/runtime")
            until = _parse_iso_datetime((runtime.get("state") or {}).get("blocked_until"))
            if until and until > datetime.now(timezone.utc):
                blocked_until = until.isoformat()
            site_session = await scraper_1688.runtime_request("GET", "/runtime/site-session")
            if include_recent:
                history = await scraper_1688.runtime_request("GET", "/crawl/runs", params={"limit": 40})
                if isinstance(history.get("runs"), list):
                    recent = [
                        {
                            **{key: run.get(key) for key in ("keyword", "status", "finished_at", "error_category")},
                            "result_count": (run.get("progress") or {}).get("collected_count", run.get("result_count")),
                        }
                        for run in history["runs"] if isinstance(run, dict) and run.get("task_type") != "enrich"
                    ]
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
    return APIResponse(
        data={
            "connected": available,
            "main_enabled": main_enabled,
            "navigation_enabled": ((runtime or {}).get("policy") or {}).get("enabled"),
            "daily_visits": (runtime.get("budget") or {}).get("used"),
            "rate": runtime.get("rate"),
            "waiting_seconds": runtime.get("waiting_seconds"),
            "queued": (runtime.get("queue") or {}).get("queued"),
            "running": (runtime.get("queue") or {}).get("running"),
            "pause_reason": (runtime.get("state") or {}).get("last_error") if blocked_until else None,
            "recent": recent,
            "last_success": last_success,
            "browser_ready": browser_ready,
            "url": scraper_1688.base_url,
            "mode": "live" if (available and browser_ready) else ("cdp" if available else "unavailable"),
            "profile_enrichment": profile_enrichment,
            "detail_enrichment": detail_enrichment,
            "site_session": site_session,
            "blocked_until": blocked_until,
        },
        source="real",
    )


@router.get("/scraper-profile-status")
async def scraper_profile_status():
    """查询 1688 店铺二级补全状态。"""
    from app.integrations.scraper_1688_client import scraper_1688
    if not await scraper_1688.refresh_availability():
        return APIResponse(success=False, error="SCRAPER_UNAVAILABLE", message="爬虫服务不可用")
    status = await scraper_1688.get_store_profile_status()
    if status is None:
        return APIResponse(success=False, error="PROFILE_STATUS_UNAVAILABLE", message="店铺补全状态不可用")
    return APIResponse(data=status, source="real")


@router.post("/scraper-profile-reset")
async def scraper_profile_reset():
    """用户完成 1688 验证后，清除店铺补全反爬熔断。"""
    from app.integrations.scraper_1688_client import scraper_1688
    if not await scraper_1688.refresh_availability():
        return APIResponse(success=False, error="SCRAPER_UNAVAILABLE", message="爬虫服务不可用")
    status = await scraper_1688.reset_store_profile_antibot()
    if status is None:
        return APIResponse(success=False, error="PROFILE_RESET_FAILED", message="店铺补全状态重置失败")
    return APIResponse(data=status, source="real", message="店铺补全状态已重置")


@router.get("/scraper-detail-status")
async def scraper_detail_status():
    """查询 1688 商品详情二级补全状态。"""
    from app.integrations.scraper_1688_client import scraper_1688
    if not await scraper_1688.refresh_availability():
        return APIResponse(success=False, error="SCRAPER_UNAVAILABLE", message="爬虫服务不可用")
    status = await scraper_1688.get_product_detail_status()
    if status is None:
        return APIResponse(success=False, error="DETAIL_STATUS_UNAVAILABLE", message="详情补全状态不可用")
    return APIResponse(data=status, source="real")


@router.post("/scraper-detail-reset")
async def scraper_detail_reset():
    """用户完成 1688 验证后，清除商品详情补全反爬熔断。"""
    from app.integrations.scraper_1688_client import scraper_1688
    if not await scraper_1688.refresh_availability():
        return APIResponse(success=False, error="SCRAPER_UNAVAILABLE", message="爬虫服务不可用")
    status = await scraper_1688.reset_product_detail_antibot()
    if status is None:
        return APIResponse(success=False, error="DETAIL_RESET_FAILED", message="详情补全状态重置失败")
    return APIResponse(data=status, source="real", message="详情补全状态已重置")


@router.post("/scraper-service/start")
async def start_scraper_service(response: Response = None):
    """显式启动本地数据服务；不打开浏览器或启用采集策略。"""
    from app.integrations.scraper_1688_client import scraper_1688

    if _scraper_local_address(scraper_1688.base_url) is None:
        service = {"ready": False, "started": False, "message": "只允许启动本机 HTTP 采集服务"}
    else:
        service = await _ensure_scraper_service(scraper_1688)
    ready = service["ready"]
    return _search_reply(response,
        success=ready, error=None if ready else "SCRAPER_SERVICE_UNAVAILABLE", message=service["message"],
        data=_scraper_state(service), source="real" if ready else "missing",
    )


async def _read_scraper_runtime(scraper_1688) -> dict:
    try:
        control = await scraper_1688.runtime_request("GET", "/runtime")
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeDenied("SCRAPER_RUNTIME_UNAVAILABLE", "无法读取采集器运行策略", 503) from exc
    policy = control.get("policy")
    enabled = policy.get("enabled") if isinstance(policy, dict) else None
    if enabled is False:
        raise RuntimeDenied("SCRAPER_DISABLED", "请先启用采集器导航策略", 423)
    if enabled is not True:
        raise RuntimeDenied("SCRAPER_RUNTIME_UNAVAILABLE", "采集器未返回有效运行策略", 503)
    return control


@router.post("/scraper-restart")
async def scraper_restart(response: Response = None):
    """校验两层运行许可，显式准备固定 Chrome 并让采集器连接。"""
    from app.integrations.scraper_1688_client import scraper_1688

    service = None
    try:
        integration_runtime.check_enabled(SCRAPER_1688)
        service = await _ensure_scraper_service(scraper_1688)
        if not service["ready"]:
            raise RuntimeDenied("SCRAPER_SERVICE_UNAVAILABLE", service["message"], 503)
        async with _scraper_browser_lock:
            integration_runtime.check_enabled(SCRAPER_1688)
            control = await _read_scraper_runtime(scraper_1688)
            state = control.get("state")
            blocked_until = _parse_iso_datetime(state.get("blocked_until")) if isinstance(state, dict) else None
            if blocked_until and blocked_until > datetime.now(timezone.utc):
                if state.get("last_error") == "COLLECTION_PAUSED":
                    raise RuntimeDenied("COLLECTION_PAUSED", "连续采集异常，已暂停，请稍后重试", 423)
                raise RuntimeDenied("AUTH_REQUIRED", "1688 会话仍在冷却。可打开固定会话验证，冷却结束后再采集", 423)
            browser = await asyncio.to_thread(_ensure_persistent_cdp_browser)
            if not browser.get("ready"):
                return _search_reply(response,
                    success=False, error="PERSISTENT_BROWSER_UNAVAILABLE", message=browser["message"],
                    data=_scraper_state(service, browser_ready=False), source="missing",
                )
            try:
                result = await asyncio.wait_for(scraper_1688.start_browser(), timeout=20)
            except asyncio.TimeoutError:
                result = None
    except RuntimeDenied as exc:
        return _search_reply(response, **_scraper_denied(exc, service).model_dump())
    ready = (result or {}).get("browser_ready") is True
    return _search_reply(response,
        success=ready, error=None if ready else "SCRAPER_BROWSER_UNAVAILABLE",
        message="采集器已连接固定 Chrome 会话" if ready else "固定 Chrome 已准备，但采集器未能连接。请查看采集器状态后重试",
        data={**_scraper_state(service, browser_ready=ready), "browser_started": bool(browser.get("started"))},
        source="real" if ready else "missing",
    )


def _open_1688_login_tab(login_url: str) -> dict:
    browser_session = _ensure_persistent_cdp_browser()
    if not browser_session.get("ready"):
        return browser_session
    request = urllib.request.Request(
        f"{CDP_URL}/json/new?{urllib.parse.quote(login_url, safe=':/?=&')}", method="PUT",
    )
    with urllib.request.urlopen(request, timeout=5):
        pass
    return browser_session


@router.post("/scraper-open-login")
async def scraper_open_login():
    """显式打开固定 Chrome 会话，供用户自行登录或验证。"""
    from app.integrations.scraper_1688_client import scraper_1688

    login_url = "https://login.1688.com/member/signin.htm"
    service = None
    try:
        integration_runtime.check_enabled(SCRAPER_1688)
        service = await _ensure_scraper_service(scraper_1688)
        if not service["ready"]:
            raise RuntimeDenied("SCRAPER_SERVICE_UNAVAILABLE", service["message"], 503)
        async with _scraper_browser_lock:
            integration_runtime.check_enabled(SCRAPER_1688)
            await _read_scraper_runtime(scraper_1688)
            async with integration_runtime.attempt(SCRAPER_1688, "browser_login") as attempt:
                browser_session = await asyncio.to_thread(_open_1688_login_tab, login_url)
                if not browser_session.get("ready"):
                    attempt.error_code = "PERSISTENT_BROWSER_UNAVAILABLE"
                    return APIResponse(
                        success=False, error=attempt.error_code,
                        message=browser_session.get("message") or "1688 固定登录浏览器启动失败",
                        data=_scraper_state(service, browser_ready=False), source="missing",
                    )
        message = "已打开 1688 固定登录会话，请在浏览器完成验证。"
        return APIResponse(message=message, data={
            **_scraper_state(service), "success": True, "login_url": login_url, "message": message,
            "browser_started": browser_session.get("started", False),
        }, source="real")
    except RuntimeDenied as exc:
        return _scraper_denied(exc, service)
    except Exception:
        logger.warning("Failed to open 1688 login page")
        return APIResponse(
            success=False, error="OPEN_LOGIN_FAILED",
            message="无法打开 1688 登录页，请检查本地采集服务和 Chrome 会话。",
            data=_scraper_state(service), source="missing",
        )


@router.get("/search/alibaba")
async def search_alibaba(keyword: Annotated[str, Query(..., min_length=1, description="搜索关键词")]):
    """搜索阿里国际站供应商"""
    result = supply_service.search_alibaba(keyword)
    return APIResponse(data=result)


@router.get("/search/alibaba-api")
async def search_alibaba_api(
    keyword: Annotated[str, Query(..., min_length=1)],
    category: Annotated[str, Query()] = "",
):
    """搜索阿里国际站（直接调用 API 客户端）— 缓存 24 小时"""
    cache_key = "alibaba:" + json.dumps([keyword, category], ensure_ascii=False)
    cached = await cache.get_supplier(cache_key)
    if cached:
        cached_payload = normalize_supplier_search_payload(cached, "alibaba")
        cached_payload["crawl_status"] = normalize_crawl_status(cached_payload, "alibaba", {"cache_hit": True})
        return APIResponse(
            data=cached_payload,
            cache_hit=True,
        )

    products = await alibaba_api.search_products(keyword, category)
    await cache.set_supplier(cache_key, products)
    return APIResponse(data=products)


@router.get("/supplier-detail")
async def get_alibaba_supplier_detail(name: Annotated[str, Query(...)]):
    """获取阿里国际站供应商详情"""
    detail = await alibaba_api.get_supplier_detail(name)
    if not detail:
        return APIResponse(data=None, message="供应商未找到")
    return APIResponse(data=detail)


@router.get("/full-estimate")
async def full_estimate(
    keyword: Annotated[str, Query(..., description="产品关键词")],
    category: Annotated[str, Query(..., description="产品类别")],
    selling_price: Annotated[float, Query(..., description="售价 (USD)")],
    weight_kg: Annotated[float, Query(description="重量 (kg)")] = 0.5,
    length_inch: Annotated[float, Query()] = 8,
    width_inch: Annotated[float, Query()] = 4,
    height_inch: Annotated[float, Query()] = 2,
):
    """完整供应链分析：搜索供应商 + 成本计算 + 统一机会评分"""
    result = await supply_service.full_estimate(
        keyword, category, selling_price, weight_kg,
        (length_inch, width_inch, height_inch),
    )

    selected = result.get("selected_supplier", {}) or {}
    cost_point = (result.get("field_evidence") or {}).get("cost_breakdown") or {}
    cost = cost_point.get("value") or {} if cost_point.get("is_scoring_eligible") else {}
    scored = result.get("supplier_scoring", []) or []

    # 统计被排除的供应商数量
    excluded_count = sum(1 for s in scored if s.get("excluded_reason"))

    data_quality = result.get("supplier_search", {}).get("data_quality", {}) or {}
    quality_gate = result.get("supplier_search", {}).get("quality_gate", {}) or {}
    data_quality_score = selected.get("data_quality_score")
    effective_quality = min(
        selected.get("quality_score") or 0,
        data_quality_score if data_quality_score is not None else selected.get("quality_score") or 0,
    )
    effective_confidence = selected.get("effective_confidence")
    if effective_confidence is None:
        effective_confidence = selected.get("price_confidence")

    source = supplier_search_source(result.get("supplier_search") or {})
    supply_chain_status = "available" if source == "1688" and selected.get("name") else "unavailable"
    if supply_chain_status == "unavailable":
        effective_quality = None
        effective_confidence = None
        cost = {}
    sp_status = sp_api_evidence_status()
    supply_evidence = supply_chain_evidence(
        quality_value=effective_quality,
        confidence_value=effective_confidence,
        availability_status=supply_chain_status,
        selection_status=selected.get("selection_status"),
        data_quality_score=data_quality_score,
    )
    result["final_opportunity"] = score_canonical_opportunity(
        demand_strength=None,  # 供应链接口无需求数据
        competition_intensity=None,  # 供应链接口无竞争数据
        profit_margin_pct=cost.get("profit_margin_pct"),
        risk_level=None,  # 供应链接口无风险扫描数据
        supply_chain_quality=effective_quality,
        supply_chain_confidence=effective_confidence,
        supply_chain_status=supply_chain_status,
        excluded_supplier_count=excluded_count,
        source_context={
            "demand_strength": missing_evidence(
                "amazon_sp_api",
                sp_status["missing_reason"] or "供应链接口未拉取 Amazon 需求数据",
            ),
            "competition_intensity": missing_evidence(
                "amazon_sp_api",
                sp_status["missing_reason"] or "供应链接口未拉取 Amazon 竞争数据",
            ),
            "profit_margin_pct": missing_evidence(
                "cost_engine", "正式利润需用已确认报价和费用重新测算",
            ),
            "risk_level": missing_evidence("risk_service", "供应链接口未执行风险扫描"),
            **supply_evidence,
        },
    )
    if quality_gate and not quality_gate.get("passed", True):
        result["final_opportunity"]["reason_codes"].append(
            f"采集质量门禁未通过: {', '.join(data_quality.get('warnings', [])) or 'DATA_QUALITY_LOW'}"
        )

    audit_record = record_opportunity_decision(
        keyword=keyword,
        category=category,
        selling_price=selling_price,
        request_params={
            "weight_kg": weight_kg,
            "length_inch": length_inch,
            "width_inch": width_inch,
            "height_inch": height_inch,
        },
        result=result,
    )
    if audit_record:
        result["opportunity_audit"] = {
            "record_id": audit_record["record_id"],
            "created_at": audit_record["created_at"],
            "degradation_reasons": audit_record["degradation_reasons"],
            "missing_dimensions": audit_record["audit_summary"]["missing_dimensions"],
            "crawl_status": audit_record["audit_summary"]["crawl_status"],
            "data_quality_score": audit_record["audit_summary"]["data_quality_score"],
        }

    decision_run = record_decision_run_from_supply_chain(
        keyword=keyword,
        category=category,
        selling_price=selling_price,
        request_params={
            "weight_kg": weight_kg,
            "length_inch": length_inch,
            "width_inch": width_inch,
            "height_inch": height_inch,
        },
        result=result,
    )
    if decision_run:
        result["decision_run"] = {
            "run_id": decision_run["run_id"],
            "created_at": decision_run["created_at"],
            "entrypoint": decision_run["entrypoint"],
            "decision": decision_run["decision"],
            "confidence": decision_run["confidence"],
        }

    return APIResponse(data=result)


@router.post("/ai-brief")
async def ai_supply_chain_brief(req: SupplyChainAIBriefRequest):
    """生成供应链/全链路 AI 选品建议卡。

    AI 只解释现有证据，不覆盖供应商评分、利润、风险门禁或机会评分。
    """
    mode = "full_chain" if req.mode == "full_chain" else "supply_chain"
    payload = req.model_dump()
    result = await build_ai_product_brief(payload, mode=mode)
    decision_run = record_decision_run_from_ai_brief(
        payload=payload,
        ai_result=result,
        mode=mode,
    )
    if decision_run:
        result["decision_run"] = {
            "run_id": decision_run["run_id"],
            "created_at": decision_run["created_at"],
            "entrypoint": decision_run["entrypoint"],
            "decision": decision_run["decision"],
            "confidence": decision_run["confidence"],
        }
    source = "ai" if result.get("source") == "ai" else "mock"
    return APIResponse(
        data=result,
        source=source,
        cache_hit=bool(result.get("cache_hit")),
    )


@router.get("/ai-brief/history")
async def ai_supply_chain_brief_history(
    mode: Annotated[str, Query(description="supply_chain / full_chain；为空返回全部")] = "",
    keyword: Annotated[str, Query(description="按关键词模糊过滤")] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """查询供应链/全链路 AI 选品建议历史。"""
    records = ai_advisor_history_store.list_recent(mode=mode, keyword=keyword, limit=limit)
    return APIResponse(
        data={
            "total": len(records),
            "records": records,
        },
        source="real",
    )


@router.get("/estimate")
async def estimate_cost(
    category: Annotated[str, Query(...)],
    selling_price: Annotated[float, Query(...)],
    purchase_price_rmb: Annotated[float, Query()] = 0,
    weight_kg: Annotated[float, Query()] = 0.5,
    length_inch: Annotated[float, Query()] = 8,
    width_inch: Annotated[float, Query()] = 4,
    height_inch: Annotated[float, Query()] = 2,
):
    """估算成本"""
    if purchase_price_rmb <= 0:
        result = supply_service.auto_estimate(category, selling_price, weight_kg, (length_inch, width_inch, height_inch))
        return APIResponse(data=result)

    breakdown = supply_service.estimate_cost(category, selling_price, purchase_price_rmb, weight_kg, length_inch, width_inch, height_inch)
    return APIResponse(data={
        "breakdown": {
            "selling_price": breakdown.selling_price, "purchase_cost": breakdown.purchase_cost,
            "international_shipping": breakdown.international_shipping, "tariff": breakdown.tariff,
            "fba_fulfillment": breakdown.fba_fulfillment, "fba_storage": breakdown.fba_storage,
            "referral_fee": breakdown.referral_fee, "advertising": breakdown.advertising,
            "net_profit": breakdown.net_profit, "profit_margin": breakdown.profit_margin,
            # v4.9: 统一利润率百分比字段，前端不再需要猜单位
            "profit_margin_pct": breakdown.profit_margin_pct,
            "size_tier": breakdown.size_tier, "hs_code": breakdown.hs_code,
        },
        "suppliers": [],
    })


@router.get("/suppliers")
async def get_suppliers(category: Annotated[str, Query(...)]):
    """获取供应商列表"""
    suppliers = supply_service.get_suppliers(category)
    return APIResponse(data=[{
        "name": s.name, "price_rmb": s.price_rmb, "moq": s.moq,
        "rating": s.rating, "monthly_sales": s.monthly_sales,
        "location": s.location, "supports_oem": s.supports_oem,
    } for s in suppliers])
