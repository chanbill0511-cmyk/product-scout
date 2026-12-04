"""工作台概览 API — 从数据库读取真实数据，fallback 到模拟数据"""
import asyncio
import logging
import time
from datetime import datetime, timedelta, date, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.cache import cache
from app.models.product import Product
from app.models.score import ProductScore
from app.models.risk import RiskReport
from app.models.library import ProductLibrary
from app.models.trend import TrendData
from app.schemas.common import APIResponse, now_iso
from app.core.selection_db import SelectionDatabaseError
from app.services.candidate_workbench_service import DEFAULT_TODAY_TIMEZONE, load_today_workbench

logger = logging.getLogger("productscout.dashboard")
router = APIRouter()


@router.get("/today", response_model=APIResponse)
def get_today_workbench(timezone: str = DEFAULT_TODAY_TIMEZONE):
    """从候选项目的已保存证据和执行记录投影今日待办。"""
    try:
        local_zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_TIMEZONE"}) from exc
    try:
        data = load_today_workbench(local_zone)
    except SelectionDatabaseError as exc:
        logger.exception("Today workbench could not read candidate storage")
        raise HTTPException(status_code=503, detail={"code": "SELECTION_DATABASE_UNAVAILABLE"}) from exc
    return APIResponse(data=data, source="real")


# 降级模拟数据（数据库无数据时使用）
FALLBACK_STATS = {
    "total_scans": 128,
    "total_products_library": 34,
    "avg_risk_score": 32,
    "high_risk_count": 8,
    "trending_categories": [
        {"name": "kitchen", "count": 28, "trend": "up"},
        {"name": "sports", "count": 22, "trend": "up"},
        {"name": "electronics", "count": 20, "trend": "down"},
        {"name": "home", "count": 18, "trend": "stable"},
        {"name": "pet_supplies", "count": 15, "trend": "up"},
    ],
    "recent_activity": [
        {"action": "风险扫描完成", "product": "Portable Blender", "time": "5 分钟前", "risk": "LOW"},
        {"action": "供应商搜索", "product": "LED Desk Lamp", "time": "12 分钟前", "source": "1688"},
        {"action": "AI 顾问咨询", "product": "Wireless Earbuds", "time": "25 分钟前", "model": "claude-sonnet-4"},
        {"action": "趋势预警触发", "product": "Yoga Mat", "time": "1 小时前", "alert": "ORANGE"},
        {"action": "产品加入选品库", "product": "Water Bottle", "time": "2 小时前"},
    ],
    "risk_distribution": {"LOW": 42, "MEDIUM": 28, "HIGH": 15, "BLOCKED": 5},
    "weekly_trends": [
        {"day": "周一", "scans": 12, "alerts": 2},
        {"day": "周二", "scans": 18, "alerts": 3},
        {"day": "周三", "scans": 15, "alerts": 1},
        {"day": "周四", "scans": 22, "alerts": 4},
        {"day": "周五", "scans": 20, "alerts": 2},
        {"day": "周六", "scans": 8, "alerts": 0},
        {"day": "周日", "scans": 5, "alerts": 1},
    ],
    "top_alerts": [
        {"keyword": "portable blender", "growth": 0.35, "level": "ORANGE"},
        {"keyword": "dog toys", "growth": 0.28, "level": "ORANGE"},
        {"keyword": "yoga mat", "growth": 0.22, "level": "YELLOW"},
    ],
}


