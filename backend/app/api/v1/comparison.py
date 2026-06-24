"""产品对比 + 详情 API — 优先 DB 查询，AI 增强降级，统一 mock 数据兜底"""
import logging
from fastapi import APIRouter, Query, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.mock_data import get_mock_product, get_mock_product_fuzzy
from app.schemas.common import APIResponse, now_iso
from app.services.scoring_service import ScoringEngine, ProductInput
from app.services.risk_service import RiskEngine, ProductData
from app.services.supply_chain_v2 import SupplyChainServiceV2
from app.services.trend_service import TrendService
from app.models.product import Product

logger = logging.getLogger("productscout.comparison")
router = APIRouter()

scoring_service = ScoringEngine()
risk_service = RiskEngine()
supply_service = SupplyChainServiceV2()
trend_service = TrendService()


def _safe_float(val, default=0.0):
    try:
        return float(val) if val is not None else default
    except (TypeError, ValueError):
        return default


def _safe_int(val, default=0):
    try:
        return int(val) if val is not None else default
    except (TypeError, ValueError):
        return default


async def _get_product_info(asin: str, db=None):
    """获取产品信息 — 优先 DB，降级到 mock 数据"""
    # 1. 尝试从数据库查询
    if db:
        try:
            result = await db.execute(select(Product).where(Product.asin == asin))
            p = result.scalar_one_or_none()
            if p:
                return {
                    "asin": p.asin, "title": p.title, "brand": p.brand or "",
                    "category": p.category or "", "price": _safe_float(p.price),
                    "rating": _safe_float(p.rating), "review_count": _safe_int(p.review_count),
                    "bsr_rank": _safe_int(p.bsr_rank), "image_url": p.image_url or "",
                }, True
        except Exception as e:
            logger.warning(f"DB 查询产品失败 {asin}: {e}")

    # 2. 降级到 mock 数据
    return get_mock_product(asin) or get_mock_product_fuzzy(asin), False


def _build_score_dict(score) -> dict:
    return {
        "composite_score": score.composite_score,
        "market_score": score.market_score,
        "competition_score": score.competition_score,
        "profit_score": score.profit_score,
        "trend_score": score.trend_score,
        "barrier_score": score.barrier_score,
        "grade": score.grade,
    }


def _build_risk_dict(risk) -> dict:
    return {
        "risk_score": risk.risk_score,
        "risk_level": risk.risk_level,
        "is_blocked": risk.is_blocked,
        "summary": risk.summary,
        "warning_flags": risk.warning_flags,
        "dimensions": {
            "patent": {"score": risk.patent_risk, "label": "专利风险", "detail": f"匹配 {risk.patent_count} 项相关专利"},
            "trademark": {"score": risk.trademark_risk, "label": "商标风险", "detail": "商标冲突风险"},
            "compliance": {"score": risk.compliance_risk, "label": "合规风险", "detail": f"缺失 {len(risk.missing_certs)} 项认证"},
            "platform": {"score": risk.platform_risk, "label": "平台风险", "detail": "亚马逊政策风险"},
            "supply_chain": {"score": risk.supply_chain_risk, "label": "供应链风险", "detail": "供应商和物流风险"},
        },
    }


