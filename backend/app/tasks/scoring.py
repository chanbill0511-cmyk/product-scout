"""Celery 异步任务 — 产品评分 & 风险扫描"""
from app.core.celery_app import celery_app
from app.services.scoring_service import ScoringEngine, ProductInput
from app.services.risk_service import RiskEngine, ProductData


def build_score_input(product_data: dict, source: str = "mock") -> ProductInput:
    """统一构建评分输入 — 缺失字段不赋默认值"""
    return ProductInput(
        asin=product_data.get("asin", ""),
        title=product_data.get("title", ""),
        category=product_data.get("category", "unknown"),
        price=product_data.get("price"),
        bsr_rank=product_data.get("bsr_rank"),
        bsr_30d_ago=product_data.get("bsr_30d_ago"),
        review_count=product_data.get("review_count"),
        new_reviews_30d=product_data.get("new_reviews_30d"),
        rating=product_data.get("rating"),
        search_volume=product_data.get("search_volume"),
        competitor_count=product_data.get("competitor_count"),
        top10_review_share=product_data.get("top10_review_share"),
        brand_count=product_data.get("brand_count"),
        seller_count=product_data.get("seller_count"),
        price_std=product_data.get("price_std"),
        avg_price=product_data.get("avg_price"),
        cost_per_unit=product_data.get("cost_per_unit"),
        google_trends_slope=product_data.get("google_trends_slope"),
        social_mentions=product_data.get("social_mentions"),
        social_growth_rate=product_data.get("social_growth_rate"),
        is_seasonal=product_data.get("is_seasonal"),
        patent_count=product_data.get("patent_count"),
        mandatory_cert_count=product_data.get("mandatory_cert_count"),
        first_batch_cost=product_data.get("first_batch_cost"),
        data_source=source,
    )


@celery_app.task(bind=True, name="calculate_product_score")
def calculate_product_score(self, product_data: dict) -> dict:
    """异步计算产品评分"""
    scoring = ScoringEngine()
    score = scoring.calculate(build_score_input(product_data, source=product_data.get("data_source", "mock")))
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
    """批量异步评分"""
    scoring = ScoringEngine()
    results = []
    for product in products:
        score = scoring.calculate(build_score_input(product, source=product.get("data_source", "mock")))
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