"""供应商质量评分 v5.0-hotfix

选品算法不应只取最低价，须评估供应商报价是否可信、是否可合作。

评分维度（总分 100）：
  - 价格可信度 (price_confidence): 25 分 — 价格区间宽度、是否异常偏离中位数
  - 可靠性 (reliability): 40 分 — 评分(20) + 月销量(12) + 经营年限(8)
  - MOQ 合理性: 15 分
  - 合作能力 (capability): 20 分 — OEM(12) + 样品(8)
  - 首批资金压力: 作为风险扣分和阻断条件，不额外扩总分

输出:
  - quality_score: 0-100
  - price_confidence: 0-1
  - risk_flags: str[]
  - reason_codes: str[]
"""

import math
from typing import Dict, List, Optional, Tuple
import statistics


BLOCKING_RISK_FLAGS = {
    "INVALID_PRICE",
    "PRICE_SEVERELY_UNRELIABLE",
    "PRICE_OUTLIER",
    "PRICE_TOO_LOW_OUTLIER",
    "HIGH_MOQ",
    "CAPITAL_PRESSURE_BLOCKING",
}

MIN_FIELD_COVERAGE = 0.60
RMB_TO_USD = 0.14
CAPITAL_PRESSURE_THRESHOLDS = {
    "low": 3000,
    "medium": 8000,
    "high": 20000,
    "blocking": 50000,
}


def _safe_float(v, default: float = 0.0) -> float:
    """安全转 float，NaN/inf/非数字返回 default"""
    try:
        f = float(v)
        if math.isfinite(f):
            return f
        return default
    except (ValueError, TypeError):
        return default


def _safe_int(v, default: int = 0) -> int:
    """安全转 int，NaN/inf/非数字返回 default"""
    try:
        f = float(v)
        if math.isfinite(f):
            return int(f)
        return default
    except (ValueError, TypeError):
        return default


