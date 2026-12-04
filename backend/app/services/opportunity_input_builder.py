"""统一机会评分输入构建器

所有业务模块在调用机会评分前必须先经过这里，避免各入口自行假设
供应链、风险、利润等关键证据已经成立。
"""

import math
from dataclasses import dataclass
from typing import Any, Optional

from app.services.opportunity_explainer import explain_opportunity
from app.services.opportunity_scoring import Decision, score_opportunity


DIMENSION_LABELS = {
    "demand_strength": "需求强度",
    "competition_intensity": "竞争强度",
    "profit_margin_pct": "利润率",
    "risk_level": "风险扫描",
    "supply_chain_quality": "供应链质量",
    "supply_chain_confidence": "供应链价格可信度",
    "supplier_availability": "供应商可用性",
}

DECISION_ORDER = {
    Decision.REJECT: 0,
    Decision.WATCH: 1,
    Decision.BUY: 2,
    Decision.STRONG_BUY: 3,
}


@dataclass(frozen=True)
class OpportunityEvidence:
    """统一机会评分的字段级证据。

    value 是进入评分层的归一化值；confidence/freshness/missing_reason
    描述这个值是否足够可信、是否新鲜、为什么缺失。
    """

    key: str
    label: str
    status: str
    source: str
    value: Any = None
    confidence: float = 0.0
    freshness: str = "unknown"
    missing_reason: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "status": self.status,
            "source": self.source,
            "value": self.value,
            "confidence": round(_clamp_confidence(self.confidence), 2),
            "freshness": self.freshness,
            "missing_reason": self.missing_reason,
        }


def score_canonical_opportunity(
    *,
    demand_strength: Optional[float] = None,
    competition_intensity: Optional[float] = None,
    profit_margin_pct: Optional[float] = None,
    risk_level: Optional[str] = None,
    supply_chain_quality: Optional[float] = None,
    supply_chain_confidence: Optional[float] = None,
    supply_chain_status: str = "unknown",
    excluded_supplier_count: int = 0,
    source_context: Optional[dict[str, Any]] = None,
    # v5.2: 类目上下文
    category: str = "",
    category_tags: Optional[list[str]] = None,
) -> dict:
    """构建标准评分输入并执行机会评分。

    supply_chain_status:
      - available: 有真实或可追溯供应链证据
      - unavailable: 明确无可用供应商，硬性 REJECT
      - unknown: 当前入口没有供应链证据，不能 BUY/STRONG_BUY
    """
    canonical = build_canonical_opportunity_input(
        demand_strength=demand_strength,
        competition_intensity=competition_intensity,
        profit_margin_pct=profit_margin_pct,
        risk_level=risk_level,
        supply_chain_quality=supply_chain_quality,
        supply_chain_confidence=supply_chain_confidence,
        supply_chain_status=supply_chain_status,
        excluded_supplier_count=excluded_supplier_count,
        source_context=source_context,
    )
    # v5.2: 传入类目标签
    result = score_opportunity(
        category=category,
        category_tags=category_tags,
        evidence_confidence=canonical.get("evidence_confidence", 0.5),
        **canonical["score_kwargs"],
    )
    result = dict(result)
    result["input_sources"] = canonical["input_sources"]
    result["input_evidence"] = canonical["input_evidence"]
    result["data_completeness"] = canonical["data_completeness"]
    result["input_quality"] = canonical["input_quality"]
    result["evidence_confidence"] = canonical["evidence_confidence"]
    result["supply_chain_status"] = canonical["supply_chain_status"]
    result["decision_caps"] = []

    if canonical["supply_chain_status"] == "unknown":
        _cap_to_watch(
            result,
            "供应链证据缺失，最高只能 WATCH",
            "缺少真实供应链证据，需完成供应商搜索/报价验证后再判断是否推荐",
        )
    elif canonical["supply_chain_status"] == "available" and not canonical["has_complete_supply_chain_evidence"]:
        _cap_to_watch(
            result,
            "供应链证据不完整，最高只能 WATCH",
            "供应链质量或价格可信度证据不完整，需补充采集字段后再推进",
        )

    if canonical["score_kwargs"].get("demand_strength") is not None and canonical["score_kwargs"]["demand_strength"] < 30:
        _cap_to_watch(
            result,
            "需求强度过弱，最高只能 WATCH",
            "需求信号偏弱，即使利润和供应链表现尚可，也不建议直接进入",
        )

    if canonical["input_evidence"]["risk_level"]["status"] == "missing":
        _cap_to_watch(
            result,
            "风险扫描缺失，最高只能 WATCH",
            "缺少风险扫描结果，需完成专利、商标、合规和平台风险检查后再推进",
        )

    if canonical["score_kwargs"].get("excluded_supplier_count", 0) >= 3:
        _cap_to_buy(
            result,
            f"异常报价供应商过多 ({canonical['score_kwargs']['excluded_supplier_count']} 个)，最高只能 BUY",
            "供应商报价异常较多，建议复核价格样本后再判断是否强推荐",
        )

    if canonical["data_completeness"]["score"] < 0.6:
        result["reason_codes"].append(
            f"评分输入完整度较低 ({canonical['data_completeness']['score']:.0%})"
        )

    if canonical["evidence_confidence"] < 0.5:
        _cap_to_watch(
            result,
            f"证据可信度较低 ({canonical['evidence_confidence']:.0%})，最高只能 WATCH",
            "评分证据可信度不足，需补充更新鲜或更可靠的数据后再推进",
        )

    result["explanation"] = explain_opportunity(result)

    return result