async def _get_db_stats(db: AsyncSession) -> dict:
    """从数据库聚合真实统计数据"""
    try:
        # 产品总数
        total_products = (await db.execute(select(func.count(Product.id)))).scalar() or 0

        # 选品库产品数
        total_library = (await db.execute(select(func.count(ProductLibrary.id)))).scalar() or 0

        # 评分统计
        avg_score = (await db.execute(
            select(func.avg(ProductScore.composite_score))
        )).scalar()

        # 风险分布 — 遍历所有风险报告，按分数分桶
        default_risk = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "BLOCKED": 0}
        risk_rows = await db.execute(
            select(RiskReport.risk_score)
        )
        for (score,) in risk_rows:
            if score is None:
                default_risk["LOW"] += 1
            elif score >= 75:
                default_risk["BLOCKED"] += 1
            elif score >= 60:
                default_risk["HIGH"] += 1
            elif score >= 30:
                default_risk["MEDIUM"] += 1
            else:
                default_risk["LOW"] += 1

        avg_risk = (await db.execute(
            select(func.avg(RiskReport.risk_score))
        )).scalar()

        high_risk_count = default_risk.get("HIGH", 0) + default_risk.get("BLOCKED", 0)

        # 品类分布（从产品表）
        cat_rows = await db.execute(
            select(Product.category, func.count(Product.id))
            .where(Product.category.isnot(None))
            .group_by(Product.category)
            .order_by(func.count(Product.id).desc())
            .limit(5)
        )
        categories = []
        for row in cat_rows:
            categories.append({"name": row[0] or "unknown", "count": row[1], "trend": "stable"})

        # 最近趋势数据
        trend_rows = await db.execute(
            select(TrendData.keyword, TrendData.value)
            .order_by(TrendData.created_at.desc())
            .limit(10)
        )
        top_alerts = []
        for row in trend_rows:
            if row[0]:
                top_alerts.append({
                    "keyword": row[0],
                    "growth": round((row[1] or 0) / 100, 2),
                    "level": "YELLOW",
                })

        return {
            "total_scans": total_products,
            "total_products_library": total_library,
            "avg_risk_score": round(avg_risk, 1) if avg_risk else 0,
            "high_risk_count": high_risk_count,
            "trending_categories": categories if categories else FALLBACK_STATS["trending_categories"],
            "risk_distribution": default_risk if any(v > 0 for v in default_risk.values()) else FALLBACK_STATS["risk_distribution"],
            "top_alerts": top_alerts if top_alerts else FALLBACK_STATS["top_alerts"],
        }
    except Exception:
        return None


