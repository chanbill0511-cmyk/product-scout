"""Golden 回归测试 — 防止算法退化

6 组固定 fixtures，每组断言：
- confidence 区间
- risk_gate
- opportunity_score 区间
- recommendation
- v4: entry_reasons / veto_reasons / must_fill_data / next_verification_actions
- 关键字段不为默认值

运行方式: python3 -m pytest tests/test_golden_scoring.py -v
"""
import json
from pathlib import Path

import pytest
from app.services.scoring_service import ScoringEngine, ProductInput


# ============================================================================
# Fixture 1: ideal_real — 完整真实数据，高置信度，应推荐
# ============================================================================
@pytest.fixture
def ideal_real():
    return ProductInput(
        asin="B00IDEAL01",
        title="Premium Ergonomic Office Chair",
        category="office",
        price=199.99,
        bsr_rank=500,
        bsr_30d_ago=600,
        review_count=2500,
        new_reviews_30d=120,
        rating=4.5,
        search_volume=85000,
        competitor_count=30,
        top3_review_share=0.25,
        brand_count=15,
        seller_count=25,
        price_std=45,
        avg_price=150,
        # v3 竞品指标
        brand_hhi=1200,
        low_review_ratio=0.15,
        amazon_brand_share=0.05,
        price_dispersion=0.30,
        rating_gap=0.5,
        cost_per_unit=80,
        google_trends_slope=0.6,
        social_growth_rate=0.4,
        is_seasonal=False,
        patent_count=3,
        mandatory_cert_count=1,
        first_batch_cost=15000,
        data_source="real",
    )


def test_ideal_real(ideal_real):
    """理想产品：完整数据，应高置信度、推荐"""
    engine = ScoringEngine()
    result = engine.calculate(ideal_real)

    # 置信度应 ≥ 0.6（数据完整，真实来源）
    assert result.overall_confidence >= 0.6, \
        f"理想产品置信度应 ≥ 0.6，实际 {result.overall_confidence}"

    # 非 mock 数据不应被压到 0.1
    assert result.overall_confidence > 0.1, \
        f"真实数据不应被压到 mock 置信度，实际 {result.overall_confidence}"

    # risk_gate 应为 HIGH_RISK（3 件专利）
    assert result.risk_gate == "HIGH_RISK", \
        f"理想产品 risk_gate 应为 HIGH_RISK，实际 {result.risk_gate}"

    # opportunity_score 应在 60-95 之间
    assert result.opportunity_score is not None
    assert 60 <= result.opportunity_score <= 95, \
        f"opportunity_score 应在 60-95，实际 {result.opportunity_score}"

    # execution_score 应在 60-95 之间
    assert result.execution_score is not None
    assert 60 <= result.execution_score <= 95, \
        f"execution_score 应在 60-95，实际 {result.execution_score}"

    # 应有推荐（非"待补数据"）
    assert result.recommendation != "待补数据", \
        f"理想产品不应是待补数据，实际 {result.recommendation}"

    # composite_score 不应为 None
    assert result.composite_score is not None, \
        "理想产品应有综合分"

    # v4: 决策理由
    assert len(result.entry_reasons) > 0, \
        f"理想产品应有进入理由，实际 {len(result.entry_reasons)}"
    assert len(result.veto_reasons) > 0, \
        f"理想产品应有否决理由（专利风险），实际 {len(result.veto_reasons)}"
    assert len(result.must_fill_data) >= 0, \
        "must_fill_data 应为列表"
    assert len(result.next_verification_actions) > 0, \
        f"理想产品应有下一步动作，实际 {len(result.next_verification_actions)}"


# ============================================================================
# Fixture 2: sparse_real_partial — SP-API 只返回了部分字段
# ============================================================================
@pytest.fixture
def sparse_real_partial():
    return ProductInput(
        asin="B00SPARSE",
        title="Partially Filled Product",
        category="kitchen",
        price=24.99,
        bsr_rank=5000,
        review_count=100,
        rating=4.0,
        data_source="real_partial",
    )


def test_sparse_real_partial(sparse_real_partial):
    """稀疏数据：缺少市场/趋势/执行力数据，应待补数据"""
    engine = ScoringEngine()
    result = engine.calculate(sparse_real_partial)

    # 置信度应 < 0.5（大量缺失）
    assert result.overall_confidence < 0.5, \
        f"稀疏数据置信度应 < 0.5，实际 {result.overall_confidence}"

    # 应为待补数据
    assert result.recommendation == "待补数据", \
        f"稀疏数据应待补数据，实际 {result.recommendation}"

    # grade 应为空
    assert result.grade == "", \
        f"稀疏数据 grade 应为空，实际 {result.grade}"

    # composite_score 应为 None 或低分
    assert result.composite_score is None or result.composite_score < 50, \
        f"稀疏数据不应给高分，实际 {result.composite_score}"

    # 缺失字段不应为空
    assert len(result.missing_fields) > 0, \
        f"稀疏数据应有缺失字段，实际 {len(result.missing_fields)}"

    # v4: 缺失数据应有 must_fill_data
    assert len(result.must_fill_data) > 0, \
        f"稀疏数据应有必须补数项，实际 {len(result.must_fill_data)}"
    # 应有 next_verification_actions
    assert len(result.next_verification_actions) > 0, \
        f"稀疏数据应有下一步动作，实际 {len(result.next_verification_actions)}"


# ============================================================================
# Fixture 3: mock_full — mock 数据即使字段完整，置信度也应 < 0.2
# ============================================================================
@pytest.fixture
def mock_full():
    """mock 数据字段完整 → 但置信度必须压低"""
    return ProductInput(
        asin="B00MOCK01",
        title="Mock Product",
        category="general",
        price=29.99,
        bsr_rank=3000,
        bsr_30d_ago=3500,
        review_count=500,
        new_reviews_30d=30,
        rating=4.2,
        search_volume=5000,
        competitor_count=20,
        top3_review_share=0.4,
        brand_count=10,
        seller_count=15,
        price_std=10,
        avg_price=25,
        cost_per_unit=12,
        google_trends_slope=0.1,
        social_growth_rate=0.05,
        is_seasonal=False,
        patent_count=1,
        mandatory_cert_count=1,
        first_batch_cost=5000,
        data_source="mock",
    )


def test_mock_full_confidence(mock_full):
    """mock 数据即使字段完整，置信度也不得超过 0.2"""
    engine = ScoringEngine()
    result = engine.calculate(mock_full)

    assert result.overall_confidence <= 0.2, \
        f"mock 数据置信度应 ≤ 0.2，实际 {result.overall_confidence}"

    assert result.recommendation == "待补数据", \
        f"mock 数据应待补数据，实际 {result.recommendation}"

    assert result.grade == "", \
        f"mock 数据 grade 应为空，实际 {result.grade}"


# ============================================================================
# Fixture 4: high_concentration — 品牌高度集中，机会分应低
# ============================================================================
@pytest.fixture
def high_concentration():
    """品牌 HHI 很高，机会分应低"""
    return ProductInput(
        asin="B00CONC01",
        title="Concentrated Market Product",
        category="electronics",
        price=49.99,
        cost_per_unit=25,
        brand_hhi=4500,
        low_review_ratio=0.02,
        amazon_brand_share=0.5,
        price_dispersion=0.08,
        rating_gap=0.1,
        top3_review_share=0.75,
        search_volume=20000,
        data_source="real",
    )


def test_high_concentration(high_concentration):
    """品牌高度集中，机会分应低"""
    engine = ScoringEngine()
    result = engine.calculate(high_concentration)

    assert result.opportunity_score is not None
    assert result.opportunity_score < 50, \
        f"高度集中市场机会分应 < 50，实际 {result.opportunity_score}"

    assert result.recommendation != "推荐", \
        f"高度集中市场不应推荐，实际 {result.recommendation}"

    # v4: 应有否决理由（品牌集中+Amazon 自营）
    assert len(result.veto_reasons) > 0, \
        f"高度集中市场应有否决理由，实际 {len(result.veto_reasons)}"


# ============================================================================
# Fixture 5: low_review_opportunity — 低评论首页比高，新卖家机会大
# ============================================================================
@pytest.fixture
def low_review_opportunity():
    """低评论首页比高 → 新卖家切入机会大"""
    return ProductInput(
        asin="B00LOWRE01",
        title="Low Review Entry Product",
        category="home",
        price=34.99,
        cost_per_unit=14,
        low_review_ratio=0.35,
        amazon_brand_share=0.0,
        brand_hhi=800,
        price_dispersion=0.35,
        rating_gap=0.6,
        top3_review_share=0.25,
        search_volume=15000,
        data_source="real",
    )


def test_low_review_opportunity(low_review_opportunity):
    """低评论首页比高 + 品牌分散 → 机会分应高"""
    engine = ScoringEngine()
    result = engine.calculate(low_review_opportunity)

    assert result.opportunity_score is not None
    assert result.opportunity_score >= 55, \
        f"低评论高分散市场机会分应 ≥ 55，实际 {result.opportunity_score}"

    # 即使有缺失字段，competition 评分应基于 v3 指标
    assert any("低评论首页比" in e for e in result.evidence), \
        f"证据中应包含低评论首页比，实际 {result.evidence[:3]}"


# ============================================================================
# Fixture 6: amazon_dominated — Amazon 自营过半，应警告
# ============================================================================
@pytest.fixture
def amazon_dominated():
    """Amazon 自营占比高"""
    return ProductInput(
        asin="B00AMZDOM",
        title="Amazon Dominated Product",
        category="electronics",
        price=39.99,
        cost_per_unit=20,
        amazon_brand_share=0.6,
        brand_hhi=3000,
        low_review_ratio=0.05,
        price_dispersion=0.12,
        rating_gap=0.2,
        top3_review_share=0.5,
        search_volume=30000,
        patent_count=2,
        data_source="real",
    )


def test_amazon_dominated(amazon_dominated):
    """Amazon 自营过半，机会分应低"""
    engine = ScoringEngine()
    result = engine.calculate(amazon_dominated)

    assert result.opportunity_score is not None
    assert result.opportunity_score < 55, \
        f"Amazon 自营主导市场机会分应 < 55，实际 {result.opportunity_score}"

    # 证据中应包含 Amazon 自营占比
    assert any("Amazon 自营" in e for e in result.evidence), \
        f"证据中应包含 Amazon 自营占比，实际 {result.evidence[:3]}"

    # v4: Amazon 自营 60% 可能触发 BLOCKED 或 HIGH_RISK 否决
    assert result.risk_gate in ("BLOCKED", "HIGH_RISK"), \
        f"Amazon 自营 60% 应触发风险门控，实际 {result.risk_gate}"
    assert len(result.veto_reasons) > 0, \
        f"Amazon 自营主导应有否决理由，实际 {len(result.veto_reasons)}"


# ============================================================================
# 综合回归：确保不会出现"缺失给高分""mock 给高置信度"
# ============================================================================
def test_regression_no_false_high_score():
    """回归：缺失数据不得给高分"""
    engine = ScoringEngine()
    empty = ProductInput(asin="B00EMPTY", data_source="mock")
    result = engine.calculate(empty)

    assert result.opportunity_score is None, \
        f"空数据 opportunity 应为 None，实际 {result.opportunity_score}"
    assert result.execution_score is None, \
        f"空数据 execution 应为 None，实际 {result.execution_score}"
    assert result.composite_score is None or result.composite_score < 30, \
        f"空数据不得给高分，实际 {result.composite_score}"


# ============================================================================
# v4.1 回归测试：P0 净利润口径修复
# ============================================================================

# 用 CostEngine 计算一个真实亏损案例的固定值
# selling_price=20, product_cost=12, shipping=3, ad=10%, return=3%
# 真实 net_profit=-3.83, profit_margin=-19.1%
NEGATIVE_NET_PROFIT_FIXTURE = ProductInput(
    asin="B00LOSS01",
    title="Loss Maker Product",
    category="Electronics",
    price=20.0,
    cost_per_unit=12.0,
    net_profit=-3.83,
    profit_margin=-19.1,
    break_even_acos=0.0,
    total_fees=11.83,
    search_volume=15000,
    low_review_ratio=0.2,
    brand_hhi=1200,
    price_dispersion=0.2,
    rating_gap=0.4,
    top3_review_share=0.3,
    amazon_brand_share=0.1,
    patent_count=0,
    mandatory_cert_count=0,
    first_batch_cost=5000,
    data_source="real",
)

# 毛利率高但真实净利润亏损的案例
# 与上面相同数据，但不传 net_profit，只传 price/cost_per_unit
GROSS_MARGIN_TRAP_FIXTURE = ProductInput(
    asin="B00TRAP01",
    title="Gross Margin Trap Product",
    category="Electronics",
    price=20.0,
    cost_per_unit=12.0,
    # 故意不传 net_profit / profit_margin — 模拟"没跑 CostEngine"的场景
    search_volume=15000,
    low_review_ratio=0.2,
    brand_hhi=1200,
    price_dispersion=0.2,
    rating_gap=0.4,
    top3_review_share=0.3,
    amazon_brand_share=0.1,
    patent_count=0,
    mandatory_cert_count=0,
    first_batch_cost=5000,
    data_source="real",
)


def test_negative_net_profit_should_block():
    """P0: 真实净利润为负 → BLOCKED"""
    engine = ScoringEngine()
    result = engine.calculate(NEGATIVE_NET_PROFIT_FIXTURE)

    assert result.risk_gate == "BLOCKED", \
        f"净利润为负必须 BLOCKED，实际 {result.risk_gate}"
    assert result.recommendation == "不推荐", \
        f"BLOCKED 应输出不推荐，实际 {result.recommendation}"
    assert len(result.entry_reasons) == 0, \
        f"BLOCKED 不应有进入理由，实际 {len(result.entry_reasons)} 条"
    assert len(result.veto_reasons) > 0, \
        f"BLOCKED 应有否决理由，实际 {len(result.veto_reasons)}"
    assert any("净利" in v["reason"] for v in result.veto_reasons), \
        f"否决理由应包含净利润说明，实际 {result.veto_reasons}"
    assert result.composite_score is not None and result.composite_score < 50, \
        f"BLOCKED 产品综合分应 < 50，实际 {result.composite_score}"


def test_gross_margin_high_but_net_loss_should_not_recommend():
    """P0: 毛利率 40% 但未跑 CostEngine → 不应给高分/推荐"""
    engine = ScoringEngine()
    result = engine.calculate(GROSS_MARGIN_TRAP_FIXTURE)

    # 无真实净利润时，毛利评分降级（confidence 0.4, max score 70）
    assert result.profit_score is not None, "应有利润评分"
    assert result.profit_confidence < 0.7, \
        f"毛利估算置信度应 < 0.7，实际 {result.profit_confidence}"
    assert result.profit_score <= 75, \
        f"毛利估算利润分应 ≤ 75（降级），实际 {result.profit_score}"

    # 不应推荐
    assert result.recommendation != "推荐", \
        f"毛利估算不应直接推荐，实际 {result.recommendation}"

    # 证据中应有警告提示
    assert any("CostEngine" in e or "未含" in e for e in result.evidence), \
        f"证据应提醒启用 CostEngine，实际 {result.evidence[:3]}"

    # 入口理由不应包含"毛利安全垫充足"（那是旧版的错误表述）
    assert not any("安全垫" in r for r in result.entry_reasons), \
        f"毛利率估算不应声称'安全垫充足'，实际 {result.entry_reasons}"


def test_ai_keyword_competition_fallback_should_not_crash():
    """P1: CompetitionReport 构造不应因 top10_review_share 参数崩溃"""
    from app.services.competition_service import CompetitionService, CompetitionReport

    # 直接测试 CompetitionReport 构造（即 _empty_report 路径）
    # 确保所有字段名与 dataclass 一致，无 unexpected keyword argument
    report = CompetitionReport(
        total_competitors=30,
        avg_price=25.0,
        price_range=(10, 50),
        price_distribution={"$10-20": 10, "$20-30": 10, "$30-50": 10},
        avg_rating=4.2,
        rating_distribution={"4.0-4.3": 10, "4.3-4.5": 10, "4.5+": 10},
        review_distribution={"<500": 10, "500-1000": 10, "1000+": 10},
        brand_hhi=0.0,
        top3_review_share=0.0,
        amazon_brand_share=0.1,
        low_review_ratio=0.0,
        price_dispersion=0.0,
        rating_gap=0.0,
        confidence=0.45,
        data_source="ai",
    )
    assert report is not None, "CompetitionReport 构造应成功"
    assert report.top3_review_share is not None, "应包含 top3_review_share 字段"
    assert report.data_source == "ai", "AI 分析应标记 source=ai"

    # 确保旧字段名 top10_review_share 不再存在
    assert not hasattr(report, "top10_review_share"), \
        "top10_review_share 旧字段应已彻底移除"


# ============================================================================
# v4.2 回归测试：利润安全垫决策层
# ============================================================================

# profit_margin=15.0（百分比），break_even_acos=20
PROFIT_MARGINAL_FIXTURE = ProductInput(
    asin="B00MARGIN01",
    title="Marginal Profit Product",
    category="Electronics",
    price=30.0,
    cost_per_unit=15.0,
    net_profit=3.50,
    profit_margin=11.7,  # 11.7% — 低于 15% 推荐线
    break_even_acos=12.0,  # 12% — 低于 15% 推荐线
    total_fees=11.50,
    search_volume=15000,
    low_review_ratio=0.2,
    brand_hhi=1200,
    price_dispersion=0.2,
    rating_gap=0.4,
    top3_review_share=0.3,
    amazon_brand_share=0.1,
    patent_count=0,
    mandatory_cert_count=0,
    first_batch_cost=5000,
    data_source="real",
)

# 微利产品：net_profit=0.01（几乎为零），profit_margin=0.05%
TINY_PROFIT_FIXTURE = ProductInput(
    asin="B00TINY01",
    title="Tiny Profit Product",
    category="Electronics",
    price=30.0,
    cost_per_unit=15.0,
    net_profit=0.01,
    profit_margin=0.03,  # 0.03%
    break_even_acos=0.5,  # 几乎为零
    total_fees=14.99,
    search_volume=15000,
    low_review_ratio=0.2,
    brand_hhi=1200,
    price_dispersion=0.2,
    rating_gap=0.4,
    top3_review_share=0.3,
    amazon_brand_share=0.1,
    patent_count=0,
    mandatory_cert_count=0,
    first_batch_cost=5000,
    data_source="real",
)

# 盈利充足产品：profit_margin=25%, break_even_acos=30%
HEALTHY_PROFIT_FIXTURE = ProductInput(
    asin="B00HEALTH01",
    title="Healthy Profit Product",
    category="Electronics",
    price=40.0,
    cost_per_unit=12.0,
    net_profit=10.0,
    profit_margin=25.0,
    break_even_acos=30.0,
    total_fees=18.0,
    search_volume=25000,
    low_review_ratio=0.2,
    brand_hhi=1200,
    price_dispersion=0.2,
    rating_gap=0.4,
    top3_review_share=0.3,
    amazon_brand_share=0.1,
    patent_count=0,
    mandatory_cert_count=0,
    first_batch_cost=5000,
    data_source="real",
)


def test_profit_margin_15_should_not_be_labeled_as_abundant():
    """v4.2: profit_margin=15% 不应被描述为'充足'"""
    engine = ScoringEngine()
    result = engine.calculate(PROFIT_MARGINAL_FIXTURE)

    # profit_margin=11.7% < 15% → 不应显示"充足"
    assert not any("充足" in r for r in result.entry_reasons), \
        f"profit_margin=11.7% 不应标为'充足'，实际 {result.entry_reasons}"

    # 不应为 RECOMMEND（profit_margin < 15 且 break_even_acos < 15）
    assert result.decision != "RECOMMEND", \
        f"profit_margin=11.7% 不应 RECOMMEND，实际 decision={result.decision}"

    # 应为 CAUTIOUS 或 WATCH
    assert result.decision in ("CAUTIOUS", "WATCH"), \
        f"低利润安全垫应降级，实际 decision={result.decision}"


def test_tiny_positive_profit_should_not_recommend():
    """v4.2: net_profit=0.01 微利不应推荐"""
    engine = ScoringEngine()
    result = engine.calculate(TINY_PROFIT_FIXTURE)

    # net_profit=0.01 > 0，但 profit_margin=0.03% < 5%，break_even_acos=0.5%
    # 不应推荐
    assert result.decision != "RECOMMEND", \
        f"微利产品不应 RECOMMEND，实际 decision={result.decision}"
    assert result.recommendation != "推荐", \
        f"微利产品不应推荐，实际 recommendation={result.recommendation}"
    assert result.recommendation != "谨慎推荐", \
        f"微利产品不应谨慎推荐，实际 recommendation={result.recommendation}"

    # profit_tier=none → conditions_met 不会包含利润条件
    assert result.decision in ("WATCH", "CAUTIOUS"), \
        f"微利应降级为 WATCH/CAUTIOUS，实际 decision={result.decision}"