def build_canonical_opportunity_input(
    *,
    demand_strength: Optional[float] = None,
    competition_intensity: Optional[float] = None,
    profit_margin_pct: Optional[float] = None,
    risk_level: Optional[str] = None,
    supply_chain_quality: Optional[float] = None,
    supply_chain_confidence: Optional[float] = None,
    supply_chain_status: str = "unknown",
    excluded_supplier_count: int = 0,
    source_context: Optional[dict[str, Any]] = None,
) -> dict:
    source_context = source_context or {}
    normalized_supply_status = _normalize_supply_status(supply_chain_status)
    normalized_risk = _normalize_risk_level(risk_level)

    demand_value = _finite_or_none(demand_strength)
    competition_value = _finite_or_none(competition_intensity)
    profit_value = _finite_or_none(profit_margin_pct)
    supply_quality_value = _finite_or_none(supply_chain_quality)
    supply_confidence_value = _finite_or_none(supply_chain_confidence)

    has_available_supplier = normalized_supply_status != "unavailable"
    has_complete_supply_chain_evidence = (
        normalized_supply_status == "available"
        and supply_quality_value is not None
        and supply_confidence_value is not None
    )

    evidence = {
        "demand_strength": _evidence_entry("demand_strength", demand_value, source_context),
        "competition_intensity": _evidence_entry(
            "competition_intensity",
            competition_value,
            source_context,
        ),
        "profit_margin_pct": _evidence_entry("profit_margin_pct", profit_value, source_context),
        "risk_level": _evidence_entry(
            "risk_level",
            normalized_risk if normalized_risk != "UNKNOWN" else None,
            source_context,
        ),
        "supply_chain_quality": _evidence_entry("supply_chain_quality", supply_quality_value, source_context),
        "supply_chain_confidence": _evidence_entry(
            "supply_chain_confidence",
            supply_confidence_value,
            source_context,
        ),
        "supplier_availability": _availability_evidence(normalized_supply_status, source_context),
    }
    input_sources = {key: item.to_dict() for key, item in evidence.items()}

    completeness_keys = [
        "demand_strength",
        "competition_intensity",
        "profit_margin_pct",
        "risk_level",
        "supply_chain_quality",
        "supply_chain_confidence",
        "supplier_availability",
    ]
    present = [
        key for key in completeness_keys
        if input_sources[key]["status"] in ("present", "available", "unavailable")
    ]
    missing = [DIMENSION_LABELS[key] for key in completeness_keys if key not in present]
    missing_reasons = [
        input_sources[key]["missing_reason"]
        for key in completeness_keys
        if key not in present and input_sources[key]["missing_reason"]
    ]
    completeness_score = len(present) / len(completeness_keys)
    evidence_confidence = _average_evidence_confidence(evidence.values())

    return {
        "score_kwargs": {
            "demand_strength": demand_value,
            "competition_intensity": competition_value,
            "profit_margin_pct": profit_value,
            "risk_level": normalized_risk,
            "supply_chain_quality": supply_quality_value,
            "supply_chain_confidence": supply_confidence_value,
            "has_available_supplier": has_available_supplier,
            "excluded_supplier_count": max(0, int(excluded_supplier_count or 0)),
        },
        "input_sources": input_sources,
        "input_evidence": input_sources,
        "data_completeness": {
            "score": round(completeness_score, 2),
            "present": len(present),
            "total": len(completeness_keys),
            "missing": missing,
            "missing_reasons": missing_reasons,
        },
        "input_quality": _input_quality(completeness_score, normalized_supply_status),
        "evidence_confidence": evidence_confidence,
        "supply_chain_status": normalized_supply_status,
        "has_complete_supply_chain_evidence": has_complete_supply_chain_evidence,
    }


