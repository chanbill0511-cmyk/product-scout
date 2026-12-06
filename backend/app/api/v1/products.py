"""产品搜索 API — SP-API 真实数据优先，模拟数据降级，结果持久化到 DB"""
from datetime import datetime, timezone
import json
import logging
from fastapi import APIRouter, Query, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.workspace import workspace_scope
from app.core.cache import cache
from app.core.celery_app import celery_app
from app.core.mock_data import get_mock_search_results, get_mock_product
from app.schemas.common import APIResponse, now_iso
from app.integrations.sp_api import sp_api
from app.services.scoring_service import ScoringEngine
from app.services.product_evaluation_builder import build_product_evaluation_context
from app.services.risk_service import RiskEngine, ProductData
from app.models.product import Product
from app.models.score import ProductScore

logger = logging.getLogger("productscout.products")

router = APIRouter()
scoring = ScoringEngine()
risk_engine = RiskEngine()


def _build_ai_product_list(keyword: str, ai_data: dict) -> list:
    """将 AI 市场分析数据转换为产品列表格式"""
    import random
    products = []
    avg_price = ai_data.get("avg_price", 29.99)
    if isinstance(avg_price, str):
        try:
            avg_price = float(avg_price.replace("$", "").replace(",", ""))
        except ValueError:
            avg_price = 29.99

    brands = ai_data.get("top_brands", ["Brand A", "Brand B", "Brand C"])
    category = ai_data.get("category", keyword)

    for i in range(min(6, len(brands) + 2)):
        asin = f"B0{keyword[:3].upper()}{random.randint(1000, 9999)}"
        price_variation = random.uniform(0.7, 1.3)
        products.append({
            "asin": asin,
            "title": f"{keyword.title()} {brands[i % len(brands)] if i < len(brands) else 'Premium'} Edition",
            "brand": brands[i % len(brands)] if i < len(brands) else "Premium Brand",
            "category": category,
            "price": round(avg_price * price_variation, 2),
            "rating": round(random.uniform(3.5, 4.8), 1),
            "review_count": random.randint(50, ai_data.get("avg_reviews", 500) or 500),
            "bsr_rank": random.randint(100, 10000),
            "image_url": "",
            "_ai_insights": {k: v for k, v in ai_data.items() if k not in ["top_brands"]},
        })
    return products


def _product_to_dict(p: Product) -> dict:
    """Product ORM → dict"""
    return {
        "id": p.id,
        "asin": p.asin,
        "title": p.title,
        "brand": p.brand,
        "category": p.category,
        "sub_category": p.sub_category,
        "price": p.price,
        "currency": p.currency,
        "rating": p.rating,
        "review_count": p.review_count,
        "bsr_category": p.bsr_category,
        "bsr_rank": p.bsr_rank,
        "dimensions": json.loads(p.dimensions) if p.dimensions else None,
        "image_url": p.image_url,
        "listing_url": p.listing_url,
        "is_available": p.is_available,
        "source": p.source,
    }


async def _save_product(db: AsyncSession, product_data: dict, *, origin: str = "unknown") -> Product:
    """保存或更新产品记录"""
    if workspace_scope() == "production" and origin != "amazon":
        return None
    observed = datetime.now(timezone.utc) if origin == "amazon" else None
    asin = product_data.get("asin")
    if not asin:
        return None

    result = await db.execute(select(Product).where(Product.asin == asin))
    existing = result.scalar_one_or_none()

    if existing:
        # 更新现有记录
        existing.title = product_data.get("title", existing.title)
        existing.brand = product_data.get("brand", existing.brand)
        existing.category = product_data.get("category", existing.category)
        existing.price = product_data.get("price", existing.price)
        existing.rating = product_data.get("rating", existing.rating)
        existing.review_count = product_data.get("review_count", existing.review_count)
        existing.bsr_rank = product_data.get("bsr_rank", existing.bsr_rank)
        existing.source = origin
        existing.data_fetched_at = observed
        await db.flush()
        return existing
    else:
        product = Product(
            asin=asin,
            title=product_data.get("title", ""),
            brand=product_data.get("brand"),
            category=product_data.get("category"),
            price=product_data.get("price"),
            rating=product_data.get("rating"),
            review_count=product_data.get("review_count"),
            bsr_rank=product_data.get("bsr_rank"),
            source=origin, data_fetched_at=observed,
            image_url=product_data.get("image_url"),
            listing_url=product_data.get("listing_url"),
            dimensions=json.dumps(product_data.get("dimensions")) if product_data.get("dimensions") else None,
        )
        db.add(product)
        await db.flush()
        return product