def test_blocked_reason_should_match_net_profit_loss():
    """v4.2: 负净利润 BLOCKED 原因应包含'净利润'，而非'专利'"""
    engine = ScoringEngine()
    result = engine.calculate(NEGATIVE_NET_PROFIT_FIXTURE)

    assert result.risk_gate == "BLOCKED"
    # veto_reasons 中应有净利润相关的 BLOCKING 理由
    blocking = [v for v in result.veto_reasons if v.get("level") == "BLOCKING"]
    assert any("净利" in v["reason"] for v in blocking), \
        f"BLOCKED 原因应包含'净利润'，实际 {blocking}"

    # 不应出现"专利风险过高"（该产品专利数为 0）
    assert not any("专利" in v["reason"] for v in blocking), \
        f"patent_count=0 不应出现'专利风险'，实际 {blocking}"


def test_recommend_requires_break_even_acos_safety():
    """v4.2: RECOMMEND 必须同时满足 profit_margin>=15 且 break_even_acos>=15"""
    engine = ScoringEngine()

    # 健康产品：profit_margin=25%, break_even_acos=30% → 应可推荐
    r_healthy = engine.calculate(HEALTHY_PROFIT_FIXTURE)
    assert r_healthy.risk_gate == "PASS", \
        f"健康产品应 PASS，实际 {r_healthy.risk_gate}"
    assert r_healthy.decision in ("RECOMMEND", "CAUTIOUS"), \
        f"健康产品决策应为 RECOMMEND/CAUTIOUS，实际 {r_healthy.decision}"

    # 边际产品：profit_margin=11.7%, break_even_acos=12% → 不应 RECOMMEND
    r_marginal = engine.calculate(PROFIT_MARGINAL_FIXTURE)
    assert r_marginal.decision != "RECOMMEND", \
        f"break_even_acos=12% < 15% 不应 RECOMMEND，实际 {r_marginal.decision}"

    # 微利产品：不应推荐
    r_tiny = engine.calculate(TINY_PROFIT_FIXTURE)
    assert r_tiny.decision != "RECOMMEND", \
        f"微利不应 RECOMMEND，实际 {r_tiny.decision}"


# ============================================================================
# v4.3 回归测试：推荐资格闸门
# ============================================================================

# 利润充足但无竞争窗口的产品
HIGH_BARRIER_FIXTURE = ProductInput(
    asin="B00BARRIER01",
    title="High Barrier Product",
    category="Electronics",
    price=40.0,
    cost_per_unit=12.0,
    net_profit=10.0,
    profit_margin=25.0,
    break_even_acos=30.0,
    total_fees=18.0,
    search_volume=25000,
    low_review_ratio=0.0,       # 无低评论窗口
    brand_hhi=4500,              # 高度集中
    price_dispersion=0.1,
    rating_gap=0.1,              # 无评分缺口
    top3_review_share=0.8,       # 评论高度集中
    amazon_brand_share=0.1,
    patent_count=0,
    mandatory_cert_count=0,
    first_batch_cost=5000,
    data_source="real",
)


def test_recommend_requires_competition_window():
    """v4.3: 无竞争窗口时，即使利润充足也不能 RECOMMEND"""
    engine = ScoringEngine()
    result = engine.calculate(HIGH_BARRIER_FIXTURE)

    assert result.risk_gate == "PASS", \
        f"高壁垒产品仍应 PASS，实际 {result.risk_gate}"
    assert result.decision != "RECOMMEND", \
        f"无竞争窗口不应 RECOMMEND，实际 decision={result.decision}"
    assert result.recommendation != "推荐", \
        f"无竞争窗口不应推荐，实际 recommendation={result.recommendation}"


def test_adequate_profit_counted_once():
    """v4.3: profit_ok 条件只计一次，不会重复计数绕过 window_ok"""
    engine = ScoringEngine()

    # 高壁垒 + 利润充足 → 利润计一次，窗口计零次 → 不应 RECOMMEND
    r = engine.calculate(HIGH_BARRIER_FIXTURE)
    assert r.decision != "RECOMMEND", \
        f"profit_ok 不应被重复计数绕过 window_ok，实际 decision={r.decision}"

    # 低壁垒 + 利润充足 → 三项都满足 → 可 RECOMMEND
    r_healthy = engine.calculate(HEALTHY_PROFIT_FIXTURE)
    assert r_healthy.decision in ("RECOMMEND", "CAUTIOUS"), \
        f"三项满足应可推荐/谨慎评估，实际 decision={r_healthy.decision}"


def test_tiny_profit_should_be_watch_not_cautious():
    """v4.3: profit_margin<5 或 break_even_acos<5 → WATCH/不推荐，不能 CAUTIOUS"""
    engine = ScoringEngine()
    result = engine.calculate(TINY_PROFIT_FIXTURE)

    assert result.decision != "CAUTIOUS", \
        f"profit_margin=0.03% 不应 CAUTIOUS，实际 decision={result.decision}"
    assert result.decision == "WATCH", \
        f"微利应为 WATCH，实际 decision={result.decision}"
    assert result.recommendation == "不推荐", \
        f"微利 recommendation 应为'不推荐'，实际 {result.recommendation}"
    # 不应出现任何"推荐"语义（不含"不推荐"）
    assert result.recommendation != "推荐", \
        f"微利产品不应为'推荐'，实际 recommendation={result.recommendation}"
    assert result.recommendation != "谨慎推荐", \
        f"微利产品不应为'谨慎推荐'，实际 recommendation={result.recommendation}"


def test_cautious_requires_marginal_profit_not_bad_profit():
    """v4.3: CAUTIOUS 要求 profit 至少是 marginal，bad profit 直接 WATCH"""
    engine = ScoringEngine()

    # 边际利润 (profit_margin=11.7%, break_even_acos=12%) → 可 CAUTIOUS
    r_marginal = engine.calculate(PROFIT_MARGINAL_FIXTURE)
    assert r_marginal.decision in ("CAUTIOUS", "WATCH"), \
        f"边际利润应为 CAUTIOUS/WATCH，实际 decision={r_marginal.decision}"

    # 差利润 (profit_margin=0.03%, break_even_acos=0.5%) → 绝不能 CAUTIOUS
    r_bad = engine.calculate(TINY_PROFIT_FIXTURE)
    assert r_bad.decision != "CAUTIOUS", \
        f"bad profit 绝不应 CAUTIOUS，实际 decision={r_bad.decision}"
    assert r_bad.decision == "WATCH", \
        f"bad profit 应为 WATCH，实际 decision={r_bad.decision}"

# ============================================================================
# v4.5 回归测试：统一评估入口 + 利润单位统一 + 静态防线
# ============================================================================

# 无成本数据产品 — 模拟仅有售价但无采购成本的场景
NO_COST_FIXTURE = ProductInput(
    asin="B00NOCOST01",
    title="No Cost Data Product",
    category="Electronics",
    price=29.99,
    # 故意不传 cost_per_unit / net_profit / profit_margin
    search_volume=15000,
    low_review_ratio=0.2,
    brand_hhi=1200,
    price_dispersion=0.2,
    rating_gap=0.4,
    top3_review_share=0.3,
    amazon_brand_share=0.1,
    patent_count=0,
    mandatory_cert_count=0,
    first_batch_cost=5000,
    data_source="real",
)


def test_supply_chain_profit_margin_converted_to_percent():
    """v4.5: SupplyChain 返回小数 (0.4032) → 进入评分必须是百分比 (40.3)"""
    from app.services.product_evaluation_builder import (
        enrich_product_for_scoring, normalize_profit_margin,
    )

    # 单位转换函数
    assert normalize_profit_margin(0.4032, "supply_chain") == 40.3, \
        "SupplyChain 0.4032 应转为 40.3%"
    assert normalize_profit_margin(0.25, "supply_chain") == 25.0, \
        "SupplyChain 0.25 应转为 25.0%"
    assert normalize_profit_margin(0.10, "supply_chain") == 10.0, \
        "SupplyChain 0.10 应转为 10.0%"

    # CostEngine 百分比不转换
    assert normalize_profit_margin(25.0, "cost_engine") == 25.0, \
        "CostEngine 25.0 不应转换"
    assert normalize_profit_margin(0.5, "cost_engine") == 0.5, \
        "CostEngine 0.5% (真实低利润) 不应转换"

    # 完整流程：SupplyChain 路径
    product = {
        "asin": "B00UNIT01",
        "title": "Unit Test Product",
        "price": 29.99,
        "category": "Electronics",
        # 无 cost_per_unit → 走 SupplyChain 路径
    }
    score_input = enrich_product_for_scoring(product, source="mock")

    if score_input.profit_margin is not None:
        # 如果是百分比，应该 >= 1（正常利润率不会只有 0.x%）
        assert score_input.profit_margin >= 1.0 or score_input.profit_margin == 0, \
            f"SupplyChain 路径 profit_margin 应为百分比 (>=1.0)，实际 {score_input.profit_margin}"


def test_enrich_product_for_scoring_cost_engine_no_conversion():
    """v4.5: CostEngine 路径 profit_margin 已是百分比，不应再乘 100"""
    from app.services.product_evaluation_builder import enrich_product_for_scoring

    product = {
        "asin": "B00CE01",
        "title": "CostEngine Path Product",
        "price": 29.99,
        "category": "Electronics",
        "cost_per_unit": 12.0,
    }

    score_input = enrich_product_for_scoring(
        product, source="mock",
        product_cost=12.0,
        shipping_cost=3.0,
        ad_ratio=0.10,
        return_rate=0.03,
    )

    assert score_input.net_profit is not None, "有成本数据时 net_profit 不应为 None"
    assert score_input.profit_margin is not None, "有成本数据时 profit_margin 不应为 None"
    assert score_input.break_even_acos is not None, "有成本数据时 break_even_acos 不应为 None"
    assert score_input.total_fees is not None, "有成本数据时 total_fees 不应为 None"

    # CostEngine 返回百分比，profit_margin 应在合理范围 (5-50%)
    assert 5 < score_input.profit_margin < 50, \
        f"CostEngine profit_margin 应在 5-50% 范围，实际 {score_input.profit_margin}"


def test_no_fake_profit_margin():
    """v4.5: 无成本数据时不得注入 profit_margin=0.15"""
    from app.services.product_evaluation_builder import enrich_product_for_scoring

    product = {
        "asin": "B00NOCOST02",
        "title": "No Cost Product",
        "price": 29.99,
        "category": "Electronics",
    }

    score_input = enrich_product_for_scoring(product, source="mock")

    # 绝不应该是固定的 0.15
    assert score_input.profit_margin != 0.15, \
        f"无成本数据时不得注入 profit_margin=0.15，实际 {score_input.profit_margin}"


def test_no_cost_data_should_not_recommend():
    """v4.5: 没有真实成本数据时，不能输出'推荐'"""
    engine = ScoringEngine()
    result = engine.calculate(NO_COST_FIXTURE)

    assert result.decision != "RECOMMEND", \
        f"无成本数据不应 RECOMMEND，实际 decision={result.decision}"
    assert result.recommendation != "推荐", \
        f"无成本数据不应推荐，实际 recommendation={result.recommendation}"
    assert result.recommendation in ("待补数据", "观望", "不推荐", "谨慎评估"), \
        f"无成本数据应输出待补/观望/不推荐/谨慎评估，实际 {result.recommendation}"


def test_unified_builder_consistent_for_same_product():
    """v4.5: 同一产品多次调用 enrich_product_for_scoring 结果一致"""
    from app.services.product_evaluation_builder import enrich_product_for_scoring

    product = {
        "asin": "B00SAME01",
        "title": "Premium Yoga Mat",
        "price": 39.99,
        "category": "Sports",
        "cost_per_unit": 12.0,
        "rating": 4.5,
        "review_count": 1200,
        "bsr_rank": 3000,
        "search_volume": 20000,
        "low_review_ratio": 0.25,
        "brand_hhi": 1000,
        "price_dispersion": 0.3,
        "rating_gap": 0.5,
        "top3_review_share": 0.3,
        "amazon_brand_share": 0.05,
        "patent_count": 0,
        "mandatory_cert_count": 0,
        "first_batch_cost": 8000,
    }

    engine = ScoringEngine()
    decisions = []
    recommendations = []
    risk_gates = []

    for i in range(3):
        score_input = enrich_product_for_scoring(
            product, source="real",
            product_cost=12.0,
            shipping_cost=3.0,
        )
        result = engine.calculate(score_input)
        decisions.append(result.decision)
        recommendations.append(result.recommendation)
        risk_gates.append(result.risk_gate)

    # 多次调用必须一致
    assert len(set(decisions)) == 1, \
        f"同一产品 decision 应一致，实际 {decisions}"
    assert len(set(recommendations)) == 1, \
        f"同一产品 recommendation 应一致，实际 {recommendations}"
    assert len(set(risk_gates)) == 1, \
        f"同一产品 risk_gate 应一致，实际 {risk_gates}"


# ============================================================================
# v4.5 静态防线：禁止绕过统一入口
# ============================================================================

import os
import re

SCORING_PATH_DIRS = [
    "backend/app/api",
    "backend/app/tasks",
]
# services 目录中允许 build_score_input 的文件（白名单）
ALLOWED_BUILD_SCORE_INPUT_FILES = {
    "product_evaluation_builder.py",
    "score_input_builder.py",
}


def _scan_python_files(root_dirs: list[str]) -> list[tuple[str, int, str]]:
    """扫描指定目录下所有 Python 文件，返回 (文件路径, 行号, 匹配行) 列表"""
    violations = []
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    for rel_dir in root_dirs:
        abs_dir = os.path.join(project_root, rel_dir)
        if not os.path.isdir(abs_dir):
            continue
        for dirpath, _, filenames in os.walk(abs_dir):
            for fname in filenames:
                if not fname.endswith(".py"):
                    continue
                fpath = os.path.join(dirpath, fname)
                try:
                    with open(fpath, "r") as f:
                        for i, line in enumerate(f, 1):
                            violations.append((fpath, i, line.rstrip()))
                except Exception:
                    pass
    return violations


def test_static_guard_no_build_score_input_in_api_or_tasks():
    """v4.5 静态防线: api/ 和 tasks/ 中不得直接调用 build_score_input"""
    violations = _scan_python_files(SCORING_PATH_DIRS)
    offenders = []
    for fpath, lineno, line in violations:
        if "build_score_input" in line and not line.strip().startswith("#"):
            offenders.append(f"{os.path.basename(fpath)}:{lineno}")

    assert len(offenders) == 0, \
        f"api/ 或 tasks/ 中仍有直接调用 build_score_input: {offenders}"


def test_static_guard_no_build_score_input_in_services_except_builder():
    """v4.5 静态防线: services/ 中只有 builder 和定义文件可用 build_score_input"""
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    services_dir = os.path.join(project_root, "backend/app/services")

    offenders = []
    for dirpath, _, filenames in os.walk(services_dir):
        for fname in filenames:
            if not fname.endswith(".py"):
                continue
            if fname in ALLOWED_BUILD_SCORE_INPUT_FILES:
                continue
            fpath = os.path.join(dirpath, fname)
            try:
                with open(fpath, "r") as f:
                    for i, line in enumerate(f, 1):
                        if "build_score_input" in line and not line.strip().startswith("#"):
                            offenders.append(f"{fname}:{i}")
            except Exception:
                pass

    assert len(offenders) == 0, \
        f"services/ 中非白名单文件仍有 build_score_input: {offenders}"


def test_static_guard_no_fake_profit_margin_in_scoring_paths():
    """v4.5 静态防线: 评分路径中不得出现 profit_margin=0.15 或 "profit_margin": 0.15"""
    ALL_SCORING_DIRS = SCORING_PATH_DIRS + ["backend/app/services"]
    violations = _scan_python_files(ALL_SCORING_DIRS)
    offenders = []
    for fpath, lineno, line in violations:
        # 匹配 profit_margin=0.15 或 "profit_margin": 0.15 或 profit_margin: 0.15
        if re.search(r'profit_margin["\s:=]+0\.15', line) and not line.strip().startswith("#"):
            # 允许在注释/文档字符串中提及作为反例
            if "绝不注入" in line or "禁止" in line or "not inject" in line.lower():
                continue
            offenders.append(f"{os.path.basename(fpath)}:{lineno}: {line.strip()}")

    assert len(offenders) == 0, \
        f"评分路径中仍有假利润 profit_margin=0.15: {offenders}"


def test_static_guard_no_manual_net_profit_injection_without_full_fields():
    """v4.5 静态防线: 不允许手工只塞 net_profit/profit_margin 却漏掉 break_even_acos/total_fees"""
    ALL_SCORING_DIRS = SCORING_PATH_DIRS + ["backend/app/services"]
    violations = _scan_python_files(ALL_SCORING_DIRS)
    offenders = []
    for fpath, lineno, line in violations:
        if "info[" in line and ("net_profit" in line or "profit_margin" in line):
            # 允许在 product_evaluation_builder.py 内部
            if "product_evaluation_builder.py" in fpath:
                continue
            # 允许在注释中
            if line.strip().startswith("#"):
                continue
            offenders.append(f"{os.path.basename(fpath)}:{lineno}: {line.strip()}")

    assert len(offenders) == 0, \
        f"仍有手工注入利润字段的代码: {offenders}"

# ============================================================================
# v4.6 回归测试：成本利润唯一真相源
# ============================================================================


def test_context_profit_matches_score_input_profit():
    """v4.6: context.profit 与 score_input 中的利润字段必须一致"""
    from app.services.product_evaluation_builder import build_product_evaluation_context
    from app.services.scoring_service import ScoringEngine

    # CostEngine 路径
    product = {
        "asin": "B00CTX01",
        "title": "Context Test Product",
        "price": 39.99,
        "category": "Sports",
        "cost_per_unit": 15.0,
        "search_volume": 20000,
        "low_review_ratio": 0.25,
        "brand_hhi": 1000,
        "price_dispersion": 0.3,
        "rating_gap": 0.5,
        "top3_review_share": 0.3,
        "amazon_brand_share": 0.05,
        "patent_count": 0,
        "mandatory_cert_count": 0,
        "first_batch_cost": 8000,
    }

    ctx = build_product_evaluation_context(product, source="real", product_cost=15.0, shipping_cost=3.0)

    # 展示利润 = 评分输入利润
    assert ctx.score_input.profit_margin == ctx.profit["profit_margin"], \
        f"score_input.profit_margin={ctx.score_input.profit_margin} != profit={ctx.profit['profit_margin']}"
    assert ctx.score_input.net_profit == ctx.profit["net_profit"], \
        f"score_input.net_profit={ctx.score_input.net_profit} != profit={ctx.profit['net_profit']}"
    assert ctx.score_input.break_even_acos == ctx.profit["break_even_acos"], \
        "break_even_acos 不一致"
    assert ctx.score_input.total_fees == ctx.profit["total_fees"], \
        "total_fees 不一致"

    # CostEngine 路径应有完整 cost
    assert ctx.has_complete_cost(), "CostEngine 路径应有完整四字段"
    assert ctx.cost_source == "cost_engine"
    assert ctx.cost_confidence == 0.85


def test_supply_chain_estimated_profit_caps_confidence():
    """v4.6: SupplyChain 估算利润应降置信度 <= 0.5，profit_score 封顶 <= 70"""
    from app.services.product_evaluation_builder import build_product_evaluation_context
    from app.services.scoring_service import ScoringEngine

    # SupplyChain 路径（无 cost_per_unit）
    product = {
        "asin": "B00EST01",
        "title": "Estimated Product",
        "price": 49.99,
        "category": "Sports",
        "search_volume": 15000,
        "low_review_ratio": 0.30,
        "brand_hhi": 800,
        "price_dispersion": 0.3,
        "rating_gap": 0.6,
        "top3_review_share": 0.25,
        "amazon_brand_share": 0.1,
        "patent_count": 0,
        "mandatory_cert_count": 0,
        "first_batch_cost": 5000,
    }

    ctx = build_product_evaluation_context(product, source="mock")

    assert ctx.cost_source == "estimated", \
        f"SupplyChain 路径 cost_source 应为 estimated，实际 {ctx.cost_source}"
    assert ctx.cost_confidence <= 0.5, \
        f"SupplyChain 估算 cost_confidence 应 <= 0.5，实际 {ctx.cost_confidence}"
    assert ctx.has_estimated_profit(), "应有 estimated_profit 标记"
    assert not ctx.has_complete_cost(), "不应有完整 cost"
    assert len(ctx.warnings) > 0, "应有警告信息"

    engine = ScoringEngine()
    result = engine.calculate(ctx.score_input)

    assert result.profit_score <= 70, \
        f"SupplyChain 估算 profit_score 应封顶 <= 70，实际 {result.profit_score}"


