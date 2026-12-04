"""统一机会评分层 v5.2

融合需求强度、竞争强度、利润率、风险扫描、供应链质量 + 类目经营画像，
输出最终选品推荐：STRONG_BUY / BUY / WATCH / REJECT。

硬性规则：
  - 风险 BLOCKED → 直接 REJECT
  - 无可用供应商 → REJECT
  - 利润率 < 10% → 最高 WATCH
  - 供应链价格可信度 < 0.75 → 最高 WATCH
  - 高需求不能掩盖供应链高风险
  - 任何维度缺数据 → confidence 降低

v5.2 新增：类目选品维度参与评分（P0）
  - high_compliance: 降低置信度，增加 NEEDS_REVIEW 概率
  - oversize: 提高供应链/物流验证权重
  - repeat_purchase: 提高长期价值分
  - size_variant: 提高退货和变体复杂度惩罚
  - design: 提高外观专利/差异化验证权重
  - 修正通过 score_breakdown 可解释输出，不硬加总分
  - AI 只能解释，不允许覆盖规则分
  - 低证据时只能提升 WATCH，不允许提升 BUY

输出:
  - opportunity_score: 0-100
  - decision: STRONG_BUY | BUY | WATCH | REJECT
  - confidence: 0-1
  - score_breakdown: 各维度贡献 + 类目修正
  - blocking_risks: 阻断性风险
  - reason_codes: 决策理由
"""

import math
from typing import Optional

from app.services.category_profile_service import compute_category_score_modifiers


# 决策层级
class Decision:
    STRONG_BUY = "STRONG_BUY"
    BUY = "BUY"
    WATCH = "WATCH"
    REJECT = "REJECT"


DECISION_ORDER = {
    Decision.REJECT: 0,
    Decision.WATCH: 1,
    Decision.BUY: 2,
    Decision.STRONG_BUY: 3,
}


# 维度权重：需求 30% + 竞争 25% + 利润 25% + 供应链 20%
WEIGHTS = {
    "demand": 0.30,
    "competition": 0.25,
    "profit": 0.25,
    "supply_chain": 0.20,
}


