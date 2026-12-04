"""选品评估管道 — 关键词级完整评估引擎

输入：关键词 + 真实竞品列表 + 成本数据 + 风险数据
输出：能不能做、为什么、缺什么数据、最敏感的利润变量、下一步要验证什么

这是 ProductScout 从"分析页面集合"转变为"选品决策引擎"的核心模块。
"""
import logging
from dataclasses import dataclass, field
from typing import List, Optional

from app.services.scoring_service import ScoringEngine, ProductInput
from app.services.competition_service import CompetitionService, CompetitorInput
from app.services.cost_engine import CostEngine
from app.services.score_input_builder import competition_report_to_score_fields
from app.services.product_evaluation_builder import enrich_product_for_scoring
from app.services.opportunity_input_builder import score_canonical_opportunity
from app.services.opportunity_evidence_context import (
    missing_evidence,
    present_evidence,
    profit_evidence,
    sp_api_evidence_status,
    value_evidence,
)

logger = logging.getLogger("productscout.evaluation")


@dataclass
class EvaluationResult:
    """完整评估结果 v4"""
    # 风险门控
    risk_gate: str = ""  # BLOCKED / HIGH_RISK / NEEDS_REVIEW / PASS
    risk_gate_reason: str = ""

    # 三维评分
    opportunity_score: Optional[float] = None
    execution_score: Optional[float] = None
    overall_confidence: float = 0.0

    # 综合判断
    composite_score: Optional[float] = None
    grade: str = ""
    decision: str = ""  # 推荐 / 谨慎评估 / 观望 / 不推荐 / 待补数据

    # v4 决策理由
    entry_reasons: list = field(default_factory=list)  # 进入理由
    veto_reasons: list = field(default_factory=list)  # 否决理由
    must_fill_data: list = field(default_factory=list)  # 必须补数项
    next_verification_actions: list = field(default_factory=list)  # 下一步验证动作

    # 竞品分析
    competition: Optional[dict] = None

    # 利润分析
    profit: Optional[dict] = None

    # 敏感性分析
    sensitivity: Optional[dict] = None

    # 诊断
    evidence: list = field(default_factory=list)
    missing_fields: list = field(default_factory=list)
    next_actions: list = field(default_factory=list)  # 兼容旧字段

    # v5.1: 统一机会评分融合层
    final_opportunity: Optional[dict] = None


