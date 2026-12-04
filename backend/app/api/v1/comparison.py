"""产品对比 + 详情 API — 优先 DB 查询，AI 增强降级，统一 mock 数据兜底"""
import logging
from fastapi import APIRouter, Query, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.mock_data import get_mock_product, get_mock_product_fuzzy
from app.schemas.common import APIResponse, now_iso
from app.services.scoring_service import ScoringEngine
from app.services.risk_service import RiskEngine, ProductData
from app.services.supply_chain_v2 import SupplyChainServiceV2
from app.services.trend_service import TrendService
from app.services.product_evaluation_builder import build_product_evaluation_context
from app.services.opportunity_input_builder import score_canonical_opportunity
from app.services.opportunity_evidence_context import (
    missing_evidence,
    present_evidence,
    profit_evidence,
    sp_api_evidence_status,
    value_evidence,
)
from app.models.product import Product
from app.services.candidate_project_service import candidate_project_store
from app.services.candidate_comparison_service import build_candidate_comparison

logger = logging.getLogger("productscout.comparison")
router = APIRouter()


@router.get("/candidates")
async def compare_saved_candidates(project_ids: str = Query(min_length=1, max_length=2000)):
    """Read saved plans only; viewing comparison cannot generate evidence or tasks."""
    requested = [item.strip() for item in project_ids.split(",")]
    identities = list(dict.fromkeys(requested))
    if any(not item for item in identities) or not 2 <= len(identities) <= 5:
        raise HTTPException(status_code=422, detail="请选择2至5个不同候选，项目标识不可为空")
    # One storage read keeps the selected plans within one SQLite read view.
    projects = {item["project_id"]: item for item in candidate_project_store.list_projects()}
    missing = [identity for identity in identities if identity not in projects]
    if missing:
        raise HTTPException(status_code=404, detail={"message": "部分候选不存在，请刷新选择", "project_ids": missing})
    return APIResponse(data=build_candidate_comparison([projects[identity] for identity in identities]), source="real")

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
        "execution_score": score.execution_detail_score,
        "grade": score.grade,
        "recommendation": score.recommendation,
        "confidence": score.overall_confidence,
        "risk_gate": score.risk_gate,
        "opportunity_score": score.opportunity_score,
        "missing_fields": score.missing_fields,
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

        # v4.6: 统一 context — 展示和评分使用同一成本利润（不再分两套引擎）
        is_real = from_db or info.get("_source") == "real"
        source = "real" if is_real else "mock"
        ctx = build_product_evaluation_context(info, source=source)

        # 评分（直接从 context 取 score_input）
        try:
            score = scoring_service.calculate(ctx.score_input)
            score_dict = _build_score_dict(score)
        except Exception as e:
            logger.error(f"评分计算失败 {asin}: {e}")
            score_dict = {"composite_score": 50, "grade": "C"}

        # v4.9: 展示利润 = 评分利润（来自同一 context），显式提供 profit_margin_pct
        supply_dict = {
            "profit_margin": ctx.profit["profit_margin"],
            "profit_margin_pct": ctx.profit["profit_margin"],  # v4.9: 已是百分比，前端直接使用
            "net_profit": ctx.profit["net_profit"],
            "best_purchase_price_rmb": ctx.supply_meta.get("best_purchase_price_rmb", 0),
            "recommendation": ctx.supply_meta.get("supply_recommendation", ""),
        }
        # 如果有完整 cost 数据，补充更多字段
        if ctx.has_complete_cost():
            supply_dict["break_even_acos"] = ctx.profit["break_even_acos"]
            supply_dict["total_fees"] = ctx.profit["total_fees"]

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

        # final_opportunity
        sp_status = sp_api_evidence_status()
        data_freshness = "db_snapshot" if is_real else "mock_fallback"
        data_confidence = 0.7 if is_real else 0.25
        market_score = score_dict.get("market_score")
        competition_score = score_dict.get("competition_score")
        competition_intensity = 100 - competition_score if competition_score is not None else None
        risk_level = risk_dict.get("risk_level") if risk_dict else None
        final_opportunity = score_canonical_opportunity(
            demand_strength=market_score,
            competition_intensity=competition_intensity,
            profit_margin_pct=supply_dict.get("profit_margin_pct"),
            risk_level=risk_level,
            supply_chain_status="unknown",
            source_context={
                "demand_strength": value_evidence(
                    source="scoring_service.market_score",
                    value=market_score,
                    confidence=data_confidence,
                    freshness=data_freshness,
                    missing_reason=sp_status["missing_reason"] or "需求强度缺失",
                ),
                "competition_intensity": value_evidence(
                    source="scoring_service.competition_score",
                    value=competition_intensity,
                    confidence=data_confidence,
                    freshness=data_freshness,
                    missing_reason=sp_status["missing_reason"] or "竞争强度缺失",
                ),
                "profit_margin_pct": profit_evidence(
                    ctx.cost_source,
                    ctx.cost_confidence,
                    supply_dict.get("profit_margin_pct") is not None,
                ),
                "risk_level": (
                    present_evidence("risk_service", data_confidence, data_freshness)
                    if risk_level is not None
                    else missing_evidence("risk_service", "风险扫描缺失")
                ),
                "supplier_availability": missing_evidence(
                    "not_loaded_in_comparison",
                    "该对比入口未执行供应链搜索",
                ),
            },
        )

        # 趋势
        keyword = " ".join(info.get("title", "").split()[:3])
        try:
            trend_points, trend_is_real = trend_service.get_trend_data(keyword=keyword, days=30)
            trend_list = [{"date": t.date, "value": t.value} for t in trend_points[-7:]]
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
            "final_opportunity": final_opportunity,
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

    # v4.6: 统一 context — 展示和评分使用同一成本利润
    is_real = info.get("_source") == "real"
    source = "real" if is_real else "mock"
    ctx = build_product_evaluation_context(info, source=source)

    # 评分（直接从 context 取 score_input）
    score = scoring_service.calculate(ctx.score_input)

    # 风险
    risk = risk_service.assess(ProductData(
        asin=asin, title=info.get("title", ""),
        category=info.get("category", "unknown"),
        target_market=target_market, supplier_count=3, supplier_rating=4.0,
    ))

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
        "supply": _build_supply_display(ctx),
        "suppliers_1688": suppliers_1688,
        "trend": trend_list,
        "recommendation": _generate_recommendation(
            score.composite_score, risk.risk_score,
            ctx.profit["profit_margin"],
        ),
    }, source="real" if from_db else "mock", data_timestamp=now_iso())


