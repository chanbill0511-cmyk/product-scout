"""Celery 异步任务 — 产品评分 & 风险扫描

v4.5: 统一入口 — 所有评分路径必须经过 enrich_product_for_scoring
"""
from app.core.celery_app import celery_app
from app.services.scoring_service import ScoringEngine, ProductInput
from app.services.risk_service import RiskEngine, ProductData
from app.services.product_evaluation_builder import enrich_product_for_scoring


@celery_app.task(bind=True, name="calculate_product_score")
def calculate_product_score(self, product_data: dict) -> dict:
    """异步计算产品评分 — 统一入口"""
    scoring = ScoringEngine()
    score_input = enrich_product_for_scoring(
        product_data,
        source=product_data.get("data_source", "mock"),
    )
    score = scoring.calculate(score_input)
    return {
        "risk_gate": score.risk_gate,
        "opportunity_score": score.opportunity_score,
        "execution_score": score.execution_score,
        "composite_score": score.composite_score,
        "overall_confidence": score.overall_confidence,
        "market_score": score.market_score,
        "competition_score": score.competition_score,
        "profit_score": score.profit_score,
        "trend_score": score.trend_score,
        "execution_detail_score": score.execution_detail_score,
        "grade": score.grade,
        "recommendation": score.recommendation,
        "missing_fields": score.missing_fields,
    }


@celery_app.task(bind=True, name="batch_score_products")
def batch_score_products(self, products: list[dict]) -> list[dict]:
    """批量异步评分 — 统一入口"""
    scoring = ScoringEngine()
    results = []
    for product in products:
        score_input = enrich_product_for_scoring(
            product,
            source=product.get("data_source", "mock"),
        )
        score = scoring.calculate(score_input)
        results.append({
            "asin": product.get("asin"),
            "risk_gate": score.risk_gate,
            "opportunity_score": score.opportunity_score,
            "execution_score": score.execution_score,
            "composite_score": score.composite_score,
            "overall_confidence": score.overall_confidence,
            "grade": score.grade,
            "recommendation": score.recommendation,
            "missing_fields": score.missing_fields,
        })
    return results


@celery_app.task(bind=True, name="scan_risk")
def scan_risk(self, product_data: dict) -> dict:
    """异步风险扫描"""
    risk_engine = RiskEngine()
    product = ProductData(
        asin=product_data.get("asin", ""),
        title=product_data.get("title", ""),
        description=product_data.get("description", ""),
        category=product_data.get("category", "general"),
        target_market=product_data.get("target_market", "US"),
        features=product_data.get("features", []),
        price=product_data.get("price", 0),
        supplier_count=product_data.get("supplier_count"),
        supplier_rating=product_data.get("supplier_rating", 0),
    )
    report = risk_engine.assess(product)
    return {
        "risk_score": report.risk_score,
        "risk_level": report.risk_level,
        "is_blocked": report.is_blocked,
        "summary": report.summary,
        "patent_risk": report.patent_risk,
        "trademark_risk": report.trademark_risk,
        "compliance_risk": report.compliance_risk,
        "platform_risk": report.platform_risk,
        "supply_chain_risk": report.supply_chain_risk,
        "warning_flags": report.warning_flags,
        "patent_count": report.patent_count,
    }