"""数据导出 API — 优先 DB 查询，降级到统一 mock 数据"""
import csv
import io
import logging
from fastapi import APIRouter, Query, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.mock_data import get_mock_products_by_category
from app.schemas.common import APIResponse, now_iso
from app.services.scoring_service import ScoringEngine, ProductInput
from app.services.risk_service import RiskEngine, ProductData
from app.models.product import Product

logger = logging.getLogger("productscout.export")
router = APIRouter()

scoring_service = ScoringEngine()
risk_service = RiskEngine()


async def _get_export_data(category: str, target_market: str, db: AsyncSession) -> tuple[list, bool]:
    """获取导出数据 — 优先从 DB 读取，降级到 mock 数据，返回 (数据, 是否真实)"""
    products = []
    is_real = False

    # 1. 尝试从数据库读取
    try:
        query = select(Product)
        if category != "all":
            query = query.where(Product.category == category)
        result = await db.execute(query.order_by(Product.created_at.desc()))
        db_products = result.scalars().all()

        if db_products:
            is_real = True
            for p in db_products:
                products.append({
                    "asin": p.asin, "title": p.title, "brand": p.brand or "",
                    "category": p.category or "", "price": float(p.price or 0),
                    "rating": float(p.rating or 0), "review_count": int(p.review_count or 0),
                    "bsr_rank": int(p.bsr_rank or 0),
                })
            logger.info(f"导出: 从 DB 读取 {len(products)} 条记录")
    except Exception as e:
        logger.warning(f"DB 导出查询失败: {e}")

    # 2. DB 无数据时降级到 mock
    if not products:
        products = get_mock_products_by_category(category)
        logger.info(f"导出: 降级到 mock 数据 {len(products)} 条")

    # 3. 补充评分和风险
    for p in products:
        try:
            score = scoring_service.calculate(ProductInput(
                asin=p.get("asin", ""), title=p.get("title", ""),
                category=p.get("category", "unknown"),
                price=p.get("price", 29.99), bsr_rank=p.get("bsr_rank", 5000),
                review_count=p.get("review_count", 100), rating=p.get("rating", 4.0),
            ))
            p["score"] = {
                "composite_score": score.composite_score,
                "market_score": score.market_score,
                "competition_score": score.competition_score,
                "profit_score": score.profit_score,
                "trend_score": score.trend_score,
                "barrier_score": score.barrier_score,
                "grade": score.grade,
            }
        except Exception as e:
            logger.warning(f"导出评分计算失败 {p.get('asin')}: {e}")
            p["score"] = {"composite_score": 50, "grade": "C"}

        try:
            risk = risk_service.assess(ProductData(
                asin=p.get("asin", ""), title=p.get("title", ""),
                category=p.get("category", "unknown"),
                target_market=target_market, supplier_count=3, supplier_rating=4.0,
            ))
            p["risk"] = {"risk_score": risk.risk_score, "risk_level": risk.risk_level}
        except Exception as e:
            logger.warning(f"导出风险评估失败 {p.get('asin')}: {e}")
            p["risk"] = {"risk_score": 50, "risk_level": "MEDIUM"}

        p["supply"] = {"profit_margin": 0.15, "net_profit": round(p.get("price", 0) * 0.15, 2)}

    return products, is_real


@router.get("/csv")
async def export_csv(
    category: str = Query("all", description="品类筛选"),
    target_market: str = Query("US"),
    db: AsyncSession = Depends(get_db),
):
    """导出产品数据为 CSV"""
    products, _ = await _get_export_data(category, target_market, db)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ASIN", "产品名称", "品牌", "品类", "售价(USD)", "评分", "评价数", "BSR",
        "综合评分", "市场机会", "竞争格局", "利润空间", "趋势增长", "进入壁垒",
        "风险评分", "风险等级", "利润率", "净利润"
    ])

    for p in products:
        writer.writerow([
            p.get("asin", ""), p.get("title", ""), p.get("brand", ""),
            p.get("category", ""), p.get("price", 0),
            p.get("rating", 0), p.get("review_count", 0), p.get("bsr_rank", 0),
            p["score"].get("composite_score", 0), p["score"].get("market_score", 0),
            p["score"].get("competition_score", 0), p["score"].get("profit_score", 0),
            p["score"].get("trend_score", 0), p["score"].get("barrier_score", 0),
            p["risk"].get("risk_score", 0), p["risk"].get("risk_level", ""),
            f"{p['supply'].get('profit_margin', 0) * 100:.1f}%",
            p["supply"].get("net_profit", 0),
        ])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=productscout_export_{category}.csv"},
    )


@router.get("/json")
async def export_json(
    category: str = Query("all"),
    target_market: str = Query("US"),
    db: AsyncSession = Depends(get_db),
):
    """导出产品数据为 JSON"""
    products, is_real = await _get_export_data(category, target_market, db)
    return APIResponse(
        data={"products": products, "total": len(products)},
        source="real" if is_real else "mock",
        data_timestamp=now_iso(),
    )