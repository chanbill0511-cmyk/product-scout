"""选品评分引擎 v2 — 缺失不打默认分，置信度控制输出

核心理念：
- 缺失数据标记为 unknown，不给默认分假装知道
- 每个子维度返回 score + confidence + missing + evidence
- 综合分按"有数据"的维度加权，但受缺失字段惩罚
- 置信度 < 0.6 时不给等级，显示"待补数据"
- v2 变更：barrier_score → execution_score（执行力评分，而非壁垒评分）
- v2 变更：增加 risk_gate（风险门控）
- 最终结果拆成：risk_gate、opportunity_score、execution_score、confidence
"""
import math
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ProductInput:
    """评分输入 — 所有字段 Optional，缺失 = None"""
    asin: str = ""
    title: str = ""
    category: str = ""
    price: Optional[float] = None
    bsr_rank: Optional[int] = None
    bsr_category: str = ""
    bsr_30d_ago: Optional[int] = None
    review_count: Optional[int] = None
    new_reviews_30d: Optional[int] = None
    rating: Optional[float] = None
    search_volume: Optional[int] = None
    competitor_count: Optional[int] = None
    top10_review_share: Optional[float] = None
    brand_count: Optional[int] = None
    seller_count: Optional[int] = None
    price_std: Optional[float] = None
    avg_price: Optional[float] = None
    cost_per_unit: Optional[float] = None
    google_trends_slope: Optional[float] = None
    social_mentions: Optional[int] = None
    social_growth_rate: Optional[float] = None
    is_seasonal: Optional[bool] = None
    patent_count: Optional[int] = None
    mandatory_cert_count: Optional[int] = None
    first_batch_cost: Optional[float] = None
    # 数据源标记
    data_source: str = "mock"  # real / ai / mock / real_partial


@dataclass
class SubScoreResult:
    """子维度评分结果"""
    score: Optional[float] = None  # None = 数据缺失，不可评分
    confidence: float = 0.0  # 0-1
    missing: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    explanation: str = ""


@dataclass
class ProductScore:
    """评分结果 v2

    拆分为四个维度：
    - risk_gate: 风险门控（BLOCKED / HIGH_RISK / NEEDS_REVIEW / PASS）
    - opportunity_score: 市场机会评分（market + competition + trend）
    - execution_score: 执行力评分（profit + barrier 逆转为执行力）
    - confidence: 整体置信度
    """
    # --- v2 新结构 ---
    risk_gate: str = ""  # BLOCKED / HIGH_RISK / NEEDS_REVIEW / PASS
    opportunity_score: Optional[float] = None  # 市场机会分 (market + competition + trend)
    execution_score: Optional[float] = None  # 执行力分 (profit + 执行门槛)
    overall_confidence: float = 0.0

    # --- 兼容旧字段 ---
    composite_score: Optional[float] = None
    market_score: Optional[float] = None
    market_confidence: float = 0.0
    competition_score: Optional[float] = None
    competition_confidence: float = 0.0
    profit_score: Optional[float] = None
    profit_confidence: float = 0.0
    trend_score: Optional[float] = None
    trend_confidence: float = 0.0
    execution_detail_score: Optional[float] = None  # 原 barrier_score
    execution_detail_confidence: float = 0.0

    # --- 元数据 ---
    missing_fields: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    grade: str = ""  # 空字符串 = 待补数据
    recommendation: str = ""  # 推荐 / 谨慎 / 观望 / 待补数据