async def _save_score(db: AsyncSession, product: Product, score) -> ProductScore:
    """保存评分记录"""
    ps = ProductScore(
        product_id=product.id,
        composite_score=score.composite_score,
        overall_confidence=score.overall_confidence,
        # v2 新字段
        risk_gate=score.risk_gate or "",
        opportunity_score=score.opportunity_score,
        execution_score=score.execution_score,
        market_score=score.market_score,
        competition_score=score.competition_score,
        profit_score=score.profit_score,
        trend_score=score.trend_score,
        execution_detail_score=score.execution_detail_score,
        grade=score.grade or "",
        recommendation=score.recommendation or "",
        missing_fields=json.dumps(score.missing_fields) if score.missing_fields else None,
        evidence=json.dumps(score.evidence) if score.evidence else None,
        demand_detail=json.dumps(score.market_score) if score.market_score is not None else None,
        competition_detail=json.dumps(score.competition_score) if score.competition_score is not None else None,
        profit_detail=json.dumps(score.profit_score) if score.profit_score is not None else None,
        trend_detail=json.dumps(score.trend_score) if score.trend_score is not None else None,
        barrier_detail=json.dumps(score.execution_detail_score) if score.execution_detail_score is not None else None,
    )
    db.add(ps)
    await db.flush()
    return ps


@router.get("/search")
async def search_products(
    keyword: str = Query(..., description="搜索关键词"),
    page_size: int = Query(12, ge=1, le=50),
    target_market: str = Query("US"),
    db: AsyncSession = Depends(get_db),
):
    """搜索产品 — 优先使用 SP-API，结果自动持久化"""
    marketplace_id = "ATVPDKIKX0DER" if target_market == "US" else target_market

    # 尝试 SP-API
    results, is_real = await sp_api.search_items(keyword, marketplace_id, page_size)
    source = "real" if is_real else "mock"

    if not is_real and workspace_scope() == "production":
        return APIResponse(data=[], source="missing", message="未取得可核实的商品资料")
    if not is_real:
        # SP-API 未配置或返回 mock 数据，尝试 AI 增强
        try:
            from app.services.ai_enrichment import ai_enrichment
            ai_data = await ai_enrichment.analyze_product_market(keyword)
            if ai_data:
                results = _build_ai_product_list(keyword, ai_data)
                source = "ai"
                logger.info(f"AI 增强成功: {keyword}")
        except Exception as e:
            logger.warning(f"AI 增强失败: {e}")

        # 如果 AI 也没有，降级到 mock
        if not results:
            results = get_mock_search_results(keyword, page_size)
            source = "mock"

    # 持久化产品 + 补充评分
    for product in results:
        try:
            # 保存到数据库
            saved = await _save_product(db, product, origin="amazon" if is_real else source)
            if saved:
                product["id"] = saved.id
                product["asin"] = saved.asin
        except Exception:
            pass

        try:
            ctx = build_product_evaluation_context(product, source=source)
            score = scoring.calculate(ctx.score_input)
            product["_score"] = score.composite_score
            product["_grade"] = score.grade or "待补数据"
            product["_confidence"] = score.overall_confidence
            product["_recommendation"] = score.recommendation
            product["_missing_fields"] = score.missing_fields
            product["_risk_gate"] = score.risk_gate
            product["_opportunity_score"] = score.opportunity_score
            product["_execution_score"] = score.execution_score
        except Exception:
            product["_score"] = None
            product["_grade"] = "待补数据"
            product["_confidence"] = 0.0
            product["_recommendation"] = "待补数据"
            product["_missing_fields"] = []

    return APIResponse(
        data=results,
        source=source,
        data_timestamp=now_iso(),
    )