def score_opportunity(
    demand_strength: Optional[float] = None,
    competition_intensity: Optional[float] = None,
    profit_margin_pct: Optional[float] = None,
    risk_level: str = "LOW",
    supply_chain_quality: Optional[float] = None,
    supply_chain_confidence: Optional[float] = None,
    has_available_supplier: bool = True,
    excluded_supplier_count: int = 0,
    # v5.2: 类目选品标签
    category: str = "",
    category_tags: Optional[list[str]] = None,
    evidence_confidence: float = 0.5,
) -> dict:
    """统一机会评分 v5.2

    Args:
        demand_strength: 需求强度 0-100 (None = 缺失)
        competition_intensity: 竞争强度 0-100 (越高越激烈，None = 缺失)
        profit_margin_pct: 利润率百分比 (如 33.1 = 33.1%，None = 缺失)
        risk_level: 风险等级 (LOW / MEDIUM / HIGH / BLOCKED)
        supply_chain_quality: 供应链质量分 0-100 (None = 缺失)
        supply_chain_confidence: 供应链价格可信度 0-1 (None = 缺失)
        has_available_supplier: 是否有可用供应商
        excluded_supplier_count: 被排除的异常供应商数量
        category: 类目名或 ID (v5.2, 用于获取选品标签)
        category_tags: 选品维度标签列表 (v5.2, 如果提供则优先使用)
        evidence_confidence: 证据可信度 (v5.2, 用于判断修正安全系数)

    Returns:
        {
            "opportunity_score": int,       # 0-100
            "decision": str,               # STRONG_BUY / BUY / WATCH / REJECT
            "confidence": float,            # 0-1
            "score_breakdown": dict,        # 各维度贡献 + 类目修正
            "blocking_risks": [str],        # 阻断性风险
            "reason_codes": [str],          # 决策理由
        }
    """
    blocking_risks: list = []
    reason_codes: list = []
    confidence = 1.0
    missing_dimensions: list = []

    # v5.1-hotfix: 风险等级归一化，大小写不敏感
    risk_level = str(risk_level or "UNKNOWN").upper()

    # v5.2: 解析类目标签
    cat_tags = list(category_tags or [])
    if not cat_tags and category:
        from app.services.category_profile_service import _get_tags
        cat_tags = _get_tags(category, "")

    # v5.2: 计算类目修正量（早于评分，用于权重调整）
    cat_modifier = compute_category_score_modifiers(category, "") if not cat_tags else _build_modifier_from_tags(cat_tags)

    # ============================================================
    # 第一层：硬性阻断检查
    # ============================================================

    # 风险 BLOCKED → 直接 REJECT
    if risk_level == "BLOCKED":
        return _build_result(
            0, Decision.REJECT, 0.0,
            {"demand": 0, "competition": 0, "profit": 0, "supply_chain": 0},
            ["风险等级为 BLOCKED，存在硬性拦截因素"],
            ["风险扫描未通过，存在硬性拦截因素"],
            "风险等级为 BLOCKED，存在硬性拦截因素",
        )

    # 无可用供应商 → REJECT
    if not has_available_supplier:
        return _build_result(
            0, Decision.REJECT, 0.0,
            {"demand": 0, "competition": 0, "profit": 0, "supply_chain": 0},
            ["无可用供应商，无法完成采购"],
            ["无可用供应商，不具备商业可行性"],
            "无可用供应商，不具备商业可行性",
        )

    # ============================================================
    # 第二层：维度评分
    # ============================================================

    # 需求评分 (0-100)
    if demand_strength is not None and math.isfinite(demand_strength):
        demand_score = max(0, min(100, demand_strength))
        if demand_score >= 70:
            reason_codes.append(f"需求强劲 ({demand_score:.0f}/100)")
        elif demand_score >= 40:
            reason_codes.append(f"需求适中 ({demand_score:.0f}/100)")
        else:
            reason_codes.append(f"需求偏弱 ({demand_score:.0f}/100)")
    else:
        demand_score = 0
        missing_dimensions.append("需求强度")
        confidence -= 0.15
        reason_codes.append("需求数据缺失，评分受限")

    # 竞争评分 (0-100) — 竞争越低分越高
    if competition_intensity is not None and math.isfinite(competition_intensity):
        # 竞争强度 0-100，反转：竞争越低分越高
        competition_score = max(0, min(100, 100 - competition_intensity))
        if competition_score >= 70:
            reason_codes.append(f"竞争格局有利 ({competition_score:.0f}/100)")
        elif competition_score >= 40:
            reason_codes.append(f"竞争适中 ({competition_score:.0f}/100)")
        else:
            reason_codes.append(f"竞争激烈 ({competition_score:.0f}/100)")
    else:
        competition_score = 0
        missing_dimensions.append("竞争强度")
        confidence -= 0.15
        reason_codes.append("竞争数据缺失，评分受限")

    # 利润评分 (0-100)
    if profit_margin_pct is not None and math.isfinite(profit_margin_pct):
        if profit_margin_pct >= 30:
            profit_score = 100
            reason_codes.append(f"利润率优秀 ({profit_margin_pct:.1f}%)")
        elif profit_margin_pct >= 20:
            profit_score = 80
            reason_codes.append(f"利润率良好 ({profit_margin_pct:.1f}%)")
        elif profit_margin_pct >= 15:
            profit_score = 60
            reason_codes.append(f"利润率尚可 ({profit_margin_pct:.1f}%)")
        elif profit_margin_pct >= 10:
            profit_score = 40
            reason_codes.append(f"利润率偏低 ({profit_margin_pct:.1f}%)")
        elif profit_margin_pct > 0:
            profit_score = 20
            reason_codes.append(f"利润率过低 ({profit_margin_pct:.1f}%)")
        else:
            profit_score = 0
            blocking_risks.append(f"利润率为负 ({profit_margin_pct:.1f}%)")
    else:
        profit_score = 0
        missing_dimensions.append("利润率")
        confidence -= 0.20
        reason_codes.append("利润率数据缺失，评分受限")

    # 供应链评分 (0-100) — v5.2: oversize 品类供应链权重增加
    if supply_chain_quality is not None and math.isfinite(supply_chain_quality):
        sc_score = max(0, min(100, supply_chain_quality))
        if sc_score >= 70:
            reason_codes.append(f"供应链质量可靠 ({sc_score:.0f}/100)")
        elif sc_score >= 40:
            reason_codes.append(f"供应链质量一般 ({sc_score:.0f}/100)")
        else:
            reason_codes.append(f"供应链质量较低 ({sc_score:.0f}/100)")
    else:
        sc_score = 0
        missing_dimensions.append("供应链质量")
        confidence -= 0.15
        reason_codes.append("供应链质量数据缺失，评分受限")

    # 供应链价格可信度修正
    if supply_chain_confidence is not None and math.isfinite(supply_chain_confidence):
        if supply_chain_confidence < 0.75:
            reason_codes.append(f"供应链价格可信度低 ({supply_chain_confidence:.2f})")
    else:
        # v5.1-hotfix: 缺失供应链可信度 → confidence 降低
        supply_chain_confidence = None
        missing_dimensions.append("供应链价格可信度")
        confidence -= 0.15

    # 被排除供应商过多 → 降低供应链可信度
    if excluded_supplier_count > 0:
        if excluded_supplier_count >= 3:
            reason_codes.append(f"有 {excluded_supplier_count} 个供应商因异常报价被排除")
            confidence -= 0.10
        else:
            reason_codes.append(f"有 {excluded_supplier_count} 个异常报价被排除")

    # ============================================================
    # v5.2: 第二层半 — 类目维度修正（在综合评分前应用权重调整）
    # ============================================================

    # oversize: 提高供应链权重
    supply_weight = WEIGHTS["supply_chain"]
    if cat_modifier.supply_weight_boost != 0:
        supply_weight = min(0.35, supply_weight + cat_modifier.supply_weight_boost)
        reason_codes.append(f"大件类目::供应链权重调高至 {supply_weight:.0%}")

    # size_variant: 退货惩罚
    demand_weight = WEIGHTS["demand"]
    competition_weight = WEIGHTS["competition"]
    profit_weight = WEIGHTS["profit"]
    if cat_modifier.return_penalty != 0:
        profit_weight = max(0.15, profit_weight - 0.05)
        supply_weight = min(0.35, supply_weight + 0.05)

    # 重新归一化权重
    total_w = demand_weight + competition_weight + profit_weight + supply_weight
    if abs(total_w - 1.0) > 0.001:
        demand_weight /= total_w
        competition_weight /= total_w
        profit_weight /= total_w
        supply_weight /= total_w

    # 加权计算
    weighted = (
        demand_score * demand_weight
        + competition_score * competition_weight
        + profit_score * profit_weight
        + sc_score * supply_weight
    )
    opportunity_score = max(0, min(100, round(weighted)))

    score_breakdown = {
        "demand": round(demand_score * demand_weight, 1),
        "competition": round(competition_score * competition_weight, 1),
        "profit": round(profit_score * profit_weight, 1),
        "supply_chain": round(sc_score * supply_weight, 1),
        # v5.2: 权重快照
        "_weights": {
            "demand": round(demand_weight, 2),
            "competition": round(competition_weight, 2),
            "profit": round(profit_weight, 2),
            "supply_chain": round(supply_weight, 2),
        },
    }

    # ============================================================
    # v5.2: 类目修正 - confidence adjustment
    # ============================================================
    if cat_modifier.confidence_adjustment != 0:
        confidence += cat_modifier.confidence_adjustment
        if cat_modifier.confidence_adjustment < 0:
            reason_codes.append(f"高合规/认证类目::置信度 {cat_modifier.confidence_adjustment:+.2f}")

    # ============================================================
    # v5.2: 类目修正 - long_term_value_boost
    # ============================================================
    if cat_modifier.long_term_value_boost != 0:
        score_breakdown["long_term_value_boost"] = cat_modifier.long_term_value_boost
        reason_codes.append(f"复购属性::长期价值 +{cat_modifier.long_term_value_boost:.0f}")

    # ============================================================
    # v5.2: 类目修正 - return_penalty
    # ============================================================
    if cat_modifier.return_penalty != 0:
        score_breakdown["return_penalty"] = cat_modifier.return_penalty
        reason_codes.append(f"尺码变体::退货惩罚 {cat_modifier.return_penalty:.0f}")

    # ============================================================
    # v5.2: 类目修正 - ip_scrutiny_boost
    # ============================================================
    if cat_modifier.ip_scrutiny_boost != 0:
        score_breakdown["ip_scrutiny_boost"] = cat_modifier.ip_scrutiny_boost
        reason_codes.append(f"设计差异化::IP审查 +{cat_modifier.ip_scrutiny_boost:.0f}")

    # ============================================================
    # v5.2: 记录 category_modifiers 到 breakdown
    # ============================================================
    score_breakdown["category_tags"] = cat_tags
    score_breakdown["category_modifiers"] = {
        "confidence_adjustment": cat_modifier.confidence_adjustment,
        "supply_weight_boost": cat_modifier.supply_weight_boost,
        "long_term_value_boost": cat_modifier.long_term_value_boost,
        "return_penalty": cat_modifier.return_penalty,
        "ip_scrutiny_boost": cat_modifier.ip_scrutiny_boost,
        "reason_codes": list(cat_modifier.reason_codes),
    }

    # 缺失维度置信度惩罚
    if missing_dimensions:
        confidence = max(0.0, confidence)
        reason_codes.append(f"缺失维度: {'、'.join(missing_dimensions)}")

    confidence = round(max(0.0, min(1.0, confidence)), 2)

    # ============================================================
    # 第四层：硬性降级规则
    # ============================================================

    # 利润率 < 10% → 最高 WATCH
    if profit_margin_pct is not None and math.isfinite(profit_margin_pct) and profit_margin_pct < 10:
        reason_codes.append(f"利润率仅 {profit_margin_pct:.1f}%，不满足推荐条件")
        if profit_margin_pct > 0:
            return _build_result(
                opportunity_score, Decision.WATCH, confidence,
                score_breakdown, blocking_risks, reason_codes,
                f"利润率偏低 ({profit_margin_pct:.1f}%)，建议优化成本结构后再评估"
            )
        else:
            return _build_result(
                opportunity_score, Decision.REJECT, confidence,
                score_breakdown, blocking_risks, reason_codes,
                "利润率为负，不具备商业可行性"
            )

    # 高需求不能掩盖供应链高风险
    if sc_score < 30 and demand_score >= 70:
        reason_codes.append("需求强劲但供应链质量不足，存在执行风险")
        confidence = max(0.0, confidence - 0.15)
        return _build_result(
            opportunity_score, Decision.WATCH, confidence,
            score_breakdown, blocking_risks, reason_codes,
            "需求强劲但供应链质量不足，不建议盲目进入"
        )

    # 供应链价格可信度 < 0.75 → 最高 WATCH
    if supply_chain_confidence is not None and supply_chain_confidence < 0.75:
        reason_codes.append(f"供应链价格不可靠 (可信度 {supply_chain_confidence:.2f})")
        return _build_result(
            opportunity_score, Decision.WATCH, confidence,
            score_breakdown, blocking_risks, reason_codes,
            "供应链价格可信度不足，建议获取真实报价并提高字段覆盖率后再评估"
        )

    # 风险等级 HIGH → 最高 BUY（cap，不强制）
    if risk_level == "HIGH":
        reason_codes.append("风险等级较高，需谨慎评估")
        confidence = max(0.0, confidence - 0.10)
        capped_decision = Decision.BUY
        if opportunity_score >= 80:
            # 本来 STRONG_BUY，降到 BUY
            return _build_result(
                opportunity_score, capped_decision, confidence,
                score_breakdown, blocking_risks, reason_codes,
                "风险等级较高，建议谨慎推进"
            )
        elif opportunity_score >= 60:
            return _build_result(
                opportunity_score, capped_decision, confidence,
                score_breakdown, blocking_risks, reason_codes,
                "风险等级较高，建议谨慎推进"
            )
        elif opportunity_score >= 40:
            return _build_result(
                opportunity_score, Decision.WATCH, confidence,
                score_breakdown, blocking_risks, reason_codes,
                "风险等级较高且综合评分一般，建议观望"
            )
        else:
            return _build_result(
                opportunity_score, Decision.WATCH, confidence,
                score_breakdown, blocking_risks, reason_codes,
                "风险等级较高且综合评分偏低，不建议当前进入"
            )

    # ============================================================
    # v5.2: 类目修正 - 决策上限 (only downgrade, never upgrade)
    # ============================================================
    raw_decision = _raw_decision(opportunity_score)

    if cat_modifier.decision_cap:
        cap_order = DECISION_ORDER.get(cat_modifier.decision_cap, 3)
        raw_order = DECISION_ORDER.get(raw_decision, 1)
        if raw_order > cap_order:
            # 低证据时只能提升 WATCH，不允许提升 BUY
            if evidence_confidence < 0.5 and cat_modifier.decision_cap == "BUY":
                raw_decision = Decision.WATCH
                reason_codes.append(f"证据可信度低 ({evidence_confidence:.0%})，类目修正 BUY cap → WATCH")
            else:
                raw_decision = cat_modifier.decision_cap
                reason_codes.append(f"类目修正::决策上限 {cat_modifier.decision_cap} (高合规/入口品类)")

    # ============================================================
    # 第五层：正常决策
    # ============================================================

    if raw_decision == Decision.STRONG_BUY:
        return _build_result(
            opportunity_score, Decision.STRONG_BUY, confidence,
            score_breakdown, blocking_risks, reason_codes,
            "综合评分优秀，推荐进入选品流程"
        )
    elif raw_decision == Decision.BUY:
        return _build_result(
            opportunity_score, Decision.BUY, confidence,
            score_breakdown, blocking_risks, reason_codes,
            "综合评分良好，可以考虑进入"
        )
    elif raw_decision == Decision.WATCH:
        return _build_result(
            opportunity_score, Decision.WATCH, confidence,
            score_breakdown, blocking_risks, reason_codes,
            "综合评分一般，建议观望或补充数据"
        )
    else:
        return _build_result(
            opportunity_score, Decision.WATCH, confidence,
            score_breakdown, blocking_risks, reason_codes,
            "综合评分偏低，不建议当前进入"
        )


def _raw_decision(opportunity_score: int) -> str:
    if opportunity_score >= 80:
        return Decision.STRONG_BUY
    elif opportunity_score >= 60:
        return Decision.BUY
    elif opportunity_score >= 40:
        return Decision.WATCH
    else:
        return Decision.WATCH


def _build_modifier_from_tags(tags: list[str]):
    """从标签列表直接构建修正量（避免重复解析类目）。"""
    from app.services.category_profile_service import compute_category_score_modifiers

    return compute_category_score_modifiers("", "", tags=tags)


def _build_result(
    score: int,
    decision: str,
    confidence: float,
    breakdown: dict,
    blocking_risks: list,
    reason_codes: list,
    summary: str,
) -> dict:
    """构建评分结果"""
    return {
        "opportunity_score": score,
        "decision": decision,
        "confidence": confidence,
        "score_breakdown": breakdown,
        "blocking_risks": blocking_risks,
        "reason_codes": reason_codes,
        "summary": summary,
    }
