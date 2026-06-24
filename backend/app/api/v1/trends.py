"""趋势预警接口 — Google Trends 真实数据优先，AI 增强降级，模拟数据兜底"""
import logging
from datetime import date, timedelta
from fastapi import APIRouter, Query
from app.services.trend_service import TrendService, TrendPoint
from app.schemas.common import APIResponse, now_iso

logger = logging.getLogger("productscout.trends")
router = APIRouter()
trend_service = TrendService()


@router.get("/data")
async def get_trend_data(
    keyword: str = Query(..., min_length=1),
    days: int = Query(30, ge=7, le=90),
):
    """获取趋势数据 — Google Trends → AI 增强 → 模拟数据"""
    data, is_real = trend_service.get_trend_data(keyword, days)
    source = "real" if is_real else "mock"

    # AI 增强：当 Google Trends 不可用时，尝试用 AI 生成趋势分析
    if not is_real:
        try:
            from app.services.ai_enrichment import ai_enrichment
            ai_data = await ai_enrichment.analyze_trends(keyword, days)
            if ai_data and ai_data.get("trend_data_points"):
                data = [
                    TrendPoint(
                        date=date.fromisoformat(p["date"]),
                        value=float(p["value"])
                    )
                    for p in ai_data["trend_data_points"]
                ]
                source = "ai"
                logger.info(f"AI 趋势分析成功: {keyword}")
        except Exception as e:
            logger.warning(f"AI 趋势分析失败: {e}")

    return APIResponse(
        data=[
            {"date": str(p.date), "value": round(p.value, 2)} for p in data
        ],
        source=source,
        data_timestamp=now_iso(),
    )


@router.get("/alerts")
async def get_alerts():
    """获取趋势预警"""
    alerts, is_real = trend_service.get_alerts()
    return APIResponse(
        data=alerts,
        source="real" if is_real else "mock",
        data_timestamp=now_iso(),
    )


@router.get("/hot")
async def get_hot_keywords(limit: int = Query(10, ge=1, le=50)):
    """获取热门关键词"""
    hot, is_real = trend_service.get_hot_keywords(limit)
    return APIResponse(
        data=hot,
        source="real" if is_real else "mock",
        data_timestamp=now_iso(),
    )