"""趋势预警接口 — Google Trends 真实数据优先，AI 增强降级，模拟数据兜底"""
import asyncio
import logging
from datetime import timedelta
from fastapi import APIRouter, Query
from app.services.trend_service import TrendService
from app.services.trend_ai_service import analyze_keyword_trend, generate_alert_candidates, build_ai_trend_points
from app.schemas.common import APIResponse, now_iso
from app.core.cache import cache

logger = logging.getLogger("productscout.trends")
router = APIRouter()
trend_service = TrendService()

TREND_ALERT_TTL = timedelta(minutes=30)
TREND_HOT_TTL = timedelta(minutes=15)
TREND_DATA_TTL = timedelta(hours=6)


@router.get("/data")
async def get_trend_data(
    keyword: str = Query(..., min_length=1),
    days: int = Query(30, ge=7, le=90),
    include_analysis: bool = Query(False, description="是否返回 AI 趋势分析，默认关闭以兼容旧调用"),
    use_real: bool = Query(True, description="是否限时尝试 Google Trends"),
):
    """获取趋势数据 — Google Trends → AI 增强 → 模拟数据"""
    cache_key = f"trend:data:{keyword}:{days}:{include_analysis}:{use_real}"
    cached = await cache.get(cache_key)
    if isinstance(cached, dict) and "data" in cached:
        return APIResponse(
            data=cached["data"],
            source=cached.get("source", "cache"),
            data_timestamp=cached.get("observed_at"),
            cache_hit=True,
        )

    data, is_real = await asyncio.to_thread(
        trend_service.get_trend_data,
        keyword,
        days,
        use_real,
        5,
    )
    source = "real" if is_real else "mock"
    ai_meta = None
    analysis = None

    # AI 增强：当 Google Trends 不可用时，尝试用 AI 生成趋势分析
    if not is_real:
        try:
            ai_result = await analyze_keyword_trend(
                keyword,
                data,
                source,
                trend_service.summarize_points(data),
            )
            analysis = ai_result["data"]
            ai_meta = {
                "source": ai_result["source"],
                "model": ai_result["model"],
                "confidence": ai_result["confidence"],
                "warnings": ai_result["warnings"],
                "generated_at": ai_result["generated_at"],
            }
            if ai_result["source"] == "ai":
                data = build_ai_trend_points(keyword, days, analysis)
                source = "ai"
                logger.info(f"AI 趋势分析成功: {keyword}")
        except Exception as e:
            logger.warning(f"AI 趋势分析失败: {e}")

    summary = trend_service.summarize_points(data)
    points_payload = [
        {"date": str(p.date), "value": round(p.value, 2)} for p in data
    ]
    payload = points_payload
    if include_analysis:
        if analysis is None:
            try:
                ai_result = await analyze_keyword_trend(keyword, data, source, summary)
                analysis = ai_result["data"]
                ai_meta = {
                    "source": ai_result["source"],
                    "model": ai_result["model"],
                    "confidence": ai_result["confidence"],
                    "warnings": ai_result["warnings"],
                    "generated_at": ai_result["generated_at"],
                }
            except Exception as e:
                logger.warning(f"AI 趋势分析失败: {e}")
        payload = {
            "points": points_payload,
            "summary": summary,
            "analysis": analysis,
            "ai_meta": ai_meta,
        }

    await cache.set(cache_key, {"data": payload, "source": source, "observed_at": now_iso()}, TREND_DATA_TTL)
    return APIResponse(
        data=payload,
        source=source,
        data_timestamp=now_iso(),
    )


@router.get("/alerts")
async def get_alerts():
    """获取趋势预警 — 默认快路径 + AI 增强，Redis 缓存 30 分钟"""
    # 尝试从缓存读取
    cached = await cache.get("trend:alerts")
    if isinstance(cached, dict) and isinstance(cached.get("items"), list):
        alerts = cached.get("items", cached) if isinstance(cached, dict) else cached
        source = cached.get("source", "cache") if isinstance(cached, dict) else "cache"
        return APIResponse(
            data=alerts,
            source=source,
            data_timestamp=cached.get("observed_at"),
            cache_hit=True,
        )

    try:
        hot, is_real = await asyncio.to_thread(trend_service.get_hot_keywords, 20, False)
        ai_result = await generate_alert_candidates(hot, limit=5)
        alerts = ai_result.get("data", {}).get("alerts", [])
        source = "ai" if ai_result.get("source") == "ai" else ("real" if is_real else "mock")
        for item in alerts:
            item.setdefault("ai_meta", {
                "source": ai_result.get("source"),
                "model": ai_result.get("model"),
                "confidence": ai_result.get("confidence"),
                "warnings": ai_result.get("warnings", []),
            })
    except Exception as e:
        logger.exception(f"趋势预警获取失败: {e}")
        alerts, source = [], "mock"

    await cache.set("trend:alerts", {"items": alerts, "source": source, "observed_at": now_iso()}, TREND_ALERT_TTL)
    return APIResponse(
        data=alerts,
        source=source,
        data_timestamp=now_iso(),
    )


@router.get("/hot")
async def get_hot_keywords(
    limit: int = Query(10, ge=1, le=50),
    use_real: bool = Query(False, description="是否限时尝试 Google Trends，默认关闭以保证页面秒开"),
):
    """获取热门关键词 — 默认不阻塞 Google Trends"""
    cache_key = f"trend:hot:{limit}:{use_real}"
    cached = await cache.get(cache_key)
    if isinstance(cached, dict) and isinstance(cached.get("items"), list):
        hot = cached.get("items", cached) if isinstance(cached, dict) else cached
        source = cached.get("source", "cache") if isinstance(cached, dict) else "cache"
        return APIResponse(data=hot, source=source, data_timestamp=cached.get("observed_at"), cache_hit=True)

    hot, is_real = await asyncio.to_thread(trend_service.get_hot_keywords, limit, use_real)
    source = "real" if is_real else "mock"
    await cache.set(cache_key, {"items": hot, "source": source, "observed_at": now_iso()}, TREND_HOT_TTL)
    return APIResponse(
        data=hot,
        source=source,
        data_timestamp=now_iso(),
    )