class EvaluationEngine:
    """选品评估引擎 — 一站式关键词评估"""

    def __init__(self):
        self.scoring = ScoringEngine()
        self.competition = CompetitionService()
        self.cost_engine = CostEngine()

    def evaluate(
        self,
        keyword: str,
        competitors: List[CompetitorInput],
        cost: dict,
        risk: dict = None,
        with_ai_insights: bool = False,
    ) -> EvaluationResult:
        """运行完整评估管道

        Args:
            keyword: 搜索关键词
            competitors: 真实竞品列表
            cost: 成本数据 {selling_price, product_cost, shipping_cost, ad_ratio, return_rate, category}
            risk: 风险数据 {patent_count, mandatory_cert_count, first_batch_cost}
            with_ai_insights: 是否生成 AI 洞察（异步）
        """
        result = EvaluationResult()
        risk = risk or {}

        # ======================================================================
        # 第一步：竞品分析
        # ======================================================================
        if competitors:
            comp_report = self.competition.analyze_competitors(keyword, competitors)
            comp_fields = competition_report_to_score_fields(comp_report)
            result.competition = {
                "total_competitors": comp_report.total_competitors,
                "brand_hhi": comp_report.brand_hhi,
                "top3_review_share": comp_report.top3_review_share,
                "amazon_brand_share": comp_report.amazon_brand_share,
                "low_review_ratio": comp_report.low_review_ratio,
                "price_dispersion": comp_report.price_dispersion,
                "rating_gap": comp_report.rating_gap,
                "market_dominance": comp_report.market_dominance,
                "entry_barrier": comp_report.entry_barrier,
                "competition_opportunity": comp_report.opportunity_score,
                "confidence": comp_report.confidence,
                "data_source": comp_report.data_source,
            }
        else:
            comp_report = self.competition.analyze_competitors(keyword, [])
            comp_fields = {}

        # ======================================================================
        # 第二步：成本利润分析（一次性计算，复用）
        # ======================================================================
        selling_price = cost.get("selling_price", 0)
        product_cost = cost.get("product_cost", 0)
        shipping_cost = cost.get("shipping_cost", 3.0)
        ad_ratio = cost.get("ad_ratio", 0.10)
        return_rate = cost.get("return_rate", 0.03)
        category = cost.get("category", "general")

        cost_breakdown = None
        if selling_price > 0 and product_cost > 0:
            cost_breakdown = self.cost_engine.full_breakdown(
                selling_price=selling_price,
                product_cost=product_cost,
                shipping_cost=shipping_cost,
                category=category,
                ad_ratio=ad_ratio,
                return_rate=return_rate,
            )
            result.profit = {
                "net_profit": cost_breakdown.net_profit,
                "profit_margin": cost_breakdown.profit_margin,
                "break_even_acos": cost_breakdown.break_even_acos,
                "total_fees": cost_breakdown.total_fees,
                "referral_fee": cost_breakdown.referral_fee,
                "fba_fee": cost_breakdown.fba_fulfillment + cost_breakdown.fba_storage,
                "ad_spend": cost_breakdown.ad_spend,
                "return_loss": cost_breakdown.return_loss,
            }

            # 敏感性分析
            result.sensitivity = self.cost_engine.sensitivity_analysis(
                product_cost=product_cost,
                selling_price=selling_price,
                base_fees=cost_breakdown.total_fees,
                ad_spend=cost_breakdown.ad_spend,
                shipping_cost=shipping_cost,
                return_loss=cost_breakdown.return_loss,
                return_rate=return_rate,
                net_profit=cost_breakdown.net_profit,
                profit_margin=cost_breakdown.profit_margin,
            )

        # ======================================================================
        # 第三步：综合评分
        # ======================================================================
        product_data = {
            "asin": keyword,
            "title": keyword,
            "category": category,
            "price": selling_price,
            "cost_per_unit": product_cost,
            "patent_count": risk.get("patent_count"),
            "mandatory_cert_count": risk.get("mandatory_cert_count"),
            "first_batch_cost": risk.get("first_batch_cost"),
            **comp_fields,
        }
        # v4.5: 统一入口 — enrich_product_for_scoring 内部处理 CostEngine + 单位归一化
        # 不再手工注入 cost_breakdown 字段
        data_source = comp_report.data_source if comp_report.data_source == "real" else "mock"
        product_input = enrich_product_for_scoring(
            product_data, source=data_source,
            product_cost=product_cost if product_cost > 0 else None,
            shipping_cost=shipping_cost, category=category,
            ad_ratio=ad_ratio, return_rate=return_rate,
        )

        score = self.scoring.calculate(product_input)

        result.risk_gate = score.risk_gate
        result.opportunity_score = score.opportunity_score
        result.execution_score = score.execution_score
        result.overall_confidence = score.overall_confidence
        result.composite_score = score.composite_score
        result.grade = score.grade
        result.evidence = score.evidence
        result.missing_fields = score.missing_fields
        result.decision = score.decision  # v4.1

        # v4: 决策理由从评分引擎直接获取
        result.entry_reasons = score.entry_reasons
        result.veto_reasons = score.veto_reasons
        result.must_fill_data = score.must_fill_data
        result.next_verification_actions = score.next_verification_actions

        # ======================================================================
        # v5.1: 统一机会评分融合层 — 从各维度聚合最终推荐
        # ======================================================================
        demand_strength = score.market_score
        competition_intensity = (
            competition_report_to_score_fields(comp_report).get("competition_intensity")
            if comp_report.total_competitors > 0 else None
        )
        profit_margin = cost_breakdown.profit_margin if cost_breakdown else None
        sp_status = sp_api_evidence_status()
        risk_has_input = any(
            risk.get(k) is not None
            for k in ("patent_count", "mandatory_cert_count", "first_batch_cost")
        )
        risk_level = score.risk_gate if risk_has_input or score.risk_gate in ("BLOCKED", "HIGH_RISK") else None
        competition_confidence = comp_report.confidence if comp_report.total_competitors > 0 else 0.0
        competition_source = (
            "competition_service.real_competitors"
            if comp_report.data_source == "real"
            else "competition_service.mock_or_estimated"
        )
        demand_confidence = score.overall_confidence if competitors else 0.35

        result.final_opportunity = score_canonical_opportunity(
            demand_strength=demand_strength,
            competition_intensity=competition_intensity,
            profit_margin_pct=profit_margin,
            risk_level=risk_level,
            supply_chain_status="unknown",
            source_context={
                "demand_strength": value_evidence(
                    source="scoring_service.market_score",
                    value=demand_strength,
                    confidence=demand_confidence,
                    freshness="runtime_user_input",
                    missing_reason=sp_status["missing_reason"] or "需求强度缺失",
                ),
                "competition_intensity": value_evidence(
                    source=competition_source,
                    value=competition_intensity,
                    confidence=competition_confidence,
                    freshness="runtime_competitor_input" if competitors else "unavailable",
                    missing_reason=sp_status["missing_reason"] or "竞品数据缺失",
                ),
                "profit_margin_pct": profit_evidence(
                    "cost_engine",
                    0.85,
                    profit_margin is not None,
                ),
                "risk_level": (
                    present_evidence("risk_gate", 0.75, "runtime_user_input")
                    if risk_level is not None
                    else missing_evidence("risk_gate", "风险扫描缺失")
                ),
                "supplier_availability": missing_evidence(
                    "not_loaded_in_evaluation_engine",
                    "该评估入口未执行供应链搜索",
                ),
            },
        )

        # ======================================================================
        # 第四步：决策
        # ======================================================================
        result.decision, result.risk_gate_reason = self._make_decision(score, result.profit, result.competition)

        # ======================================================================
        # 第五步：下一步行动
        # ======================================================================
        result.next_actions = self._generate_next_actions(
            score, result.profit, result.sensitivity, result.competition, result.missing_fields
        )

        return result

    def _make_decision(self, score, profit: Optional[dict], competition: Optional[dict]) -> tuple:
        """生成决策和理由 v4.2"""
        reasons = []

        # 风险门控 — 优先从评分引擎的 veto_reasons 读取精确原因
        if score.risk_gate == "BLOCKED":
            # 读取评分引擎已生成的 BLOCKING 级别否决理由
            blocking_reasons = [v for v in score.veto_reasons if v.get("level") == "BLOCKING"]
            if blocking_reasons:
                return "不推荐", blocking_reasons[0]["reason"]
            # 降级：手动推断
            if score.execution_detail_score is not None and score.execution_detail_score <= 0:
                return "不推荐", "利润为负，不具备商业可行性"
            return "不推荐", "存在硬性拦截因素，不建议进入此品类"
        if score.risk_gate == "HIGH_RISK":
            reasons.append("风险等级高，需谨慎评估")

        # 利润
        if profit:
            if profit["profit_margin"] < 10:
                reasons.append(f"利润率过低 ({profit['profit_margin']}%)，建议优化成本结构")
            elif profit["profit_margin"] < 15:
                reasons.append(f"利润率偏低 ({profit['profit_margin']}%)，安全垫不足")
            elif profit["profit_margin"] >= 30:
                reasons.append(f"利润率健康 ({profit['profit_margin']}%)")

        # 竞品
        if competition:
            if competition.get("low_review_ratio", 0) >= 0.2:
                reasons.append("低评论产品占比高，新卖家有机会进入")
            if competition.get("amazon_brand_share", 0) > 0.3:
                reasons.append("Amazon 自营占比较高，竞争压力大")
            if competition.get("brand_hhi", 10000) < 1000:
                reasons.append("品牌高度分散，市场格局有利")

        # 缺失数据
        if score.missing_fields:
            prefix = "核心" if any(
                "市场" in m or "竞争" in m or "利润" in m
                for m in score.missing_fields
            ) else "部分"
            reasons.append(f"{prefix}数据缺失，建议补充后再评估")

        reason_str = "；".join(reasons) if reasons else "数据完整，可进入选品决策流程"

        # 决策
        if score.risk_gate == "BLOCKED":
            return "不推荐", reason_str
        if score.risk_gate == "HIGH_RISK":
            return "高风险，谨慎评估", reason_str
        if score.missing_fields and score.overall_confidence < 0.5:
            return "待补数据", reason_str

        rec = score.recommendation if score.recommendation else "待补数据"
        return rec, reason_str

    def _generate_next_actions(
        self, score, profit, sensitivity, competition, missing_fields
    ) -> list:
        """生成下一步行动清单"""
        actions = []

        # 缺失数据
        for m in missing_fields:
            if "专利" in m:
                actions.append({"action": "专利检索", "detail": "在 USPTO / WIPO 检索该品类相关专利", "priority": "high"})
            if "认证" in m:
                actions.append({"action": "认证调研", "detail": "确认目标市场强制认证要求（FDA / CE / FCC）", "priority": "high"})
            if "资金" in m:
                actions.append({"action": "资金规划", "detail": "核算首批采购 + 物流 + 广告预算", "priority": "high"})
            if "搜索量" in m:
                actions.append({"action": "关键词验证", "detail": "用 Helium10 / Jungle Scout 验证搜索量", "priority": "medium"})
            if "BSR" in m:
                actions.append({"action": "BSR 追踪", "detail": "追踪竞品 BSR 30-90 天历史数据", "priority": "medium"})
            if "成本" in m:
                actions.append({"action": "供应商询价", "detail": "联系 3-5 家供应商获取报价", "priority": "high"})

        # 敏感性分析
        if sensitivity and sensitivity.get("risk_level") == "HIGH":
            worst = None
            for s in sensitivity.get("scenarios", []):
                if s["new_profit"] is not None and s["new_profit"] < 0:
                    worst = s["name"]
                    break
            if worst:
                actions.append({
                    "action": "优化成本结构",
                    "detail": f"最敏感场景「{worst}」会导致亏损，建议谈判供应商价格或提高售价",
                    "priority": "high",
                })
        elif sensitivity and sensitivity.get("risk_level") == "MEDIUM":
            actions.append({
                "action": "建立成本缓冲",
                "detail": "利润对成本波动敏感，建议预留 15-20% 成本缓冲",
                "priority": "medium",
            })

        # 竞品
        if competition:
            if competition.get("amazon_brand_share", 0) > 0.2:
                actions.append({
                    "action": "差异化策略",
                    "detail": f"Amazon 自营占比 {competition['amazon_brand_share']:.0%}，需要明确差异化卖点",
                    "priority": "high",
                })
            if competition.get("top3_review_share", 0) > 0.5:
                actions.append({
                    "action": "评论策略",
                    "detail": "头部评论集中度高，建议 Vine 计划 + 早期评论积累",
                    "priority": "medium",
                })
            if competition.get("low_review_ratio", 0) > 0.15:
                actions.append({
                    "action": "抢占先机",
                    "detail": f"低评论首页比 {competition['low_review_ratio']:.0%}，新卖家窗口期可能较短",
                    "priority": "high",
                })

        # 利润
        if profit:
            if profit["profit_margin"] < 15:
                actions.append({
                    "action": "利润优化",
                    "detail": f"当前利润率 {profit['profit_margin']}%，建议：减少广告占比或提高售价",
                    "priority": "high",
                })
            if profit["break_even_acos"] < 15:
                actions.append({
                    "action": "广告预算控制",
                    "detail": f"最大可承受 ACOS 仅 {profit['break_even_acos']}%，广告投放需严格控制",
                    "priority": "high",
                })

        # 去重
        seen = set()
        unique = []
        for a in actions:
            key = a["action"]
            if key not in seen:
                seen.add(key)
                unique.append(a)
        return unique