@router.get("/compare")
async def compare_products(
    asins: str = Query(..., description="逗号分隔的 ASIN 列表"),
    target_market: str = Query("US"),
    db: AsyncSession = Depends(get_db),
):
    """多产品横向对比分析"""
    asin_list = [a.strip() for a in asins.split(",") if a.strip()]
    if not asin_list or len(asin_list) < 2:
        return APIResponse(data=None, message="至少需要 2 个产品进行对比")

    products = []
    any_real = False
    for asin in asin_list:
        info, from_db = await _get_product_info(asin, db)
        if from_db:
            any_real = True
        if not info:
            logger.warning(f"产品未找到: {asin}")
            continue

        # 评分
        try:
            score = scoring_service.calculate(ProductInput(
                asin=asin,
                title=info.get("title", ""),
                category=info.get("category", "unknown"),
                price=info.get("price", 29.99),
                bsr_rank=info.get("bsr_rank", 5000),
                review_count=info.get("review_count", 100),
                rating=info.get("rating", 4.0),
            ))
            score_dict = _build_score_dict(score)
        except Exception as e:
            logger.error(f"评分计算失败 {asin}: {e}")
            score_dict = {"composite_score": 50, "grade": "C"}

        # 风险
        try:
            risk = risk_service.assess(ProductData(
                asin=asin, title=info.get("title", ""),
                category=info.get("category", "unknown"),
                target_market=target_market, supplier_count=3, supplier_rating=4.0,
            ))
            risk_dict = _build_risk_dict(risk)
        except Exception as e:
            logger.error(f"风险评估失败 {asin}: {e}")
            risk_dict = {"risk_score": 50, "risk_level": "MEDIUM"}

        # 供应链
        try:
            supply = supply_service.auto_estimate(
                category=info.get("category", "unknown"),
                selling_price=info.get("price", 29.99),
                weight_kg=0.5, dims_inch=(8, 4, 2),
            )
            supply_dict = {
                "profit_margin": supply["breakdown"].profit_margin,
                "net_profit": supply["breakdown"].net_profit,
                "best_purchase_price_rmb": supply.get("best_purchase_price_rmb", 0),
                "recommendation": supply.get("recommendation", ""),
            }
        except Exception as e:
            logger.error(f"供应链分析失败 {asin}: {e}")
            supply_dict = {"profit_margin": 0.15, "net_profit": 0}

        # 趋势
        keyword = " ".join(info.get("title", "").split()[:3])
        try:
            trend = trend_service.get_trend_data(keyword=keyword, days=30)
            trend_list = [{"date": t.date, "value": t.value} for t in trend[-7:]]
        except Exception as e:
            logger.debug(f"趋势数据获取失败 {keyword}: {e}")
            trend_list = []

        products.append({
            "asin": asin, "title": info.get("title", ""),
            "brand": info.get("brand", ""), "category": info.get("category", ""),
            "price": info.get("price", 0), "rating": info.get("rating", 0),
            "review_count": info.get("review_count", 0), "bsr_rank": info.get("bsr_rank", 0),
            "score": score_dict, "risk": risk_dict,
            "supply": supply_dict, "trend": trend_list,
        })

    # 对比汇总
    summary = {
        "total": len(products),
        "best_score": None, "best_risk": None, "best_profit": None,
        "price_range": {"min": 0, "max": 0},
        "score_range": {"min": 100, "max": 0},
        "risk_range": {"min": 100, "max": 0},
    }

    if products:
        best_score = max(products, key=lambda p: p["score"].get("composite_score", 0))
        best_risk = min(products, key=lambda p: p["risk"].get("risk_score", 100))
        best_profit = max(products, key=lambda p: p["supply"].get("profit_margin", 0))
        prices = [p["price"] for p in products]
        scores = [p["score"].get("composite_score", 0) for p in products]
        risks = [p["risk"].get("risk_score", 0) for p in products]

        summary["best_score"] = {"asin": best_score["asin"], "value": best_score["score"].get("composite_score", 0)}
        summary["best_risk"] = {"asin": best_risk["asin"], "value": best_risk["risk"].get("risk_score", 0)}
        summary["best_profit"] = {"asin": best_profit["asin"], "value": best_profit["supply"].get("profit_margin", 0)}
        summary["price_range"] = {"min": min(prices), "max": max(prices)}
        summary["score_range"] = {"min": min(scores), "max": max(scores)}
        summary["risk_range"] = {"min": min(risks), "max": max(risks)}

    return APIResponse(
        data={"products": products, "summary": summary},
        source="real" if any_real else "mock",
        data_timestamp=now_iso(),
    )


@router.get("/compare/ai")
async def compare_products_ai(
    asins: str = Query(..., description="逗号分隔的 ASIN 列表"),
):
    """AI 产品对比分析 — 使用 DeepSeek 进行深度对比"""
    asin_list = [a.strip() for a in asins.split(",") if a.strip()]
    if not asin_list or len(asin_list) < 2:
        return APIResponse(data=None, message="至少需要 2 个产品进行对比")

    # 获取产品基本信息
    products = []
    for asin in asin_list:
        info, _ = await _get_product_info(asin)
        if info:
            products.append(info)

    try:
        from app.services.ai_enrichment import ai_enrichment
        ai_result = await ai_enrichment.compare_products(asin_list, products)
        if ai_result:
            return APIResponse(
                data={
                    "asins": asin_list,
                    "products": products,
                    "ai_analysis": ai_result,
                },
                source="ai",
                data_timestamp=now_iso(),
            )
    except Exception as e:
        logger.warning(f"AI 产品对比失败: {e}")

    return APIResponse(
        data={"asins": asin_list, "products": products},
        message="AI 对比暂时不可用，请查看基础数据对比",
        source="mock",
        data_timestamp=now_iso(),
    )


