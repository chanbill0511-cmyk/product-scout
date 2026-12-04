"""统一评分输入构建器 — 所有入口调用此函数构造 ProductInput

原则：
- 缺失字段不赋默认值，保持 None
- data_source 必须显式传入（real / ai / mock / real_partial）
- 所有评分入口（products.py / comparison.py / export.py / tasks）统一调用
"""
from typing import Optional
from app.services.scoring_service import ProductInput


def build_score_input(
    product_data: dict,
    source: str = "mock",
) -> ProductInput:
    """统一构建评分输入 — 缺失字段不赋默认值

    Args:
        product_data: 产品数据字典，字段缺失时使用 None
        source: 数据来源 (real / ai / mock / real_partial)

    Returns:
        ProductInput with all fields Optional, no hardcoded defaults
    """
    # 判断 real_partial：SP-API 返回了但关键字段缺失
    if source == "real":
        has_price = product_data.get("price") is not None and product_data.get("price", 0) > 0
        has_rating = product_data.get("rating") is not None
        has_review = product_data.get("review_count") is not None and product_data.get("review_count", 0) > 0
        has_bsr = product_data.get("bsr_rank") is not None and product_data.get("bsr_rank", 0) > 0
        if not (has_price and has_rating and has_review and has_bsr):
            source = "real_partial"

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
        top3_review_share=product_data.get("top3_review_share"),
        brand_count=product_data.get("brand_count"),
        seller_count=product_data.get("seller_count"),
        price_std=product_data.get("price_std"),
        avg_price=product_data.get("avg_price"),
        # v3 竞品指标
        brand_hhi=product_data.get("brand_hhi"),
        low_review_ratio=product_data.get("low_review_ratio"),
        amazon_brand_share=product_data.get("amazon_brand_share"),
        price_dispersion=product_data.get("price_dispersion"),
        rating_gap=product_data.get("rating_gap"),
        cost_per_unit=product_data.get("cost_per_unit"),
        # v4.1: 真实净利润
        net_profit=product_data.get("net_profit"),
        profit_margin=product_data.get("profit_margin"),
        break_even_acos=product_data.get("break_even_acos"),
        total_fees=product_data.get("total_fees"),
        google_trends_slope=product_data.get("google_trends_slope"),
        social_mentions=product_data.get("social_mentions"),
        social_growth_rate=product_data.get("social_growth_rate"),
        is_seasonal=product_data.get("is_seasonal"),
        patent_count=product_data.get("patent_count"),
        mandatory_cert_count=product_data.get("mandatory_cert_count"),
        first_batch_cost=product_data.get("first_batch_cost"),
        data_source=source,
        # v5.6: Showstopper 阻断项
        required_safety_certs=product_data.get("required_safety_certs"),
        safety_certs_missing=product_data.get("safety_certs_missing"),
        ip_clearance=product_data.get("ip_clearance"),
        ip_risk_details=product_data.get("ip_risk_details"),
        wtp_ceiling=product_data.get("wtp_ceiling"),
        wtp_ceiling_source=product_data.get("wtp_ceiling_source"),
    )


def _calc_competition_intensity(report) -> float:
    """v5.1: 从竞争报告中计算竞争强度 0-100（越高越激烈）

    综合四个维度：
    - 市场支配度 (market_dominance): FRAGMENTED→20, MODERATE→50, CONCENTRATED→80, DOMINATED→100
    - 进入壁垒 (entry_barrier): LOW→20, MEDIUM→50, HIGH→80
    - Amazon 自营占比: 直接映射 (0.3 → 30)
    - 头部评论集中度: 直接映射 (0.5 → 50)
    """
    dominance_map = {"FRAGMENTED": 20, "MODERATE": 50, "CONCENTRATED": 80, "DOMINATED": 100}
    barrier_map = {"LOW": 20, "MEDIUM": 50, "HIGH": 80}

    dominance_score = dominance_map.get(getattr(report, "market_dominance", ""), 50)
    barrier_score = barrier_map.get(getattr(report, "entry_barrier", ""), 50)
    amazon_share = (getattr(report, "amazon_brand_share", 0) or 0) * 100
    top3_share = (getattr(report, "top3_review_share", 0) or 0) * 100

    intensity = dominance_score * 0.3 + barrier_score * 0.3 + amazon_share * 0.2 + top3_share * 0.2
    return round(max(0, min(100, intensity)))


def competition_report_to_score_fields(report) -> dict:
    """将 CompetitionReport 转为评分引擎可用的竞品字段 (v3)

    从真实竞品分析结果中提取：
    - competitor_count / top3_review_share / brand_count / seller_count
    - v3 指标: brand_hhi / low_review_ratio / amazon_brand_share / price_dispersion / rating_gap / avg_price
    """
    if report.total_competitors == 0:
        return {}

    # 品牌数估算：假设均匀分布，从 HHI 反推
    if report.brand_hhi > 0:
        brand_count = max(1, int(10000 / report.brand_hhi))
    else:
        brand_count = max(1, int(report.brand_concentration * report.total_competitors))

    return {
        "competitor_count": report.total_competitors,
        "top3_review_share": report.top3_review_share,
        "brand_count": brand_count,
        "seller_count": report.total_competitors,
        "price_std": round(report.price_dispersion * report.avg_price, 2) if report.avg_price > 0 else None,
        "avg_price": report.avg_price if report.avg_price > 0 else None,
        # v3 真实指标
        "brand_hhi": report.brand_hhi,
        "low_review_ratio": report.low_review_ratio,
        "amazon_brand_share": report.amazon_brand_share,
        "price_dispersion": report.price_dispersion,
        "rating_gap": report.rating_gap,
        # v5.1: 竞争强度 — 市场支配度 + 进入壁垒 + 自营占比 + 头部集中度
        "competition_intensity": _calc_competition_intensity(report),
    }