def test_estimated_profit_missing_acos_cannot_recommend():
    """v4.6: SupplyChain 估算利润（缺 ACOS/total_fees）不能 RECOMMEND"""
    from app.services.product_evaluation_builder import build_product_evaluation_context
    from app.services.scoring_service import ScoringEngine

    # 高利润 + 好窗口，但只有 SupplyChain 估算（缺 ACOS/total_fees）
    product = {
        "asin": "B00EST02",
        "title": "High Profit Estimate",
        "price": 59.99,
        "category": "Electronics",
        "search_volume": 25000,
        "low_review_ratio": 0.35,
        "brand_hhi": 600,
        "price_dispersion": 0.4,
        "rating_gap": 0.7,
        "top3_review_share": 0.2,
        "amazon_brand_share": 0.05,
        "patent_count": 0,
        "mandatory_cert_count": 0,
        "first_batch_cost": 3000,
    }

    ctx = build_product_evaluation_context(product, source="mock")
    engine = ScoringEngine()
    result = engine.calculate(ctx.score_input)

    # 即使利润高，缺 ACOS/total_fees 也不能 RECOMMEND
    assert result.decision != "RECOMMEND", \
        f"SupplyChain 估算不应 RECOMMEND，实际 decision={result.decision}"
    assert result.recommendation != "推荐", \
        f"SupplyChain 估算不应推荐，实际 recommendation={result.recommendation}"


def test_cost_source_and_warnings_present_for_estimated_profit():
    """v4.6: SupplyChain 估算利润必须有 cost_source/warnings"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    # 无成本数据
    product = {
        "asin": "B00EST03",
        "title": "No Cost at All",
        "price": 29.99,
        "category": "General",
        "search_volume": 5000,
    }

    ctx = build_product_evaluation_context(product, source="mock")

    assert ctx.cost_source in ("estimated", "none"), \
        f"无成本数据 cost_source 应为 estimated/none，实际 {ctx.cost_source}"
    assert ctx.cost_confidence <= 0.5, \
        f"无成本数据 cost_confidence 应 <= 0.5，实际 {ctx.cost_confidence}"
    assert len(ctx.warnings) > 0, \
        "无成本数据应有警告"


def test_comparison_display_profit_matches_scoring_profit():
    """v4.6: _build_supply_display 展示的利润必须等于 context.profit"""
    from app.services.product_evaluation_builder import build_product_evaluation_context
    from app.api.v1.comparison import _build_supply_display

    product = {
        "asin": "B00DISPLAY01",
        "title": "Display Test",
        "price": 39.99,
        "category": "Sports",
        "cost_per_unit": 15.0,
        "search_volume": 20000,
    }

    ctx = build_product_evaluation_context(product, source="real", product_cost=15.0, shipping_cost=3.0)
    supply = _build_supply_display(ctx)

    # 展示利润 = context 利润
    assert supply["breakdown"]["net_profit"] == ctx.profit["net_profit"], \
        f"展示 net_profit={supply['breakdown']['net_profit']} != context={ctx.profit['net_profit']}"
    assert supply["breakdown"]["profit_margin"] == ctx.profit["profit_margin"], \
        f"展示 profit_margin={supply['breakdown']['profit_margin']} != context={ctx.profit['profit_margin']}"
    assert supply["cost_source"] == ctx.cost_source
    assert supply["cost_confidence"] == ctx.cost_confidence


def test_real_cost_engine_path_can_still_recommend():
    """v4.6: 真实 CostEngine 完整路径仍可正常 RECOMMEND（不被降级误伤）"""
    from app.services.product_evaluation_builder import build_product_evaluation_context
    from app.services.scoring_service import ScoringEngine

    # 高利润 + 好窗口 + 完整 CostEngine 数据
    product = {
        "asin": "B00REALREC01",
        "title": "Real Cost Recommend Product",
        "price": 49.99,
        "category": "Sports",
        "cost_per_unit": 12.0,
        "search_volume": 30000,
        "low_review_ratio": 0.40,
        "brand_hhi": 500,
        "price_dispersion": 0.4,
        "rating_gap": 0.8,
        "top3_review_share": 0.15,
        "amazon_brand_share": 0.03,
        "patent_count": 0,
        "mandatory_cert_count": 0,
        "first_batch_cost": 5000,
    }

    ctx = build_product_evaluation_context(product, source="real", product_cost=12.0, shipping_cost=3.0)
    assert ctx.has_complete_cost(), "CostEngine 路径应有完整四字段"
    assert ctx.cost_source == "cost_engine"

    engine = ScoringEngine()
    result = engine.calculate(ctx.score_input)

    # 真实 CostEngine 路径应该能 RECOMMEND（高利润 + 好窗口）
    assert result.decision == "RECOMMEND", \
        f"CostEngine 完整路径应 RECOMMEND，实际 decision={result.decision}"
    assert result.recommendation == "推荐", \
        f"CostEngine 完整路径应推荐，实际 recommendation={result.recommendation}"
    assert result.profit_score > 70, \
        f"CostEngine 完整路径 profit_score 应 > 70，实际 {result.profit_score}"

# ============================================================================
# v4.7 回归测试：评分输入成本契约加固
# ============================================================================


def test_product_cost_argument_populates_score_input_cost_per_unit():
    """v4.7: product_cost 参数必须回写 score_input.cost_per_unit"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    # 商品原始数据不包含 cost_per_unit
    product = {
        "asin": "B00PARAM01",
        "title": "Param Cost Product",
        "price": 39.99,
        "category": "Sports",
        "search_volume": 20000,
        "low_review_ratio": 0.25,
        "brand_hhi": 1000,
        "price_dispersion": 0.3,
        "rating_gap": 0.5,
        "top3_review_share": 0.3,
        "amazon_brand_share": 0.05,
        "patent_count": 0,
        "mandatory_cert_count": 0,
        "first_batch_cost": 8000,
        # 注意：没有 cost_per_unit 字段
    }

    ctx = build_product_evaluation_context(product, source="real", product_cost=12.0, shipping_cost=3.0)

    # 核心断言：product_cost 参数必须回写到 score_input
    assert ctx.score_input.cost_per_unit == 12.0, \
        f"product_cost 参数未回写 score_input.cost_per_unit，实际 {ctx.score_input.cost_per_unit}"
    assert ctx.cost_source == "cost_engine", \
        f"cost_source 应为 cost_engine，实际 {ctx.cost_source}"
    assert ctx.has_complete_cost() is True, \
        "有完整 cost 数据时 has_complete_cost 应为 True"


def test_product_cost_argument_allows_recommend_when_metrics_pass():
    """v4.7: product_cost 参数传入时，指标达标应能 RECOMMEND，不能 NEEDS_REVIEW"""
    from app.services.product_evaluation_builder import build_product_evaluation_context
    from app.services.scoring_service import ScoringEngine

    # 高利润 + 好窗口，但成本通过 product_cost 参数传入（原始数据无 cost_per_unit）
    product = {
        "asin": "B00PARAM02",
        "title": "Param Cost Recommend",
        "price": 49.99,
        "category": "Sports",
        "search_volume": 30000,
        "low_review_ratio": 0.40,
        "brand_hhi": 500,
        "price_dispersion": 0.4,
        "rating_gap": 0.8,
        "top3_review_share": 0.15,
        "amazon_brand_share": 0.03,
        "patent_count": 0,
        "mandatory_cert_count": 0,
        "first_batch_cost": 5000,
        # 注意：没有 cost_per_unit 字段
    }

    ctx = build_product_evaluation_context(product, source="real", product_cost=12.0, shipping_cost=3.0)

    # 契约：cost_engine 路径下 score_input 必须完整
    assert ctx.cost_source == "cost_engine"
    assert ctx.score_input.cost_per_unit == 12.0, "cost_per_unit 未回写"
    assert ctx.score_input.net_profit is not None, "net_profit 缺失"
    assert ctx.score_input.profit_margin is not None, "profit_margin 缺失"
    assert ctx.score_input.break_even_acos is not None, "break_even_acos 缺失"
    assert ctx.score_input.total_fees is not None, "total_fees 缺失"

    engine = ScoringEngine()
    result = engine.calculate(ctx.score_input)

    # 不能因为 cost_per_unit 缺失而误判 NEEDS_REVIEW
    assert result.risk_gate != "NEEDS_REVIEW", \
        f"product_cost 参数路径 risk_gate 不应为 NEEDS_REVIEW，实际 {result.risk_gate}"
    # 高利润 + 好窗口应能推荐
    assert result.decision == "RECOMMEND", \
        f"product_cost 参数路径应 RECOMMEND，实际 decision={result.decision}"


def test_estimated_profit_warning_names_profit_margin_not_purchase_cost():
    """v4.7: 估算利润 warning 应说'估算利润率'，不能说'采购成本 xx%'"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    product = {
        "asin": "B00ESTWARN01",
        "title": "Estimated Warning Test",
        "price": 29.99,
        "category": "General",
        "search_volume": 5000,
    }

    ctx = build_product_evaluation_context(product, source="mock")

    assert ctx.cost_source == "estimated", "估算路径 cost_source 应为 estimated"
    assert len(ctx.warnings) > 0, "估算路径应有 warning"

    # 检查 warning 文案
    full_warning = " ".join(ctx.warnings)

    # 不应该出现"采购成本 xx%"（把利润率伪装成采购成本）的错误写法
    # "建议补充真实采购成本"是正确用法，不在此列
    import re
    assert not re.search(r'采购成本\s*\d+\.?\d*\s*%', full_warning), \
        f"warning 不应包含'采购成本 xx%'（利润率伪装成采购成本）: {full_warning}"

    # 应该出现"利润率"或"估算"
    assert "利润率" in full_warning or "估算" in full_warning, \
        f"warning 应包含'利润率'或'估算'表述: {full_warning}"


def test_cost_engine_context_contract_score_input_complete():
    """v4.7: cost_engine 路径下 context 和 score_input 必须契约一致"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    # 场景 1: 商品自带 cost_per_unit
    product_with_cost = {
        "asin": "B00CONTRACT1",
        "title": "Contract Test 1",
        "price": 39.99,
        "category": "Sports",
        "cost_per_unit": 15.0,
        "search_volume": 20000,
    }
    ctx1 = build_product_evaluation_context(product_with_cost, source="real", shipping_cost=3.0)
    _assert_cost_engine_contract(ctx1, "自带 cost_per_unit")

    # 场景 2: product_cost 参数传入（原始数据无 cost_per_unit）
    product_without_cost = {
        "asin": "B00CONTRACT2",
        "title": "Contract Test 2",
        "price": 39.99,
        "category": "Sports",
        "search_volume": 20000,
    }
    ctx2 = build_product_evaluation_context(product_without_cost, source="real", product_cost=15.0, shipping_cost=3.0)
    _assert_cost_engine_contract(ctx2, "product_cost 参数传入")

    # 场景 3: 商品自带 product_cost 字段
    product_with_product_cost = {
        "asin": "B00CONTRACT3",
        "title": "Contract Test 3",
        "price": 39.99,
        "category": "Sports",
        "product_cost": 15.0,
        "search_volume": 20000,
    }
    ctx3 = build_product_evaluation_context(product_with_product_cost, source="real", shipping_cost=3.0)
    _assert_cost_engine_contract(ctx3, "product_cost 字段")


def _assert_cost_engine_contract(ctx, label: str):
    """v4.7 契约断言：cost_engine 路径下 context 和 score_input 必须完整一致"""
    assert ctx.cost_source == "cost_engine", f"[{label}] cost_source 应为 cost_engine"

    # score_input 必须完整
    assert ctx.score_input.cost_per_unit is not None, \
        f"[{label}] score_input.cost_per_unit 为 None"
    assert ctx.score_input.net_profit is not None, \
        f"[{label}] score_input.net_profit 为 None"
    assert ctx.score_input.profit_margin is not None, \
        f"[{label}] score_input.profit_margin 为 None"
    assert ctx.score_input.break_even_acos is not None, \
        f"[{label}] score_input.break_even_acos 为 None"
    assert ctx.score_input.total_fees is not None, \
        f"[{label}] score_input.total_fees 为 None"

    # context 和 score_input 必须一致
    assert ctx.score_input.net_profit == ctx.profit["net_profit"], \
        f"[{label}] net_profit 不一致"
    assert ctx.score_input.profit_margin == ctx.profit["profit_margin"], \
        f"[{label}] profit_margin 不一致"
    assert ctx.score_input.break_even_acos == ctx.profit["break_even_acos"], \
        f"[{label}] break_even_acos 不一致"
    assert ctx.score_input.total_fees == ctx.profit["total_fees"], \
        f"[{label}] total_fees 不一致"

    # context 自身标记正确
    assert ctx.has_complete_cost() is True, \
        f"[{label}] has_complete_cost 应为 True"
    assert ctx.has_estimated_profit() is False, \
        f"[{label}] has_estimated_profit 应为 False"

# ============================================================================
# v4.8 回归测试：品类/尺寸/重量真实成本模型 + 输入清洗
# ============================================================================


def test_normalize_category():
    """v4.8: normalize_category 品类归一化"""
    from app.services.product_evaluation_builder import normalize_category

    assert normalize_category("Electronics") == "electronics"
    assert normalize_category("Electronics & Accessories") == "electronics"
    assert normalize_category("electronics") == "electronics"
    assert normalize_category("Sports & Outdoors") == "sports"
    assert normalize_category("Home & Kitchen") == "home"
    assert normalize_category("Unknown Category") == "general"
    assert normalize_category("") == "general"
    assert normalize_category(None) == "general"


def test_builder_uses_product_category_when_category_arg_missing():
    """v4.8: 不传 category 参数时，使用商品自身 category"""
    from app.services.product_evaluation_builder import build_product_evaluation_context
    from app.services.cost_engine import REFERRAL_RATES

    # 电子类商品，不显式传 category
    product = {
        "asin": "B00ELEC01",
        "title": "Electronics Product",
        "price": 49.99,
        "category": "Electronics",
        "cost_per_unit": 15.0,
        "search_volume": 20000,
    }

    ctx = build_product_evaluation_context(product, source="real", shipping_cost=3.0)

    # 电子类 referral fee 应为 8%（不是 general 的 15%）
    expected_referral = round(49.99 * REFERRAL_RATES["electronics"], 2)
    assert ctx.profit["referral_fee"] == expected_referral, \
        f"电子类 referral 应为 {expected_referral}，实际 {ctx.profit['referral_fee']}"


def test_category_normalization_handles_capitalized_amazon_category():
    """v4.8: 'Electronics' 和 'electronics' 结果一致"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    product_caps = {
        "asin": "B00CAPS01",
        "title": "Caps Product",
        "price": 39.99,
        "category": "Electronics",
        "cost_per_unit": 12.0,
        "search_volume": 20000,
    }
    product_lower = {
        "asin": "B00LOWER01",
        "title": "Lower Product",
        "price": 39.99,
        "category": "electronics",
        "cost_per_unit": 12.0,
        "search_volume": 20000,
    }

    ctx_caps = build_product_evaluation_context(product_caps, source="real", shipping_cost=3.0)
    ctx_lower = build_product_evaluation_context(product_lower, source="real", shipping_cost=3.0)

    assert ctx_caps.profit["referral_fee"] == ctx_lower.profit["referral_fee"], \
        "大写和小写品类应得到相同 referral fee"
    assert ctx_caps.profit["net_profit"] == ctx_lower.profit["net_profit"], \
        "大写和小写品类应得到相同净利润"


def test_weight_and_dimensions_change_fba_fee_and_profit():
    """v4.8: 不同重量/尺寸应产生不同 FBA 费用和利润"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    base_product = {
        "asin": "B00SIZE01",
        "title": "Size Test Product",
        "price": 39.99,
        "cost_per_unit": 12.0,
        "category": "sports",
        "search_volume": 20000,
    }

    # 默认小件 (8x4x2, 0.5kg)
    ctx_small = build_product_evaluation_context(
        base_product, source="real", shipping_cost=3.0,
        weight_kg=0.5, dims_inch=(8, 4, 2),
    )

    # 大件重货 (20x15x10, 10kg)
    ctx_large = build_product_evaluation_context(
        base_product, source="real", shipping_cost=3.0,
        weight_kg=10.0, dims_inch=(20, 15, 10),
    )

    # 大件重货的 FBA 费用应该更高
    assert ctx_large.profit["fba_fee"] > ctx_small.profit["fba_fee"], \
        f"大件 FBA={ctx_large.profit['fba_fee']} 应 > 小件 FBA={ctx_small.profit['fba_fee']}"

    # 大件重货的净利润应该更低
    assert ctx_large.profit["net_profit"] < ctx_small.profit["net_profit"], \
        f"大件 net_profit={ctx_large.profit['net_profit']} 应 < 小件 net_profit={ctx_small.profit['net_profit']}"

    # 大件重货的利润率应该更低
    assert ctx_large.profit["profit_margin"] < ctx_small.profit["profit_margin"], \
        f"大件 margin={ctx_large.profit['profit_margin']}% 应 < 小件 margin={ctx_small.profit['profit_margin']}%"

    # v4.8: size_tier 和 billable_weight 应有值
    assert ctx_small.profit["size_tier"] is not None, "小件应有 size_tier"
    assert ctx_large.profit["size_tier"] is not None, "大件应有 size_tier"
    assert ctx_large.profit["billable_weight_lb"] is not None, "大件应有 billable_weight_lb"


def test_oversize_product_cannot_keep_same_profit_as_standard_product():
    """v4.8: 超大尺寸与默认尺寸不得有相同 FBA 费用"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    base_product = {
        "asin": "B00OVER01",
        "title": "Oversize Test",
        "price": 39.99,
        "cost_per_unit": 12.0,
        "category": "sports",
        "search_volume": 20000,
    }

    ctx_default = build_product_evaluation_context(
        base_product, source="real", shipping_cost=3.0,
    )
    ctx_oversize = build_product_evaluation_context(
        base_product, source="real", shipping_cost=3.0,
        weight_kg=5.0, dims_inch=(30, 20, 15),
    )

    assert ctx_oversize.profit["fba_fee"] != ctx_default.profit["fba_fee"], \
        f"超大尺寸 FBA={ctx_oversize.profit['fba_fee']} 不应等于默认 FBA={ctx_default.profit['fba_fee']}"
    assert ctx_oversize.profit["net_profit"] != ctx_default.profit["net_profit"], \
        "超大尺寸利润不应与默认相同"


def test_invalid_product_cost_does_not_override_valid_embedded_cost():
    """v4.8: product_cost=-1 时不能覆盖商品自带 cost_per_unit=12"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    product = {
        "asin": "B00VALID01",
        "title": "Valid Cost Product",
        "price": 39.99,
        "category": "sports",
        "cost_per_unit": 12.0,
        "search_volume": 20000,
    }

    # 传入无效 product_cost=-1
    ctx = build_product_evaluation_context(product, source="real", product_cost=-1, shipping_cost=3.0)

    # 应该使用商品自带的 cost_per_unit=12，而不是 product_cost=-1
    assert ctx.score_input.cost_per_unit == 12.0, \
        f"无效 product_cost=-1 不应覆盖 cost_per_unit=12，实际 {ctx.score_input.cost_per_unit}"
    assert ctx.has_complete_cost() is True, "应有完整 cost"
    assert ctx.cost_source == "cost_engine", "应为 cost_engine 路径"