def score_supplier_quality(
    supplier: dict,
    all_suppliers: Optional[List[dict]] = None,
) -> dict:
    """评估单个供应商质量

    Args:
        supplier: 供应商字典，字段见下
        all_suppliers: 同批次所有供应商列表，用于计算中位数价格（异常检测）

    Required fields:
        price_rmb: float — 单一报价
        price_range_rmb: [float, float] — 价格区间

    Optional fields:
        moq: int — 最小起订量
        rating: float — 评分 (1-5)
        monthly_sales: int — 月销量
        years: float — 经营年限
        supports_oem: bool — 是否支持 OEM
        supports_sample: bool — 是否支持样品

    Returns:
        {
            "quality_score": int,        # 0-100
            "price_confidence": float,   # 0-1
            "risk_flags": [str],         # 风险标记
            "reason_codes": [str],       # 决策原因
        }
    """
    if not isinstance(supplier, dict):
        return {
            "quality_score": 0,
            "price_confidence": 0.0,
            "field_coverage": {"score": 0, "present": [], "missing": []},
            "capital_pressure": _empty_capital_pressure(),
            "risk_flags": ["INVALID_INPUT"],
            "reason_codes": ["输入数据无效"],
        }

    price_rmb = _safe_float(supplier.get("price_rmb"))
    price_range = supplier.get("price_range_rmb", [])

    moq = _safe_int(supplier.get("moq"), 0)
    rating = _safe_float(supplier.get("rating"), 0.0)
    monthly_sales = _safe_int(supplier.get("monthly_sales"), 0)
    years = _safe_float(supplier.get("years"), 0.0)
    supports_oem = bool(supplier.get("supports_oem", False))
    supports_sample = bool(supplier.get("supports_sample", False))
    field_coverage = _calc_field_coverage(supplier)

    risk_flags: List[str] = []
    reason_codes: List[str] = []

    # ============================================================
    # 0. 价格有效性检查 — NaN/inf/0/负数全部无效
    # ============================================================
    if not math.isfinite(price_rmb) or price_rmb <= 0:
        risk_flags.append("INVALID_PRICE")
        reason_codes.append(f"价格无效 ({price_rmb})")
        return {
            "quality_score": 0,
            "price_confidence": 0.0,
            "field_coverage": field_coverage,
            "capital_pressure": _empty_capital_pressure(),
            "risk_flags": risk_flags,
            "reason_codes": reason_codes,
        }

    # ============================================================
    # 1. 价格可信度 (price_confidence): 0-1
    # ============================================================
    price_confidence = _calc_price_confidence(price_rmb, price_range, all_suppliers)

    if price_confidence < 0.5:
        risk_flags.append("LOW_PRICE_CONFIDENCE")
        reason_codes.append(f"价格区间过宽或异常 (置信度 {price_confidence:.2f})")

    if price_confidence < 0.3:
        risk_flags.append("PRICE_SEVERELY_UNRELIABLE")

    # 字段覆盖不足会显著降低供应商可信度。这里不直接判死刑，
    # 但进入选择层时会参与置信度封顶和 LOW_CONFIDENCE_ONLY 降级。
    if field_coverage["score"] < MIN_FIELD_COVERAGE:
        risk_flags.append("LOW_FIELD_COVERAGE")
        reason_codes.append(
            f"关键字段覆盖不足 ({field_coverage['score']:.0%})，缺失: {'、'.join(field_coverage['missing'])}"
        )

    # ============================================================
    # 2. 价格异常检测 — 偏离同批次中位数过远
    # ============================================================
    if all_suppliers and price_rmb > 0:
        other_prices = []
        for o in all_suppliers:
            if o is supplier:
                continue
            op = _safe_float(o.get("price_rmb"))
            if math.isfinite(op) and op > 0:
                other_prices.append(op)
        if len(other_prices) >= 3:
            median = statistics.median(other_prices)
            if median > 0:
                deviation = abs(price_rmb - median) / median
                if deviation > 0.5:  # 偏离中位数 > 50%
                    if price_rmb < median:
                        risk_flags.append("PRICE_TOO_LOW_OUTLIER")
                        reason_codes.append(
                            f"报价 {price_rmb} 异常偏低（中位数 {median:.1f}，偏离 {deviation:.0%}）"
                        )
                    else:
                        risk_flags.append("PRICE_OUTLIER")
                        reason_codes.append(
                            f"报价 {price_rmb} 异常偏高（中位数 {median:.1f}，偏离 {deviation:.0%}）"
                        )

    # ============================================================
    # 3. 可靠性评分 (reliability): 0-40 (v5.0-hotfix: 从 50 缩减到 40)
    # ============================================================
    reliability = 0.0

    # 评分 (0-5 → 0-20)
    if rating >= 4.5:
        reliability += 20
    elif rating >= 4.0:
        reliability += 16
    elif rating >= 3.5:
        reliability += 10
    elif rating >= 3.0:
        reliability += 5
    elif rating > 0:
        reliability += 2
        risk_flags.append("LOW_RATING")
        reason_codes.append(f"评分仅 {rating}，低于 3.0")

    # 月销量 (0-15000+ → 0-12)
    if monthly_sales >= 5000:
        reliability += 12
    elif monthly_sales >= 2000:
        reliability += 8
    elif monthly_sales >= 500:
        reliability += 4
    elif monthly_sales > 0:
        reliability += 2
        risk_flags.append("LOW_SALES")
        reason_codes.append(f"月销量仅 {monthly_sales}")

    # 经营年限 (0-10+ → 0-8)
    if years >= 5:
        reliability += 8
    elif years >= 2:
        reliability += 4
    elif years > 0:
        reliability += 2
        if years < 1:
            risk_flags.append("NEW_SUPPLIER")
            reason_codes.append(f"经营年限不足 1 年")

    # ============================================================
    # 4. MOQ 合理性 (0-15)
    # ============================================================
    moq_score = 0.0
    # 合理 MOQ 范围：100-500 为正常，<50 可能太小（不靠谱），>5000 可能太高
    if moq <= 0:
        moq_score = 0
        risk_flags.append("NO_MOQ_DATA")
        reason_codes.append("无 MOQ 数据")
    elif moq < 50:
        moq_score = 5  # 太小，可能是小作坊
        reason_codes.append(f"MOQ 仅 {moq}，可能为小作坊")
    elif moq <= 500:
        moq_score = 15
    elif moq <= 2000:
        moq_score = 10
    elif moq <= 5000:
        moq_score = 5
    else:
        moq_score = 2
        risk_flags.append("HIGH_MOQ")
        reason_codes.append(f"MOQ 过高 ({moq})，首批资金压力大")

    # ============================================================
    # 5. 首批资金压力（price_rmb * MOQ）— 不扩总分，作为现金流风险扣分
    # ============================================================
    capital_pressure = _calc_capital_pressure(price_rmb, moq)
    if capital_pressure["level"] == "medium":
        risk_flags.append("CAPITAL_PRESSURE_MEDIUM")
        reason_codes.append(capital_pressure["reason"])
    elif capital_pressure["level"] == "high":
        risk_flags.append("CAPITAL_PRESSURE_HIGH")
        reason_codes.append(capital_pressure["reason"])
    elif capital_pressure["level"] == "blocking":
        risk_flags.append("CAPITAL_PRESSURE_BLOCKING")
        reason_codes.append(capital_pressure["reason"])

    # ============================================================
    # 6. 合作能力加分 (0-20)
    # ============================================================
    capability = 0.0

    if supports_oem:
        capability += 12
        reason_codes.append("支持 OEM")
    if supports_sample:
        capability += 8
        reason_codes.append("支持样品")

    # ============================================================
    # 7. 综合评分 (v5.0-hotfix: 重标定到 100)
    # ============================================================
    # 价格可信度加权 (0-1 → 0-25)
    price_weighted = price_confidence * 25

    raw_score = reliability + moq_score + capability + price_weighted
    # 总分 40+15+20+25=100，不再需要截断，但保留保护
    quality_score = max(0, min(100, round(raw_score)))

    # 如果有严重风险标记，额外扣分
    if "PRICE_SEVERELY_UNRELIABLE" in risk_flags:
        quality_score = max(0, quality_score - 20)
    if "PRICE_OUTLIER" in risk_flags or "PRICE_TOO_LOW_OUTLIER" in risk_flags:
        quality_score = max(0, quality_score - 25)
    if "CAPITAL_PRESSURE_MEDIUM" in risk_flags:
        quality_score = max(0, quality_score - 5)
    if "CAPITAL_PRESSURE_HIGH" in risk_flags:
        quality_score = max(0, quality_score - 12)
    if "CAPITAL_PRESSURE_BLOCKING" in risk_flags:
        quality_score = max(0, quality_score - 25)
    if "LOW_RATING" in risk_flags and rating < 3.0:
        quality_score = max(0, quality_score - 10)
    if "LOW_FIELD_COVERAGE" in risk_flags:
        quality_score = max(0, quality_score - 15)

    return {
        "quality_score": quality_score,
        "price_confidence": round(price_confidence, 2),
        "field_coverage": field_coverage,
        "capital_pressure": capital_pressure,
        "risk_flags": risk_flags,
        "reason_codes": reason_codes,
    }