@router.get("/detail/{asin}")
async def product_detail(
    asin: str,
    target_market: str = Query("US"),
    db: AsyncSession = Depends(get_db),
):
    """产品完整分析报告"""
    info, from_db = await _get_product_info(asin, db)
    if not info:
        return APIResponse(data=None, message="产品未找到")

    # 评分
    score = scoring_service.calculate(ProductInput(
        asin=asin, title=info.get("title", ""),
        category=info.get("category", "unknown"),
        price=info.get("price", 29.99), bsr_rank=info.get("bsr_rank", 5000),
        review_count=info.get("review_count", 100), rating=info.get("rating", 4.0),
    ))

    # 风险
    risk = risk_service.assess(ProductData(
        asin=asin, title=info.get("title", ""),
        category=info.get("category", "unknown"),
        target_market=target_market, supplier_count=3, supplier_rating=4.0,
    ))

    # 供应链
    supply = supply_service.auto_estimate(
        category=info.get("category", "unknown"),
        selling_price=info.get("price", 29.99),
        weight_kg=0.5, dims_inch=(8, 4, 2),
    )

    # 供应商
    keyword = " ".join(info.get("title", "").split()[:3])
    try:
        suppliers_1688 = supply_service.search_1688(keyword)
    except Exception as e:
        logger.warning(f"1688 搜索失败 {keyword}: {e}")
        suppliers_1688 = {"total_results": 0, "results": []}

    # 趋势
    try:
        trend = trend_service.get_trend_data(keyword=keyword, days=60)
        trend_list = [{"date": t.date, "value": t.value} for t in trend]
    except Exception as e:
        logger.debug(f"趋势数据获取失败 {keyword}: {e}")
        trend_list = []

    return APIResponse(data={
        "product": info,
        "score": _build_score_dict(score),
        "risk": {
            **_build_risk_dict(risk),
            "missing_certs": [{"name": c["name"], "authority": c.get("authority", ""), "days": c.get("days", 0), "cost_usd": c.get("cost_usd", 0)} for c in risk.missing_certs],
            "tariff_info": risk.tariff_info if isinstance(risk.tariff_info, dict) else {},
        },
        "supply": {
            "breakdown": {
                "selling_price": supply["breakdown"].selling_price,
                "purchase_cost": supply["breakdown"].purchase_cost,
                "international_shipping": supply["breakdown"].international_shipping,
                "tariff": supply["breakdown"].tariff,
                "fba_fulfillment": supply["breakdown"].fba_fulfillment,
                "fba_storage": supply["breakdown"].fba_storage,
                "referral_fee": supply["breakdown"].referral_fee,
                "advertising": supply["breakdown"].advertising,
                "net_profit": supply["breakdown"].net_profit,
                "profit_margin": supply["breakdown"].profit_margin,
                "size_tier": supply["breakdown"].size_tier,
                "hs_code": supply["breakdown"].hs_code,
            },
            "recommendation": supply.get("recommendation", ""),
        },
        "suppliers_1688": suppliers_1688,
        "trend": trend_list,
        "recommendation": _generate_recommendation(
            score.composite_score, risk.risk_score,
            supply["breakdown"].profit_margin,
        ),
    }, source="real" if from_db else "mock", data_timestamp=now_iso())


def _generate_recommendation(composite_score: float, risk_score: float, profit_margin: float) -> str:
    parts = []
    if composite_score >= 70:
        parts.append("综合评分优秀，市场机会显著")
    elif composite_score >= 50:
        parts.append("综合评分良好，有一定市场空间")
    else:
        parts.append("综合评分偏低，建议谨慎评估")

    if risk_score < 30:
        parts.append("风险较低，可放心推进")
    elif risk_score < 50:
        parts.append("存在一定风险，建议关注合规和专利")
    else:
        parts.append("风险较高，需重点评估专利和合规问题")

    if profit_margin > 0.25:
        parts.append(f"利润率 {profit_margin*100:.0f}% 优秀，利润空间充足")
    elif profit_margin > 0.1:
        parts.append(f"利润率 {profit_margin*100:.0f}% 良好，可持续经营")
    else:
        parts.append(f"利润率 {profit_margin*100:.0f}% 偏低，需优化成本结构")

    return "。".join(parts) + "。"