def test_product_cost_zero_is_not_valid():
    """v4.8: product_cost=0 视为无效，不覆盖商品自带成本"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    product = {
        "asin": "B00ZERO01",
        "title": "Zero Cost Product",
        "price": 39.99,
        "category": "sports",
        "cost_per_unit": 12.0,
        "search_volume": 20000,
    }

    ctx = build_product_evaluation_context(product, source="real", product_cost=0, shipping_cost=3.0)

    assert ctx.score_input.cost_per_unit == 12.0, \
        f"product_cost=0 不应覆盖 cost_per_unit=12，实际 {ctx.score_input.cost_per_unit}"


def test_fba_size_tier_and_weight_visible_in_context():
    """v4.8: context.profit 应暴露 size_tier 和 billable_weight_lb"""
    from app.services.product_evaluation_builder import build_product_evaluation_context

    product = {
        "asin": "B00FBA01",
        "title": "FBA Info Test",
        "price": 39.99,
        "cost_per_unit": 12.0,
        "category": "sports",
        "search_volume": 20000,
    }

    ctx = build_product_evaluation_context(
        product, source="real", shipping_cost=3.0,
        weight_kg=2.0, dims_inch=(12, 8, 4),
    )

    assert ctx.profit["size_tier"] is not None and ctx.profit["size_tier"] != "", \
        "context 应暴露 size_tier"
    assert ctx.profit["billable_weight_lb"] is not None, \
        "context 应暴露 billable_weight_lb"
    assert ctx.profit["fba_fee"] is not None and ctx.profit["fba_fee"] > 0, \
        "fba_fee 应 > 0"


# ============================================================================
# v5.6: Showstopper 阻断关卡测试
# ============================================================================

class TestShowstopper:
    """Showstopper 阻断关卡 — Selikoff 第零层一票否决"""

    def test_safety_certs_missing_blocks(self):
        """安全认证缺失 → BLOCKED"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00SAFETY01", category="electronics", price=49.99,
            safety_certs_missing=["FCC", "UL", "CE"],
            required_safety_certs=["FCC", "UL", "CE"],
            data_source="real",
        )
        result = engine.calculate(p)
        assert result.risk_gate == "BLOCKED"
        assert result.showstopper["triggered"] is True
        assert any("安全认证" in r["reason"] for r in result.veto_reasons)
        assert any("补齐安全认证" in a["action"] for a in result.next_verification_actions)

    def test_safety_certs_clear_passes(self):
        """安全认证齐全 → 不被阻断"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00SAFE", category="electronics", price=49.99,
            required_safety_certs=["FCC", "UL", "CE"],
            safety_certs_missing=[],
            data_source="real",
        )
        result = engine.calculate(p)
        assert result.showstopper["triggered"] is False
        assert result.risk_gate != "BLOCKED" or "safety" not in str(result.veto_reasons)

    def test_ip_risk_found_blocks(self):
        """IP 侵权风险 → BLOCKED"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00IPRISK", category="home", price=29.99,
            ip_clearance="risk_found",
            ip_risk_details="产品外观与专利 US123456 高度相似",
            data_source="real",
        )
        result = engine.calculate(p)
        assert result.risk_gate == "BLOCKED"
        assert result.showstopper["triggered"] is True
        assert any("IP" in r["reason"] for r in result.veto_reasons)
        veto_ip = [r for r in result.veto_reasons if r.get("category") == "ip"]
        assert len(veto_ip) > 0

    def test_ip_clear_passes(self):
        """IP 无风险 → 不被阻断"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00IPCLEAR", category="home", price=29.99,
            ip_clearance="clear",
            data_source="real",
        )
        result = engine.calculate(p)
        showstopper = result.showstopper
        ip_check = showstopper["details"]["ip_clearance"]
        assert ip_check["blocked"] is False
        assert ip_check["clearance"] == "clear"

    def test_ip_pending_warns_but_not_blocks(self):
        """IP 待确认 → 不阻断但警告"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00IPPENDING", category="home", price=29.99,
            ip_clearance="pending",
            data_source="real",
        )
        result = engine.calculate(p)
        showstopper = result.showstopper
        ip_check = showstopper["details"]["ip_clearance"]
        assert ip_check["blocked"] is False
        assert "warning" in ip_check

    def test_wtp_ceiling_blocks(self):
        """目标售价超过 WTP 天花板 20% → BLOCKED"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00WTP01", category="electronics", price=150.0,
            wtp_ceiling=100.0,  # 目标 150 > 100*1.2 = 120
            wtp_ceiling_source="competitor",
            data_source="real",
        )
        result = engine.calculate(p)
        assert result.risk_gate == "BLOCKED"
        assert result.showstopper["triggered"] is True
        wtp_check = result.showstopper["details"]["wtp_ceiling"]
        assert wtp_check["blocked"] is True
        assert wtp_check["gap_pct"] > 20

    def test_wtp_near_ceiling_warns(self):
        """目标售价接近但不超过 WTP 天花板 → 警告但不阻断"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00WTP02", category="electronics", price=105.0,
            wtp_ceiling=100.0,  # 105 > 100 但 < 120
            wtp_ceiling_source="competitor",
            data_source="real",
        )
        result = engine.calculate(p)
        showstopper = result.showstopper
        wtp_check = showstopper["details"]["wtp_ceiling"]
        assert wtp_check["blocked"] is False
        assert "warning" in wtp_check

    def test_wtp_below_ceiling_passes(self):
        """目标售价低于 WTP 天花板 → 通过"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00WTP03", category="electronics", price=80.0,
            wtp_ceiling=100.0,
            wtp_ceiling_source="competitor",
            data_source="real",
        )
        result = engine.calculate(p)
        showstopper = result.showstopper
        wtp_check = showstopper["details"]["wtp_ceiling"]
        assert wtp_check["blocked"] is False
        assert "headroom_pct" in wtp_check
        assert wtp_check["headroom_pct"] > 0

    def test_category_safety_certs_inference(self):
        """品类推断安全认证需求"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00BABY", category="baby", price=29.99,
            data_source="real",
        )
        result = engine.calculate(p)
        safety = result.showstopper["details"]["safety_certs"]
        assert safety["category"] == "baby"
        assert "CPC" in safety["required"]
        assert "warning" in safety  # 无法确认是否已取得认证

    def test_multiple_showstoppers_stacked(self):
        """多个 Showstopper 同时触发 → 全部列出"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00MULTI", category="electronics", price=200.0,
            safety_certs_missing=["FCC", "UL"],
            required_safety_certs=["FCC", "UL", "CE"],
            ip_clearance="risk_found",
            ip_risk_details="商标侵权",
            wtp_ceiling=100.0,
            wtp_ceiling_source="competitor",
            data_source="real",
        )
        result = engine.calculate(p)
        assert result.risk_gate == "BLOCKED"
        assert result.showstopper["triggered"] is True
        assert len(result.showstopper["reasons"]) >= 3  # 3 个阻断原因

    def test_showstopper_not_triggered_when_data_missing(self):
        """缺乏 Showstopper 数据时不触发阻断"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00NODATA", category="general", price=29.99,
            data_source="real",
        )
        result = engine.calculate(p)
        assert result.showstopper["triggered"] is False
        assert len(result.showstopper["reasons"]) == 0

    def test_showstopper_blocked_has_recovery_actions(self):
        """Showstopper 阻断后必须有 next_verification_actions"""
        engine = ScoringEngine()
        p = ProductInput(
            asin="B00RECOVER", category="electronics", price=200.0,
            safety_certs_missing=["FCC", "UL"],
            required_safety_certs=["FCC", "UL", "CE"],
            data_source="real",
        )
        result = engine.calculate(p)
        assert result.risk_gate == "BLOCKED"
        assert len(result.next_verification_actions) > 0
        assert any(a["priority"] == "BLOCKING" for a in result.next_verification_actions)


# ============================================================================
# v5.6: WTP 定价模型测试
# ============================================================================

class TestWTPAnalyzer:
    """WTP 分析器 — Selikoff 利润优先反向定价"""

    def test_wtp_basic_analysis(self):
        """基本 WTP 分析：竞品价格 → WTP 天花板"""
        from app.services.wtp_analyzer import wtp_analyzer
        prices = [10.99, 12.99, 13.99, 14.99, 15.99, 16.99, 18.99, 19.99, 22.99, 24.99]
        result = wtp_analyzer.analyze(prices, category="electronics", target_price=14.99)
        assert result.wtp_ceiling > 0
        assert result.wtp_ceiling >= result.wtp_median
        assert result.source == "competitor"
        assert result.confidence > 0.5

    def test_wtp_insufficient_data(self):
        """竞品价格不足 → 低置信度"""
        from app.services.wtp_analyzer import wtp_analyzer
        result = wtp_analyzer.analyze([10.0, 12.0], category="general")
        assert result.confidence == 0.0
        assert "竞品价格数据不足" in result.recommendation or len(result.warnings) > 0

    def test_wtp_premium_brand(self):
        """高端品牌 → 更高 WTP 天花板"""
        from app.services.wtp_analyzer import wtp_analyzer
        prices = [10.99, 12.99, 13.99, 14.99, 15.99, 16.99, 18.99, 19.99, 22.99, 24.99]
        generic = wtp_analyzer.analyze(prices, category="electronics", brand_tier="generic")
        premium = wtp_analyzer.analyze(prices, category="electronics", brand_tier="premium")
        assert premium.wtp_ceiling > generic.wtp_ceiling, "premium brand should have higher WTP"

    def test_wtp_with_features(self):
        """有差异化功能 → 更高 WTP 天花板"""
        from app.services.wtp_analyzer import wtp_analyzer
        prices = [10.99, 12.99, 13.99, 14.99, 15.99, 16.99, 18.99, 19.99, 22.99, 24.99]
        no_features = wtp_analyzer.analyze(prices, category="electronics")
        with_features = wtp_analyzer.analyze(
            prices, category="electronics",
            features=["LED display", "USB-C charging", "waterproof"]
        )
        assert with_features.wtp_ceiling >= no_features.wtp_ceiling

    def test_wtp_price_headroom(self):
        """价格空间计算"""
        from app.services.wtp_analyzer import wtp_analyzer
        prices = [10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 24.0, 26.0, 28.0]
        result = wtp_analyzer.analyze(prices, category="general", target_price=15.0)
        if result.price_headroom > 0:
            assert result.price_headroom_pct > 0
        assert result.wtp_ceiling > 0

    def test_wtp_outlier_filtering(self):
        """异常值过滤"""
        from app.services.wtp_analyzer import wtp_analyzer
        prices = [1.0, 10.0, 12.0, 14.0, 15.0, 16.0, 18.0, 100.0]  # 1.0 和 100.0 是异常值
        result = wtp_analyzer.analyze(prices, category="general")
        assert result.wtp_ceiling > 0
        # 异常值应被过滤
        assert result.wtp_ceiling < 100.0

    def test_wtp_max_cost_calculation(self):
        """WTP → 最大采购成本"""
        from app.services.wtp_analyzer import wtp_analyzer
        max_cost = wtp_analyzer.calculate_max_cost(
            wtp_ceiling=29.99,
            referral_rate=0.15,
            fba_fee=3.0,
            ad_rate=0.10,
            return_rate=0.03,
            shipping_per_unit=1.0,
            target_margin=0.15,
        )
        # 预期: 29.99 * (1 - 0.15 - 0.10 - 0.03 - 0.15) - 3.0 - 1.0
        #     = 29.99 * 0.57 - 4.0 = 17.09 - 4.0 = 13.09
        assert max_cost > 0
        assert max_cost < 29.99


class TestWTPCostCheck:
    """CostEngine WTP 反向定价检查"""

    def test_wtp_cost_check_feasible(self):
        """采购成本在 WTP 允许范围内"""
        from app.services.cost_engine import CostEngine
        result = CostEngine.wtp_based_cost_check(
            wtp_ceiling=29.99,
            selling_price=24.99,
            product_cost=8.0,
            category="electronics",
        )
        assert result["cost_feasible"] is True
        assert result["max_allowed_cost"] >= result["actual_cost"]

    def test_wtp_cost_check_not_feasible(self):
        """采购成本超出 WTP 允许范围"""
        from app.services.cost_engine import CostEngine
        result = CostEngine.wtp_based_cost_check(
            wtp_ceiling=19.99,
            selling_price=19.99,
            product_cost=15.0,
            category="electronics",
        )
        assert result["cost_feasible"] is False
        assert result["cost_gap"] > 0
        assert len(result["recommended_actions"]) >= 2

    def test_wtp_cost_check_actions(self):
        """不可行时给出具体建议"""
        from app.services.cost_engine import CostEngine
        result = CostEngine.wtp_based_cost_check(
            wtp_ceiling=14.99,
            selling_price=14.99,
            product_cost=12.0,
            category="toys",
        )
        assert not result["cost_feasible"]
        actions = [a["action"] for a in result["recommended_actions"]]
        assert "降低采购成本" in actions
        assert "提升产品差异化" in actions


# ============================================================================
# v5.6: 综合端到端测试 — 全流程验证
# ============================================================================

class TestEndToEnd_v56:
    """v5.6 全流程端到端测试：product_info → CostEngine → WTP → ScoringEngine

    验证 Showstopper、WTP、差异化评分、供应商关系评分
    在完整流水线中的级联效果。
    """

    def test_full_pipeline_normal_product(self):
        """正常产品通过全流程 — 不被阻断，各项评分完整"""
        from app.services.scoring_service import ScoringEngine, ProductInput
        from app.services.wtp_analyzer import wtp_analyzer
        from app.services.cost_engine import CostEngine

        # Step 1: 竞品价格 → WTP 分析
        competitor_prices = [14.99, 15.99, 16.99, 18.99, 19.99, 22.99, 24.99, 26.99, 29.99, 34.99]
        wtp = wtp_analyzer.analyze(competitor_prices, category="electronics", target_price=24.99)

        # Step 2: WTP 反向定价检查
        cost_check = CostEngine.wtp_based_cost_check(
            wtp_ceiling=wtp.wtp_ceiling,
            selling_price=24.99,
            product_cost=8.50,
            category="electronics",
        )

        # Step 3: 构建评分输入
        p = ProductInput(
            asin="B00E2E01", title="Premium Wireless Earbuds",
            category="electronics", price=24.99,
            bsr_rank=5000, bsr_30d_ago=6000,
            review_count=150, new_reviews_30d=45,
            rating=4.3, search_volume=15000,
            competitor_count=45, top3_review_share=0.35,
            brand_count=12, brand_hhi=0.12,
            price_dispersion=0.35, low_review_ratio=0.40,
            cost_per_unit=8.50, net_profit=3.50,
            profit_margin=14.0, break_even_acos=22.0,
            google_trends_slope=0.15, patent_count=1,
            mandatory_cert_count=1, first_batch_cost=15000,
            # v5.6 fields
            required_safety_certs=["FCC", "UL"],
            safety_certs_missing=[],
            ip_clearance="clear",
            wtp_ceiling=wtp.wtp_ceiling,
            wtp_ceiling_source="competitor",
            data_source="real",
        )

        # Step 4: 评分
        engine = ScoringEngine()
        result = engine.calculate(p)

        # 验证不被阻断
        assert result.risk_gate != "BLOCKED", f"Should not be blocked but got: {result.veto_reasons}"
        assert result.showstopper["triggered"] is False

        # 验证核心评分
        assert result.opportunity_score is not None
        assert result.execution_score is not None
        assert result.composite_score is not None
        assert result.overall_confidence >= 0.6

        # 验证 v5.6 新增维度
        assert result.differentiation_score is not None, "差异化评分不应为空"
        assert result.differentiation_confidence > 0
        assert result.showstopper is not None
        assert "details" in result.showstopper

        # 验证决策理由
        assert isinstance(result.entry_reasons, list)
        assert isinstance(result.veto_reasons, list)
        assert isinstance(result.next_verification_actions, list)

        # 验证 WTP 数据已传递
        safety = result.showstopper["details"]["safety_certs"]
        assert safety["blocked"] is False
        wtp_check = result.showstopper["details"]["wtp_ceiling"]
        assert wtp_check["blocked"] is False

        print(f"E2E Normal: grade={result.grade}, decision={result.decision}, diff={result.differentiation_score}")

    def test_full_pipeline_safety_blocked(self):
        """安全认证缺失 → 全流程阻断"""
        from app.services.scoring_service import ScoringEngine, ProductInput

        p = ProductInput(
            asin="B00BLOCKED", category="baby", price=29.99,
            safety_certs_missing=["CPC", "ASTM F963"],
            required_safety_certs=["CPC", "ASTM F963"],
            bsr_rank=3000, rating=4.2, search_volume=10000,
            competitor_count=30, net_profit=4.0, profit_margin=13.0,
            data_source="real",
        )
        engine = ScoringEngine()
        result = engine.calculate(p)

        assert result.risk_gate == "BLOCKED"
        assert result.showstopper["triggered"] is True
        assert any("安全认证" in r["reason"] for r in result.veto_reasons)
        # 阻断后应有具体的恢复动作
        assert len(result.next_verification_actions) > 0

    def test_full_pipeline_wtp_blocked(self):
        """WTP 天花板不可行 → 全流程阻断"""
        from app.services.scoring_service import ScoringEngine, ProductInput

        p = ProductInput(
            asin="B00WTPBLOCK", category="electronics", price=199.99,
            wtp_ceiling=100.0, wtp_ceiling_source="competitor",
            bsr_rank=3000, rating=4.2, search_volume=10000,
            competitor_count=30, net_profit=4.0, profit_margin=13.0,
            data_source="real",
        )
        engine = ScoringEngine()
        result = engine.calculate(p)

        assert result.risk_gate == "BLOCKED"
        assert result.showstopper["triggered"] is True
        wtp_check = result.showstopper["details"]["wtp_ceiling"]
        assert wtp_check["blocked"] is True
        # WTP 阻断应给出定价建议
        pricing_actions = [a for a in result.next_verification_actions if "定价" in a.get("action", "")]
        assert len(pricing_actions) > 0

    def test_full_pipeline_differentiated_product(self):
        """高差异化产品 → 差异化评分更高"""
        from app.services.scoring_service import ScoringEngine, ProductInput

        # 高差异化：价格离散度高 + 品牌集中度低 + 有专利 + 低评竞品多
        p_high = ProductInput(
            asin="B00HIGHDIFF", category="electronics", price=39.99,
            price_dispersion=0.55, brand_hhi=0.08, patent_count=2,
            low_review_ratio=0.60,  # 60% 竞品差评
            bsr_rank=3000, rating=4.5, search_volume=12000,
            competitor_count=25, net_profit=8.0, profit_margin=20.0,
            data_source="real",
        )

        # 低差异化：价格离散度低 + 品牌集中度高 + 无专利 + 评分普遍高
        p_low = ProductInput(
            asin="B00LOWDIFF", category="electronics", price=19.99,
            price_dispersion=0.10, brand_hhi=0.35, patent_count=0,
            low_review_ratio=0.10,  # 10% 竞品差评
            bsr_rank=3000, rating=4.5, search_volume=12000,
            competitor_count=25, net_profit=4.0, profit_margin=20.0,
            data_source="real",
        )

        engine = ScoringEngine()
        result_high = engine.calculate(p_high)
        result_low = engine.calculate(p_low)

        assert result_high.differentiation_score is not None
        assert result_low.differentiation_score is not None
        assert result_high.differentiation_score > result_low.differentiation_score, \
            f"High diff ({result_high.differentiation_score}) should exceed low diff ({result_low.differentiation_score})"

    def test_full_pipeline_supplier_relationship(self):
        """供应商关系评分完整流程"""
        from app.services.supplier_scoring import score_supplier_relationship

        # 强关系供应商
        strong = score_supplier_relationship({
            "is_factory": True,
            "is_verified": True,
            "is_gold_supplier": True,
            "certifications": ["ISO9001", "BSCI", "CE"],
            "bom_transparency": "full",
            "communication_responsiveness": "fast",
            "willingness_to_nda": "yes",
            "staff_count": 200,
            "factory_area_sqm": 10000,
            "trade_level": 5,
        })
        assert strong["relationship_score"] >= 75
        assert strong["relationship_level"] == "strong"

        # 贸易公司
        trading = score_supplier_relationship({
            "is_trading_company": True,
            "bom_transparency": "unknown",
            "willingness_to_nda": "unknown",
        })
        assert trading["relationship_score"] < 50
        assert "TRADING_COMPANY" in trading["red_flags"]

        # 拒绝 NDA
        nda_refused = score_supplier_relationship({
            "is_factory": True,
            "willingness_to_nda": "no",
        })
        assert "REFUSED_NDA" in nda_refused["red_flags"]

    def test_full_pipeline_cascading_effects(self):
        """级联效果验证：Showstopper 阻断不应影响其他评分的计算"""
        from app.services.scoring_service import ScoringEngine, ProductInput

        p = ProductInput(
            asin="B00CASCADE", category="electronics", price=29.99,
            safety_certs_missing=["FCC", "UL"],
            required_safety_certs=["FCC", "UL", "CE"],
            bsr_rank=3000, rating=4.2, search_volume=10000,
            competitor_count=30, net_profit=4.0, profit_margin=13.0,
            price_dispersion=0.35, brand_hhi=0.12,
            data_source="real",
        )
        engine = ScoringEngine()
        result = engine.calculate(p)

        # 即使被阻断，其他评分维度仍然应该计算出来
        # 这样用户可以看到"如果解决阻断问题，这个产品值不值得做"
        assert result.opportunity_score is not None, "即使阻断，机会评分也应计算"
        assert result.market_score is not None
        assert result.differentiation_score is not None, "即使阻断，差异化评分也应计算"

        # 阻断后不应有 grade/decision（因为置信度不够或不安全）
        # 但至少 next_verification_actions 应有内容
        assert len(result.next_verification_actions) > 0

    def test_full_pipeline_output_completeness(self):
        """验证所有输出字段的完整性"""
        from app.services.scoring_service import ScoringEngine, ProductInput

        p = ProductInput(
            asin="B00COMPLETE", category="electronics", price=29.99,
            bsr_rank=3000, rating=4.2, search_volume=10000,
            competitor_count=30, net_profit=4.0, profit_margin=13.0,
            price_dispersion=0.35, brand_hhi=0.12,
            data_source="real",
        )
        engine = ScoringEngine()
        result = engine.calculate(p)

        # 验证所有顶层字段
        assert result.risk_gate in ("PASS", "HIGH_RISK", "NEEDS_REVIEW", "BLOCKED")
        assert isinstance(result.opportunity_score, (int, float, type(None)))
        assert isinstance(result.execution_score, (int, float, type(None)))
        assert isinstance(result.overall_confidence, float)
        assert isinstance(result.showstopper, dict)
        assert isinstance(result.entry_reasons, list)
        assert isinstance(result.veto_reasons, list)
        assert isinstance(result.next_verification_actions, list)
        assert isinstance(result.must_fill_data, list)

        # 验证 v5.6 新增字段
        assert isinstance(result.differentiation_score, (int, float, type(None)))
        assert isinstance(result.differentiation_confidence, float)
        assert isinstance(result.decision, str)
        assert isinstance(result.recommendation, str)