def _calc_field_coverage(supplier: dict) -> dict:
    """关键供应商字段覆盖率，用于降低低证据供应商的置信度。"""
    checks = {
        "price_rmb": _safe_float(supplier.get("price_rmb")) > 0,
        "price_range_rmb": _valid_price_range(supplier.get("price_range_rmb")),
        "moq": _safe_int(supplier.get("moq")) > 0,
        "rating": _safe_float(supplier.get("rating")) > 0,
        "monthly_sales": _safe_int(supplier.get("monthly_sales")) > 0,
        "years": _safe_float(supplier.get("years")) > 0,
        "supports_oem": "supports_oem" in supplier,
        "supports_sample": "supports_sample" in supplier,
    }
    present = [k for k, ok in checks.items() if ok]
    missing = [k for k, ok in checks.items() if not ok]
    return {
        "score": round(len(present) / len(checks), 2),
        "present": present,
        "missing": missing,
    }


def _valid_price_range(price_range) -> bool:
    if not isinstance(price_range, (list, tuple)) or len(price_range) < 2:
        return False
    try:
        p_min = float(price_range[0])
        p_max = float(price_range[1])
    except (TypeError, ValueError):
        return False
    return math.isfinite(p_min) and math.isfinite(p_max) and p_min > 0 and p_max >= p_min