class ScoringEngine:
    """选品综合评分引擎 v2"""

    # 机会评分权重：market + competition + trend
    OPPORTUNITY_WEIGHTS = {
        "market": 0.45,
        "competition": 0.35,
        "trend": 0.20,
    }

    # 执行力评分权重：profit + execution_detail
    EXECUTION_WEIGHTS = {
        "profit": 0.55,
        "execution_detail": 0.45,
    }

    # 传统综合权重（兼容）
    WEIGHTS = {
        "market": 0.30,
        "competition": 0.25,
        "profit": 0.20,
        "trend": 0.15,
        "execution_detail": 0.10,
    }

    # 核心维度：缺失这些维度时大幅降低置信度
    CRITICAL_DIMENSIONS = {"market", "competition", "profit"}

    # 风险门控阈值
    RISK_GATE_THRESHOLDS = {
        "patent_blocked": 5,  # 专利 >= 5 → BLOCKED
        "patent_high_risk": 3,  # 专利 >= 3 → HIGH_RISK
        "cert_high_risk": 3,  # 强制认证 >= 3 → HIGH_RISK
        "batch_cost_high_risk": 50000,  # 首批资金 >= 5万 → HIGH_RISK
    }

    def calculate(self, product: ProductInput) -> ProductScore:
        """计算综合评分"""
        market = self._score_market_demand(product)
        competition = self._score_competition(product)
        profit = self._score_profit(product)
        trend = self._score_trend(product)
        execution_detail = self._score_execution(product)

        sub_scores = {
            "market": market, "competition": competition,
            "profit": profit, "trend": trend, "execution_detail": execution_detail,
        }

        # 收集所有缺失字段
        all_missing = []
        all_evidence = []
        for dim, ss in sub_scores.items():
            dim_label = dim if dim != "execution_detail" else "执行力"
            all_missing.extend(f"[{dim_label}] {m}" for m in ss.missing)
            all_evidence.extend(ss.evidence)

        # --- 计算机会评分 (opportunity_score) ---
        opportunity = self._calc_weighted(
            {"market": market, "competition": competition, "trend": trend},
            self.OPPORTUNITY_WEIGHTS,
        )

        # --- 计算执行力评分 (execution_score) ---
        execution = self._calc_weighted(
            {"profit": profit, "execution_detail": execution_detail},
            self.EXECUTION_WEIGHTS,
        )

        # --- 计算综合分 (兼容旧接口) ---
        composite = self._calc_weighted(sub_scores, self.WEIGHTS)

        # --- 计算置信度 ---
        avg_confidence = self._calc_confidence(sub_scores, self.WEIGHTS)

        # 置信度惩罚：缺失核心维度
        missing_critical = [
            dim for dim in self.CRITICAL_DIMENSIONS
            if sub_scores[dim].score is None
        ]
        if missing_critical:
            penalty = 0.3 * len(missing_critical)
            avg_confidence = max(0.0, avg_confidence - penalty)

        # 数据源置信度上限
        if product.data_source == "ai":
            avg_confidence = min(avg_confidence, 0.55)
        elif product.data_source == "real_partial":
            avg_confidence = max(0.0, avg_confidence - 0.15)
        elif product.data_source == "mock":
            avg_confidence = min(avg_confidence, 0.10)

        overall_confidence = round(avg_confidence, 2)

        # --- 风险门控 ---
        risk_gate = self._calc_risk_gate(product)

        # --- 等级 ---
        grade = ""
        recommendation = "待补数据"
        if composite is not None and overall_confidence >= 0.6:
            grade = self._grade(composite)
            recommendation = self._recommend(grade, overall_confidence, risk_gate)

        return ProductScore(
            # v2 新结构
            risk_gate=risk_gate,
            opportunity_score=round(opportunity, 2) if opportunity is not None else None,
            execution_score=round(execution, 2) if execution is not None else None,
            overall_confidence=overall_confidence,
            # 兼容
            composite_score=round(composite, 2) if composite is not None else None,
            market_score=round(market.score, 2) if market.score is not None else None,
            market_confidence=round(market.confidence, 2),
            competition_score=round(competition.score, 2) if competition.score is not None else None,
            competition_confidence=round(competition.confidence, 2),
            profit_score=round(profit.score, 2) if profit.score is not None else None,
            profit_confidence=round(profit.confidence, 2),
            trend_score=round(trend.score, 2) if trend.score is not None else None,
            trend_confidence=round(trend.confidence, 2),
            execution_detail_score=round(execution_detail.score, 2) if execution_detail.score is not None else None,
            execution_detail_confidence=round(execution_detail.confidence, 2),
            missing_fields=all_missing,
            evidence=all_evidence,
            grade=grade,
            recommendation=recommendation,
        )

    # ------------------------------------------------------------------
    # 风险门控
    # ------------------------------------------------------------------
    def _calc_risk_gate(self, p: ProductInput) -> str:
        """计算风险门控等级"""
        reasons = []

        if p.patent_count is not None:
            if p.patent_count >= self.RISK_GATE_THRESHOLDS["patent_blocked"]:
                return "BLOCKED"
            elif p.patent_count >= self.RISK_GATE_THRESHOLDS["patent_high_risk"]:
                reasons.append(f"专利风险 ({p.patent_count}件)")

        if p.mandatory_cert_count is not None:
            if p.mandatory_cert_count >= self.RISK_GATE_THRESHOLDS["cert_high_risk"]:
                reasons.append(f"认证复杂 ({p.mandatory_cert_count}项)")

        if p.first_batch_cost is not None:
            if p.first_batch_cost >= self.RISK_GATE_THRESHOLDS["batch_cost_high_risk"]:
                reasons.append(f"资金门槛高 (${p.first_batch_cost:,.0f})")

        if reasons:
            return "HIGH_RISK"

        # 如果核心维度缺失，标记为 NEEDS_REVIEW
        if p.cost_per_unit is None or p.price is None:
            return "NEEDS_REVIEW"

        return "PASS"

    # ------------------------------------------------------------------
    # 市场需求评分 (30%)
    # ------------------------------------------------------------------
    def _score_market_demand(self, p: ProductInput) -> SubScoreResult:
        missing = []
        evidence = []
        confidence_bits = []
        sub_scores = []

        if p.search_volume is not None and p.search_volume > 0:
            score = min(100, math.log(p.search_volume) / math.log(100000) * 100)
            sub_scores.append(("搜索量", 0.4, score))
            evidence.append(f"月搜索量 {p.search_volume:,}")
            confidence_bits.append(0.8)
        else:
            missing.append("搜索量")

        if p.bsr_30d_ago is not None and p.bsr_rank is not None and p.bsr_30d_ago > 0 and p.bsr_rank > 0:
            bsr_change = (p.bsr_rank / p.bsr_30d_ago - 1) * 100
            score = max(0, 100 - bsr_change)
            sub_scores.append(("BSR趋势", 0.3, score))
            evidence.append(f"BSR 30天变化 {bsr_change:+.1f}%")
            confidence_bits.append(0.8)
        else:
            missing.append("BSR 30天历史")

        if p.review_count is not None and p.new_reviews_30d is not None and p.review_count > 0:
            velocity = p.new_reviews_30d / p.review_count * 100
            score = min(100, velocity * 10)
            sub_scores.append(("评论增速", 0.3, score))
            evidence.append(f"30天新增评论 {p.new_reviews_30d}（增速 {velocity:.1f}%）")
            confidence_bits.append(0.7)
        else:
            missing.append("评论增速")

        if not sub_scores:
            return SubScoreResult(
                score=None, confidence=0.0, missing=missing,
                evidence=evidence, explanation="市场需求数据不足，无法评分"
            )

        total = sum(s * w for _, w, s in sub_scores)
        confidence = sum(confidence_bits) / len(confidence_bits) if confidence_bits else 0.0

        return SubScoreResult(
            score=total, confidence=confidence, missing=missing,
            evidence=evidence,
            explanation=f"基于 {len(sub_scores)}/{len(sub_scores)+len(missing)} 个维度评分"
        )

    # ------------------------------------------------------------------
    # 竞争度评分 (25%)
    # ------------------------------------------------------------------
    def _score_competition(self, p: ProductInput) -> SubScoreResult:
        missing = []
        evidence = []
        confidence_bits = []
        sub_scores = []

        if p.competitor_count is not None:
            score = 100 * (1 - self._sigmoid(p.competitor_count / 50))
            sub_scores.append(("竞品数量", 0.30, score))
            evidence.append(f"竞品 {p.competitor_count} 个")
            confidence_bits.append(0.7)
        else:
            missing.append("竞品数量")

        if p.top10_review_share is not None:
            if p.top10_review_share < 0.3:
                score = 90
            elif p.top10_review_share < 0.5:
                score = 70
            elif p.top10_review_share < 0.7:
                score = 40
            else:
                score = 10
            sub_scores.append(("评论集中度", 0.30, score))
            evidence.append(f"Top10 评论占比 {p.top10_review_share:.0%}")
            confidence_bits.append(0.7)
        else:
            missing.append("评论集中度")

        if p.brand_count is not None and p.seller_count is not None and p.seller_count > 0:
            ratio = p.brand_count / p.seller_count
            score = min(100, ratio * 100)
            sub_scores.append(("品牌集中度", 0.20, score))
            evidence.append(f"品牌/卖家比 {ratio:.2f}")
            confidence_bits.append(0.6)
        else:
            missing.append("品牌/卖家数据")

        if p.price_std is not None and p.avg_price is not None and p.avg_price > 0:
            dispersion = p.price_std / p.avg_price
            if dispersion > 0.3:
                score = 80
            elif dispersion > 0.15:
                score = 60
            else:
                score = 30
            sub_scores.append(("价格分散度", 0.20, score))
            evidence.append(f"价格离散度 {dispersion:.2f}")
            confidence_bits.append(0.6)
        else:
            missing.append("价格分散度")

        if not sub_scores:
            return SubScoreResult(
                score=None, confidence=0.0, missing=missing,
                evidence=evidence, explanation="竞争数据不足，无法评分"
            )

        total = sum(s * w for _, w, s in sub_scores)
        confidence = sum(confidence_bits) / len(confidence_bits) if confidence_bits else 0.0

        return SubScoreResult(
            score=total, confidence=confidence, missing=missing,
            evidence=evidence,
            explanation=f"基于 {len(sub_scores)}/{len(sub_scores)+len(missing)} 个维度评分"
        )

    # ------------------------------------------------------------------
    # 利润率评分 (20%)
    # ------------------------------------------------------------------
    def _score_profit(self, p: ProductInput) -> SubScoreResult:
        missing = []
        evidence = []

        if p.price is None or p.price <= 0:
            missing.append("售价")
        if p.cost_per_unit is None or p.cost_per_unit <= 0:
            missing.append("成本")

        if missing:
            return SubScoreResult(
                score=None, confidence=0.0, missing=missing,
                evidence=["利润数据缺失，需补充售价和成本"],
                explanation="缺少售价或成本数据，无法计算利润率"
            )

        margin = (p.price - p.cost_per_unit) / p.price

        if margin >= 0.50:
            score = 100
        elif margin >= 0.30:
            score = 80
        elif margin >= 0.20:
            score = 60
        elif margin >= 0.10:
            score = 40
        elif margin >= 0:
            score = 20
        else:
            score = 0

        evidence.append(f"售价 ${p.price:.2f} / 成本 ${p.cost_per_unit:.2f}")
        evidence.append(f"利润率 {margin:.1%}")

        confidence = 0.7

        return SubScoreResult(
            score=score, confidence=confidence, missing=missing,
            evidence=evidence,
            explanation=f"净利润率 {margin:.1%}"
        )

    # ------------------------------------------------------------------
    # 趋势评分 (15%)
    # ------------------------------------------------------------------
    def _score_trend(self, p: ProductInput) -> SubScoreResult:
        missing = []
        evidence = []
        confidence_bits = []
        sub_scores = []

        if p.google_trends_slope is not None:
            slope = p.google_trends_slope
            if slope > 0.5:
                score = 90
            elif slope > 0.2:
                score = 75
            elif slope > 0:
                score = 60
            elif slope > -0.1:
                score = 40
            else:
                score = 20
            sub_scores.append(("趋势斜率", 0.4, score))
            evidence.append(f"Google Trends 斜率 {slope:.2f}")
            confidence_bits.append(0.7)
        else:
            missing.append("Google Trends 趋势")

        if p.social_growth_rate is not None:
            rate = p.social_growth_rate
            if rate > 0.5:
                score = 90
            elif rate > 0.2:
                score = 70
            elif rate > 0:
                score = 50
            else:
                score = 30
            sub_scores.append(("社媒热度", 0.3, score))
            evidence.append(f"社媒增长率 {rate:.1%}")
            confidence_bits.append(0.5)
        else:
            missing.append("社媒热度")

        if p.is_seasonal is not None:
            score = 30 if p.is_seasonal else 80
            sub_scores.append(("季节性", 0.3, score))
            evidence.append("季节性产品" if p.is_seasonal else "非季节性产品")
            confidence_bits.append(0.6)
        else:
            missing.append("季节性判断")

        if not sub_scores:
            return SubScoreResult(
                score=None, confidence=0.0, missing=missing,
                evidence=evidence, explanation="趋势数据不足，无法评分"
            )

        total = sum(s * w for _, w, s in sub_scores)
        confidence = sum(confidence_bits) / len(confidence_bits) if confidence_bits else 0.0

        return SubScoreResult(
            score=total, confidence=confidence, missing=missing,
            evidence=evidence,
            explanation=f"基于 {len(sub_scores)}/{len(sub_scores)+len(missing)} 个维度评分"
        )

    # ------------------------------------------------------------------
    # 执行力评分 (10%) — 原 barrier_score，逆向为执行力
    # ------------------------------------------------------------------
    def _score_execution(self, p: ProductInput) -> SubScoreResult:
        """执行力评分：衡量卖家执行该产品的难度

        与 barrier_score 相反：
        - 高专利/认证/资金 → 执行力低 → 低分
        - 低专利/认证/资金 → 执行容易 → 高分
        """
        m = []
        e = []
        c = []
        ss = []

        if p.patent_count is not None:
            if p.patent_count == 0:
                score = 95  # 无专利风险，执行容易
            elif p.patent_count <= 2:
                score = 65  # 少量专利，需注意
            elif p.patent_count <= 4:
                score = 35  # 较多专利，需要规避
            else:
                score = 10  # 专利密集，执行困难
            ss.append(("专利风险", 0.4, score))
            e.append(f"相关专利 {p.patent_count} 件")
            c.append(0.5)
        else:
            m.append("专利数据")

        if p.mandatory_cert_count is not None:
            if p.mandatory_cert_count == 0:
                score = 95  # 无需认证，执行容易
            elif p.mandatory_cert_count == 1:
                score = 70
            elif p.mandatory_cert_count == 2:
                score = 45
            else:
                score = 15  # 多项认证，执行复杂
            ss.append(("认证复杂度", 0.3, score))
            e.append(f"强制认证 {p.mandatory_cert_count} 项")
            c.append(0.5)
        else:
            m.append("认证数据")

        if p.first_batch_cost is not None:
            if p.first_batch_cost <= 5000:
                score = 95  # 低资金门槛，容易启动
            elif p.first_batch_cost <= 20000:
                score = 70
            elif p.first_batch_cost <= 50000:
                score = 40
            else:
                score = 10  # 高资金门槛，执行困难
            ss.append(("资金门槛", 0.3, score))
            e.append(f"首批资金 ${p.first_batch_cost:,.0f}")
            c.append(0.6)
        else:
            m.append("首批资金")

        if not ss:
            return SubScoreResult(
                score=None, confidence=0.0, missing=m,
                evidence=e, explanation="执行力数据不足，无法评分"
            )

        total = sum(s * w for _, w, s in ss)
        conf = sum(c) / len(c) if c else 0.0

        return SubScoreResult(
            score=total, confidence=conf, missing=m,
            evidence=e,
            explanation=f"基于 {len(ss)}/{len(ss)+len(m)} 个维度评分"
        )

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    @staticmethod
    def _sigmoid(x: float) -> float:
        return 1 / (1 + math.exp(-x))

    @staticmethod
    def _calc_weighted(sub_scores: dict, weights: dict) -> Optional[float]:
        """计算加权平均分"""
        available = {}
        for dim, ss in sub_scores.items():
            if ss.score is not None:
                available[dim] = ss.score

        if not available:
            return None

        total_weight = sum(weights.get(dim, 0) for dim in available)
        if total_weight == 0:
            return None

        return sum(
            available[dim] * weights.get(dim, 0) / total_weight
            for dim in available
        )

    @staticmethod
    def _calc_confidence(sub_scores: dict, weights: dict) -> float:
        """计算加权置信度"""
        available = {}
        for dim, ss in sub_scores.items():
            if ss.score is not None:
                available[dim] = ss.confidence

        if not available:
            return 0.0

        total_weight = sum(weights.get(dim, 0) for dim in available)
        if total_weight == 0:
            return 0.0

        return sum(
            available[dim] * weights.get(dim, 0) / total_weight
            for dim in available
        )

    @staticmethod
    def _grade(score: float) -> str:
        if score >= 80:
            return "S"
        elif score >= 65:
            return "A"
        elif score >= 50:
            return "B"
        elif score >= 35:
            return "C"
        else:
            return "D"

    @staticmethod
    def _recommend(grade: str, confidence: float, risk_gate: str = "PASS") -> str:
        if risk_gate == "BLOCKED":
            return "不推荐"
        if risk_gate == "HIGH_RISK":
            return "高风险，谨慎评估"

        if grade in ("S", "A"):
            return "推荐" if confidence >= 0.7 else "谨慎推荐"
        elif grade == "B":
            return "谨慎"
        elif grade == "C":
            return "观望"
        else:
            return "不推荐"