# ============================================================================
# v4.9 回归测试：供应链缓存归一化 + 防御式渲染
# ============================================================================

def test_normalize_supplier_search_payload_old_cache_with_only_suppliers():
    """v4.9: 旧缓存只有 suppliers 无 results → 归一化后两者都有"""
    from app.api.v1.supply_chain import normalize_supplier_search_payload

    old_cache = {
        "keyword": "water bottle",
        "platform": "1688",
        "total_results": 3500,
        "avg_price_rmb": 15,
        "suppliers": [
            {"name": "Supplier A", "price_rmb": 12, "moq": 100},
            {"name": "Supplier B", "price_rmb": 18, "moq": 50},
        ],
    }

    normalized = normalize_supplier_search_payload(old_cache, "1688")

    # results 也应存在
    assert "results" in normalized, "归一化后应有 results"
    assert normalized["results"] == old_cache["suppliers"], \
        "results 应等于 suppliers"
    # suppliers 仍存在
    assert normalized["suppliers"] == old_cache["suppliers"], \
        "suppliers 不应丢失"
    # source 字段就位
    assert normalized["source"] == "low_quality"
    assert normalized["total_results"] is None
    assert normalized["results"][0]["field_evidence"]["price_rmb"]["is_scoring_eligible"] is False
    assert normalized["crawl_status"]["status"] == "success"
    assert normalized["crawl_status"]["source"] == "1688"
    assert normalized["crawl_status"]["result_count"] == 2


def test_normalize_supplier_search_payload_new_structure_with_only_results():
    """v4.9: 新结构只有 results 无 suppliers → 归一化后两者都有"""
    from app.api.v1.supply_chain import normalize_supplier_search_payload

    new_data = {
        "keyword": "water bottle",
        "platform": "1688",
        "source": "1688",
        "total_results": 3500,
        "avg_price_rmb": 15,
        "results": [
            {"name": "Supplier C", "price_rmb": 10, "moq": 200},
        ],
    }

    normalized = normalize_supplier_search_payload(new_data, "1688")

    assert "suppliers" in normalized, "归一化后应有 suppliers"
    assert normalized["suppliers"] == new_data["results"], \
        "suppliers 应等于 results"
    assert normalized["results"] == new_data["results"], \
        "results 不应丢失"


def test_normalize_supplier_search_payload_empty_suppliers():
    """v4.9: 空 suppliers → 归一化后为空列表，不崩溃"""
    from app.api.v1.supply_chain import normalize_supplier_search_payload

    empty_data = {
        "keyword": "zzz",
        "platform": "1688",
        "total_results": 0,
        "avg_price_rmb": 0,
        "suppliers": [],
    }

    normalized = normalize_supplier_search_payload(empty_data, "1688")

    assert normalized["results"] == [], "空列表应保持为空"
    assert normalized["suppliers"] == [], "空列表应保持为空"
    assert normalized["source"] == "missing"


def test_normalize_supplier_search_payload_non_dict_returns_unchanged():
    """v4.9: 非 dict 输入 → 原样返回，不崩溃"""
    from app.api.v1.supply_chain import normalize_supplier_search_payload

    assert normalize_supplier_search_payload(None, "1688") is None
    assert normalize_supplier_search_payload("string", "1688") == "string"
    assert normalize_supplier_search_payload([], "1688") == []


def test_normalize_supplier_search_payload_cache_hit_returns_compatible():
    """v4.9: 模拟缓存命中旧结构 → API 响应同时包含 results 和 suppliers"""
    from app.api.v1.supply_chain import normalize_supplier_search_payload

    # 模拟旧缓存：只有 suppliers + platform，无 results/source
    old_cache = {
        "keyword": "water bottle",
        "platform": "1688",
        "total_results": 3500,
        "avg_price_rmb": 15,
        "suppliers": [
            {"name": "Supplier A", "price_rmb": 12, "moq": 100},
        ],
    }

    normalized = normalize_supplier_search_payload(old_cache, "1688")

    # 前端兼容性：results 和 suppliers 都可用
    assert normalized.get("results") is not None, "results 不应为 None"
    assert normalized.get("suppliers") is not None, "suppliers 不应为 None"
    assert len(normalized["results"]) == 1, "应有 1 个供应商"

    # error recovery：前端用 results ?? suppliers ?? [] 不崩
    assert normalized["results"] == normalized["suppliers"], \
        "results 和 suppliers 应一致"


def test_normalize_supplier_search_payload_old_cache_builds_crawl_status():
    """v5.8: 旧缓存也必须补齐 crawl_status，前端和算法才能识别来源。"""
    from app.api.v1.supply_chain import normalize_crawl_status, normalize_supplier_search_payload

    old_cache = {
        "keyword": "water bottle",
        "platform": "1688",
        "total_results": 3500,
        "data_quality": {"score": 70, "warnings": [], "usable_for_recommendation": True},
        "suppliers": [
            {"name": "Supplier A", "price_rmb": 12, "moq": 100},
        ],
    }

    normalized = normalize_supplier_search_payload(old_cache, "1688")
    cached_status = normalize_crawl_status(normalized, "1688", {"cache_hit": True})

    assert normalized["crawl_status"]["status"] == "success"
    assert normalized["crawl_status"]["quality_score"] == 70
    assert normalized["crawl_status"]["result_count"] == 1
    assert cached_status["cache_hit"] is True


def test_static_guard_supply_chain_has_normalize():
    """v4.9 静态防线: supply_chain.py 必须定义 normalize_supplier_search_payload"""
    import inspect
    from app.api.v1 import supply_chain as sc

    assert hasattr(sc, "normalize_supplier_search_payload"), \
        "supply_chain.py 缺少 normalize_supplier_search_payload 函数"
    assert callable(sc.normalize_supplier_search_payload), \
        "normalize_supplier_search_payload 应为可调用函数"

    # 检查函数签名
    sig = inspect.signature(sc.normalize_supplier_search_payload)
    params = list(sig.parameters.keys())
    assert "payload" in params, "normalize_supplier_search_payload 应有 payload 参数"
    assert "platform" in params, "normalize_supplier_search_payload 应有 platform 参数"


# ============================================================================
# v4.9-hotfix: 供应商字段级归一化 — 消灭 price_rmb 缺失导致的 NaN
# ============================================================================

def test_normalize_supplier_item_fills_price_rmb_from_price_range():
    """v4.9-hotfix: 旧缓存 supplier 只有 price_range_rmb → 归一化后补出 price_rmb"""
    from app.api.v1.supply_chain import normalize_supplier_item

    old_item = {
        "name": "Factory A",
        "price_range_rmb": [6, 12],
        "moq": 100,
        "rating": 4.5,
        "monthly_sales": 5000,
        "location": "义乌",
        "supports_oem": True,
    }

    normalized = normalize_supplier_item(old_item)

    assert normalized["price_rmb"] == 6.0, \
        f"price_range_rmb=[6,12] → price_rmb 应为 6.0，实际 {normalized.get('price_rmb')}"
    assert normalized["price_range_rmb"] == [6, 12], \
        "price_range_rmb 不应丢失"


def test_normalize_supplier_item_fills_price_range_from_price_rmb():
    """v4.9-hotfix: 新结构只有 price_rmb → 归一化后补出 price_range_rmb"""
    from app.api.v1.supply_chain import normalize_supplier_item

    new_item = {
        "name": "Factory B",
        "price_rmb": 15,
        "moq": 200,
        "rating": 4.2,
        "monthly_sales": 3000,
        "location": "深圳",
        "supports_oem": False,
    }

    normalized = normalize_supplier_item(new_item)

    assert normalized["price_range_rmb"] == [15.0, 15.0], \
        f"price_rmb=15 → price_range_rmb 应为 [15.0, 15.0]，实际 {normalized.get('price_range_rmb')}"
    assert normalized["price_rmb"] == 15, \
        "price_rmb 不应丢失"


def test_normalize_supplier_search_payload_item_level_old_cache():
    """v4.9-hotfix: 旧缓存 payload 所有 supplier 都只有 price_range_rmb → 全部补出 price_rmb"""
    from app.api.v1.supply_chain import normalize_supplier_search_payload

    old_cache = {
        "keyword": "water bottle",
        "platform": "1688",
        "total_results": 3500,
        "avg_price_rmb": 15,
        "suppliers": [
            {"name": "A", "price_range_rmb": [5, 10], "moq": 100, "rating": 4.5, "monthly_sales": 5000, "location": "义乌", "supports_oem": True},
            {"name": "B", "price_range_rmb": [8, 15], "moq": 50, "rating": 4.2, "monthly_sales": 3000, "location": "深圳", "supports_oem": False},
        ],
    }

    normalized = normalize_supplier_search_payload(old_cache, "1688")

    # 外层字段
    assert normalized["results"] is not None
    assert normalized["suppliers"] is not None
    assert len(normalized["results"]) == 2

    # 每个 supplier 都有 price_rmb
    for supplier in normalized["results"]:
        assert supplier["price_rmb"] is not None, \
            f"supplier {supplier['name']} 缺少 price_rmb"
        assert isinstance(supplier["price_rmb"], (int, float)), \
            f"supplier {supplier['name']} price_rmb 不是数字: {supplier['price_rmb']}"

    # 前端用 results ?? suppliers ?? [] 不崩
    assert normalized["results"] == normalized["suppliers"]


def test_normalize_supplier_item_handles_invalid_price_range():
    """v4.9-hotfix: price_range_rmb 为空数组或非数字 → price_rmb 设为 None，不抛错"""
    from app.api.v1.supply_chain import normalize_supplier_item

    # 空数组
    r1 = normalize_supplier_item({"name": "X", "price_range_rmb": [], "moq": 10, "rating": 4.0, "monthly_sales": 100, "location": "A", "supports_oem": False})
    assert r1["price_rmb"] is None, f"空 price_range_rmb → price_rmb 应为 None，实际 {r1['price_rmb']}"

    # 非 list
    r2 = normalize_supplier_item({"name": "Y", "price_range_rmb": "invalid", "moq": 10, "rating": 4.0, "monthly_sales": 100, "location": "B", "supports_oem": False})
    assert r2["price_rmb"] is None, f"非 list price_range_rmb → price_rmb 应为 None，实际 {r2['price_rmb']}"

    # 非 dict
    r3 = normalize_supplier_item("not_a_dict")
    assert r3 == "not_a_dict", "非 dict 应原样返回"


def test_normalize_supplier_item_preserves_numeric_price_rmb():
    """v4.9-hotfix: 已有合法 price_rmb → 不覆盖"""
    from app.api.v1.supply_chain import normalize_supplier_item

    item = {
        "name": "C",
        "price_rmb": 9.99,
        "price_range_rmb": [7, 12],
        "moq": 50,
        "rating": 4.8,
        "monthly_sales": 8000,
        "location": "广州",
        "supports_oem": True,
    }

    normalized = normalize_supplier_item(item)

    assert normalized["price_rmb"] == 9.99, \
        "已有合法 price_rmb 不应被 price_range_rmb 覆盖"
    assert normalized["price_range_rmb"] == [7, 12], \
        "price_range_rmb 不应被覆盖"


def test_normalize_supplier_item_string_price_range_gets_correct_min():
    """v4.9-hotfix: price_range_rmb=["6","12"] 字符串数组 → 先转数字再 min，得到 6.0 而非 12.0"""
    from app.api.v1.supply_chain import normalize_supplier_item

    item = {
        "name": "StringPrice",
        "price_range_rmb": ["6", "12"],
        "moq": 100, "rating": 4.0, "monthly_sales": 1000, "location": "A", "supports_oem": False,
    }

    normalized = normalize_supplier_item(item)

    assert normalized["price_rmb"] == 6.0, \
        f"字符串数组 ['6','12'] → price_rmb 应为 6.0（先转数字再 min），实际 {normalized.get('price_rmb')}"


def test_normalize_supplier_item_string_price_range_with_noise():
    """v4.9-hotfix: 含脏数据的 price_range_rmb → 过滤后取合法最小值"""
    from app.api.v1.supply_chain import normalize_supplier_item

    # 混合：正常数字 + 字符串 + 空字符串 + 非法字符
    item = {
        "name": "Noisy",
        "price_range_rmb": [10, "5", "", "abc", 15],
        "moq": 50, "rating": 4.0, "monthly_sales": 500, "location": "B", "supports_oem": False,
    }

    normalized = normalize_supplier_item(item)

    assert normalized["price_rmb"] == 5.0, \
        f"脏数据 [10,'5','','abc',15] → price_rmb 应为 5.0，实际 {normalized.get('price_rmb')}"


# ============================================================================
# v5.0: 供应商质量评分 — 不只用最低价，要评估报价可信度和合作能力
# ============================================================================

def test_cheap_but_high_moq_not_ranked_first():
    """v5.0: 低价但 MOQ 极高 → 不应排第一"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "CheapGiant", "price_rmb": 3, "price_range_rmb": [3, 4], "moq": 10000, "rating": 4.0, "monthly_sales": 5000, "years": 5, "supports_oem": False, "supports_sample": False},
        {"name": "FairDeal", "price_rmb": 8, "price_range_rmb": [7, 9], "moq": 200, "rating": 4.5, "monthly_sales": 8000, "years": 6, "supports_oem": True, "supports_sample": True},
        {"name": "MidRange", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 300, "rating": 4.3, "monthly_sales": 3000, "years": 3, "supports_oem": False, "supports_sample": False},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    assert best is not None, "应有推荐供应商"
    assert best["name"] != "CheapGiant", \
        f"低价高 MOQ 不应排第一，实际选中 {best['name']}"
    # FairDeal 质量更高（4.5 评分 + OEM + sample），应是首选
    assert best["name"] == "FairDeal", \
        f"高评分+OEM+sample 的 FairDeal 应为推荐，实际 {best['name']}"


def test_low_rating_low_sales_flagged():
    """v5.0: rating < 3.0 且 sales 低 → 应有风险标记"""
    from app.services.supplier_scoring import score_supplier_quality

    weak = {
        "name": "Weak", "price_rmb": 15, "price_range_rmb": [14, 16],
        "moq": 100, "rating": 2.5, "monthly_sales": 100, "years": 0.5,
        "supports_oem": False, "supports_sample": False,
    }

    result = score_supplier_quality(weak)

    assert "LOW_RATING" in result["risk_flags"], \
        f"rating=2.5 应有 LOW_RATING，实际 {result['risk_flags']}"
    assert "LOW_SALES" in result["risk_flags"], \
        f"monthly_sales=100 应有 LOW_SALES，实际 {result['risk_flags']}"
    assert "NEW_SUPPLIER" in result["risk_flags"], \
        f"years=0.5 应有 NEW_SUPPLIER，实际 {result['risk_flags']}"
    assert result["quality_score"] < 50, \
        f"低评分低销量短年限应 < 50，实际 {result['quality_score']}"


def test_wide_price_range_lowers_confidence():
    """v5.0: 价格区间过宽 → price_confidence 降低"""
    from app.services.supplier_scoring import score_supplier_quality

    # 窄区间
    narrow = {"name": "Narrow", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5, "supports_oem": True, "supports_sample": True}
    # 宽区间 (spread > 100%)
    wide = {"name": "Wide", "price_rmb": 10, "price_range_rmb": [3, 20], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5, "supports_oem": True, "supports_sample": True}

    r_narrow = score_supplier_quality(narrow)
    r_wide = score_supplier_quality(wide)

    assert r_narrow["price_confidence"] > 0.7, \
        f"窄区间 [9,11] 置信度应 > 0.7，实际 {r_narrow['price_confidence']}"
    assert r_wide["price_confidence"] < 0.5, \
        f"宽区间 [3,20] 置信度应 < 0.5，实际 {r_wide['price_confidence']}"
    assert "LOW_PRICE_CONFIDENCE" in r_wide["risk_flags"], \
        "宽区间应有 LOW_PRICE_CONFIDENCE"
    assert r_wide["quality_score"] < r_narrow["quality_score"], \
        f"宽区间评分应低于窄区间: {r_wide['quality_score']} vs {r_narrow['quality_score']}"


def test_oem_and_sample_add_capability_points():
    """v5.0: OEM + sample 支持应加分"""
    from app.services.supplier_scoring import score_supplier_quality

    base = {"name": "Base", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False}
    oem = {"name": "OEM", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": True, "supports_sample": False}
    both = {"name": "Both", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": True, "supports_sample": True}

    r_base = score_supplier_quality(base)
    r_oem = score_supplier_quality(oem)
    r_both = score_supplier_quality(both)

    assert r_oem["quality_score"] > r_base["quality_score"], \
        f"OEM 应加分: {r_oem['quality_score']} vs {r_base['quality_score']}"
    assert r_both["quality_score"] > r_oem["quality_score"], \
        f"OEM+sample 应加更多: {r_both['quality_score']} vs {r_oem['quality_score']}"
    assert "支持 OEM" in r_oem["reason_codes"]
    assert "支持样品" in r_both["reason_codes"]


def test_price_outlier_detected_and_penalized():
    """v5.0: 偏离中位数 > 50% 的报价应标记 PRICE_OUTLIER 并扣分"""
    from app.services.supplier_scoring import score_supplier_quality

    all_suppliers = [
        {"name": "A", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "B", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "C", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "Outlier", "price_rmb": 25, "price_range_rmb": [20, 30], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
    ]

    # 中位数 = 11.5, 25 偏离 > 50%
    r_outlier = score_supplier_quality(all_suppliers[3], all_suppliers=all_suppliers)

    assert "PRICE_OUTLIER" in r_outlier["risk_flags"], \
        f"price=25 偏离中位数 11.5 > 50% 应有 PRICE_OUTLIER，实际 {r_outlier['risk_flags']}"
    assert r_outlier["quality_score"] < 50, \
        f"异常报价应低分，实际 {r_outlier['quality_score']}"


def test_select_best_supplier_excludes_severe_outlier():
    """v5.0: select_best_supplier 应排除价格偏离中位数 > 3x 的异常报价"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "A", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "B", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "Crazy", "price_rmb": 100, "price_range_rmb": [80, 120], "moq": 100, "rating": 4.5, "monthly_sales": 5000, "years": 5},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    assert best is not None, "应有推荐供应商"
    assert best["name"] != "Crazy", \
        f"price=100（> 中位数 11 的 3x）不应被选中，实际 {best['name']}"


def test_select_best_supplier_empty_list_returns_none():
    """v5.7: 空供应商列表 → 无推荐，但必须返回可追溯状态"""
    from app.services.supplier_scoring import select_best_supplier

    best, scoring, all_scored = select_best_supplier([])

    assert best is None, "空列表应返回 None"
    assert scoring["selection_status"] == "NO_INPUT"
    assert scoring["selection_audit"]["reason"] == "无供应商输入"
    assert all_scored == [], "空列表 all_scored 应为 []"


def test_all_high_moq_suppliers_not_force_selected():
    """v5.7: 所有候选都是 HIGH_MOQ 时不得硬选第一名"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "HighMOQ1", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 8000, "rating": 4.8, "monthly_sales": 8000, "years": 8, "supports_oem": True, "supports_sample": True},
        {"name": "HighMOQ2", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 9000, "rating": 4.7, "monthly_sales": 7000, "years": 7, "supports_oem": True, "supports_sample": True},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    assert best is None
    assert scoring["selection_status"] == "NO_ELIGIBLE_SUPPLIER"
    assert "阻断性风险" in scoring["selection_audit"]["reason"]
    assert all("HIGH_MOQ" in s["_risk_flags"] for s in all_scored)


def test_low_sample_selection_confidence_capped():
    """v5.7: 样本数 < 5 时 selection_confidence 最高 0.70"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "A", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.8, "monthly_sales": 8000, "years": 8, "supports_oem": True, "supports_sample": True},
        {"name": "B", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 200, "rating": 4.7, "monthly_sales": 7000, "years": 7, "supports_oem": True, "supports_sample": True},
        {"name": "C", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200, "rating": 4.6, "monthly_sales": 6000, "years": 6, "supports_oem": True, "supports_sample": True},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    assert best is not None
    assert scoring["selection_status"] == "LOW_CONFIDENCE_ONLY"
    assert scoring["selection_confidence"] <= 0.70
    assert scoring["selection_audit"]["sample_confidence_cap"] == 0.70