def _empty_capital_pressure() -> dict:
    return {
        "first_order_capital_rmb": 0,
        "first_order_capital_usd": 0,
        "level": "unknown",
        "score": 0,
        "reason": "缺少有效价格或 MOQ，无法评估首批资金压力",
    }


def _calc_capital_pressure(price_rmb: float, moq: int) -> dict:
    """评估首批资金占用压力：单价便宜但 MOQ 大时不能被误判为好供应商。"""
    if not math.isfinite(price_rmb) or price_rmb <= 0 or moq <= 0:
        return _empty_capital_pressure()

    capital_rmb = round(price_rmb * moq, 2)
    capital_usd = round(capital_rmb * RMB_TO_USD, 2)

    if capital_rmb > CAPITAL_PRESSURE_THRESHOLDS["blocking"]:
        level = "blocking"
        score = 0
        reason = f"首批资金占用约 ¥{capital_rmb:,.0f}，超过 ¥{CAPITAL_PRESSURE_THRESHOLDS['blocking']:,} 阻断线"
    elif capital_rmb > CAPITAL_PRESSURE_THRESHOLDS["high"]:
        level = "high"
        score = 2
        reason = f"首批资金占用约 ¥{capital_rmb:,.0f}，资金压力高"
    elif capital_rmb > CAPITAL_PRESSURE_THRESHOLDS["medium"]:
        level = "medium"
        score = 5
        reason = f"首批资金占用约 ¥{capital_rmb:,.0f}，需评估现金周转"
    elif capital_rmb > CAPITAL_PRESSURE_THRESHOLDS["low"]:
        level = "manageable"
        score = 8
        reason = f"首批资金占用约 ¥{capital_rmb:,.0f}，压力可控"
    else:
        level = "low"
        score = 10
        reason = f"首批资金占用约 ¥{capital_rmb:,.0f}，适合小批量试单"

    return {
        "first_order_capital_rmb": capital_rmb,
        "first_order_capital_usd": capital_usd,
        "level": level,
        "score": score,
        "reason": reason,
    }


def _calc_price_confidence(
    price_rmb: float,
    price_range: list,
    all_suppliers: Optional[List[dict]] = None,
) -> float:
    """计算价格可信度 0-1

    因素：
    - 价格区间宽度：min/max 越接近 → 置信度越高
    - 价格区间数据质量：NaN/inf/非数字/空数组 → 置信度 0
    """
    if not math.isfinite(price_rmb) or price_rmb <= 0:
        return 0.0

    # 解析价格区间
    if not isinstance(price_range, (list, tuple)) or len(price_range) < 2:
        return 0.0

    try:
        p_min = float(price_range[0])
        p_max = float(price_range[1])
    except (ValueError, TypeError):
        return 0.0

    if not math.isfinite(p_min) or not math.isfinite(p_max):
        return 0.0
    if p_min <= 0 or p_max <= 0 or p_min > p_max:
        return 0.0

    # 区间宽度比率
    spread_ratio = (p_max - p_min) / p_min

    if spread_ratio <= 0.15:
        base_confidence = 0.95  # 非常窄
    elif spread_ratio <= 0.30:
        base_confidence = 0.85
    elif spread_ratio <= 0.50:
        base_confidence = 0.65
    elif spread_ratio <= 1.00:
        base_confidence = 0.40
    else:
        base_confidence = 0.15  # 区间 > 100%，价格不确定

    # 价格是否在区间内
    if p_min <= price_rmb <= p_max:
        base_confidence = min(1.0, base_confidence + 0.05)

    return round(base_confidence, 2)