def _evidence_entry(key_name: str, value: Any, source_context: dict) -> OpportunityEvidence:
    ctx = _context_for(source_context, key_name)
    status = "present" if value is not None else "missing"
    default_confidence = 1.0 if status == "present" else 0.0
    missing_reason = None
    if status == "missing":
        missing_reason = ctx.get("missing_reason") or f"{DIMENSION_LABELS[key_name]}缺失"

    return OpportunityEvidence(
        key=key_name,
        label=DIMENSION_LABELS[key_name],
        status=status,
        source=ctx.get("source") or "unknown",
        value=value,
        confidence=_coerce_confidence(ctx.get("confidence"), default_confidence),
        freshness=ctx.get("freshness") or "unknown",
        missing_reason=missing_reason,
    )


def _availability_evidence(status: str, source_context: dict) -> OpportunityEvidence:
    key_name = "supplier_availability"
    ctx = _context_for(source_context, key_name)
    missing_reason = None
    if status == "unknown":
        missing_reason = ctx.get("missing_reason") or "供应商可用性未知"
    return OpportunityEvidence(
        key=key_name,
        label=DIMENSION_LABELS[key_name],
        status=status,
        source=ctx.get("source") or "supply_chain",
        value=status,
        confidence=_coerce_confidence(ctx.get("confidence"), 0.0 if status == "unknown" else 1.0),
        freshness=ctx.get("freshness") or "unknown",
        missing_reason=missing_reason,
    )


def _context_for(source_context: dict, key_name: str) -> dict:
    raw = (source_context or {}).get(key_name)
    if isinstance(raw, dict):
        return dict(raw)
    if raw:
        return {"source": str(raw)}
    return {}


def _coerce_confidence(value: Any, default: float) -> float:
    try:
        n = float(value)
        if math.isfinite(n):
            return _clamp_confidence(n)
    except (TypeError, ValueError):
        pass
    return _clamp_confidence(default)


def _clamp_confidence(value: float) -> float:
    return max(0.0, min(1.0, value))


def _average_evidence_confidence(items) -> float:
    values = [_clamp_confidence(item.confidence) for item in items]
    if not values:
        return 0.0
    return round(sum(values) / len(values), 2)


def _finite_or_none(value: Optional[float]) -> Optional[float]:
    try:
        n = float(value)
        if math.isfinite(n):
            return n
    except (TypeError, ValueError):
        pass
    return None


def _normalize_supply_status(status: str) -> str:
    value = str(status or "unknown").lower()
    if value in ("available", "usable", "real", "snapshot"):
        return "available"
    if value in ("unavailable", "none", "missing", "no_supplier"):
        return "unavailable"
    return "unknown"


def _normalize_risk_level(risk_level: Optional[str]) -> str:
    value = str(risk_level or "UNKNOWN").upper()
    if value in ("BLOCKED", "REJECT"):
        return "BLOCKED"
    if value in ("HIGH", "HIGH_RISK"):
        return "HIGH"
    if value in ("MEDIUM", "NEEDS_REVIEW", "CAUTIOUS"):
        return "MEDIUM"
    if value in ("LOW", "PASS", "OK"):
        return "LOW"
    return "UNKNOWN"


def _input_quality(completeness_score: float, supply_chain_status: str) -> str:
    if supply_chain_status == "unknown":
        return "PARTIAL_NO_SUPPLY_CHAIN"
    if completeness_score >= 0.85:
        return "FULL"
    if completeness_score >= 0.6:
        return "PARTIAL"
    return "INSUFFICIENT"


def _cap_to_watch(result: dict, reason: str, summary: str) -> None:
    result["reason_codes"].append(reason)
    result["decision_caps"].append(reason)
    if DECISION_ORDER.get(result.get("decision"), 0) > DECISION_ORDER[Decision.WATCH]:
        result["decision"] = Decision.WATCH
        result["summary"] = summary


def _cap_to_buy(result: dict, reason: str, summary: str) -> None:
    result["reason_codes"].append(reason)
    result["decision_caps"].append(reason)
    if DECISION_ORDER.get(result.get("decision"), 0) > DECISION_ORDER[Decision.BUY]:
        result["decision"] = Decision.BUY
        result["summary"] = summary