@router.get("/{asin}/score")
async def get_score(
    asin: str,
    target_market: str = Query("US"),
    db: AsyncSession = Depends(get_db),
):
    """获取产品评分 — 自动持久化，Redis 缓存 2 小时"""
    # 优先从缓存读取
    cached = await cache.get_score(asin)
    if isinstance(cached, dict) and "score" in cached and cached.get("workspace") == workspace_scope() and cached.get("verified") is True:
        return APIResponse(data=cached["score"], cache_hit=True, source="real", data_timestamp=cached.get("observed_at"))
    items, is_real = await sp_api.get_items([asin])
    if workspace_scope() == "production" and not (items and is_real):
        raise HTTPException(503, "未取得可核实的商品资料")
    if items:
        product_data = items[0]
    else:
        product_data = get_mock_product(asin) or {"title": f"Product {asin}", "brand": "Unknown", "category": "general", "price": 24.99, "rating": 4.0, "review_count": 500, "bsr_rank": 5000}
        is_real = False

    # 保存产品
    product = await _save_product(db, product_data, origin="amazon" if is_real else "mock")

    ctx = build_product_evaluation_context(product_data, source="real" if is_real else "mock")
    score = scoring.calculate(ctx.score_input)

    # 保存评分
    if product:
        try:
            await _save_score(db, product, score)
        except Exception as e:
            logger.exception(f"评分保存失败 asin={asin}: {e}")

    result = {
        "risk_gate": score.risk_gate,
        "opportunity_score": score.opportunity_score,
        "execution_score": score.execution_score,
        "composite_score": score.composite_score,
        "overall_confidence": score.overall_confidence,
        "market_score": score.market_score,
        "market_confidence": score.market_confidence,
        "competition_score": score.competition_score,
        "competition_confidence": score.competition_confidence,
        "profit_score": score.profit_score,
        "profit_confidence": score.profit_confidence,
        "trend_score": score.trend_score,
        "trend_confidence": score.trend_confidence,
        "execution_detail_score": score.execution_detail_score,
        "execution_detail_confidence": score.execution_detail_confidence,
        "missing_fields": score.missing_fields,
        "grade": score.grade,
        "recommendation": score.recommendation,
    }

    # 写入缓存
    if is_real:
        await cache.set_score(asin, dict(workspace=workspace_scope(), verified=True, score=result, observed_at=now_iso()))

    return APIResponse(data=result, source="real" if is_real else "mock", data_timestamp=now_iso())


@router.get("/{asin}/pricing")
async def get_pricing(asin: str):
    """获取产品定价"""
    pricing = await sp_api.get_pricing([asin])
    competitive = await sp_api.get_competitive_pricing([asin])
    return APIResponse(data={
        "pricing": pricing.get(asin, {}),
        "competitive": competitive.get(asin, {}),
    })


@router.get("/{asin}/bsr")
async def get_bsr(asin: str):
    """获取 BSR 排名"""
    bsr = await sp_api.get_sales_rank(asin)
    return APIResponse(data=bsr)


@router.post("/score/async")
async def score_async(product_data: dict):
    """异步计算产品评分 — 返回 task_id，前端轮询 /api/v1/task/{task_id}"""
    task = celery_app.send_task("calculate_product_score", args=[product_data])
    return APIResponse(data={
        "task_id": task.id,
        "status": "PENDING",
    }, message="评分任务已提交")


@router.post("/batch-score/async")
async def batch_score_async(products: list[dict]):
    """批量异步评分"""
    task = celery_app.send_task("batch_score_products", args=[products])
    return APIResponse(data={
        "task_id": task.id,
        "count": len(products),
    }, message="批量评分已提交")


def _mock_product(asin: str) -> dict:
    return {"title": f"Product {asin}", "brand": "Unknown", "category": "general", "price": 24.99, "rating": 4.0, "review_count": 500, "bsr_rank": 5000}