def select_best_supplier(
    suppliers: List[dict],
    min_quality_score: int = 25,
) -> Tuple[Optional[dict], Optional[dict], List[dict]]:
    """从供应商列表中选择最佳供应商

    策略：
    1. 过滤 NaN/inf
    2. 双向过滤严重异常报价（p < median/3 或 p > median*3）
    3. 对每个供应商评分（不修改原始对象）
    4. 按 quality_score 排序，取 top 层
    5. 排除 PRICE_OUTLIER / PRICE_TOO_LOW_OUTLIER / HIGH_MOQ 供应商
    6. 在高可信层中选合理低价

    Tie-breaker: quality_score desc → price_confidence desc → risk_count asc
    → first_order_capital_rmb asc → price_rmb asc

    Args:
        suppliers: 供应商列表（不会被修改）
        min_quality_score: 最低质量分阈值，低于此分不参与推荐。
            默认值保留给真实 1688 列表的稀疏字段场景：允许低置信推荐，
            但仍通过 selection_confidence 和 selection_status 明确降级。

    Returns:
        (best_supplier, best_scoring, all_scored)
        - best_supplier: 推荐供应商副本（含 _ 内部字段）
        - best_scoring: 推荐供应商的评分详情
        - all_scored: 所有供应商的评分结果（含被排除的，带 _excluded_reason）
    """
    total_suppliers = len(suppliers or [])
    audit = {
        "selection_status": "NO_INPUT",
        "total_suppliers": total_suppliers,
        "valid_price_suppliers": 0,
        "candidate_count": 0,
        "eligible_count": 0,
        "excluded_count": 0,
        "median_price": None,
        "low_outlier_threshold": None,
        "high_outlier_threshold": None,
        "sample_confidence_cap": _sample_confidence_cap(total_suppliers),
        "reason": "无供应商输入",
    }

    if not suppliers:
        return None, _build_no_selection("NO_INPUT", audit, "无供应商输入"), []

    # 1. 过滤 NaN/inf
    valid_suppliers = [
        s for s in suppliers
        if math.isfinite(_safe_float(s.get("price_rmb"))) and _safe_float(s.get("price_rmb")) > 0
    ]
    audit["valid_price_suppliers"] = len(valid_suppliers)

    if not valid_suppliers:
        audit["reason"] = "所有供应商价格无效"
        invalid_scored = [
            {
                **s,
                "_quality_score": 0,
                "_price_confidence": 0.0,
                "_field_coverage": _calc_field_coverage(s) if isinstance(s, dict) else {"score": 0, "present": [], "missing": []},
                "_capital_pressure": _empty_capital_pressure(),
                "_risk_flags": ["INVALID_PRICE"],
                "_reason_codes": ["价格无效，无法参与推荐"],
                "_excluded_reason": "价格无效，无法参与推荐",
            }
            for s in suppliers
            if isinstance(s, dict)
        ]
        return None, _build_no_selection("NO_ELIGIBLE_SUPPLIER", audit, audit["reason"]), invalid_scored

    # 2. 双向过滤严重异常报价（p < median/3 或 p > median*3）
    all_prices = [_safe_float(s.get("price_rmb")) for s in valid_suppliers]
    excluded_suppliers: List[dict] = []
    candidates = list(valid_suppliers)

    if len(all_prices) >= 3:
        median_price = statistics.median(all_prices)
        if median_price > 0:
            audit["median_price"] = round(median_price, 2)
            candidates = []
            low_threshold = median_price / 3
            high_threshold = median_price * 3
            audit["low_outlier_threshold"] = round(low_threshold, 2)
            audit["high_outlier_threshold"] = round(high_threshold, 2)
            for s in valid_suppliers:
                p = _safe_float(s.get("price_rmb"))
                if p < low_threshold:
                    excluded_suppliers.append({
                        **s, "_excluded_reason": f"价格 {p} 异常偏低（中位数 {median_price:.1f}，低于 {low_threshold:.1f}）"
                    })
                elif p > high_threshold:
                    excluded_suppliers.append({
                        **s, "_excluded_reason": f"价格 {p} 异常偏高（中位数 {median_price:.1f}，超过 {high_threshold:.1f}）"
                    })
                else:
                    candidates.append(s)

    if not candidates:
        all_excluded_scored = []
        for s in excluded_suppliers:
            scoring = score_supplier_quality(s, all_suppliers=valid_suppliers)
            all_excluded_scored.append({
                **s,
                "_quality_score": scoring["quality_score"],
                "_price_confidence": scoring["price_confidence"],
                "_field_coverage": scoring["field_coverage"],
                "_capital_pressure": scoring["capital_pressure"],
                "_risk_flags": scoring["risk_flags"],
                "_reason_codes": scoring["reason_codes"],
                "_excluded_reason": s["_excluded_reason"],
            })
        audit["excluded_count"] = len(all_excluded_scored)
        audit["reason"] = "所有供应商均被严重价格异常过滤"
        return None, _build_no_selection("NO_ELIGIBLE_SUPPLIER", audit, audit["reason"]), all_excluded_scored

    # 3. 对所有候选供应商评分 — 不修改原始对象，创建副本
    all_scored = []
    for s in candidates:
        scoring = score_supplier_quality(s, all_suppliers=candidates)
        all_scored.append({
            **s,
            "_quality_score": scoring["quality_score"],
            "_price_confidence": scoring["price_confidence"],
            "_field_coverage": scoring["field_coverage"],
            "_capital_pressure": scoring["capital_pressure"],
            "_risk_flags": scoring["risk_flags"],
            "_reason_codes": scoring["reason_codes"],
        })

    # 被排除的供应商也加入评分明细，但不参与推荐
    for s in excluded_suppliers:
        scoring = score_supplier_quality(s, all_suppliers=candidates)
        all_scored.append({
            **s,
            "_quality_score": scoring["quality_score"],
            "_price_confidence": scoring["price_confidence"],
            "_field_coverage": scoring["field_coverage"],
            "_capital_pressure": scoring["capital_pressure"],
            "_risk_flags": scoring["risk_flags"],
            "_reason_codes": scoring["reason_codes"],
            "_excluded_reason": s["_excluded_reason"],
        })
    audit["candidate_count"] = len(candidates)
    audit["excluded_count"] = len(excluded_suppliers)

    # 4. 按质量分排序，tie-breaker：
    #    quality_score desc → price_confidence desc → risk_count asc
    #    → first_order_capital_rmb asc → price_rmb asc
    all_scored.sort(key=lambda x: (
        -x["_quality_score"],
        -x["_price_confidence"],
        len(x["_risk_flags"]),
        x.get("_capital_pressure", {}).get("first_order_capital_rmb", float("inf")),
        _safe_float(x.get("price_rmb"), float("inf")),
    ))

    qualified = [s for s in all_scored if s["_quality_score"] >= min_quality_score]

    if not qualified:
        audit["reason"] = f"无供应商达到最低质量分 {min_quality_score}"
        return None, _build_no_selection("NO_ELIGIBLE_SUPPLIER", audit, audit["reason"]), all_scored

    # 5. 排除阻断性风险 — 异常价格、高 MOQ、价格严重不可信不可进入推荐
    eligible = [
        s for s in qualified
        if not _has_blocking_risk(s.get("_risk_flags", []))
        and "_excluded_reason" not in s
    ]
    audit["eligible_count"] = len(eligible)

    if not eligible:
        audit["reason"] = "合格供应商均存在阻断性风险"
        return None, _build_no_selection("NO_ELIGIBLE_SUPPLIER", audit, audit["reason"]), all_scored

    # 6. 在 top 层中选合理低价
    top_count = max(3, len(eligible) // 2)
    top_tier = eligible[:top_count]

    # HIGH_MOQ 已在 eligible 阶段排除，这里保留变量名兼容阅读。
    top_no_moq = top_tier

    target_pool = top_no_moq if top_no_moq else top_tier

    if not target_pool:
        audit["reason"] = "无可推荐供应商"
        return None, _build_no_selection("NO_ELIGIBLE_SUPPLIER", audit, audit["reason"]), all_scored

    # 按质量分排序，选最高的
    best = max(target_pool, key=lambda s: s["_quality_score"])
    field_confidence = best.get("_field_coverage", {}).get("score", 0)
    selection_confidence = min(
        best["_price_confidence"],
        audit["sample_confidence_cap"],
        field_confidence,
    )
    selection_status = "SELECTED"
    if audit["sample_confidence_cap"] < 0.75 or field_confidence < 0.80:
        selection_status = "LOW_CONFIDENCE_ONLY"

    best_scoring = {
        "quality_score": best["_quality_score"],
        "price_confidence": best["_price_confidence"],
        "field_coverage": best.get("_field_coverage", {}),
        "capital_pressure": best.get("_capital_pressure", _empty_capital_pressure()),
        "selection_confidence": round(selection_confidence, 2),
        "selection_status": selection_status,
        "selection_audit": {
            **audit,
            "selection_status": selection_status,
            "eligible_count": len(eligible),
            "selected_supplier": best.get("name"),
            "selected_price_rmb": best.get("price_rmb"),
            "reason": (
                "低样本或字段覆盖不足，仅可低置信使用"
                if selection_status == "LOW_CONFIDENCE_ONLY"
                else "选中高质量且无阻断风险供应商"
            ),
        },
        "risk_flags": best["_risk_flags"],
        "reason_codes": best["_reason_codes"],
    } if best else None

    return best, best_scoring, all_scored


def _has_blocking_risk(risk_flags: List[str]) -> bool:
    return any(flag in BLOCKING_RISK_FLAGS for flag in risk_flags or [])


def _sample_confidence_cap(sample_size: int) -> float:
    if sample_size >= 10:
        return 1.0
    if sample_size >= 5:
        return 0.85
    if sample_size >= 3:
        return 0.70
    if sample_size >= 1:
        return 0.50
    return 0.0


def _build_no_selection(status: str, audit: dict, reason: str) -> dict:
    return {
        "quality_score": 0,
        "price_confidence": 0.0,
        "field_coverage": {"score": 0, "present": [], "missing": []},
        "capital_pressure": _empty_capital_pressure(),
        "selection_confidence": 0.0,
        "selection_status": status,
        "selection_audit": {
            **audit,
            "selection_status": status,
            "reason": reason,
        },
        "risk_flags": ["NO_ELIGIBLE_SUPPLIER"],
        "reason_codes": [reason],
    }


# ============================================================================
# v5.6: 供应商关系评分 — 工厂联姻评估 (Selikoff Guanxi)
# ============================================================================

def score_supplier_relationship(
    supplier: dict,
) -> dict:
    """评估供应商关系质量 — Selikoff"工厂联姻"视角

    不同于质量评分（关注价格/认证/可靠性），关系评分关注：
    1. 沟通响应速度 (communication_responsiveness)
    2. NDA 签署意愿 (willingness_to_nda)
    3. 贸易公司/中间商检测 (is_trading_company)
    4. BOM 透明度 (bom_transparency)
    5. 工厂实力 (factory_strength)

    Returns:
        {
            "relationship_score": int,          # 0-100
            "relationship_level": str,           # strong / moderate / weak / red_flag
            "red_flags": [str],                  # 关系红牌
            "recommendations": [str],            # 建议
        }
    """
    if not isinstance(supplier, dict):
        return {
            "relationship_score": 0,
            "relationship_level": "red_flag",
            "red_flags": ["INVALID_INPUT"],
            "recommendations": ["输入数据无效"],
        }

    red_flags: list = []
    recommendations: list = []
    score = 50  # 初始中性分

    # 1. 贸易公司检测 (最关键的 red flag)
    supplier_type = supplier.get("supplier_type", "").lower()
    is_trading = supplier.get("is_trading_company", False)
    if isinstance(is_trading, str):
        is_trading = is_trading.lower() in ("true", "yes", "1")
    if is_trading or supplier_type in ("trading", "贸易公司", "中间商"):
        score -= 30
        red_flags.append("TRADING_COMPANY")
        recommendations.append("该供应商为贸易公司/中间商，建议直接联系工厂以获得更好价格和品控")

    # 2. 工厂认证/资质
    is_verified = supplier.get("is_verified", False)
    if isinstance(is_verified, str):
        is_verified = is_verified.lower() in ("true", "yes", "1")
    is_gold = supplier.get("is_gold_supplier", False)
    if isinstance(is_gold, str):
        is_gold = is_gold.lower() in ("true", "yes", "1")
    is_factory = supplier.get("is_factory", False)
    if isinstance(is_factory, str):
        is_factory = is_factory.lower() in ("true", "yes", "1")

    certs = supplier.get("certifications", [])
    if isinstance(certs, str):
        certs = [c.strip() for c in certs.split(",") if c.strip()]

    # 认证加分
    if is_verified:
        score += 10
    if is_gold:
        score += 8
    if is_factory:
        score += 12
    if len(certs) >= 3:
        score += 10
    elif len(certs) >= 1:
        score += 5

    # 缺少认证的警告
    if not is_verified and not is_gold:
        red_flags.append("NO_CERTIFICATION")
        recommendations.append("供应商未通过任何平台认证，建议要求提供营业执照或第三方验厂报告")

    # 3. BOM 透明度
    bom_transparency = supplier.get("bom_transparency", "unknown")
    if bom_transparency == "full":
        score += 15
        recommendations.append("供应商提供完整 BOM 明细，合作透明度高")
    elif bom_transparency == "partial":
        score += 5
        recommendations.append("建议要求供应商提供完整 BOM 明细以评估成本构成")
    else:
        red_flags.append("BOM_NOT_TRANSPARENT")
        recommendations.append("供应商未提供 BOM 明细，存在隐性成本风险")

    # 4. 沟通响应速度
    comm_resp = supplier.get("communication_responsiveness", "unknown")
    if comm_resp == "fast":
        score += 10
    elif comm_resp == "normal":
        score += 3
    elif comm_resp == "slow":
        score -= 10
        red_flags.append("SLOW_COMMUNICATION")
        recommendations.append("供应商沟通响应慢，可能影响后续合作效率")

    # 5. NDA 意愿
    nda = supplier.get("willingness_to_nda", "unknown")
    if nda == "yes":
        score += 10
    elif nda == "no":
        score -= 15
        red_flags.append("REFUSED_NDA")
        recommendations.append("供应商拒绝签署 NDA，存在 IP 泄露风险，强烈建议更换")

    # 6. 工厂规模
    staff = _safe_int(supplier.get("staff_count"), 0)
    factory_area = _safe_float(supplier.get("factory_area_sqm"), 0.0)
    if staff >= 100 and factory_area >= 5000:
        score += 8
    elif staff >= 50 and factory_area >= 2000:
        score += 4
    elif staff == 0 and factory_area == 0:
        # 无规模数据，不加分也不扣分
        pass
    else:
        score += 2

    # 7. 交易等级
    trade_level = supplier.get("trade_level", 0)
    if isinstance(trade_level, (int, float)) and trade_level >= 4:
        score += 5

    # 标准化分数
    score = max(0, min(100, score))

    # 关系等级
    if score >= 75:
        level = "strong"
        if not red_flags:
            recommendations.insert(0, "供应商关系质量高，适合建立长期合作（工厂联姻）")
    elif score >= 50:
        level = "moderate"
    elif score >= 30:
        level = "weak"
        recommendations.insert(0, "供应商关系质量偏低，建议多询价对比")
    else:
        level = "red_flag"
        recommendations.insert(0, "严重警告：该供应商存在多项风险，不建议合作")

    return {
        "relationship_score": score,
        "relationship_level": level,
        "red_flags": red_flags,
        "recommendations": recommendations,
    }
