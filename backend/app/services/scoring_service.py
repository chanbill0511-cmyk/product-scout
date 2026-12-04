"""选品评分引擎 v4 — 三层决策架构

核心理念：
- 缺失数据标记为 unknown，不给默认分假装知道
- 每个子维度返回 score + confidence + missing + evidence
- 综合分按"有数据"的维度加权，但受缺失字段惩罚
- 置信度 < 0.6 时不给等级，显示"待补数据"

v4 三层决策架构：
  第一层：硬性拦截 — 专利/认证/利润为负/Amazon 自营过高
  第二层：机会评分 — 需求、低评论窗口、品牌分散度、价格带空间、评论增速
  第三层：执行评分 — 毛利安全垫、首批资金、供应链复杂度、广告容忍度

v4 输出增强：
  - entry_reasons: 进入理由
  - veto_reasons: 否决理由
  - must_fill_data: 必须补数项
  - next_verification_actions: 下一步验证动作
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
    top3_review_share: Optional[float] = None
    brand_count: Optional[int] = None
    seller_count: Optional[int] = None
    price_std: Optional[float] = None
    avg_price: Optional[float] = None
    # v3 竞品指标
    brand_hhi: Optional[float] = None
    low_review_ratio: Optional[float] = None
    amazon_brand_share: Optional[float] = None
    price_dispersion: Optional[float] = None
    rating_gap: Optional[float] = None
    cost_per_unit: Optional[float] = None
    # v4.1: 真实净利润（CostEngine 计算，含 FBA/佣金/广告/退货/头程）
    net_profit: Optional[float] = None        # 单件真实净利润
    profit_margin: Optional[float] = None      # 真实净利润率 (%)
    break_even_acos: Optional[float] = None    # 最大可承受 ACOS
    total_fees: Optional[float] = None         # 总费用（FBA+佣金+广告+退货+头程）
    google_trends_slope: Optional[float] = None
    social_mentions: Optional[int] = None
    social_growth_rate: Optional[float] = None
    is_seasonal: Optional[bool] = None
    patent_count: Optional[int] = None
    mandatory_cert_count: Optional[int] = None
    first_batch_cost: Optional[float] = None
    # 数据源标记
    data_source: str = "mock"  # real / ai / mock / real_partial
    # v5.6: Showstopper 阻断项
    required_safety_certs: Optional[list] = None  # 产品必须的安全认证列表 (CE, FCC, UL, CPC 等)
    safety_certs_missing: Optional[list] = None   # 缺失的安全认证
    ip_clearance: Optional[str] = None             # IP 初步筛查结果: 'clear' / 'risk_found' / 'pending' / None
    ip_risk_details: Optional[str] = None          # IP 风险详情
    wtp_ceiling: Optional[float] = None            # WTP 天花板价格（消费者最高支付意愿）
    wtp_ceiling_source: Optional[str] = None       # WTP 数据来源: 'competitor' / 'survey' / 'ai' / 'unknown'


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
    """评分结果 v4 — 三层决策输出

    三个维度：
    - risk_gate: 硬性拦截（BLOCKED / HIGH_RISK / NEEDS_REVIEW / PASS）
    - opportunity_score: 机会评分（需求 + 低评论窗口 + 品牌分散度 + 价格带空间 + 评论增速）
    - execution_score: 执行评分（毛利安全垫 + 首批资金 + 供应链复杂度 + 广告容忍度）
    """
    # --- v4 核心结构 ---
    risk_gate: str = ""  # BLOCKED / HIGH_RISK / NEEDS_REVIEW / PASS
    opportunity_score: Optional[float] = None  # 机会分
    execution_score: Optional[float] = None  # 执行分
    overall_confidence: float = 0.0

    # --- v4 决策理由 ---
    entry_reasons: list = field(default_factory=list)  # 进入理由
    veto_reasons: list = field(default_factory=list)  # 否决理由
    must_fill_data: list = field(default_factory=list)  # 必须补数项
    next_verification_actions: list = field(default_factory=list)  # 下一步验证动作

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
    execution_detail_score: Optional[float] = None
    execution_detail_confidence: float = 0.0
    # v5.6: 差异化评分 — 紫牛评估
    differentiation_score: Optional[float] = None
    differentiation_confidence: float = 0.0

    # --- 元数据 ---
    missing_fields: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    grade: str = ""  # 空字符串 = 待补数据
    decision: str = ""  # v4.1: 决策矩阵结论 (RECOMMEND / CAUTIOUS / WATCH / BLOCKED / NEEDS_DATA)
    recommendation: str = ""  # 推荐 / 谨慎 / 观望 / 不推荐 / 待补数据

    # v5.6: Showstopper 阻断详情
    showstopper: dict = field(default_factory=dict)  # {triggered: bool, reasons: [], details: {...}}


class ScoringEngine:
    """选品综合评分引擎 v5.6 — 三层决策 + Showstopper 阻断

    第零层：Showstopper 阻断 (v5.6 新增)
      - 安全认证缺失 (CE/FCC/UL/CPC)
      - IP 侵权风险 (商标/外观/设计)
      - WTP 天花板不可行 (目标售价 > 消费者支付意愿)

    第一层：硬性拦截
      - 专利 ≥ 5 → BLOCKED
      - 利润率为负 → BLOCKED
      - Amazon 自营 ≥ 50% → BLOCKED
      - 认证 ≥ 3 / 首批资金 ≥ $50K → HIGH_RISK

    第二层：机会评分
      - 需求（搜索量 + BSR 趋势 + 评论增速）
      - 低评论窗口（low_review_ratio）
      - 品牌分散度（brand HHI）
      - 价格带空间（price_dispersion）
      - 评论增速

    第三层：执行评分
      - 毛利安全垫（利润率 + break_even_acos）
      - 首批资金（first_batch_cost）
      - 供应链复杂度（专利 + 认证）
      - 广告容忍度（利润空间决定广告预算上限）
    """

    # 机会评分权重：market + competition + trend + differentiation (v5.6)
    OPPORTUNITY_WEIGHTS = {
        "market": 0.35,
        "competition": 0.30,
        "trend": 0.15,
        "differentiation": 0.20,
    }

    # 执行力评分权重：profit + execution_detail
    EXECUTION_WEIGHTS = {
        "profit": 0.55,
        "execution_detail": 0.45,
    }

    # 传统综合权重（兼容）
    WEIGHTS = {
        "market": 0.25,
        "competition": 0.20,
        "profit": 0.18,
        "trend": 0.12,
        "execution_detail": 0.10,
        "differentiation": 0.15,
    }

    # 核心维度：缺失这些维度时大幅降低置信度
    CRITICAL_DIMENSIONS = {"market", "competition", "profit"}

    # 风险门控阈值 v4
    RISK_GATE_THRESHOLDS = {
        "patent_blocked": 5,  # 专利 >= 5 → BLOCKED
        "patent_high_risk": 3,  # 专利 >= 3 → HIGH_RISK
        "cert_high_risk": 3,  # 强制认证 >= 3 → HIGH_RISK
        "batch_cost_high_risk": 50000,  # 首批资金 >= 5万 → HIGH_RISK
        "amazon_share_blocked": 0.5,  # Amazon 自营 >= 50% → BLOCKED
        "amazon_share_high_risk": 0.3,  # Amazon 自营 >= 30% → HIGH_RISK
    }

    # v5.6: 产品品类 → 强制安全认证映射
    CATEGORY_SAFETY_CERTS = {
        "electronics": ["FCC", "UL", "CE"],
        "baby": ["CPC", "ASTM F963"],
        "toys": ["CPC", "ASTM F963"],
        "beauty": ["FDA Registration"],
        "health": ["FDA Registration"],
        "clothing": ["CPSC", "Flammability Test"],
        "kitchen": ["FDA Food Contact"],
        "sports": ["ASTM", "CPSC"],
        "pet": ["FDA", "Material Safety"],
        "home": ["CPSC", "Flammability Test"],
        "jewelry": ["CPSIA", "Lead Test"],
        "shoes": ["CPSC", "Material Safety"],
        "office": ["CPSC"],
        "tools": ["UL", "FCC (if motorized)"],
    }

    def _check_showstopper(self, p: ProductInput) -> dict:
        """第零层：Showstopper 阻断检查（一票否决）

        Selikoff 核心原则：在花一分钱之前，先查三个阻断项：
        1. 安全认证 — 缺失必要认证 → BLOCKED
        2. IP 侵权风险 — 初步筛查发现风险 → BLOCKED
        3. WTP 天花板 — 目标售价超过消费者支付意愿 → BLOCKED

        Returns:
            {triggered: bool, reasons: list, details: dict}
        """
        triggered = False
        reasons = []
        details = {}

        # --- 1. 安全认证检查 ---
        safety_certs_result = self._check_safety_certs(p)
        details["safety_certs"] = safety_certs_result
        if safety_certs_result["blocked"]:
            triggered = True
            reasons.append(safety_certs_result["reason"])

        # --- 2. IP 侵权风险检查 ---
        ip_result = self._check_ip_clearance(p)
        details["ip_clearance"] = ip_result
        if ip_result["blocked"]:
            triggered = True
            reasons.append(ip_result["reason"])

        # --- 3. WTP 天花板检查 ---
        wtp_result = self._check_wtp_ceiling(p)
        details["wtp_ceiling"] = wtp_result
        if wtp_result["blocked"]:
            triggered = True
            reasons.append(wtp_result["reason"])

        return {"triggered": triggered, "reasons": reasons, "details": details}

    def _check_safety_certs(self, p: ProductInput) -> dict:
        """检查安全认证是否满足

        如果 required_safety_certs 已提供，直接检查缺失项。
        如果未提供，根据品类推断必要认证。
        """
        # 如果已明确传入缺失列表，直接使用
        if p.safety_certs_missing is not None and len(p.safety_certs_missing) > 0:
            return {
                "blocked": True,
                "reason": f"安全认证缺失: {', '.join(p.safety_certs_missing)}",
                "required": p.required_safety_certs or [],
                "missing": p.safety_certs_missing,
                "category": p.category,
            }

        # 如果明确标记为已通过，返回 safe
        if p.required_safety_certs is not None and p.safety_certs_missing == []:
            return {
                "blocked": False,
                "reason": "",
                "required": p.required_safety_certs,
                "missing": [],
                "category": p.category,
            }

        # 根据品类推断必要认证
        cat = p.category.lower() if p.category else ""
        required = self.CATEGORY_SAFETY_CERTS.get(cat, [])
        if required:
            return {
                "blocked": False,
                "reason": "",
                "required": required,
                "missing": None,  # 不确定是否缺失，标记为需要验证
                "category": cat,
                "warning": "安全认证需人工确认，建议验证产品是否已取得相关认证",
            }

        return {
            "blocked": False,
            "reason": "",
            "required": [],
            "missing": None,
            "category": cat,
            "note": "未识别到高安全要求品类",
        }

    def _check_ip_clearance(self, p: ProductInput) -> dict:
        """检查 IP 初步筛查结果

        ip_clearance:
        - 'clear' → 通过
        - 'risk_found' → 阻断
        - 'pending' / None → 标记为需要验证，不阻断但警告
        """
        if p.ip_clearance == "risk_found":
            return {
                "blocked": True,
                "reason": f"IP 侵权风险: {p.ip_risk_details or '发现潜在侵权风险'}",
                "clearance": "risk_found",
                "details": p.ip_risk_details,
            }
        elif p.ip_clearance == "clear":
            return {
                "blocked": False,
                "reason": "",
                "clearance": "clear",
                "details": p.ip_risk_details,
            }
        elif p.ip_clearance == "pending":
            return {
                "blocked": False,
                "reason": "",
                "clearance": "pending",
                "details": p.ip_risk_details,
                "warning": "IP 筛查尚未完成，建议在采购前确认",
            }
        return {"blocked": False, "reason": "", "clearance": None, "note": "未进行 IP 筛查"}

    def _check_wtp_ceiling(self, p: ProductInput) -> dict:
        """检查 WTP 天花板：目标售价是否超过消费者支付意愿

        WTP 天花板：消费者愿意为该品类产品支付的最高价格。
        如果目标售价 > WTP 天花板，产品在定价上不可行。
        """
        if p.wtp_ceiling is None:
            return {"blocked": False, "reason": "", "wtp_ceiling": None, "note": "缺少 WTP 数据"}

        if p.price is None:
            return {"blocked": False, "reason": "", "wtp_ceiling": p.wtp_ceiling, "note": "缺少目标售价数据"}

        target_price = p.price
        if target_price > p.wtp_ceiling * 1.2:  # 超过天花板 20% 视为不可行
            return {
                "blocked": True,
                "reason": f"目标售价 (${target_price:.2f}) 超过 WTP 天花板 (${p.wtp_ceiling:.2f}) 20%",
                "wtp_ceiling": p.wtp_ceiling,
                "target_price": target_price,
                "gap_pct": round((target_price - p.wtp_ceiling) / p.wtp_ceiling * 100, 1),
                "source": p.wtp_ceiling_source,
            }
        elif target_price > p.wtp_ceiling:
            # 接近天花板，发出警告
            return {
                "blocked": False,
                "reason": "",
                "wtp_ceiling": p.wtp_ceiling,
                "target_price": target_price,
                "gap_pct": round((target_price - p.wtp_ceiling) / p.wtp_ceiling * 100, 1),
                "source": p.wtp_ceiling_source,
                "warning": f"目标售价接近 WTP 天花板，溢价空间有限",
            }
        return {
            "blocked": False,
            "reason": "",
            "wtp_ceiling": p.wtp_ceiling,
            "target_price": target_price,
            "headroom_pct": round((p.wtp_ceiling - target_price) / p.wtp_ceiling * 100, 1),
            "source": p.wtp_ceiling_source,
        }

    def calculate(self, product: ProductInput) -> ProductScore:
        """计算综合评分 v5.6"""
        market = self._score_market_demand(product)
        competition = self._score_competition(product)
        profit = self._score_profit(product)
        trend = self._score_trend(product)
        execution_detail = self._score_execution(product)
        differentiation = self._score_differentiation(product)  # v5.6

        sub_scores = {
            "market": market, "competition": competition,
            "profit": profit, "trend": trend, "execution_detail": execution_detail,
            "differentiation": differentiation,
        }

        # 收集所有缺失字段
        all_missing = []
        all_evidence = []
        for dim, ss in sub_scores.items():
            dim_label = dim if dim != "execution_detail" else "执行力"
            all_missing.extend(f"[{dim_label}] {m}" for m in ss.missing)
            all_evidence.extend(ss.evidence)

        # --- v5.6: Showstopper 阻断检查（第零层） ---
        showstopper = self._check_showstopper(product)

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

        # --- 风险门控 (v5.6: Showstopper 优先) ---
        if showstopper["triggered"]:
            risk_gate = "BLOCKED"
        else:
            risk_gate = self._calc_risk_gate(product)

        # --- 等级 ---
        grade = ""
        decision = "待补数据"
        recommendation = "待补数据"
        if composite is not None and overall_confidence >= 0.6:
            grade = self._grade(composite)
            # v4.1: 决策矩阵替代简单推荐
            decision_result = self._decision_matrix(product, grade, overall_confidence, risk_gate)
            decision = decision_result["decision"]
            recommendation = decision_result["recommendation"]

        # --- v4: 决策理由生成 ---
        entry_reasons = self._generate_entry_reasons(product, sub_scores, risk_gate)
        veto_reasons = self._generate_veto_reasons(product, risk_gate, showstopper)
        must_fill = self._generate_must_fill_data(product, sub_scores)
        next_actions = self._generate_next_verification_actions(
            product, sub_scores, risk_gate, all_missing, showstopper
        )

        return ProductScore(
            # v4 核心结构
            risk_gate=risk_gate,
            opportunity_score=round(opportunity, 2) if opportunity is not None else None,
            execution_score=round(execution, 2) if execution is not None else None,
            overall_confidence=overall_confidence,
            # v4 决策理由
            entry_reasons=entry_reasons,
            veto_reasons=veto_reasons,
            must_fill_data=must_fill,
            next_verification_actions=next_actions,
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
            # v5.6: 差异化
            differentiation_score=round(differentiation.score, 2) if differentiation.score is not None else None,
            differentiation_confidence=round(differentiation.confidence, 2),
            missing_fields=all_missing,
            evidence=all_evidence,
            grade=grade,
            recommendation=recommendation,
            decision=decision,
            # v5.6: Showstopper 详情
            showstopper=showstopper,
        )

    # ------------------------------------------------------------------
    # 风险门控
    # ------------------------------------------------------------------
    def _calc_risk_gate(self, p: ProductInput) -> str:
        """计算风险门控等级 v4.1

        硬性拦截 (BLOCKED):
        - 专利 >= 5
        - 真实净利润 <= 0（基于 CostEngine 全成本计算）
        - 毛利率记分 <= 0（仅当无真实净利润时，作为降级备用）
        - Amazon 自营 >= 50%
        """
        reasons = []

        # 专利检查
        if p.patent_count is not None:
            if p.patent_count >= self.RISK_GATE_THRESHOLDS["patent_blocked"]:
                return "BLOCKED"
            elif p.patent_count >= self.RISK_GATE_THRESHOLDS["patent_high_risk"]:
                reasons.append(f"专利风险 ({p.patent_count}件)")

        # 强制认证
        if p.mandatory_cert_count is not None:
            if p.mandatory_cert_count >= self.RISK_GATE_THRESHOLDS["cert_high_risk"]:
                reasons.append(f"认证复杂 ({p.mandatory_cert_count}项)")

        # 首批资金
        if p.first_batch_cost is not None:
            if p.first_batch_cost >= self.RISK_GATE_THRESHOLDS["batch_cost_high_risk"]:
                reasons.append(f"资金门槛高 (${p.first_batch_cost:,.0f})")

        # v4.1: 真实净利润 <= 0 → BLOCKED（最优先）
        if p.net_profit is not None:
            if p.net_profit <= 0:
                return "BLOCKED"

        # v4.1: 降级检查 — 无真实净利润时，用毛利做粗略判断
        if p.net_profit is None and p.price is not None and p.cost_per_unit is not None and p.price > 0:
            gross_margin = (p.price - p.cost_per_unit) / p.price
            if gross_margin <= 0:
                return "BLOCKED"

        # v4: Amazon 自营过高 → BLOCKED
        if p.amazon_brand_share is not None:
            if p.amazon_brand_share >= self.RISK_GATE_THRESHOLDS["amazon_share_blocked"]:
                return "BLOCKED"
            elif p.amazon_brand_share >= self.RISK_GATE_THRESHOLDS["amazon_share_high_risk"]:
                reasons.append(f"Amazon 自营占比较高 ({p.amazon_brand_share:.0%})")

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
    # 竞争度评分 (25%) — v3: 优先使用真实竞品指标
    # ------------------------------------------------------------------
    def _score_competition(self, p: ProductInput) -> SubScoreResult:
        missing = []
        evidence = []
        confidence_bits = []
        sub_scores = []

        # --- v3 指标(优先)：低评论首页比 -- 新卖家切入机会 ---
        if p.low_review_ratio is not None:
            if p.low_review_ratio >= 0.3:
                score = 95  # 30%以上低评论在首页，新卖家机会大
            elif p.low_review_ratio >= 0.15:
                score = 80
            elif p.low_review_ratio >= 0.05:
                score = 65
            else:
                score = 40  # 低评论首页比低，老卖家壁垒高
            sub_scores.append(("低评论首页比", 0.25, score))
            evidence.append(f"低评论首页比 {p.low_review_ratio:.0%}")
            confidence_bits.append(0.85)  # 真实竞品数据，置信度高
        else:
            missing.append("v3 低评论首页比")

        # --- v3 指标：Amazon 自营占比 ---
        if p.amazon_brand_share is not None:
            if p.amazon_brand_share == 0:
                score = 95  # 无 Amazon 自营，机会大
            elif p.amazon_brand_share <= 0.1:
                score = 80
            elif p.amazon_brand_share <= 0.2:
                score = 65
            elif p.amazon_brand_share <= 0.4:
                score = 40
            else:
                score = 15  # Amazon 自营过半，竞争激烈
            sub_scores.append(("Amazon 自营占比", 0.20, score))
            evidence.append(f"Amazon 自营占比 {p.amazon_brand_share:.0%}")
            confidence_bits.append(0.85)
        else:
            missing.append("v3 Amazon 自营占比")

        # --- v3 指标：品牌 HHI ---
        if p.brand_hhi is not None:
            if p.brand_hhi < 1000:
                score = 95  # 高度分散
            elif p.brand_hhi < 1500:
                score = 80
            elif p.brand_hhi < 2500:
                score = 60
            elif p.brand_hhi < 4000:
                score = 35
            else:
                score = 10  # 高度集中
            sub_scores.append(("品牌 HHI", 0.20, score))
            evidence.append(f"品牌 HHI {p.brand_hhi:.0f}")
            confidence_bits.append(0.85)
        else:
            missing.append("v3 品牌 HHI")

        # --- v3 指标：评分缺口 ---
        if p.rating_gap is not None:
            if p.rating_gap >= 0.8:
                score = 85  # 差距大，有差异化空间
            elif p.rating_gap >= 0.4:
                score = 70
            elif p.rating_gap >= 0.2:
                score = 55
            else:
                score = 35  # 评分接近，难以突破
            sub_scores.append(("评分缺口", 0.15, score))
            evidence.append(f"评分缺口 {p.rating_gap:.2f}")
            confidence_bits.append(0.85)
        else:
            missing.append("v3 评分缺口")

        # --- v3 指标：价格离散度 ---
        if p.price_dispersion is not None:
            if p.price_dispersion > 0.4:
                score = 90  # 价格离散大，定价空间大
            elif p.price_dispersion > 0.2:
                score = 75
            elif p.price_dispersion > 0.1:
                score = 55
            else:
                score = 30
            sub_scores.append(("价格离散度", 0.10, score))
            evidence.append(f"价格离散度 {p.price_dispersion:.2f}")
            confidence_bits.append(0.85)
        else:
            missing.append("v3 价格离散度")

        # --- v3 指标：Top3 评论集中度 ---
        if p.top3_review_share is not None:
            if p.top3_review_share < 0.3:
                score = 90
            elif p.top3_review_share < 0.5:
                score = 70
            elif p.top3_review_share < 0.7:
                score = 40
            else:
                score = 10
            sub_scores.append(("评论集中度", 0.10, score))
            evidence.append(f"Top3 评论占比 {p.top3_review_share:.0%}")
            confidence_bits.append(0.85)
        else:
            missing.append("评论集中度")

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
            explanation=f"基于 v3 竞品指标 {len(sub_scores)}/{len(sub_scores)+len(missing)} 个维度评分"
        )

    # ------------------------------------------------------------------
    # 利润率评分 (20%) — v4.1: 优先使用真实净利润率
    # ------------------------------------------------------------------
    def _score_profit(self, p: ProductInput) -> SubScoreResult:
        missing = []
        evidence = []
        confidence = 0.0

        # v4.6: 真实净利润率 — 区分完整 CostEngine 和 SupplyChain 估算
        if p.profit_margin is not None and p.net_profit is not None:
            margin = p.profit_margin  # 已是百分比，如 15.2 表示 15.2%
            net = p.net_profit

            # v4.6: 检查是否缺少 break_even_acos 或 total_fees（SupplyChain 估算）
            has_full_cost = p.break_even_acos is not None and p.total_fees is not None

            if has_full_cost:
                # CostEngine 完整路径：高置信度，正常评分
                confidence = 0.85
                if margin >= 25:
                    score = 100
                elif margin >= 15:
                    score = 80
                elif margin >= 10:
                    score = 60
                elif margin >= 5:
                    score = 40
                elif margin > 0:
                    score = 20
                elif margin <= 0:
                    score = 0  # 净利润为负
                evidence.append(f"真实净利润 ${net:.2f} / 净利润率 {margin:.1f}%")
                evidence.append(f"总费用 ${p.total_fees:.2f}（含 FBA/佣金/广告/退货/头程）")
                evidence.append(f"最大可承受 ACOS {p.break_even_acos:.1f}%")
                explanation = f"真实净利润率 {margin:.1f}%（基于 CostEngine 全成本计算）"
            else:
                # v4.6: SupplyChain 估算路径 — 缺 ACOS/total_fees，降置信度 + 封顶
                confidence = 0.5
                if margin >= 25:
                    score = 70  # 封顶
                elif margin >= 15:
                    score = 60
                elif margin >= 10:
                    score = 45
                elif margin >= 5:
                    score = 30
                elif margin > 0:
                    score = 15
                elif margin <= 0:
                    score = 0
                evidence.append(f"估算净利润 ${net:.2f} / 净利润率 {margin:.1f}%")
                evidence.append("⚠️ 缺少 break_even_acos 和 total_fees（供应链估算，非完整 CostEngine）")
                explanation = f"估算净利润率 {margin:.1f}%（基于供应链估算，缺少 ACOS 安全垫和总费用，置信度低）"

            return SubScoreResult(
                score=score, confidence=confidence, missing=missing,
                evidence=evidence,
                explanation=explanation
            )

        # 降级：仅有售价和采购成本时，用毛利估算（不可靠，置信度低）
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

        gross_margin = (p.price - p.cost_per_unit) / p.price

        if gross_margin >= 0.50:
            score = 70  # 降级：毛利高但未经全成本验证
        elif gross_margin >= 0.30:
            score = 55
        elif gross_margin >= 0.20:
            score = 40
        elif gross_margin >= 0.10:
            score = 25
        elif gross_margin >= 0:
            score = 10
        else:
            score = 0

        evidence.append(f"售价 ${p.price:.2f} / 采购成本 ${p.cost_per_unit:.2f}")
        evidence.append(f"毛利率 {gross_margin:.1%}（⚠️ 未含 FBA/佣金/广告/退货/头程，建议启用 CostEngine 全成本计算）")

        confidence = 0.4  # 毛利估算不可靠

        return SubScoreResult(
            score=score, confidence=confidence, missing=missing,
            evidence=evidence,
            explanation=f"毛利率 {gross_margin:.1%}（仅售价-采购成本，不可靠）"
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

    # ==================================================================
    # v5.6: 差异化评分 — 紫牛评估 (Selikoff Differentiated Products)
    # ==================================================================

    def _score_differentiation(self, p: ProductInput) -> SubScoreResult:
        """评估产品差异化程度

        Selikoff 核心原则：差异化 = 定价权 = 利润。
        通过四个维度评估产品是否具备"紫牛"特质：
        1. 价格离散度 (price_dispersion) — 高离散度 → 差异化空间大
        2. 品牌集中度 (brand_hhi) — 低集中度 → 新品牌有机会
        3. 专利壁垒 (patent_count) — 有专利 → 护城河
        4. 评论差距 (rating_gap) — 存在差评竞品 → 改进空间
        """
        m, e, c = [], [], []

        # 1. 价格离散度 → 差异化空间
        if p.price_dispersion is not None:
            if p.price_dispersion > 0.4:  # 高离散
                e.append(f"价格离散度高 ({p.price_dispersion:.2f})，差异化空间大")
                c.append(0.7)
                score_pd = 85
            elif p.price_dispersion > 0.2:
                e.append(f"价格离散度中等 ({p.price_dispersion:.2f})，存在差异化空间")
                c.append(0.7)
                score_pd = 60
            else:
                e.append(f"价格离散度低 ({p.price_dispersion:.2f})，价格竞争激烈")
                c.append(0.7)
                score_pd = 30
        else:
            m.append("价格离散度")
            score_pd = 50

        # 2. 品牌集中度 → 新品牌入场机会
        if p.brand_hhi is not None:
            if p.brand_hhi < 0.15:  # 低集中
                e.append(f"品牌集中度低 (HHI {p.brand_hhi:.3f})，新品牌有机会")
                c.append(0.7)
                score_brand = 80
            elif p.brand_hhi < 0.25:
                e.append(f"品牌集中度中等 (HHI {p.brand_hhi:.3f})")
                c.append(0.7)
                score_brand = 55
            else:
                e.append(f"品牌集中度高 (HHI {p.brand_hhi:.3f})，新品牌进入困难")
                c.append(0.7)
                score_brand = 25
        else:
            m.append("品牌集中度")
            score_brand = 50

        # 3. 专利壁垒 → 护城河深度
        if p.patent_count is not None:
            if p.patent_count >= 3:
                e.append(f"专利壁垒高 ({p.patent_count} 项)，但进入风险也高")
                c.append(0.8)
                score_patent = 40  # 有专利 = 壁垒 + 风险
            elif p.patent_count >= 1:
                e.append(f"存在专利 ({p.patent_count} 项)，可建立护城河")
                c.append(0.8)
                score_patent = 70
            else:
                e.append("无明显专利壁垒")
                c.append(0.5)
                score_patent = 50
        else:
            m.append("专利数据")
            score_patent = 50

        # 4. 评论差距 → 改进空间（差评竞品多 = 有改进空间）
        if p.low_review_ratio is not None:
            if p.low_review_ratio > 0.5:  # 超过 50% 竞品差评
                e.append(f"低评竞品比例高 ({p.low_review_ratio:.0%})，改进空间大")
                c.append(0.6)
                score_review = 85
            elif p.low_review_ratio > 0.3:
                e.append(f"低评竞品比例中等 ({p.low_review_ratio:.0%})")
                c.append(0.6)
                score_review = 60
            else:
                e.append(f"竞品评分普遍较高 ({p.low_review_ratio:.0%})")
                c.append(0.6)
                score_review = 35
        else:
            m.append("评论数据")
            score_review = 50

        # 加权计算
        weights = {"price_dispersion": 0.25, "brand_hhi": 0.30, "patent": 0.20, "review_gap": 0.25}
        scores = {
            "price_dispersion": score_pd if p.price_dispersion is not None else None,
            "brand_hhi": score_brand if p.brand_hhi is not None else None,
            "patent": score_patent if p.patent_count is not None else None,
            "review_gap": score_review if p.low_review_ratio is not None else None,
        }

        available = [(k, w, s) for k, w in weights.items() for sk, s in scores.items() if k == sk and s is not None]
        if not available:
            return SubScoreResult(
                score=None, confidence=0.0, missing=m,
                evidence=e, explanation="差异化数据不足，无法评分"
            )

        total = sum(s * w for _, w, s in available)
        conf = sum(c) / len(c) if c else 0.0

        return SubScoreResult(
            score=total, confidence=conf, missing=m,
            evidence=e,
            explanation=f"基于 {len(available)}/{len(weights)} 个差异化维度评分"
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

    # ------------------------------------------------------------------
    # v4.1: 决策矩阵 — 替代简单评分推荐
    # ------------------------------------------------------------------

    @staticmethod
    def _decision_matrix(p: "ProductInput", grade: str, confidence: float, risk_gate: str) -> dict:
        """v4.1 决策矩阵

        决定层级：
        1. BLOCKED → 不推荐（硬性拦截：净利润为负、专利过高、Amazon 垄断）
        2. HIGH_RISK → 高风险，谨慎评估（认证多、资金高、ACOS 安全垫不足）
        3. NEEDS_REVIEW → 待补数据（核心维度缺失）
        4. RECOMMEND → 推荐（必须同时满足：真实净利润为正、置信度达标、竞争窗口存在）
        5. CAUTIOUS → 谨慎评估（机会存在但有风险因素）
        6. WATCH → 观望（机会不明朗，建议等待更多数据）

        Returns:
            {"decision": "RECOMMEND", "recommendation": "推荐"}
        """
        if risk_gate == "BLOCKED":
            return {"decision": "BLOCKED", "recommendation": "不推荐"}

        if risk_gate == "HIGH_RISK":
            return {"decision": "HIGH_RISK", "recommendation": "高风险，谨慎评估"}

        if risk_gate == "NEEDS_REVIEW":
            return {"decision": "NEEDS_DATA", "recommendation": "待补数据"}

        # --- v4.3: 推荐资格闸门 — 布尔变量，禁止重复计数 ---
        # 利润闸门
        profit_ok = False
        profit_marginal = False
        profit_bad = True  # 默认：利润不可靠

        if p.net_profit is not None and p.profit_margin is not None and p.break_even_acos is not None:
            if p.net_profit > 0 and p.profit_margin >= 15 and p.break_even_acos >= 15:
                profit_ok = True
                profit_bad = False
            elif p.net_profit > 0 and p.profit_margin >= 5 and p.break_even_acos >= 5:
                profit_marginal = True
                profit_bad = False
            else:
                profit_bad = True
        elif p.net_profit is not None and p.net_profit > 0:
            # 无完整 CostEngine 数据 → 边缘情况
            profit_marginal = True
            profit_bad = False
        elif p.price is not None and p.cost_per_unit is not None and p.price > 0:
            gross = (p.price - p.cost_per_unit) / p.price
            if gross > 0.20:
                profit_marginal = True
                profit_bad = False

        # 置信度闸门
        confidence_ok = confidence >= 0.6

        # 竞争窗口闸门
        window_ok = False
        if p.low_review_ratio is not None and p.low_review_ratio >= 0.10:
            window_ok = True
        if p.brand_hhi is not None and p.brand_hhi < 2000:
            window_ok = True
        if p.rating_gap is not None and p.rating_gap >= 0.3:
            window_ok = True

        # v4.3: 利润闸门 — bad profit 禁止任何推荐语义
        if profit_bad:
            return {"decision": "WATCH", "recommendation": "不推荐"}

        # RECOMMEND: 三项全部满足 + 高等级
        if profit_ok and confidence_ok and window_ok and grade in ("S", "A"):
            return {"decision": "RECOMMEND", "recommendation": "推荐"}

        # CAUTIOUS: 利润充足 + 窗口 OK + 置信度 OK，但评分略低 (B)
        if profit_ok and confidence_ok and window_ok and grade == "B":
            return {"decision": "CAUTIOUS", "recommendation": "谨慎评估"}

        # CAUTIOUS: 利润边缘但置信度和窗口存在
        if profit_marginal and confidence_ok and window_ok and grade in ("S", "A", "B"):
            return {"decision": "CAUTIOUS", "recommendation": "谨慎评估"}

        # 利润充足但窗口或置信度不足
        if profit_ok and not (confidence_ok and window_ok) and grade in ("S", "A", "B"):
            return {"decision": "CAUTIOUS", "recommendation": "谨慎评估"}

        # 边缘利润 + 部分条件
        if profit_marginal and grade in ("S", "A", "B"):
            return {"decision": "WATCH", "recommendation": "观望"}

        # C 级一律观望
        if grade == "C":
            return {"decision": "WATCH", "recommendation": "观望"}

        return {"decision": "WATCH", "recommendation": "不推荐"}

    # ------------------------------------------------------------------
    # v4: 决策理由生成
    # ------------------------------------------------------------------

    def _generate_entry_reasons(
        self, p: ProductInput, sub_scores: dict, risk_gate: str
    ) -> list:
        """生成进入理由 — 正面因素"""
        reasons = []

        if risk_gate == "BLOCKED":
            return reasons  # 已拦截，不生成进入理由

        # 需求维度
        if p.search_volume is not None and p.search_volume > 0:
            if p.search_volume >= 50000:
                reasons.append(f"搜索需求旺盛（月搜索量 {p.search_volume:,}），市场容量大")
            elif p.search_volume >= 10000:
                reasons.append(f"搜索需求良好（月搜索量 {p.search_volume:,}），有稳定流量基础")

        # 评论增速（新卖家信号）
        if p.new_reviews_30d is not None and p.review_count is not None and p.review_count > 0:
            velocity = p.new_reviews_30d / p.review_count * 100
            if velocity >= 5:
                reasons.append(f"评论增速强劲（{velocity:.1f}%/月），市场需求活跃")

        # 低评论首页比 — 新卖家切入点
        if p.low_review_ratio is not None:
            if p.low_review_ratio >= 0.3:
                reasons.append(f"低评论首页比高（{p.low_review_ratio:.0%}），新卖家进入机会大")
            elif p.low_review_ratio >= 0.15:
                reasons.append(f"低评论首页比适中（{p.low_review_ratio:.0%}），存在切入窗口")

        # 品牌分散度
        if p.brand_hhi is not None:
            if p.brand_hhi < 1000:
                reasons.append(f"品牌高度分散（HHI={p.brand_hhi:.0f}），无垄断格局")
            elif p.brand_hhi < 1500:
                reasons.append(f"品牌较分散（HHI={p.brand_hhi:.0f}），竞争格局有利")

        # 价格带空间
        if p.price_dispersion is not None:
            if p.price_dispersion > 0.3:
                reasons.append(f"价格离散度大（{p.price_dispersion:.2f}），差异化定价空间充足")
            elif p.price_dispersion > 0.15:
                reasons.append(f"价格有一定离散度（{p.price_dispersion:.2f}），存在定价优化空间")

        # 评分缺口
        if p.rating_gap is not None:
            if p.rating_gap >= 0.6:
                reasons.append(f"评分缺口大（{p.rating_gap:.2f}），产品差异化可突破")

        # 利润率（v4.2: 百分比阈值 25/15/10）
        if p.profit_margin is not None and p.net_profit is not None:
            if p.profit_margin >= 25:
                reasons.append(f"真实净利润率充足（{p.profit_margin:.1f}%），可承受广告和价格波动")
            elif p.profit_margin >= 15:
                reasons.append(f"真实净利润率健康（{p.profit_margin:.1f}%），具备盈利基础")
            elif p.profit_margin >= 10:
                reasons.append(f"真实净利润率尚可（{p.profit_margin:.1f}%），需控制广告成本")
        elif p.price is not None and p.cost_per_unit is not None and p.price > 0:
            gross = (p.price - p.cost_per_unit) / p.price
            if gross >= 0.40:
                reasons.append(f"毛利率充足（{gross:.1%}），建议启用 CostEngine 验证真实净利润")
            elif gross >= 0.25:
                reasons.append(f"毛利率健康（{gross:.1%}），建议启用 CostEngine 验证真实净利润")

        # 无 Amazon 自营
        if p.amazon_brand_share is not None and p.amazon_brand_share == 0:
            reasons.append("无 Amazon 自营竞争，第三方卖家主导")

        return reasons

    def _generate_veto_reasons(self, p: ProductInput, risk_gate: str, showstopper: dict = None) -> list:
        """生成否决理由 — 风险因素 (v5.6: 含 Showstopper)"""
        reasons = []

        # v5.6: Showstopper 阻断原因优先
        if showstopper and showstopper.get("triggered"):
            details = showstopper.get("details", {})
            # 安全认证
            safety = details.get("safety_certs", {})
            if safety.get("blocked"):
                reasons.append({
                    "reason": safety.get("reason", "安全认证缺失"),
                    "level": "BLOCKING",
                    "category": "safety",
                })
            # IP 风险
            ip = details.get("ip_clearance", {})
            if ip.get("blocked"):
                reasons.append({
                    "reason": ip.get("reason", "IP 侵权风险"),
                    "level": "BLOCKING",
                    "category": "ip",
                })
            # WTP 天花板
            wtp = details.get("wtp_ceiling", {})
            if wtp.get("blocked"):
                reasons.append({
                    "reason": wtp.get("reason", "WTP 天花板不可行"),
                    "level": "BLOCKING",
                    "category": "pricing",
                    "detail": f"目标售价 ${wtp.get('target_price', 0):.2f} vs WTP 天花板 ${wtp.get('wtp_ceiling', 0):.2f}",
                })
            return reasons

        if risk_gate == "BLOCKED":
            # 明确否决原因
            if p.patent_count is not None and p.patent_count >= self.RISK_GATE_THRESHOLDS["patent_blocked"]:
                reasons.append({
                    "reason": f"专利风险过高（{p.patent_count}件），建议放弃该品类",
                    "level": "BLOCKING",
                })
            if p.amazon_brand_share is not None and p.amazon_brand_share >= self.RISK_GATE_THRESHOLDS["amazon_share_blocked"]:
                reasons.append({
                    "reason": f"Amazon 自营占据 {p.amazon_brand_share:.0%} 市场份额，第三方卖家空间极小",
                    "level": "BLOCKING",
                })
            if p.net_profit is not None and p.net_profit <= 0:
                reasons.append({
                    "reason": f"真实净利润为 ${p.net_profit:.2f}（已含 FBA/佣金/广告/退货/头程），不具备商业可行性",
                    "level": "BLOCKING",
                })
            elif p.price is not None and p.cost_per_unit is not None and p.price > 0:
                margin = (p.price - p.cost_per_unit) / p.price
                if margin <= 0:
                    reasons.append({
                        "reason": f"利润率为负（{margin:.0%}），不具备商业可行性",
                        "level": "BLOCKING",
                    })
            return reasons

        if risk_gate == "HIGH_RISK":
            if p.patent_count is not None and p.patent_count >= self.RISK_GATE_THRESHOLDS["patent_high_risk"]:
                reasons.append({
                    "reason": f"专利风险较高（{p.patent_count}件），需专业律师评估",
                    "level": "HIGH",
                })
            if p.mandatory_cert_count is not None and p.mandatory_cert_count >= self.RISK_GATE_THRESHOLDS["cert_high_risk"]:
                reasons.append({
                    "reason": f"强制认证 {p.mandatory_cert_count} 项，合规成本和时间成本高",
                    "level": "HIGH",
                })
            if p.first_batch_cost is not None and p.first_batch_cost >= self.RISK_GATE_THRESHOLDS["batch_cost_high_risk"]:
                reasons.append({
                    "reason": f"首批资金 ${p.first_batch_cost:,.0f}，资本门槛高",
                    "level": "HIGH",
                })
            if p.amazon_brand_share is not None and p.amazon_brand_share >= self.RISK_GATE_THRESHOLDS["amazon_share_high_risk"]:
                reasons.append({
                    "reason": f"Amazon 自营占比 {p.amazon_brand_share:.0%}，竞争压力较大",
                    "level": "HIGH",
                })

        # v4.1: 真实净利润为负 — 已在 BLOCKED，补充说明
        if p.net_profit is not None and p.net_profit <= 0:
            reasons.append({
                "reason": f"真实净利润为 ${p.net_profit:.2f}，不具备商业可行性（已含 FBA/佣金/广告/退货/头程）",
                "level": "BLOCKING",
            })
        # v4.2: 降级 — 低真实净利润率警告
        elif p.profit_margin is not None and p.net_profit is not None:
            if p.profit_margin < 5:
                reasons.append({
                    "reason": f"真实净利润率偏低（{p.profit_margin:.1f}%），广告和退货容错空间极小",
                    "level": "MEDIUM",
                })
        elif p.price is not None and p.cost_per_unit is not None and p.price > 0:
            gross = (p.price - p.cost_per_unit) / p.price
            if 0 < gross < 0.15:
                reasons.append({
                    "reason": f"毛利率偏低（{gross:.1%}），建议启用 CostEngine 验证真实净利润",
                    "level": "MEDIUM",
                })

        # 品牌集中警告
        if p.brand_hhi is not None and p.brand_hhi >= 2500:
            reasons.append({
                "reason": f"品牌高度集中（HHI={p.brand_hhi:.0f}），头部品牌壁垒较强",
                "level": "MEDIUM",
            })

        return reasons

    def _generate_must_fill_data(
        self, p: ProductInput, sub_scores: dict
    ) -> list:
        """生成必须补数项 — 影响决策的关键缺失"""
        must_fill = []

        # 核心维度缺失
        if sub_scores["market"].score is None:
            must_fill.append({
                "field": "市场数据",
                "detail": "缺少搜索量或 BSR 数据，无法评估市场需求",
                "priority": "BLOCKING",
                "how_to_get": "使用 Helium10 / Jungle Scout 获取关键词搜索量和 BSR 历史",
            })

        if sub_scores["competition"].score is None:
            must_fill.append({
                "field": "竞品数据",
                "detail": "缺少竞品列表，无法评估竞争格局",
                "priority": "BLOCKING",
                "how_to_get": "在 Amazon 搜索关键词，手动录入 Top10 竞品 ASIN",
            })

        if sub_scores["profit"].score is None:
            must_fill.append({
                "field": "成本数据",
                "detail": "缺少售价或采购成本，无法计算利润率",
                "priority": "BLOCKING",
                "how_to_get": "联系 3-5 家供应商获取报价，对比竞品售价",
            })

        # 高风险维度缺失
        if p.patent_count is None:
            must_fill.append({
                "field": "专利检索",
                "detail": "缺少专利数据，存在侵权风险",
                "priority": "HIGH",
                "how_to_get": "在 USPTO / WIPO 检索该品类关键词，或使用专业专利检索工具",
            })

        if p.mandatory_cert_count is None:
            must_fill.append({
                "field": "认证要求",
                "detail": "未确认目标市场强制认证要求",
                "priority": "HIGH",
                "how_to_get": "查阅 FDA / CE / FCC / CPC 等认证要求，咨询认证代理机构",
            })

        if p.first_batch_cost is None:
            must_fill.append({
                "field": "首批资金",
                "detail": "未核算首批采购 + 物流 + 广告总预算",
                "priority": "MEDIUM",
                "how_to_get": "根据供应商报价和物流方案核算首单总成本",
            })

        # 趋势数据缺失
        if sub_scores["trend"].score is None:
            must_fill.append({
                "field": "趋势数据",
                "detail": "缺少 Google Trends 和季节性判断",
                "priority": "MEDIUM",
                "how_to_get": "在 Google Trends 查询该品类关键词，观察近 5 年趋势",
            })

        return must_fill

    def _generate_next_verification_actions(
        self, p: ProductInput, sub_scores: dict, risk_gate: str, all_missing: list, showstopper: dict = None
    ) -> list:
        """生成下一步验证动作 — 具体可执行步骤 (v5.6: 含 Showstopper)"""
        actions = []

        # v5.6: Showstopper 阻断 → 给出具体修复动作
        if showstopper and showstopper.get("triggered"):
            details = showstopper.get("details", {})
            safety = details.get("safety_certs", {})
            if safety.get("blocked"):
                actions.append({
                    "action": "补齐安全认证",
                    "detail": f"联系认证机构获取所需认证: {', '.join(safety.get('missing', []))}",
                    "priority": "BLOCKING",
                    "cost": "$1000-5000",
                    "timeline": "4-8 周",
                })
            ip = details.get("ip_clearance", {})
            if ip.get("blocked"):
                actions.append({
                    "action": "IP 风险排查",
                    "detail": f"咨询专利律师进行 FTO (Freedom to Operate) 分析，评估规避设计可行性",
                    "priority": "BLOCKING",
                    "cost": "$500-2000",
                    "timeline": "1-2 周",
                })
            wtp = details.get("wtp_ceiling", {})
            if wtp.get("blocked"):
                actions.append({
                    "action": "重新评估定价策略",
                    "detail": f"目标售价 ${wtp.get('target_price', 0):.2f} 超出 WTP 天花板 ${wtp.get('wtp_ceiling', 0):.2f}。建议：(1)降低采购成本 (2)缩减功能降本 (3)转向更高端品类",
                    "priority": "BLOCKING",
                    "cost": "$0",
                    "timeline": "立即",
                })
            return actions

        if risk_gate == "BLOCKED":
            actions.append({
                "action": "放弃或转向",
                "detail": "该品类存在硬性拦截因素，建议转向相邻品类或放弃",
                "priority": "BLOCKING",
                "cost": "N/A",
                "timeline": "立即",
            })
            return actions

        # 专利相关
        if p.patent_count is not None and p.patent_count >= 2:
            actions.append({
                "action": "专利规避设计",
                "detail": f"存在 {p.patent_count} 件相关专利，建议咨询专利律师进行 FTO 分析",
                "priority": "HIGH",
                "cost": "$500-2000",
                "timeline": "1-2 周",
            })

        # 认证相关
        if p.mandatory_cert_count is not None and p.mandatory_cert_count >= 1:
            actions.append({
                "action": "认证申请",
                "detail": f"需要 {p.mandatory_cert_count} 项强制认证，联系认证机构启动流程",
                "priority": "HIGH",
                "cost": "$1000-5000",
                "timeline": "4-8 周",
            })

        # 供应商
        if p.cost_per_unit is None:
            actions.append({
                "action": "供应商询价",
                "detail": "联系 3-5 家供应商获取报价，确认 MOQ 和交期",
                "priority": "HIGH",
                "cost": "$0（询价免费）",
                "timeline": "3-5 天",
            })
        elif p.price is not None and p.cost_per_unit > p.price * 0.6:
            actions.append({
                "action": "优化采购成本",
                "detail": f"采购成本（${p.cost_per_unit}）占售价（${p.price}）比例偏高，尝试谈判或寻找新供应商",
                "priority": "HIGH",
                "cost": "$0",
                "timeline": "1-2 周",
            })

        # 竞品验证
        if p.amazon_brand_share is not None and p.amazon_brand_share > 0.2:
            actions.append({
                "action": "差异化定位",
                "detail": f"Amazon 自营占比 {p.amazon_brand_share:.0%}，需明确产品差异化卖点和目标客群",
                "priority": "HIGH",
                "cost": "$0",
                "timeline": "3-5 天",
            })

        if p.low_review_ratio is not None and p.low_review_ratio > 0.15:
            actions.append({
                "action": "快速切入执行",
                "detail": f"低评论首页比 {p.low_review_ratio:.0%}，新卖家窗口期有限，建议优先启动",
                "priority": "HIGH",
                "cost": "取决于首批采购",
                "timeline": "2-4 周",
            })

        # 关键词验证
        if p.search_volume is None:
            actions.append({
                "action": "关键词验证",
                "detail": "使用 Helium10 / Jungle Scout 验证核心关键词搜索量和竞争度",
                "priority": "MEDIUM",
                "cost": "$30-100/月",
                "timeline": "1-2 天",
            })
        elif p.search_volume < 5000:
            actions.append({
                "action": "拓展关键词",
                "detail": f"主关键词搜索量偏低（{p.search_volume:,}），尝试拓展长尾关键词组合",
                "priority": "MEDIUM",
                "cost": "$0",
                "timeline": "1-2 天",
            })

        # 趋势验证
        if p.google_trends_slope is None:
            actions.append({
                "action": "趋势分析",
                "detail": "在 Google Trends 查询该品类关键词近 5 年趋势，排除季节性风险",
                "priority": "LOW",
                "cost": "$0",
                "timeline": "30 分钟",
            })

        # 排序：BLOCKING > HIGH > MEDIUM > LOW
        priority_order = {"BLOCKING": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
        actions.sort(key=lambda a: priority_order.get(a.get("priority", "LOW"), 99))

        return actions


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
        top3_review_share=0.25,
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