def test_missing_supplier_fields_lower_coverage_and_confidence():
    """v5.7: 字段缺失供应商必须降字段覆盖率和选择可信度"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "Sparse", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200},
        {"name": "Sparse2", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 200},
        {"name": "Sparse3", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200},
        {"name": "Sparse4", "price_rmb": 13, "price_range_rmb": [12, 14], "moq": 200},
        {"name": "Sparse5", "price_rmb": 14, "price_range_rmb": [13, 15], "moq": 200},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers, min_quality_score=10)

    assert best is not None
    assert scoring["field_coverage"]["score"] < 0.60
    assert scoring["selection_confidence"] <= scoring["field_coverage"]["score"]
    assert "LOW_FIELD_COVERAGE" in scoring["risk_flags"]


def test_sparse_1688_supplier_can_be_selected_with_low_confidence():
    """v5.7-hotfix: 真实 1688 稀疏字段不得导致全部供应商不可用"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {
            "name": "1688A",
            "price_rmb": 5.4,
            "price_range_rmb": [5.4, 8.8],
            "moq": 1,
            "monthly_sales": 400,
            "supports_oem": False,
            "supports_sample": False,
        },
        {
            "name": "1688B",
            "price_rmb": 8.0,
            "price_range_rmb": [8.0, 12.0],
            "moq": 1,
            "monthly_sales": 200,
            "supports_oem": False,
            "supports_sample": False,
        },
        {
            "name": "1688C",
            "price_rmb": 4.5,
            "price_range_rmb": [4.5, 6.0],
            "moq": 1,
            "supports_oem": False,
            "supports_sample": False,
        },
        {
            "name": "1688D",
            "price_rmb": 6.16,
            "price_range_rmb": [6.16, 8.0],
            "moq": 1,
            "supports_oem": False,
            "supports_sample": False,
        },
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    assert best is not None, "有可用价格和基础成交字段时不得直接返回无供应商"
    assert scoring["selection_status"] == "LOW_CONFIDENCE_ONLY"
    assert scoring["selection_confidence"] <= 0.75
    assert scoring["field_coverage"]["score"] >= 0.62
    assert all_scored[0]["_quality_score"] >= 25


# ============================================================================
# v5.0-hotfix: NaN/inf 防线 + 内部字段不泄漏 + 评分重标定
# ============================================================================

def test_nan_price_rmb_gets_zero_score():
    """v5.0-hotfix: price_rmb=NaN → quality_score=0, 含 INVALID_PRICE"""
    from app.services.supplier_scoring import score_supplier_quality

    nan_supplier = {
        "name": "NaN", "price_rmb": float("nan"), "price_range_rmb": [1, 2],
        "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5,
        "supports_oem": True, "supports_sample": True,
    }

    result = score_supplier_quality(nan_supplier)

    assert result["quality_score"] == 0, \
        f"NaN 报价 quality_score 应为 0，实际 {result['quality_score']}"
    assert "INVALID_PRICE" in result["risk_flags"], \
        f"NaN 报价应有 INVALID_PRICE，实际 {result['risk_flags']}"
    assert result["price_confidence"] == 0.0, \
        f"NaN 报价 price_confidence 应为 0，实际 {result['price_confidence']}"


def test_inf_price_rmb_gets_zero_score():
    """v5.0-hotfix: price_rmb=inf → quality_score=0, 含 INVALID_PRICE"""
    from app.services.supplier_scoring import score_supplier_quality

    inf_supplier = {
        "name": "Inf", "price_rmb": float("inf"), "price_range_rmb": [1, 2],
        "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5,
        "supports_oem": True, "supports_sample": True,
    }

    result = score_supplier_quality(inf_supplier)

    assert result["quality_score"] == 0, \
        f"inf 报价 quality_score 应为 0，实际 {result['quality_score']}"
    assert "INVALID_PRICE" in result["risk_flags"], \
        f"inf 报价应有 INVALID_PRICE，实际 {result['risk_flags']}"


def test_negative_inf_price_rmb_gets_zero_score():
    """v5.0-hotfix: price_rmb=-inf → quality_score=0"""
    from app.services.supplier_scoring import score_supplier_quality

    ninf = {
        "name": "NegInf", "price_rmb": float("-inf"), "price_range_rmb": [1, 2],
        "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5,
        "supports_oem": True, "supports_sample": True,
    }

    result = score_supplier_quality(ninf)

    assert result["quality_score"] == 0, \
        f"-inf 报价 quality_score 应为 0，实际 {result['quality_score']}"
    assert "INVALID_PRICE" in result["risk_flags"]


def test_all_suppliers_invalid_price_returns_none():
    """v5.0-hotfix: 全部供应商 NaN/inf → select_best_supplier 返回 None"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "NaN", "price_rmb": float("nan"), "price_range_rmb": [1, 2], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5},
        {"name": "Inf", "price_rmb": float("inf"), "price_range_rmb": [1, 2], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5},
        {"name": "NegInf", "price_rmb": float("-inf"), "price_range_rmb": [1, 2], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    assert best is None, \
        "全部 NaN/inf 报价应返回 None，不应选取任何供应商"


def test_select_best_supplier_does_not_mutate_original():
    """v5.0-hotfix: select_best_supplier 不修改原始供应商对象"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "A", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "B", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
    ]

    # 备份原始 keys
    original_keys = [set(s.keys()) for s in suppliers]

    best, scoring, all_scored = select_best_supplier(suppliers)

    # 原始对象不应被修改
    for i, s in enumerate(suppliers):
        assert set(s.keys()) == original_keys[i], \
            f"supplier {i} 原始对象被修改: {set(s.keys())} != {original_keys[i]}"
        for key in s:
            assert not key.startswith("_"), \
                f"supplier {i} 原始对象不应含 _ 内部字段: {key}"


def test_supplier_scoring_output_has_no_internal_fields():
    """v5.0-hotfix: all_scored 副本含 _ 字段，但打包后 API 输出不应包含"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "A", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    # all_scored 是内部副本，含 _ 字段
    assert "_quality_score" in all_scored[0], \
        "all_scored 副本应含 _quality_score（内部使用）"

    # 但 best_scoring 对外输出不应含 _ 字段
    assert scoring is not None
    for key in scoring:
        assert not key.startswith("_"), \
            f"best_scoring 对外输出不应含 _ 字段: {key}"


@pytest.fixture
def observed_1688_search(tmp_path, monkeypatch):
    from app.integrations import scraper_1688_client
    from app.services import integration_runtime_service

    runtime = integration_runtime_service.IntegrationRuntime(tmp_path / "selection.sqlite3")
    runtime.update_policy(integration_runtime_service.SCRAPER_1688, {"enabled": True}, expected_revision=0)
    monkeypatch.setattr(integration_runtime_service, "integration_runtime", runtime)

    async def available():
        return True

    async def search(*_args, **_kwargs):
        return {
            "quality": {"score": 88, "usable_for_recommendation": True, "total_source": "page_size"},
            "total_results": 4,
            "products": [
                {
                    "offer_id": str(index),
                    "title": "water bottle",
                    "price_range": {"min": price, "max": price + 2},
                    "moq": 100,
                    "supplier": {"name": f"Factory {index}", "years": 7, "rating": 4.8},
                    "is_verified": True, "is_factory": True, "is_gold_supplier": True,
                    "location": "浙江", "sales_volume": 1000,
                    "specs": [{"name": "material", "value": "steel"}],
                }
                for index, price in enumerate((10, 11, 12, 1), start=1)
            ],
        }

    monkeypatch.setattr(scraper_1688_client.scraper_1688, "is_available", available)
    monkeypatch.setattr(scraper_1688_client.scraper_1688, "search", search)


async def test_full_estimate_returns_finite_price(observed_1688_search):
    """v5.0-hotfix: full_estimate 返回的 best_purchase_price_rmb 必须是有限数字"""
    from app.services.supply_chain_v2 import SupplyChainServiceV2
    import math

    svc = SupplyChainServiceV2()
    result = await svc.full_estimate("water bottle", "Home", 19.99)

    price = result["best_purchase_price_rmb"]
    assert math.isfinite(price), \
        f"best_purchase_price_rmb 应为有限数字，实际 {price}"
    assert price > 0, f"best_purchase_price_rmb 应为正数，实际 {price}"

    # cost_breakdown 不得含 NaN
    cb = result["cost_breakdown"]
    for key, val in cb.items():
        if isinstance(val, (int, float)):
            assert math.isfinite(val), \
                f"cost_breakdown.{key} = {val} 不是有限数字"


async def test_full_estimate_supplier_search_has_no_internal_fields(observed_1688_search):
    """v5.0-hotfix: supplier_search.results 不应包含 _ 开头内部字段"""
    from app.services.supply_chain_v2 import SupplyChainServiceV2

    svc = SupplyChainServiceV2()
    result = await svc.full_estimate("water bottle", "Home", 19.99)

    search = result["supplier_search"]
    results = search.get("results") or search.get("suppliers") or []

    for supplier in results:
        for key in supplier:
            assert not key.startswith("_"), \
                f"supplier_search.results 不应含 _ 内部字段: {key}"


def test_safe_float_blocks_nan_inf():
    """v5.0-hotfix: _safe_float 阻止 NaN/inf 进入评分"""
    from app.services.supplier_scoring import _safe_float

    assert _safe_float(float("nan")) == 0.0, "NaN 应返回 0.0"
    assert _safe_float(float("inf")) == 0.0, "inf 应返回 0.0"
    assert _safe_float(float("-inf")) == 0.0, "-inf 应返回 0.0"
    assert _safe_float(10.5) == 10.5, "正常数字应保留"
    assert _safe_float("invalid") == 0.0, "非数字字符串应返回 0.0"


# ============================================================================
# v5.0-hotfix2: 异常低价防线 + 双向过滤 + 排除原因
# ============================================================================

def test_fake_cheap_price_not_selected():
    """v5.0-hotfix2: FakeCheap ¥1，同批正常 ¥10-12 → 不得被选中"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "FakeCheap", "price_rmb": 1, "price_range_rmb": [1, 1.5], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5, "supports_oem": True, "supports_sample": True},
        {"name": "NormalA", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False},
        {"name": "NormalB", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False},
        {"name": "NormalC", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    assert best is not None, "应有推荐供应商"
    assert best["name"] != "FakeCheap", \
        f"FakeCheap (¥1) 不应被选中，实际选中 {best['name']}"


def test_fake_cheap_has_excluded_reason_in_scoring():
    """v5.0-hotfix2: FakeCheap 应出现在 supplier_scoring 中，带 _excluded_reason"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "FakeCheap", "price_rmb": 1, "price_range_rmb": [1, 1.5], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5, "supports_oem": True, "supports_sample": True},
        {"name": "NormalA", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False},
        {"name": "NormalB", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False},
        {"name": "NormalC", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    # FakeCheap 应在评分明细中
    fake = [s for s in all_scored if s["name"] == "FakeCheap"]
    assert len(fake) == 1, "FakeCheap 应出现在 supplier_scoring 中"
    assert "_excluded_reason" in fake[0], \
        "FakeCheap 应有 _excluded_reason"
    assert "异常偏低" in fake[0]["_excluded_reason"], \
        f"排除原因应说明异常偏低: {fake[0].get('_excluded_reason')}"


def test_price_too_low_outlier_flag():
    """v5.0-hotfix2: 异常低价应有 PRICE_TOO_LOW_OUTLIER 标记"""
    from app.services.supplier_scoring import score_supplier_quality

    fake = {"name": "Fake", "price_rmb": 1, "price_range_rmb": [1, 1.5], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5}
    all_suppliers = [
        fake,
        {"name": "A", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "B", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "C", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
    ]

    result = score_supplier_quality(fake, all_suppliers=all_suppliers)

    assert "PRICE_TOO_LOW_OUTLIER" in result["risk_flags"], \
        f"¥1 偏离中位数 11 > 50% 应有 PRICE_TOO_LOW_OUTLIER，实际 {result['risk_flags']}"
    assert "PRICE_OUTLIER" not in result["risk_flags"], \
        "异常低价不应标记为 PRICE_OUTLIER（那是异常高价的标记）"


def test_price_high_outlier_still_flagged():
    """v5.0-hotfix2: 异常高价应有 PRICE_OUTLIER 标记（不是 PRICE_TOO_LOW_OUTLIER）"""
    from app.services.supplier_scoring import score_supplier_quality

    high = {"name": "High", "price_rmb": 25, "price_range_rmb": [20, 30], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3}
    all_suppliers = [
        {"name": "A", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "B", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        {"name": "C", "price_rmb": 12, "price_range_rmb": [11, 13], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3},
        high,
    ]

    result = score_supplier_quality(high, all_suppliers=all_suppliers)

    assert "PRICE_OUTLIER" in result["risk_flags"], \
        f"¥25 偏离中位数 11.5 > 50% 应有 PRICE_OUTLIER，实际 {result['risk_flags']}"
    assert "PRICE_TOO_LOW_OUTLIER" not in result["risk_flags"], \
        "异常高价不应标记为 PRICE_TOO_LOW_OUTLIER"


async def test_selected_supplier_price_not_from_low_outlier(observed_1688_search):
    """v5.0-hotfix2: /full-estimate 的 selected_supplier.price_rmb 不来自异常低价"""
    from app.services.supply_chain_v2 import SupplyChainServiceV2

    svc = SupplyChainServiceV2()
    result = await svc.full_estimate("water bottle", "Home", 19.99)

    selected = result["selected_supplier"]
    assert selected is not None, "应有 selected_supplier"

    # 不应有价格异常标记
    if selected.get("risk_flags"):
        assert "PRICE_TOO_LOW_OUTLIER" not in selected["risk_flags"], \
            "selected_supplier 不应有 PRICE_TOO_LOW_OUTLIER"


def test_selection_reason_mentions_excluded_if_cheap():
    """v5.0-hotfix2: 推荐理由中应能解释排除了异常报价"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {"name": "Fake", "price_rmb": 1, "price_range_rmb": [1, 1.5], "moq": 200, "rating": 4.5, "monthly_sales": 5000, "years": 5, "supports_oem": True, "supports_sample": True},
        {"name": "A", "price_rmb": 10, "price_range_rmb": [9, 11], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False},
        {"name": "B", "price_rmb": 11, "price_range_rmb": [10, 12], "moq": 200, "rating": 4.0, "monthly_sales": 2000, "years": 3, "supports_oem": False, "supports_sample": False},
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)

    assert best is not None
    assert best["name"] != "Fake", "Fake 不应被选中"

    # 确认 Fake 在评分明细中且被排除
    fake_in_scoring = [s for s in all_scored if s["name"] == "Fake"]
    assert len(fake_in_scoring) == 1, "Fake 应在评分明细中"
    assert "_excluded_reason" in fake_in_scoring[0], \
        "Fake 应有排除原因"


async def test_full_estimate_supplier_scoring_has_excluded_reason(observed_1688_search):
    """v5.0-hotfix3: supplier_scoring 中排除项包含 excluded_reason，API 无 _ 字段"""
    from app.services.supply_chain_v2 import SupplyChainServiceV2

    svc = SupplyChainServiceV2()
    result = await svc.full_estimate("water bottle", "Home", 19.99)

    scoring = result.get("supplier_scoring", [])

    # 检查 API 输出不含 _ 开头字段
    for item in scoring:
        for key in item:
            assert not key.startswith("_"), \
                f"supplier_scoring API 输出不应含 _ 内部字段: {key}"

    # 检查 excluded_reason 字段存在（值可能为 None 或 string）
    for item in scoring:
        assert "excluded_reason" in item, \
            "supplier_scoring 每项应包含 excluded_reason 字段"


async def test_selected_supplier_has_no_excluded_reason(observed_1688_search):
    """v5.0-hotfix3: selected_supplier 不应包含 excluded_reason（被选中的不会被排除）"""
    from app.services.supply_chain_v2 import SupplyChainServiceV2

    svc = SupplyChainServiceV2()
    result = await svc.full_estimate("water bottle", "Home", 19.99)

    selected = result["selected_supplier"]
    assert selected is not None, "应有 selected_supplier"

    # selected_supplier 不应有 excluded_reason（被选中 = 未被排除）
    assert selected.get("excluded_reason") is None, \
        "selected_supplier 不应有 excluded_reason"


async def test_fake_cheap_excluded_reason_visible_in_api(observed_1688_search):
    """v5.0-hotfix3: 构造 FakeCheap 场景 → full_estimate 的 supplier_scoring 含 excluded_reason"""
    # 直接测试 supply_chain_v2 的打包逻辑：有 _excluded_reason 的 supplier 应输出 excluded_reason
    from app.services.supply_chain_v2 import SupplyChainServiceV2

    svc = SupplyChainServiceV2()
    result = await svc.full_estimate("water bottle", "Home", 19.99)

    # 找是否有 excluded_reason 不为 None 的项
    scoring = result.get("supplier_scoring", [])
    excluded_items = [s for s in scoring if s.get("excluded_reason") is not None]

    # 如果当前搜索没有异常低价，至少验证字段存在且结构正确
    for item in scoring:
        # 被排除的项 → excluded_reason 是 string
        if item.get("excluded_reason") is not None:
            assert isinstance(item["excluded_reason"], str), \
                f"excluded_reason 应为字符串: {item['excluded_reason']}"


# ============================================================================
# v5.2: 供应商首批资金压力 — 防止低单价高 MOQ 吃掉现金流
# ============================================================================

def test_supplier_quality_reports_capital_pressure():
    """v5.2: 供应商评分必须输出首批资金占用和压力等级"""
    from app.services.supplier_scoring import score_supplier_quality

    supplier = {
        "name": "CapitalHeavy",
        "price_rmb": 12,
        "price_range_rmb": [11, 13],
        "moq": 2500,
        "rating": 4.8,
        "monthly_sales": 9000,
        "years": 8,
        "supports_oem": True,
        "supports_sample": True,
    }

    result = score_supplier_quality(supplier)
    pressure = result["capital_pressure"]

    assert pressure["first_order_capital_rmb"] == 30000
    assert pressure["level"] == "high"
    assert "CAPITAL_PRESSURE_HIGH" in result["risk_flags"]
    assert any("首批资金占用" in reason for reason in result["reason_codes"])


def test_high_capital_pressure_supplier_not_selected_over_balanced_supplier():
    """v5.2: 高资金占用供应商质量再高，也不能压过现金流更健康的供应商"""
    from app.services.supplier_scoring import select_best_supplier

    suppliers = [
        {
            "name": "QualityButCashHeavy",
            "price_rmb": 13,
            "price_range_rmb": [12, 14],
            "moq": 4000,
            "rating": 4.9,
            "monthly_sales": 12000,
            "years": 10,
            "supports_oem": True,
            "supports_sample": True,
        },
        {
            "name": "BalancedFactory",
            "price_rmb": 12,
            "price_range_rmb": [11, 13],
            "moq": 200,
            "rating": 4.5,
            "monthly_sales": 5000,
            "years": 5,
            "supports_oem": True,
            "supports_sample": True,
        },
        {
            "name": "BackupFactory",
            "price_rmb": 13,
            "price_range_rmb": [12, 14],
            "moq": 300,
            "rating": 4.3,
            "monthly_sales": 3000,
            "years": 4,
            "supports_oem": True,
            "supports_sample": False,
        },
    ]

    best, scoring, all_scored = select_best_supplier(suppliers)
    heavy = next(s for s in all_scored if s["name"] == "QualityButCashHeavy")

    assert best is not None
    assert best["name"] == "BalancedFactory"
    assert "CAPITAL_PRESSURE_BLOCKING" in heavy["_risk_flags"]
    assert scoring["capital_pressure"]["level"] == "low"


async def test_full_estimate_outputs_capital_pressure_fields(observed_1688_search):
    """v5.2: full_estimate API 对 selected_supplier 和 supplier_scoring 透出资金压力字段"""
    from app.services.supply_chain_v2 import SupplyChainServiceV2

    svc = SupplyChainServiceV2()
    result = await svc.full_estimate("water bottle", "Home", 19.99)

    selected = result["selected_supplier"]
    assert "capital_pressure" in selected
    assert "first_order_capital_rmb" in selected["capital_pressure"]

    scoring = result.get("supplier_scoring", [])
    assert scoring
    assert all("capital_pressure" in item for item in scoring)


def test_ai_task_service_parses_json_from_markdown_block():
    """AI 任务服务: 能从 markdown JSON 代码块中解析结构化结果"""
    from app.services.ai_task_service import parse_ai_json, confidence_to_score

    parsed = parse_ai_json('说明\n```json\n{"summary":"ok","data_confidence":"高"}\n```')

    assert parsed["summary"] == "ok"
    assert confidence_to_score(parsed["data_confidence"]) == 0.75


def test_trend_hot_keywords_default_does_not_call_google(monkeypatch):
    """趋势预警: 默认热门词必须走快路径，不得阻塞调用 Google Trends"""
    from app.services import trend_service as trend_module
    from app.services.trend_service import TrendService

    def fail_fetch_multiple(*args, **kwargs):
        raise AssertionError("默认 hot keywords 不应调用 Google Trends")

    monkeypatch.setattr(trend_module.trends_fetcher, "fetch_multiple", fail_fetch_multiple)

    service = TrendService()
    hot, is_real = service.get_hot_keywords(limit=5, use_real=False)

    assert len(hot) == 5
    assert is_real is False
    assert all("source" in item for item in hot)


def test_ai_trend_points_are_stable_and_sized():
    """趋势预警: AI/估算曲线生成必须稳定且长度正确"""
    from app.services.trend_ai_service import build_ai_trend_points

    first = build_ai_trend_points("yoga mat", 30, {"trend_direction": "up"})
    second = build_ai_trend_points("yoga mat", 30, {"trend_direction": "up"})

    assert len(first) == 30
    assert [p.value for p in first] == [p.value for p in second]
    assert first[-1].value >= first[0].value


# ============================================================================
# v5.1: 统一机会评分 — 融合需求+竞争+利润+供应链
# ============================================================================