# ============================================================================
# 测试
# ============================================================================
if __name__ == "__main__":
    engine = ScoringEngine()

    # 测试：数据充足的产品
    ideal = ProductInput(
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
        top10_review_share=0.25,
        brand_count=15,
        seller_count=25,
        price_std=45,
        avg_price=150,
        cost_per_unit=80,
        google_trends_slope=0.6,
        social_mentions=5000,
        social_growth_rate=0.4,
        is_seasonal=False,
        patent_count=3,
        mandatory_cert_count=1,
        first_batch_cost=15000,
    )
    score = engine.calculate(ideal)
    print(f"理想产品:")
    print(f"  risk_gate={score.risk_gate}")
    print(f"  opportunity_score={score.opportunity_score}")
    print(f"  execution_score={score.execution_score}")
    print(f"  综合={score.composite_score}, 置信度={score.overall_confidence}")
    print(f"  等级={score.grade}, 推荐={score.recommendation}")
    print(f"  缺失字段: {score.missing_fields}")

    # 测试：高风险产品
    high_risk = ProductInput(
        asin="B00RISKY",
        title="Risky Product",
        category="electronics",
        price=29.99,
        bsr_rank=5000,
        review_count=100,
        rating=4.0,
        patent_count=6,
        mandatory_cert_count=4,
        first_batch_cost=80000,
        cost_per_unit=15,
    )
    score2 = engine.calculate(high_risk)
    print(f"\n高风险产品:")
    print(f"  risk_gate={score2.risk_gate}")
    print(f"  execution_score={score2.execution_score}")
    print(f"  推荐={score2.recommendation}")

    # 测试：完全空数据
    empty = ProductInput(asin="B00EMPTY")
    score3 = engine.calculate(empty)
    print(f"\n空产品:")
    print(f"  risk_gate={score3.risk_gate}")
    print(f"  opportunity_score={score3.opportunity_score}")
    print(f"  execution_score={score3.execution_score}")
    print(f"  推荐={score3.recommendation}")