def _build_supply_display(ctx) -> dict:
    """v4.6: 从统一 context 构建展示用 supply 数据（与评分同源）"""
    if ctx.raw_breakdown is not None:
        # SupplyChain 路径：有完整 breakdown 供展示
        bd = ctx.raw_breakdown
        return {
            "breakdown": {
                "selling_price": bd.selling_price,
                "purchase_cost": bd.purchase_cost,
                "international_shipping": bd.international_shipping,
                "tariff": bd.tariff,
                "fba_fulfillment": bd.fba_fulfillment,
                "fba_storage": bd.fba_storage,
                "referral_fee": bd.referral_fee,
                "advertising": bd.advertising,
                "net_profit": ctx.profit["net_profit"],  # 归一化后的值
                "profit_margin": ctx.profit["profit_margin"],  # 百分比
                "size_tier": bd.size_tier,
                "hs_code": bd.hs_code,
            },
            "recommendation": ctx.supply_meta.get("supply_recommendation", ""),
            "cost_source": ctx.cost_source,
            "cost_confidence": ctx.cost_confidence,
            "warnings": ctx.warnings,
        }
    elif ctx.has_complete_cost():
        # CostEngine 路径：使用 profit 字段
        return {
            "breakdown": {
                "net_profit": ctx.profit["net_profit"],
                "profit_margin": ctx.profit["profit_margin"],
                "break_even_acos": ctx.profit["break_even_acos"],
                "total_fees": ctx.profit["total_fees"],
                "referral_fee": ctx.profit["referral_fee"],
                "fba_fee": ctx.profit["fba_fee"],
                "ad_spend": ctx.profit["ad_spend"],
                "shipping_cost": ctx.profit["shipping_cost"],
                "return_loss": ctx.profit["return_loss"],
            },
            "recommendation": "",
            "cost_source": ctx.cost_source,
            "cost_confidence": ctx.cost_confidence,
            "warnings": ctx.warnings,
        }
    else:
        return {
            "breakdown": {
                "net_profit": ctx.profit["net_profit"],
                "profit_margin": ctx.profit["profit_margin"],
            },
            "recommendation": "",
            "cost_source": ctx.cost_source,
            "cost_confidence": ctx.cost_confidence,
            "warnings": ctx.warnings,
        }


def _generate_recommendation(composite_score: float, risk_score: float, profit_margin: float) -> str:
    """v4.6: profit_margin 已是百分比数值 (25.0 = 25%)"""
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

    if profit_margin is not None and profit_margin >= 25:
        parts.append(f"利润率 {profit_margin:.1f}% 优秀，利润空间充足")
    elif profit_margin is not None and profit_margin >= 10:
        parts.append(f"利润率 {profit_margin:.1f}% 良好，可持续经营")
    elif profit_margin is not None:
        parts.append(f"利润率 {profit_margin:.1f}% 偏低，需优化成本结构")
    else:
        parts.append("利润率未知，建议补全成本数据")

    return "。".join(parts) + "。"