@router.get("/overview", response_model=APIResponse)
async def get_dashboard_overview(request: Request, db: AsyncSession = Depends(get_db)):
    """工作台总览 — Redis 缓存 5 分钟"""
    user_id = "default"
    started_at = time.perf_counter()

    # 尝试从缓存读取
    cached = await cache.get_dashboard(user_id)
    if cached:
        cached.setdefault("_meta", {
            "source": "cache",
            "generated_at": now_iso(),
            "duration_ms": 0,
            "cache_ttl_seconds": 300,
        })
        return APIResponse(data=cached, source="cache", data_timestamp=now_iso())

    db_stats = await _get_db_stats(db)

    # 尝试从 Google Trends 获取真实趋势预警
    trend_alerts_real = False
    trend_top_alerts = None
    try:
        from app.services.trend_service import TrendService
        trend_service = TrendService()
        alerts, is_real = await asyncio.wait_for(
            asyncio.to_thread(trend_service.get_alerts),
            timeout=3,
        )
        if alerts and is_real:
            trend_top_alerts = [
                {
                    "keyword": a["keyword"],
                    "growth": a.get("growth_rate", 0),
                    "level": a.get("alert_level", "YELLOW"),
                }
                for a in alerts[:5]
            ]
            trend_alerts_real = True
            logger.info(f"Google Trends 预警数据获取成功: {len(trend_top_alerts)} 条")
    except Exception as e:
        logger.warning(f"Google Trends 预警获取失败，降级: {e}")

    # 最近动态 — 从评分记录表获取真实数据
    try:
        recent = (await db.execute(text("""
            SELECT p.title, p.asin, ps.composite_score, ps.scored_at
            FROM product_scores ps
            JOIN products p ON ps.product_id = p.id
            ORDER BY ps.scored_at DESC
            LIMIT 5
        """))).fetchall()
        if recent:
            recent_activity = [
                {
                    "action": f"分析了 {r.title or r.asin}",
                    "detail": f"综合评分 {r.composite_score:.1f} 分",
                    "time": r.scored_at.isoformat() if r.scored_at else now_iso(),
                }
                for r in recent
            ]
        else:
            recent_activity = FALLBACK_STATS["recent_activity"]
    except Exception:
        recent_activity = FALLBACK_STATS["recent_activity"]

    # 本周趋势 — 从评分记录聚合
    try:
        weekly = (await db.execute(text("""
            SELECT
                date(ps.scored_at) as day,
                count(*) as scans,
                avg(ps.composite_score) as avg_score
            FROM product_scores ps
            WHERE ps.scored_at >= date('now', '-7 days')
            GROUP BY date(ps.scored_at)
            ORDER BY day
        """))).fetchall()
        if weekly:
            today = date.today()
            weekly_trends = []
            for i in range(7):
                d = today - timedelta(days=i)
                scan = next((w for w in weekly if w.day == str(d)), None)
                weekly_trends.insert(0, {
                    "date": str(d),
                    "scans": scan.scans if scan else 0,
                    "avg_score": round(scan.avg_score, 1) if scan and scan.avg_score else 0,
                })
        else:
            weekly_trends = FALLBACK_STATS["weekly_trends"]
    except Exception:
        weekly_trends = FALLBACK_STATS["weekly_trends"]

    if db_stats and db_stats.get("total_scans", 0) > 0:
        # 决定 top_alerts 来源
        if trend_top_alerts:
            top_alerts = trend_top_alerts
        else:
            top_alerts = db_stats.get("top_alerts", FALLBACK_STATS["top_alerts"])

        result = {
            **FALLBACK_STATS,
            **db_stats,
            "recent_activity": recent_activity,
            "weekly_trends": weekly_trends,
            "top_alerts": top_alerts,
            "data_sources": {
                "stats": "real",
                "trending_categories": "real" if db_stats.get("trending_categories") else "mock",
                "recent_activity": "real" if recent_activity != FALLBACK_STATS["recent_activity"] else "mock",
                "weekly_trends": "real" if weekly_trends != FALLBACK_STATS["weekly_trends"] else "mock",
                "risk_distribution": "real" if db_stats.get("risk_distribution") else "mock",
                "top_alerts": "real" if trend_alerts_real else ("real" if db_stats.get("top_alerts") else "mock"),
            },
        }
    else:
        result = {
            **FALLBACK_STATS,
            "data_sources": {
                "stats": "mock",
                "trending_categories": "mock",
                "recent_activity": "mock",
                "weekly_trends": "mock",
                "risk_distribution": "mock",
                "top_alerts": "mock",
            },
        }

    result["_meta"] = {
        "source": "live",
        "generated_at": now_iso(),
        "duration_ms": round((time.perf_counter() - started_at) * 1000),
        "cache_ttl_seconds": 300,
    }

    # 写入缓存
    await cache.set_dashboard(user_id, result)
    return APIResponse(data=result, source="live", data_timestamp=now_iso())


@router.get("/stats")
async def quick_stats(db: AsyncSession = Depends(get_db)):
    """快速统计卡片"""
    db_stats = await _get_db_stats(db)

    if db_stats and db_stats.get("total_scans", 0) > 0:
        return APIResponse(data={
            "total_scans": db_stats["total_scans"],
            "library_size": db_stats["total_products_library"],
            "avg_risk": db_stats["avg_risk_score"],
            "high_risk": db_stats["high_risk_count"],
            "top_category": (db_stats.get("trending_categories") or [{}])[0].get("name", "—"),
        }, source="real", data_timestamp=now_iso())

    return APIResponse(data={
        "total_scans": FALLBACK_STATS["total_scans"],
        "library_size": FALLBACK_STATS["total_products_library"],
        "avg_risk": FALLBACK_STATS["avg_risk_score"],
        "high_risk": FALLBACK_STATS["high_risk_count"],
        "top_category": FALLBACK_STATS["trending_categories"][0]["name"],
    }, source="mock", data_timestamp=now_iso())


@router.post("/refresh-cache")
async def refresh_dashboard_cache():
    """刷新工作台缓存"""
    await cache.delete("dashboard:overview:default")
    return APIResponse(data={"message": "缓存已清除"}, message="OK")