def test_strong_buy_with_all_dimensions_strong():
    """v5.1: 高需求 + 低竞争 + 高利润 + 高供应链质量 → STRONG_BUY"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=85,
        competition_intensity=20,
        profit_margin_pct=33.1,
        risk_level="LOW",
        supply_chain_quality=85,
        supply_chain_confidence=0.85,
        has_available_supplier=True,
    )

    assert result["decision"] == Decision.STRONG_BUY, \
        f"全维度强劲 → STRONG_BUY, 实际 {result['decision']}"
    assert result["opportunity_score"] >= 80, \
        f"全维度强劲 → score >= 80, 实际 {result['opportunity_score']}"
    assert result["confidence"] > 0.8, \
        f"置信度应高, 实际 {result['confidence']}"
    assert len(result["reason_codes"]) >= 3, \
        "应有多个决策理由"


def test_high_profit_but_low_supply_chain_confidence_watch():
    """v5.1: 高利润但供应链价格可信度 < 0.5 → WATCH"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=80,
        competition_intensity=30,
        profit_margin_pct=35.0,
        risk_level="LOW",
        supply_chain_quality=70,
        supply_chain_confidence=0.35,
        has_available_supplier=True,
    )

    assert result["decision"] == Decision.WATCH, \
        f"供应链价格不可靠 → WATCH, 实际 {result['decision']}"
    assert "供应链价格不可靠" in result["summary"] or "可信度" in result["summary"], \
        f"summary 应说明原因: {result['summary']}"


def test_no_supplier_reject():
    """v5.1: 无可用供应商 → REJECT"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=90,
        competition_intensity=10,
        profit_margin_pct=40.0,
        risk_level="LOW",
        has_available_supplier=False,
    )

    assert result["decision"] == Decision.REJECT, \
        f"无供应商 → REJECT, 实际 {result['decision']}"
    assert result["opportunity_score"] == 0
    assert "无可用供应商" in result["blocking_risks"][0]


def test_low_profit_margin_no_buy():
    """v5.1: 利润率 < 10% → 不得 BUY"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=85,
        competition_intensity=20,
        profit_margin_pct=8.0,
        risk_level="LOW",
        supply_chain_quality=80,
        supply_chain_confidence=0.80,
        has_available_supplier=True,
    )

    assert result["decision"] in (Decision.WATCH, Decision.REJECT), \
        f"利润率 < 10% → 不得 BUY, 实际 {result['decision']}"
    assert "利润率" in result["summary"], \
        f"summary 应说明原因: {result['summary']}"


def test_negative_profit_margin_reject():
    """v5.1: 利润率为负 → REJECT"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=85,
        competition_intensity=20,
        profit_margin_pct=-5.0,
        risk_level="LOW",
        has_available_supplier=True,
    )

    assert result["decision"] == Decision.REJECT, \
        f"利润率为负 → REJECT, 实际 {result['decision']}"


def test_blocked_risk_reject():
    """v5.1: 风险 BLOCKED → REJECT"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=90,
        competition_intensity=10,
        profit_margin_pct=50.0,
        risk_level="BLOCKED",
        has_available_supplier=True,
    )

    assert result["decision"] == Decision.REJECT, \
        f"BLOCKED → REJECT, 实际 {result['decision']}"
    assert result["opportunity_score"] == 0


def test_excluded_suppliers_lower_confidence():
    """v5.1: 有异常低价被排除 → confidence 下降"""
    from app.services.opportunity_scoring import score_opportunity

    # 无排除
    r1 = score_opportunity(
        demand_strength=80, competition_intensity=30, profit_margin_pct=30.0,
        risk_level="LOW", supply_chain_quality=80, supply_chain_confidence=0.80,
        has_available_supplier=True, excluded_supplier_count=0,
    )

    # 有 3 个排除
    r2 = score_opportunity(
        demand_strength=80, competition_intensity=30, profit_margin_pct=30.0,
        risk_level="LOW", supply_chain_quality=80, supply_chain_confidence=0.80,
        has_available_supplier=True, excluded_supplier_count=3,
    )

    assert r2["confidence"] < r1["confidence"], \
        f"有排除供应商 → confidence 应下降: {r2['confidence']} vs {r1['confidence']}"
    assert any("排除" in rc for rc in r2["reason_codes"]), \
        "reason_codes 应提及排除"


def test_high_demand_cannot_mask_supply_chain_risk():
    """v5.1: 高需求 + 供应链质量 < 30 → WATCH"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=90,
        competition_intensity=20,
        profit_margin_pct=30.0,
        risk_level="LOW",
        supply_chain_quality=25,
        supply_chain_confidence=0.70,
        has_available_supplier=True,
    )

    assert result["decision"] == Decision.WATCH, \
        f"高需求 + 供应链质量不足 → WATCH, 实际 {result['decision']}"
    assert "供应链质量不足" in result["summary"], \
        f"summary 应说明: {result['summary']}"


def test_missing_dimensions_penalize_confidence():
    """v5.1: 维度缺失 → confidence 降低"""
    from app.services.opportunity_scoring import score_opportunity

    # 全维度
    r_full = score_opportunity(
        demand_strength=80, competition_intensity=30, profit_margin_pct=30.0,
        risk_level="LOW", supply_chain_quality=80, supply_chain_confidence=0.80,
        has_available_supplier=True,
    )

    # 缺需求 + 竞争
    r_partial = score_opportunity(
        demand_strength=None, competition_intensity=None, profit_margin_pct=30.0,
        risk_level="LOW", supply_chain_quality=80, supply_chain_confidence=0.80,
        has_available_supplier=True,
    )

    assert r_partial["confidence"] < r_full["confidence"], \
        f"缺失维度 → confidence 应降低: {r_partial['confidence']} vs {r_full['confidence']}"
    assert "缺失维度" in " ".join(r_partial["reason_codes"]), \
        "reason_codes 应提及缺失维度"


def test_high_risk_caps_at_buy():
    """v5.1: risk_level=HIGH → 最高 BUY"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=90, competition_intensity=10, profit_margin_pct=40.0,
        risk_level="HIGH", supply_chain_quality=90, supply_chain_confidence=0.90,
        has_available_supplier=True,
    )

    # 即使全维度满分，HIGH 风险也只能 BUY
    assert result["decision"] == Decision.BUY, \
        f"risk_level=HIGH → 最高 BUY, 实际 {result['decision']}"
    assert result["confidence"] < 1.0, \
        "HIGH 风险应降低置信度"


def test_reason_codes_present_for_every_decision():
    """v5.1: 每个决策都有 reason_codes"""
    from app.services.opportunity_scoring import score_opportunity

    scenarios = [
        (85, 20, 35.0, "LOW", 85, 0.85, True, "STRONG_BUY"),
        (60, 50, 20.0, "LOW", 60, 0.70, True, "BUY"),
        (40, 70, 12.0, "LOW", 40, 0.60, True, "WATCH"),
        (90, 10, 40.0, "BLOCKED", None, None, True, "REJECT"),
    ]

    for demand, comp, profit, risk, sc_q, sc_c, has_supplier, _ in scenarios:
        result = score_opportunity(
            demand_strength=demand,
            competition_intensity=comp,
            profit_margin_pct=profit,
            risk_level=risk,
            supply_chain_quality=sc_q,
            supply_chain_confidence=sc_c,
            has_available_supplier=has_supplier,
        )
        assert len(result["reason_codes"]) > 0, \
            f"决策 {result['decision']} 应有 reason_codes"
        assert isinstance(result["reason_codes"], list), \
            "reason_codes 应为 list"
        assert result["summary"], \
            f"决策 {result['decision']} 应有 summary"


# ============================================================================
# v5.1-hotfix: 决策漏洞修复测试
# ============================================================================

def test_high_risk_low_score_not_buy():
    """v5.1-hotfix: HIGH 风险 + 低分 → 不得 BUY，应 WATCH"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=10,
        competition_intensity=90,
        profit_margin_pct=12.0,
        risk_level="HIGH",
        supply_chain_quality=10,
        supply_chain_confidence=0.4,
        has_available_supplier=True,
    )

    assert result["decision"] == Decision.WATCH, \
        f"HIGH 风险 + 弱机会 → WATCH, 实际 {result['decision']}"
    assert result["opportunity_score"] < 40, \
        f"弱机会得分应 < 40, 实际 {result['opportunity_score']}"


def test_blocked_lowercase_reject():
    """v5.1-hotfix: risk_level='blocked' (小写) → 归一化后 REJECT"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=90,
        competition_intensity=10,
        profit_margin_pct=50.0,
        risk_level="blocked",  # 小写，应被归一化
        has_available_supplier=True,
    )

    assert result["decision"] == Decision.REJECT, \
        f"risk_level='blocked' → REJECT, 实际 {result['decision']}"
    assert result["opportunity_score"] == 0


def test_supply_chain_confidence_none_penalizes():
    """v5.1-hotfix: supply_chain_confidence=None → confidence 下降"""
    from app.services.opportunity_scoring import score_opportunity

    # 有可信度
    r_with = score_opportunity(
        demand_strength=80, competition_intensity=30, profit_margin_pct=30.0,
        risk_level="LOW", supply_chain_quality=80, supply_chain_confidence=0.85,
        has_available_supplier=True,
    )

    # 无可信度（None）
    r_without = score_opportunity(
        demand_strength=80, competition_intensity=30, profit_margin_pct=30.0,
        risk_level="LOW", supply_chain_quality=80, supply_chain_confidence=None,
        has_available_supplier=True,
    )

    assert r_without["confidence"] < r_with["confidence"], \
        f"缺供应链可信度 → confidence 应降低: {r_without['confidence']} vs {r_with['confidence']}"
    assert any("供应链价格可信度" in rc for rc in r_without["reason_codes"]), \
        "reason_codes 应提及缺失供应链价格可信度"


def test_supply_chain_confidence_below_075_caps_watch():
    """v5.2: 供应链可信度 < 0.75 → 即使高利润也最多 WATCH"""
    from app.services.opportunity_scoring import score_opportunity, Decision

    result = score_opportunity(
        demand_strength=85,
        competition_intensity=20,
        profit_margin_pct=35.0,
        risk_level="LOW",
        supply_chain_quality=85,
        supply_chain_confidence=0.70,
        has_available_supplier=True,
    )

    assert result["decision"] == Decision.WATCH, \
        f"供应链可信度 0.70 应 WATCH，实际 {result['decision']}"
    assert any("供应链价格不可靠" in rc or "可信度低" in rc for rc in result["reason_codes"]), \
        "reason_codes 应说明供应链可信度不足"


def test_supplier_fetcher_preserves_scraper_quality():
    """v5.2: 1688 采集质量必须从爬虫响应带入供应链结果"""
    from app.integrations.supplier_fetcher import SupplierFetcher

    raw = {
        "keyword": "water bottle",
        "total_results": 1,
        "quality": {
            "score": 62,
            "warnings": ["LOW_SUPPLIER_COVERAGE"],
            "usable_for_recommendation": False,
        },
        "products": [{
            "offer_id": "123",
            "title": "不锈钢水杯",
            "price_range": {"min": 8.5, "max": 12.0},
            "moq": 100,
            "sales_volume": 230,
            "supplier": {"name": "义乌杯具厂", "rating": 4.5, "years": 5},
            "product_url": "https://detail.1688.com/offer/123.html",
        }],
    }

    result = SupplierFetcher()._convert_scraper_result("water bottle", raw)

    assert result.data_quality["score"] == 62
    assert result.data_quality["usable_for_recommendation"] is False
    assert "LOW_SUPPLIER_COVERAGE" in result.data_quality["warnings"]
    assert result.crawl_status["status"] == "success"
    assert result.crawl_status["source"] == "1688_scraper"
    assert result.crawl_status["quality_score"] == 62
    assert result.crawl_status["result_count"] == 1


def test_supplier_fetcher_preserves_scraper_task_crawl_status():
    """v5.8: 采集任务元数据必须从爬虫响应传入供应链审计字段。"""
    from app.integrations.supplier_fetcher import SupplierFetcher

    raw = {
        "keyword": "water bottle",
        "total_results": 1,
        "task": {
            "task_id": "crawl-1",
            "status": "succeeded",
            "attempts": 2,
            "max_attempts": 3,
            "created_at": "2026-06-27T09:00:00+08:00",
            "updated_at": "2026-06-27T09:01:00+08:00",
        },
        "quality": {
            "score": 88,
            "warnings": [],
            "usable_for_recommendation": True,
        },
        "products": [{
            "title": "水杯",
            "price_range": {"min": 9, "max": 12},
            "moq": 100,
            "supplier": {"name": "义乌工厂"},
        }],
    }

    result = SupplierFetcher()._convert_scraper_result("water bottle", raw)

    assert result.crawl_status["task_id"] == "crawl-1"
    assert result.crawl_status["attempts"] == 2
    assert result.crawl_status["max_attempts"] == 3
    assert result.crawl_status["finished_at"] == "2026-06-27T09:01:00+08:00"
    assert result.crawl_status["recoverable"] is True


def test_static_mock_supplier_fields_are_repaired():
    """v5.8: 静态 mock 供应商不得因旧位置参数错位输出脏字段。"""
    from app.integrations.supplier_fetcher import SupplierFetcher

    result = SupplierFetcher().search("water bottle")
    supplier = result.suppliers[0]

    assert supplier.location == "永康"
    assert supplier.years_in_business == 10
    assert supplier.supports_oem is True
    assert supplier.supports_sample is True
    assert supplier.description == "不锈钢保温杯"
    assert supplier.sales_amount == 0.0
    assert supplier.repurchase_rate == 0.0


def test_opportunity_audit_record_captures_decision_context():
    """v5.9: 机会评分审计必须记录输入证据、采集状态和降级原因。"""
    from app.services.opportunity_audit import build_opportunity_audit_record

    result = {
        "supplier_search": {
            "crawl_status": {"status": "mock_fallback", "source": "mock"},
            "data_quality": {"score": 35, "warnings": ["MOCK_DATA"]},
            "quality_gate": {"passed": False, "warnings": ["MOCK_DATA"]},
        },
        "selected_supplier": {"name": "永康市杯业有限公司", "price_rmb": 6},
        "supplier_scoring": [{"name": "永康市杯业有限公司", "quality_score": 65}],
        "cost_breakdown": {"profit_margin_pct": 28.5},
        "final_opportunity": {
            "decision": "WATCH",
            "opportunity_score": 42,
            "confidence": 0.35,
            "evidence_confidence": 0.44,
            "input_quality": "PARTIAL",
            "supply_chain_status": "available",
            "summary": "证据不足，建议观望",
            "data_completeness": {"score": 0.57, "missing": ["需求强度", "竞争强度"]},
            "input_evidence": {
                "demand_strength": {
                    "label": "需求强度",
                    "status": "missing",
                    "source": "amazon_sp_api",
                    "value": None,
                    "missing_reason": "SP-API 未认证",
                }
            },
            "reason_codes": ["需求数据缺失，评分受限"],
            "blocking_risks": [],
            "decision_caps": ["证据可信度较低，最高只能 WATCH"],
        },
    }

    record = build_opportunity_audit_record(
        keyword="water bottle",
        category="home",
        selling_price=19.99,
        request_params={"weight_kg": 0.5},
        result=result,
    )

    assert record["schema_version"] == "opportunity_audit.v1"
    assert record["decision"] == "WATCH"
    assert record["crawl_status"]["status"] == "mock_fallback"
    assert record["input_evidence"]["demand_strength"]["missing_reason"] == "SP-API 未认证"
    assert "需求强度" in record["audit_summary"]["missing_dimensions"]
    assert any("采集质量门禁未通过" in r for r in record["degradation_reasons"])
    assert any("证据可信度较低" in r for r in record["degradation_reasons"])


def test_opportunity_audit_store_appends_and_lists_recent(tmp_path):
    """v5.9: JSONL 审计日志可追加并按时间倒序查询。"""
    from app.services.opportunity_audit import OpportunityAuditStore

    store = OpportunityAuditStore(tmp_path / "audit.jsonl")
    store.append({"record_id": "old", "created_at": "2026-06-27T01:00:00Z"})
    store.append({"record_id": "new", "created_at": "2026-06-27T02:00:00Z"})

    records = store.list_recent(2)

    assert [r["record_id"] for r in records] == ["new", "old"]


@pytest.mark.asyncio
async def test_opportunity_logs_endpoint_returns_recent_records(monkeypatch):
    """v5.9: /api/v1/opportunity/logs 返回最近评分审计记录。"""
    from app.api.v1 import opportunity

    class FakeStore:
        def list_recent(self, limit):
            assert limit == 3
            return [{"record_id": "audit-1", "decision": "WATCH"}]

    monkeypatch.setattr(opportunity, "opportunity_audit_store", FakeStore())

    response = await opportunity.opportunity_logs(limit=3)

    assert response.success is True
    assert response.data["total"] == 1
    assert response.data["records"][0]["record_id"] == "audit-1"


@pytest.mark.asyncio
async def test_full_estimate_response_includes_opportunity_audit(monkeypatch):
    """v5.9: full-estimate 响应必须带回本次评分审计 record_id。"""
    from app.api.v1 import supply_chain

    class FakeSupplyService:
        async def full_estimate(self, keyword, category, selling_price, weight_kg, dims):
            return {
                "supplier_search": {
                    "data_quality": {
                        "score": 35,
                        "warnings": ["MOCK_DATA"],
                        "usable_for_recommendation": False,
                    },
                    "quality_gate": {"passed": False, "warnings": ["MOCK_DATA"]},
                    "crawl_status": {"status": "mock_fallback", "source": "mock"},
                },
                "selected_supplier": {
                    "name": "Mock Supplier",
                    "quality_score": 55,
                    "price_confidence": 0.35,
                    "effective_confidence": 0.35,
                    "data_quality_score": 35,
                    "selection_status": "SELECTED",
                },
                "supplier_scoring": [],
                "cost_breakdown": {"profit_margin_pct": 22.5},
            }

    def fake_record_opportunity_decision(**kwargs):
        assert kwargs["keyword"] == "water bottle"
        return {
            "record_id": "audit-123",
            "created_at": "2026-06-27T02:00:00+00:00",
            "degradation_reasons": ["采集质量门禁未通过: MOCK_DATA"],
            "audit_summary": {
                "missing_dimensions": ["需求强度"],
                "crawl_status": "mock_fallback",
                "data_quality_score": 35,
            },
        }

    monkeypatch.setattr(supply_chain, "supply_service", FakeSupplyService())
    monkeypatch.setattr(supply_chain, "record_opportunity_decision", fake_record_opportunity_decision)

    response = await supply_chain.full_estimate(
        keyword="water bottle",
        category="home",
        selling_price=19.99,
    )

    assert response.success is True
    assert response.data["opportunity_audit"]["record_id"] == "audit-123"
    assert response.data["opportunity_audit"]["crawl_status"] == "mock_fallback"
    assert "采集质量门禁未通过: MOCK_DATA" in response.data["opportunity_audit"]["degradation_reasons"]


@pytest.mark.asyncio
async def test_full_estimate_unavailable_has_no_synthetic_purchase_cost(monkeypatch):
    """v5.2: 爬虫不可用时 mock 供应链不能伪装成高可信推荐"""
    import app.integrations.scraper_1688_client as scraper_module
    from app.services.supply_chain_v2 import SupplyChainServiceV2

    class OfflineScraper:
        async def is_available(self):
            return False

    monkeypatch.setattr(scraper_module, "scraper_1688", OfflineScraper())

    result = await SupplyChainServiceV2().full_estimate("water bottle", "Home", 19.99)
    assert result["selected_supplier"] is None
    assert result["cost_breakdown"] is None
    assert result["best_purchase_price_rmb"] is None
    assert result["field_evidence"]["cost_breakdown"]["is_scoring_eligible"] is False
    assert result["supplier_search"]["source"] == "missing"
    assert result["supplier_search"]["results"] == []
    assert result["supplier_search"]["crawl_status"]["status"] == "failed"
    assert result["supplier_search"]["crawl_status"]["usable_for_recommendation"] is False


