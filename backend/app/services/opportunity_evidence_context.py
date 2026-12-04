"""机会评分证据上下文构建工具。

业务入口只负责提供事实，证据口径在这里统一：
- source: 数据从哪里来
- confidence: 0-1 证据可信度
- freshness: 数据新鲜度/采集方式
- missing_reason: 缺失原因，尤其要明确 SP-API 未认证
"""

from __future__ import annotations

from typing import Any, Optional

from app.integrations.sp_api import sp_api as sp_api_client


SP_API_AUTH_MISSING_REASON = "SP-API 身份验证未完成"


def sp_api_evidence_status() -> dict:
    """返回 SP-API 证据状态，不触发认证请求。"""
    status = sp_api_client.get_status()
    configured = bool(status.get("configured"))
    authenticated = bool(status.get("authenticated"))
    last_error = status.get("last_error")

    if authenticated:
        return {
            "source": "amazon_sp_api",
            "confidence": 0.9,
            "freshness": "live_sp_api",
            "missing_reason": None,
        }

    reason = SP_API_AUTH_MISSING_REASON if configured else "SP-API 未配置"
    if last_error:
        reason = f"{reason}: {last_error}"
    return {
        "source": "amazon_sp_api",
        "confidence": 0.0,
        "freshness": "unavailable",
        "missing_reason": reason,
    }


def present_evidence(source: str, confidence: float = 1.0, freshness: str = "runtime") -> dict:
    return {
        "source": source,
        "confidence": _clamp(confidence),
        "freshness": freshness,
    }


def missing_evidence(source: str, reason: str, freshness: str = "unavailable") -> dict:
    return {
        "source": source,
        "confidence": 0.0,
        "freshness": freshness,
        "missing_reason": reason,
    }


def value_evidence(
    *,
    source: str,
    value: Any,
    confidence: float,
    freshness: str,
    missing_reason: str,
) -> dict:
    if _has_value(value):
        return present_evidence(source, confidence, freshness)
    return missing_evidence(source, missing_reason, freshness)


def profit_evidence(cost_source: Optional[str], cost_confidence: Optional[float], has_profit: bool) -> dict:
    if not has_profit:
        return missing_evidence("cost_engine", "利润率缺失")
    if cost_source == "cost_engine":
        return present_evidence("cost_engine", cost_confidence or 0.85, "runtime_cost_model")
    if cost_source in ("estimated", "supply_chain"):
        return present_evidence("supply_chain_estimate", cost_confidence or 0.5, "estimated")
    return present_evidence("profit_context", cost_confidence or 0.5, "runtime")


def supply_chain_evidence(
    *,
    quality_value: Any,
    confidence_value: Any,
    availability_status: str,
    selection_status: Optional[str] = None,
    data_quality_score: Optional[float] = None,
) -> dict:
    freshness = "live_1688" if availability_status == "available" else "unavailable"
    base_confidence = _coerce_confidence(confidence_value, 0.0)
    if data_quality_score is not None:
        base_confidence = min(base_confidence, _coerce_percent_confidence(data_quality_score, 0.0))
    if selection_status and selection_status != "SELECTED":
        base_confidence = min(base_confidence, 0.75)

    return {
        "supply_chain_quality": value_evidence(
            source="supplier_quality_score+data_quality_gate",
            value=quality_value,
            confidence=base_confidence,
            freshness=freshness,
            missing_reason="无可用供应商质量证据",
        ),
        "supply_chain_confidence": value_evidence(
            source="supplier_price_confidence+data_quality_gate",
            value=confidence_value,
            confidence=base_confidence,
            freshness=freshness,
            missing_reason="无供应链价格可信度证据",
        ),
        "supplier_availability": (
            present_evidence("selected_supplier", base_confidence, freshness)
            if availability_status == "available"
            else missing_evidence("selected_supplier", "无可用供应商")
        ),
    }


def _has_value(value: Any) -> bool:
    return value is not None


def _coerce_confidence(value: Any, default: float) -> float:
    try:
        return _clamp(float(value))
    except (TypeError, ValueError):
        return _clamp(default)


def _coerce_percent_confidence(value: Any, default: float) -> float:
    try:
        return _clamp(float(value) / 100)
    except (TypeError, ValueError):
        return _clamp(default)


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))
