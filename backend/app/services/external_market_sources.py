"""First-wave external data source registry for the market opportunity radar.

The registry is intentionally capability-first. It lets the product show which
sources are production-ready, which credentials are missing, and where each
source contributes to the fused exploration/opportunity workflow.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from os import getenv
from time import time
from typing import Optional
from urllib.parse import quote_plus

import httpx

from app.config import settings

EXTERNAL_SIGNAL_CACHE_TTL_SECONDS = 15 * 60
_EXTERNAL_SIGNAL_CACHE: dict[str, tuple[float, dict]] = {}


@dataclass(frozen=True)
class MarketSource:
    key: str
    name: str
    source_type: str
    access_difficulty: str
    auth_requirement: str
    primary_value: str
    best_for: list[str]
    target_users: str
    modules: list[str]
    core_fields: list[str]
    required_env: list[str] = field(default_factory=list)
    optional_env: list[str] = field(default_factory=list)
    commercial_note: str = ""
    crawl_policy: str = "API first"
    pilot_priority: int = 1


FIRST_WAVE_SOURCES: tuple[MarketSource, ...] = (
    MarketSource(
        key="ebay",
        name="eBay Browse API",
        source_type="marketplace_api",
        access_difficulty="low_medium",
        auth_requirement="eBay Developer app + OAuth client credentials",
        primary_value="成交型长尾需求、价格带、类目与在售供给",
        best_for=["长尾商品", "收藏/汽配/翻新", "价格带验证"],
        target_users="欧美成熟电商买家与长尾需求人群",
        modules=["market_exploration", "opportunity_discovery"],
        core_fields=["keyword", "category", "price", "condition", "seller", "item_url", "shipping"],
        required_env=["EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET"],
        commercial_note="官方 Browse API 适合生产接入；额度不足后申请增长检查。",
        pilot_priority=1,
    ),
    MarketSource(
        key="etsy",
        name="Etsy Open API v3",
        source_type="marketplace_api",
        access_difficulty="medium",
        auth_requirement="API key; scoped endpoints require OAuth 2.0",
        primary_value="礼品、手工、定制、小众审美与高溢价方向",
        best_for=["定制礼品", "家居装饰", "婚礼/节日", "小众审美"],
        target_users="创意消费、女性礼品、定制化购买人群",
        modules=["market_exploration", "opportunity_discovery"],
        core_fields=["listing_id", "title", "price", "shop", "taxonomy", "tags", "url"],
        required_env=["ETSY_API_KEY"],
        optional_env=["ETSY_CLIENT_SECRET"],
        commercial_note="公开 listing 搜索适合机会池；店铺/订单等私有范围需 OAuth scope。",
        pilot_priority=1,
    ),
    MarketSource(
        key="keepa",
        name="Keepa API",
        source_type="paid_data_api",
        access_difficulty="medium",
        auth_requirement="Paid Keepa API subscription + access key",
        primary_value="Amazon 价格历史、销售排名历史、Buy Box 与竞争波动",
        best_for=["Amazon 真实需求验证", "价格历史", "BSR/排名", "竞争强度"],
        target_users="Amazon FBA/FBM 卖家与选品分析师",
        modules=["opportunity_discovery", "market_exploration"],
        core_fields=["asin", "price_history", "sales_rank", "rating", "review_count", "offer_count"],
        required_env=["KEEPA_API_KEY"],
        commercial_note="建议替代直接重爬 Amazon 页面；注意 token/min 成本控制。",
        pilot_priority=1,
    ),
    MarketSource(
        key="product_hunt",
        name="Product Hunt API",
        source_type="trend_api",
        access_difficulty="low",
        auth_requirement="Developer app + OAuth client token",
        primary_value="科技、新品、AI 工具与早期采用者反馈",
        best_for=["AI 产品", "生产力工具", "新硬件概念", "SaaS 周边"],
        target_users="创客、开发者、科技早期采用者",
        modules=["market_exploration"],
        core_fields=["post", "topic", "votes", "comments", "maker", "launch_date", "url"],
        required_env=["PRODUCT_HUNT_CLIENT_ID", "PRODUCT_HUNT_CLIENT_SECRET"],
        commercial_note="GraphQL fair-use；适合低频趋势扫描与新品标签归类。",
        pilot_priority=2,
    ),
    MarketSource(
        key="hacker_news",
        name="HN Algolia API",
        source_type="public_search_api",
        access_difficulty="very_low",
        auth_requirement="No API key",
        primary_value="技术社区需求、开发者痛点、新兴话题讨论热度",
        best_for=["开发者工具", "AI/自动化", "开源硬件", "效率产品"],
        target_users="开发者、创业者、技术早期采用者",
        modules=["market_exploration", "opportunity_discovery"],
        core_fields=["story", "comment", "points", "author", "created_at", "url", "tags"],
        commercial_note="公开搜索 API，适合作为第一批最快落地的趋势信号。",
        pilot_priority=1,
    ),
)


def build_market_source_readiness() -> dict:
    """Return source capability and credential readiness for the UI."""
    sources = [_serialize_source(source) for source in sorted(FIRST_WAVE_SOURCES, key=lambda item: item.pilot_priority)]
    ready_count = sum(1 for source in sources if source["status"] == "ready")
    partial_count = sum(1 for source in sources if source["status"] == "partial")
    blocked_count = sum(1 for source in sources if source["status"] == "blocked")
    return {
        "summary": {
            "total": len(sources),
            "ready": ready_count,
            "partial": partial_count,
            "blocked": blocked_count,
            "production_ready": ready_count >= 3,
            "recommended_mvp_order": [source.key for source in sorted(FIRST_WAVE_SOURCES, key=lambda item: item.pilot_priority)],
        },
        "sources": sources,
        "workflow_fit": [
            {"step": "探索", "description": "从 eBay/Etsy/Product Hunt/HN 拉取需求、审美、趋势和痛点信号。"},
            {"step": "验证", "description": "用 Keepa 与真实竞品/评论/供应链证据校验价格、排名和进入门槛。"},
            {"step": "发现", "description": "把多源信号沉淀为机会卡，按机会分、风险分和证据置信度排序。"},
        ],
    }


def first_wave_source_labels() -> list[str]:
    return [source.name for source in FIRST_WAVE_SOURCES]


async def fetch_first_wave_market_signals(keyword: str, *, timeout_seconds: float = 3.0) -> dict:
    """Fetch low-friction first-wave signals that can safely enhance exploration.

    Only no-auth public sources are called here. Credentialed sources stay in the
    readiness registry until their API keys are configured.
    """
    keyword = (keyword or "").strip()
    if not keyword:
        return _empty_external_signal("empty_keyword")
    if not settings.ENABLE_EXTERNAL_MARKET_SIGNALS:
        return _empty_external_signal("disabled")

    cache_key = keyword.lower()
    cached = _read_external_signal_cache(cache_key)
    if cached:
        return {**cached, "cache_hit": True, "cache_state": "fresh"}

    hn_signal = await _fetch_hn_algolia_signal(keyword, timeout_seconds=timeout_seconds)
    signals = [hn_signal] if hn_signal.get("status") == "present" else []
    stale = _read_external_signal_cache(cache_key, allow_stale=True) if not signals else None
    if stale:
        return {
            **stale,
            "cache_hit": True,
            "cache_state": "stale",
            "warning": hn_signal.get("missing_reason") or "external_refresh_failed",
        }
    community_heat = sum(_safe_int(signal.get("heat_score"), 0) for signal in signals)
    top_hits = []
    for signal in signals:
        top_hits.extend(signal.get("top_hits") or [])
    result = {
        "status": "present" if signals else "missing",
        "source": "first_wave_external",
        "ready_sources_used": [signal["source"] for signal in signals],
        "community_heat": community_heat,
        "signals": signals,
        "top_hits": top_hits[:5],
        "summary": _external_summary(signals, community_heat),
        "missing_reason": None if signals else hn_signal.get("missing_reason") or "no_external_signal",
        "cache_hit": False,
        "cache_state": "live" if signals else "empty",
    }
    if signals:
        _EXTERNAL_SIGNAL_CACHE[cache_key] = (time(), result)
    return result


def _serialize_source(source: MarketSource) -> dict:
    present_required = [name for name in source.required_env if _env_present(name)]
    missing_required = [name for name in source.required_env if name not in present_required]
    present_optional = [name for name in source.optional_env if _env_present(name)]
    if not source.required_env or len(present_required) == len(source.required_env):
        status = "ready"
    elif present_required:
        status = "partial"
    else:
        status = "blocked"
    return {
        "key": source.key,
        "name": source.name,
        "source_type": source.source_type,
        "status": status,
        "access_difficulty": source.access_difficulty,
        "auth_requirement": source.auth_requirement,
        "primary_value": source.primary_value,
        "best_for": source.best_for,
        "target_users": source.target_users,
        "modules": source.modules,
        "core_fields": source.core_fields,
        "required_env": source.required_env,
        "optional_env": source.optional_env,
        "present_required": present_required,
        "missing_required": missing_required,
        "present_optional": present_optional,
        "commercial_note": source.commercial_note,
        "crawl_policy": source.crawl_policy,
        "pilot_priority": source.pilot_priority,
    }


def _env_present(name: str) -> bool:
    value = getattr(settings, name, None)
    if value is None:
        value = getenv(name)
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def _read_external_signal_cache(cache_key: str, *, allow_stale: bool = False) -> Optional[dict]:
    cached = _EXTERNAL_SIGNAL_CACHE.get(cache_key)
    if not cached:
        return None
    created_at, payload = cached
    if allow_stale or time() - created_at <= EXTERNAL_SIGNAL_CACHE_TTL_SECONDS:
        return payload
    return None


async def _fetch_hn_algolia_signal(keyword: str, *, timeout_seconds: float) -> dict:
    url = f"https://hn.algolia.com/api/v1/search?query={quote_plus(keyword)}&tags=story&hitsPerPage=6"
    try:
        timeout = httpx.Timeout(timeout_seconds, connect=min(2.0, timeout_seconds))
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:
        return {
            "source": "HN Algolia API",
            "status": "missing",
            "missing_reason": f"HN_FETCH_FAILED:{type(exc).__name__}",
            "heat_score": 0,
            "top_hits": [],
        }

    hits = payload.get("hits") or []
    normalized_hits = []
    for hit in hits[:5]:
        title = str(hit.get("title") or hit.get("story_title") or "").strip()
        if not title:
            continue
        points = _safe_int(hit.get("points"), 0)
        comments = _safe_int(hit.get("num_comments"), 0)
        normalized_hits.append({
            "title": title,
            "points": points,
            "comments": comments,
            "url": hit.get("url") or hit.get("story_url"),
            "created_at": hit.get("created_at"),
        })
    heat_score = min(100, sum(item["points"] + item["comments"] * 2 for item in normalized_hits) // 10)
    return {
        "source": "HN Algolia API",
        "status": "present" if normalized_hits else "missing",
        "missing_reason": None if normalized_hits else "no_hn_hits",
        "heat_score": heat_score,
        "hit_count": _safe_int(payload.get("nbHits"), len(normalized_hits)),
        "top_hits": normalized_hits,
        "summary": (
            f"HN 命中 {payload.get('nbHits', len(normalized_hits))} 条，社区热度 {heat_score}。"
            if normalized_hits else "HN 暂无可用讨论信号。"
        ),
    }


def _empty_external_signal(reason: str) -> dict:
    return {
        "status": "missing",
        "source": "first_wave_external",
        "ready_sources_used": [],
        "community_heat": 0,
        "signals": [],
        "top_hits": [],
        "summary": "第一批外部信号暂未启用。",
        "missing_reason": reason,
    }


def _external_summary(signals: list[dict], community_heat: int) -> str:
    if not signals:
        return "第一批外部源暂未返回可用信号。"
    names = " / ".join(signal.get("source", "external") for signal in signals)
    return f"{names} 已返回真实社区/趋势信号，综合热度 {community_heat}。"


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default