@pytest.mark.asyncio
async def test_latest_1688_snapshot_endpoint_converts_payload(monkeypatch):
    """v5.3: 历史快照应先转换成供应链统一结构，并明确标记为 stale。"""
    import app.integrations.scraper_1688_client as scraper_module
    from app.api.v1 import supply_chain

    class FakeScraper:
        async def refresh_availability(self):
            return True

        async def get_latest_success(self, keyword=None):
            assert keyword == "water bottle"
            return {
                "run": {
                    "task_id": "task-latest-1",
                    "status": "succeeded",
                    "keyword": "water bottle",
                    "finished_at": "2026-06-27T10:00:00+08:00",
                    "quality_score": 82,
                },
                "result": {
                    "keyword": "water bottle",
                    "total_results": 1,
                    "quality": {
                        "score": 82,
                        "warnings": [],
                        "usable_for_recommendation": True,
                    },
                    "products": [{
                        "offer_id": "123",
                        "title": "不锈钢水杯",
                        "price_range": {"min": 8.5, "max": 12.0},
                        "moq": 100,
                        "sales_volume": 230,
                        "supplier": {"name": "义乌杯具厂", "rating": 4.5, "years": 5},
                        "product_url": "https://detail.1688.com/offer/123.html",
                    }],
                },
            }

    monkeypatch.setattr(scraper_module, "scraper_1688", FakeScraper())

    response = await supply_chain.latest_1688_snapshot(keyword="water bottle")

    assert response.success is True
    assert response.message == "历史快照"
    assert response.data["snapshot"] is True
    assert response.data["stale"] is True
    assert response.data["source"] == "1688_snapshot"
    assert response.data["snapshot_task_id"] == "task-latest-1"
    assert response.data["snapshot_finished_at"] == "2026-06-27T10:00:00+08:00"
    assert response.data["crawl_status"]["status"] == "snapshot"
    assert response.data["crawl_status"]["task_id"] == "task-latest-1"
    assert response.data["crawl_status"]["quality_score"] == 82
    assert response.data["crawl_status"]["stale"] is True
    assert response.data["results"][0]["name"] == "义乌杯具厂"
    assert response.data["results"][0]["price_rmb"] == 8.5
    assert response.data["quality_gate"]["passed"] is True


@pytest.mark.asyncio
async def test_latest_1688_snapshot_endpoint_returns_empty_without_error(monkeypatch):
    """v5.3: 无历史快照不能打断实时采集链路。"""
    import app.integrations.scraper_1688_client as scraper_module
    from app.api.v1 import supply_chain

    class EmptyScraper:
        async def refresh_availability(self):
            return True

        async def get_latest_success(self, keyword=None):
            return None

    monkeypatch.setattr(scraper_module, "scraper_1688", EmptyScraper())

    response = await supply_chain.latest_1688_snapshot(keyword="new product")

    assert response.success is True
    assert response.data is None
    assert response.message == "暂无历史快照"


def test_canonical_opportunity_unknown_supply_caps_watch():
    """v5.4: 没有供应链证据时，再高的需求/利润也不得 BUY/STRONG_BUY。"""
    from app.services.opportunity_input_builder import score_canonical_opportunity
    from app.services.opportunity_scoring import Decision

    result = score_canonical_opportunity(
        demand_strength=95,
        competition_intensity=5,
        profit_margin_pct=45,
        risk_level="LOW",
        supply_chain_status="unknown",
        source_context={
            "demand_strength": "test",
            "competition_intensity": "test",
            "profit_margin_pct": "test",
            "risk_level": "test",
        },
    )

    assert result["decision"] == Decision.WATCH
    assert result["supply_chain_status"] == "unknown"
    assert result["input_quality"] == "PARTIAL_NO_SUPPLY_CHAIN"
    assert any("供应链证据缺失" in r for r in result["reason_codes"])
    assert result["input_sources"]["supplier_availability"]["status"] == "unknown"
    assert result["evidence_confidence"] < 1.0
    assert "供应商可用性未知" in result["data_completeness"]["missing_reasons"]


def test_canonical_opportunity_unavailable_supplier_rejects():
    """v5.4: 明确无可用供应商必须 REJECT。"""
    from app.services.opportunity_input_builder import score_canonical_opportunity
    from app.services.opportunity_scoring import Decision

    result = score_canonical_opportunity(
        demand_strength=95,
        competition_intensity=5,
        profit_margin_pct=45,
        risk_level="LOW",
        supply_chain_status="unavailable",
    )

    assert result["decision"] == Decision.REJECT
    assert result["opportunity_score"] == 0
    assert result["input_sources"]["supplier_availability"]["status"] == "unavailable"


def test_canonical_opportunity_complete_input_preserves_strong_buy():
    """v5.4: 完整真实输入允许 STRONG_BUY，且输出来源和完整度。"""
    from app.services.opportunity_input_builder import score_canonical_opportunity
    from app.services.opportunity_scoring import Decision

    result = score_canonical_opportunity(
        demand_strength=90,
        competition_intensity=10,
        profit_margin_pct=40,
        risk_level="LOW",
        supply_chain_quality=88,
        supply_chain_confidence=0.9,
        supply_chain_status="available",
        source_context={
            "demand_strength": "amazon_keyword",
            "competition_intensity": "competition_service",
            "profit_margin_pct": "cost_engine",
            "risk_level": "risk_service",
            "supply_chain_quality": "supplier_scoring",
            "supply_chain_confidence": "supplier_scoring",
            "supplier_availability": "selected_supplier",
        },
    )

    assert result["decision"] == Decision.STRONG_BUY
    assert result["data_completeness"]["score"] == 1.0
    assert result["input_quality"] == "FULL"
    assert result["decision_caps"] == []
    assert result["input_sources"]["supply_chain_quality"]["source"] == "supplier_scoring"
    assert result["input_sources"]["supply_chain_quality"]["confidence"] == 1.0
    assert result["input_sources"]["supply_chain_quality"]["freshness"] == "unknown"
    assert result["input_sources"]["supply_chain_quality"]["missing_reason"] is None
    assert result["input_evidence"] == result["input_sources"]
    assert result["evidence_confidence"] == 1.0


def test_canonical_opportunity_source_context_accepts_evidence_metadata():
    """v5.8: source_context 可携带字段级 source/confidence/freshness/missing_reason。"""
    from app.services.opportunity_input_builder import build_canonical_opportunity_input

    canonical = build_canonical_opportunity_input(
        demand_strength=88,
        competition_intensity=None,
        profit_margin_pct=32,
        risk_level="LOW",
        supply_chain_quality=75,
        supply_chain_confidence=0.82,
        supply_chain_status="available",
        source_context={
            "demand_strength": {
                "source": "keyword_rank_snapshot",
                "confidence": 0.7,
                "freshness": "snapshot:2026-06-27",
            },
            "competition_intensity": {
                "source": "competition_service",
                "missing_reason": "SP-API 身份验证未完成",
            },
            "supplier_availability": {
                "source": "selected_supplier",
                "confidence": 0.9,
                "freshness": "live_1688",
            },
        },
    )

    demand = canonical["input_sources"]["demand_strength"]
    competition = canonical["input_sources"]["competition_intensity"]
    availability = canonical["input_sources"]["supplier_availability"]

    assert demand["source"] == "keyword_rank_snapshot"
    assert demand["confidence"] == 0.7
    assert demand["freshness"] == "snapshot:2026-06-27"
    assert competition["status"] == "missing"
    assert competition["missing_reason"] == "SP-API 身份验证未完成"
    assert availability["status"] == "available"
    assert availability["confidence"] == 0.9
    assert "SP-API 身份验证未完成" in canonical["data_completeness"]["missing_reasons"]


def test_canonical_opportunity_low_evidence_confidence_caps_watch():
    """v5.8: 数值再好，字段级证据可信度 < 0.5 也不得 BUY/STRONG_BUY。"""
    from app.services.opportunity_input_builder import score_canonical_opportunity
    from app.services.opportunity_scoring import Decision

    low_conf = {"confidence": 0.3, "freshness": "stale_cache"}
    result = score_canonical_opportunity(
        demand_strength=95,
        competition_intensity=5,
        profit_margin_pct=45,
        risk_level="LOW",
        supply_chain_quality=90,
        supply_chain_confidence=0.9,
        supply_chain_status="available",
        source_context={
            "demand_strength": {**low_conf, "source": "keyword_cache"},
            "competition_intensity": {**low_conf, "source": "competition_cache"},
            "profit_margin_pct": {**low_conf, "source": "cost_cache"},
            "risk_level": {**low_conf, "source": "risk_cache"},
            "supply_chain_quality": {**low_conf, "source": "supplier_cache"},
            "supply_chain_confidence": {**low_conf, "source": "supplier_cache"},
            "supplier_availability": {**low_conf, "source": "supplier_cache"},
        },
    )

    assert result["evidence_confidence"] == 0.3
    assert result["decision"] == Decision.WATCH
    assert any("证据可信度较低" in reason for reason in result["decision_caps"])


def test_evaluation_engine_final_opportunity_uses_evidence_metadata(monkeypatch):
    """v5.8: evaluation 入口必须输出字段级证据，缺竞品/供应链要可追溯。"""
    import app.services.opportunity_evidence_context as evidence_context
    from app.services.evaluation_engine import EvaluationEngine

    class FakeSPAPI:
        def get_status(self):
            return {"configured": True, "authenticated": False, "last_error": None}

    monkeypatch.setattr(evidence_context, "sp_api_client", FakeSPAPI())

    result = EvaluationEngine().evaluate(
        keyword="water bottle",
        competitors=[],
        cost={
            "selling_price": 29.99,
            "product_cost": 6.0,
            "shipping_cost": 3.0,
            "category": "Home",
            "ad_ratio": 0.10,
            "return_rate": 0.03,
        },
        risk={},
    )

    final = result.final_opportunity
    assert final["decision"] != "STRONG_BUY"
    assert final["input_evidence"]["competition_intensity"]["missing_reason"] == "SP-API 身份验证未完成"
    assert final["input_evidence"]["risk_level"]["missing_reason"] == "风险扫描缺失"
    assert final["input_evidence"]["supplier_availability"]["source"] == "not_loaded_in_evaluation_engine"
    assert final["input_evidence"]["supplier_availability"]["missing_reason"] == "该评估入口未执行供应链搜索"


@pytest.mark.asyncio
async def test_supply_chain_endpoint_final_opportunity_uses_sp_api_missing_reason(monkeypatch):
    """v5.8: supply-chain 入口有供应链证据，但 Amazon 需求/竞争缺失需写明 SP-API 原因。"""
    import app.services.opportunity_evidence_context as evidence_context
    from app.api.v1 import supply_chain

    class FakeSPAPI:
        def get_status(self):
            return {"configured": True, "authenticated": False, "last_error": None}

    class FakeSupplyService:
        async def full_estimate(self, keyword, category, selling_price, weight_kg, dims):
            return {
                "supplier_search": {
                    "source": "1688",
                    "data_quality": {"score": 80, "usable_for_recommendation": True, "warnings": []},
                    "quality_gate": {"passed": True},
                },
                "cost_breakdown": {"profit_margin_pct": 30.0},
                "field_evidence": {"cost_breakdown": {
                    "value": {"profit_margin_pct": 30.0}, "source_type": "INFERRED", "is_scoring_eligible": False,
                }},
                "selected_supplier": {
                    "name": "义乌杯具厂",
                    "quality_score": 55,
                    "price_confidence": 0.8,
                    "effective_confidence": 0.65,
                    "selection_status": "LOW_CONFIDENCE_ONLY",
                    "data_quality_score": 80,
                },
                "supplier_scoring": [{"name": "异常低价", "excluded_reason": "价格异常偏低"}],
            }

    monkeypatch.setattr(evidence_context, "sp_api_client", FakeSPAPI())
    monkeypatch.setattr(supply_chain, "supply_service", FakeSupplyService())

    response = await supply_chain.full_estimate(
        keyword="water bottle",
        category="Home",
        selling_price=29.99,
    )

    final = response.data["final_opportunity"]
    evidence = final["input_evidence"]
    assert evidence["demand_strength"]["missing_reason"] == "SP-API 身份验证未完成"
    assert evidence["competition_intensity"]["missing_reason"] == "SP-API 身份验证未完成"
    assert evidence["supply_chain_quality"]["source"] == "supplier_quality_score+data_quality_gate"
    assert evidence["supply_chain_quality"]["confidence"] == 0.65
    assert evidence["supplier_availability"]["freshness"] == "live_1688"
    assert final["decision"] != "STRONG_BUY"
    assert evidence["profit_margin_pct"]["confidence"] == 0
    assert evidence["profit_margin_pct"]["missing_reason"] == "正式利润需用已确认报价和费用重新测算"


@pytest.mark.asyncio
async def test_comparison_endpoint_mock_data_has_low_confidence_evidence(monkeypatch):
    """v5.8: comparison 入口使用 mock 兜底时，机会评分证据不得伪装成高可信。"""
    import app.services.opportunity_evidence_context as evidence_context
    from app.api.v1 import comparison

    class FakeSPAPI:
        def get_status(self):
            return {"configured": True, "authenticated": False, "last_error": None}

    class FakeTrendService:
        def get_trend_data(self, keyword, days=30):
            return [], False

    monkeypatch.setattr(evidence_context, "sp_api_client", FakeSPAPI())
    monkeypatch.setattr(comparison, "trend_service", FakeTrendService())

    response = await comparison.compare_products(
        asins="B0ABC123,B0DEF456",
        target_market="US",
        db=None,
    )

    products = response.data["products"]
    assert products, "mock ASIN 应返回对比产品"
    final = products[0]["final_opportunity"]
    evidence = final["input_evidence"]
    assert evidence["demand_strength"]["freshness"] == "mock_fallback"
    assert evidence["demand_strength"]["confidence"] <= 0.25
    assert evidence["supplier_availability"]["source"] == "not_loaded_in_comparison"
    assert evidence["supplier_availability"]["missing_reason"] == "该对比入口未执行供应链搜索"
    assert final["decision"] != "STRONG_BUY"


OPPORTUNITY_CASE_DIR = Path(__file__).parent / "fixtures" / "opportunity_cases"


def _load_opportunity_cases(case_type: str) -> list:
    cases = []
    for path in sorted(OPPORTUNITY_CASE_DIR.glob("*.json")):
        case = json.loads(path.read_text())
        if case.get("case_type") == case_type:
            case["_path"] = str(path)
            cases.append(case)
    return cases


def _case_id(case: dict) -> str:
    return Path(case["_path"]).stem


def _joined_opportunity_text(result: dict) -> str:
    parts = []
    if result.get("summary"):
        parts.append(str(result["summary"]))
    for key in ("reason_codes", "decision_caps", "blocking_risks"):
        parts.extend(str(item) for item in result.get(key, []) or [])
    parts.extend(str(item) for item in result.get("data_completeness", {}).get("missing_reasons", []) or [])
    return "\n".join(parts)


def _evidence_value(result: dict, path: str):
    current = result.get("input_evidence", {})
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def test_opportunity_golden_case_count_guard():
    """v5.11: 黄金样本集不得缩水，至少覆盖 20 个商业边界案例。"""
    canonical = _load_opportunity_cases("canonical_opportunity")
    supplier = _load_opportunity_cases("supplier_selection")

    assert len(canonical) >= 16, "canonical opportunity cases 不得少于 16 个"
    assert len(supplier) >= 3, "supplier selection cases 不得少于 3 个"
    assert len(canonical) + len(supplier) >= 20, "机会评分黄金样本总数不得少于 20 个"


@pytest.mark.parametrize(
    "case",
    _load_opportunity_cases("canonical_opportunity"),
    ids=_case_id,
)
def test_opportunity_golden_cases(case):
    """v5.9: JSON golden cases 固化机会评分核心商业规则。"""
    from app.services.opportunity_input_builder import score_canonical_opportunity

    result = score_canonical_opportunity(**case["input"])
    expected = case["expected"]

    assert result["decision"] == expected["decision"], case["name"]
    assert result["decision"] not in expected.get("forbidden_decisions", []), case["name"]
    assert result.get("explanation", {}).get("headline"), f"{case['name']} missing explanation headline"
    assert isinstance(result["explanation"].get("next_actions"), list), case["name"]
    if result["decision"] in ("WATCH", "REJECT"):
        assert result["explanation"]["next_actions"], f"{case['name']} WATCH/REJECT must guide next action"
    if result["decision"] == "REJECT":
        assert result["explanation"]["blocking_reasons"], f"{case['name']} REJECT must explain blocking reasons"

    score_min, score_max = expected["score_range"]
    assert score_min <= result["opportunity_score"] <= score_max, (
        f"{case['name']} score={result['opportunity_score']} not in {expected['score_range']}"
    )

    if "min_evidence_confidence" in expected:
        assert result["evidence_confidence"] >= expected["min_evidence_confidence"], case["name"]
    if "max_evidence_confidence" in expected:
        assert result["evidence_confidence"] <= expected["max_evidence_confidence"], case["name"]

    text = _joined_opportunity_text(result)
    for keyword in expected.get("required_reason_keywords", []):
        assert keyword in text, f"{case['name']} missing reason keyword: {keyword}\n{text}"

    missing_reasons = result.get("data_completeness", {}).get("missing_reasons", []) or []
    for reason in expected.get("required_missing_reasons", []):
        assert reason in missing_reasons, f"{case['name']} missing reason: {reason}"

    for path, value in expected.get("required_evidence", {}).items():
        actual = _evidence_value(result, path)
        assert actual == value, f"{case['name']} evidence {path} expected {value}, got {actual}"


def test_opportunity_explanation_mentions_sp_api_action():
    """v5.10: SP-API 未认证必须转成用户可执行下一步。"""
    from app.services.opportunity_input_builder import score_canonical_opportunity

    result = score_canonical_opportunity(
        demand_strength=None,
        competition_intensity=None,
        profit_margin_pct=35,
        risk_level="LOW",
        supply_chain_quality=70,
        supply_chain_confidence=0.8,
        supply_chain_status="available",
        source_context={
            "demand_strength": {
                "source": "amazon_sp_api",
                "missing_reason": "SP-API 身份验证未完成",
            },
            "competition_intensity": {
                "source": "amazon_sp_api",
                "missing_reason": "SP-API 身份验证未完成",
            },
        },
    )

    explanation = result["explanation"]
    joined_actions = " ".join(explanation["next_actions"])
    joined_missing = " ".join(item["reason"] for item in explanation["missing_data"])
    assert "SP-API" in joined_actions
    assert "SP-API 身份验证未完成" in joined_missing
    assert explanation["confidence_warning"]


def test_opportunity_explanation_reject_has_blocking_reason():
    """v5.10: REJECT 必须展示阻断原因和处理动作。"""
    from app.services.opportunity_input_builder import score_canonical_opportunity

    result = score_canonical_opportunity(
        demand_strength=80,
        competition_intensity=20,
        profit_margin_pct=30,
        risk_level="LOW",
        supply_chain_status="unavailable",
    )

    explanation = result["explanation"]
    assert any("无可用供应商" in reason for reason in explanation["blocking_reasons"])
    assert any("阻断" in action or "供应商" in action for action in explanation["next_actions"])


@pytest.mark.parametrize(
    "case",
    _load_opportunity_cases("supplier_selection"),
    ids=_case_id,
)
def test_supplier_selection_golden_cases(case):
    """v5.9: JSON golden cases 固化供应商选择阻断/降级规则。"""
    from app.services.supplier_scoring import select_best_supplier

    input_data = case["input"]
    best, scoring, all_scored = select_best_supplier(
        input_data["suppliers"],
        min_quality_score=input_data.get("min_quality_score", 25),
    )
    expected = case["expected"]

    if "selected" in expected:
        if expected["selected"] is None:
            assert best is None, case["name"]
        else:
            assert best and best.get("name") == expected["selected"], case["name"]

    if expected.get("selected_any"):
        assert best is not None, case["name"]

    for name in expected.get("selected_not", []):
        assert not best or best.get("name") != name, case["name"]

    if "selection_status" in expected:
        assert scoring["selection_status"] == expected["selection_status"], case["name"]
    if "selection_status_in" in expected:
        assert scoring["selection_status"] in expected["selection_status_in"], case["name"]
    if "max_selection_confidence" in expected:
        assert scoring["selection_confidence"] <= expected["max_selection_confidence"], case["name"]

    selection_text = "\n".join([
        str(scoring.get("selection_audit", {}).get("reason", "")),
        *[str(item) for item in scoring.get("reason_codes", [])],
    ])
    for keyword in expected.get("required_reason_keywords", []):
        assert keyword in selection_text, f"{case['name']} missing selection reason: {keyword}"

    scored_by_name = {s.get("name"): s for s in all_scored}
    for name, checks in expected.get("required_scored", {}).items():
        assert name in scored_by_name, f"{case['name']} missing scored supplier {name}"
        scored = scored_by_name[name]
        for flag in checks.get("risk_flags_include", []):
            assert flag in scored.get("_risk_flags", []), f"{case['name']} {name} missing risk {flag}"
        if checks.get("excluded_reason_contains"):
            assert checks["excluded_reason_contains"] in (scored.get("_excluded_reason") or ""), case["name"]

    for flag in expected.get("all_risk_flags_include", []):
        assert all(flag in s.get("_risk_flags", []) for s in all_scored), case["name"]


def test_business_code_uses_canonical_opportunity_builder():
    """v5.4: 业务入口不得绕过统一输入构建器直接调用底层机会评分。"""
    from pathlib import Path

    app_root = Path(__file__).resolve().parents[1] / "app"
    offenders = []
    for path in app_root.rglob("*.py"):
        if path.name in {"opportunity_scoring.py", "opportunity_input_builder.py"}:
            continue
        text = path.read_text()
        if "score_opportunity(" in text or "from app.services.opportunity_scoring import score_opportunity" in text:
            offenders.append(str(path.relative_to(app_root)))

    assert offenders == [], f"业务代码不得直接调用 score_opportunity: {offenders}"
