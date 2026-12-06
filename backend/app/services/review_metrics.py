"""Pure review metrics against the immutable prediction captured at launch."""
from __future__ import annotations

from copy import deepcopy
from datetime import timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
from typing import Union
import unicodedata

from app.schemas.review import ActualObservation

METRICS = (
    "selling_price", "purchase_cost", "shipping_cost", "platform_fees_per_unit",
    "net_profit_per_unit", "profit_margin_pct", "monthly_units", "return_rate", "ad_ratio",
)
PROFIT_METRICS = {"net_profit_per_unit", "profit_margin_pct"}
NO_SALES_METRICS = {"selling_price", "net_profit_per_unit", "profit_margin_pct", "return_rate", "ad_ratio"}
RATIO_METRICS = {"return_rate", "ad_ratio"}
REVIEW_REASON_LABELS = {
    "UNOBSERVED_DATA": "来源为估算或方法未知，仅作研究记录",
    "MISSING_SALES_UNIT": "历史上架记录的销售单位不明确",
    "SALES_UNIT_MISMATCH": "实际记录的销售包装与上架时不一致",
    "NO_SALES": "本期售出数量为0，不能定义每售出单位收入、利润或销售比率",
    "ACTUAL_MISSING": "本项实际值未知",
    "PREDICTION_MISSING": "上架时没有可比较的本项预测",
    "NON_PROSPECTIVE_BASELINE": "预测在上架后补录，不计入事前预测回测",
    "INCOMPLETE_HORIZON": "观察期未完整对应本次累计复盘窗口",
    "UNCONFIRMED_PROFIT_BASELINE": "上架时利润输入未通过正式费用与报价核验",
    "DERIVED_OUT_OF_RANGE": "派生结果超出支持范围，保持未知",
}


def _decimal(value):
    if isinstance(value, dict):
        value = value.get("value")
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _number(value):
    number = _decimal(value)
    if number is None:
        return None
    result = float(number)
    return result if math.isfinite(result) else None


def _rounded(value, places=4):
    number = _decimal(value)
    if number is None or abs(number) > Decimal("1000000000000"):
        return None
    return float(number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _unit(value):
    if not isinstance(value, dict):
        return None
    label = " ".join(unicodedata.normalize("NFKC", str(value.get("label") or "")).split()).casefold()
    count = _decimal(value.get("units_per_sale"))
    if not label or count is None or count <= 0 or count != count.to_integral_value():
        return None
    return label, int(count)


def extract_prediction(snapshot: dict) -> dict:
    """Read this historical snapshot only; never consult a later candidate."""
    assessment = snapshot.get("system_assessment") or {}
    context_scope = (assessment.get("evaluation_context") or {}).get("candidate_scope") or snapshot.get("scope")
    cost = (snapshot.get("sections") or {}).get("cost") or {}
    result = {
        **dict.fromkeys(METRICS), "formal_profit_eligible": False,
        "scope": deepcopy(context_scope), "prediction_recorded_at": snapshot.get("created_at"),
        "prediction_status": "missing",
    }
    if not cost or not isinstance(context_scope, dict):
        return result
    if cost.get("scope") != context_scope:
        result["prediction_status"] = "wrong_scope"
        return result
    inputs = cost.get("inputs_snapshot") or {}
    base = (cost.get("scenarios") or {}).get("base") or {}

    def input_value(key, fallback):
        return _number(inputs[key] if key in inputs else fallback)

    result.update(
        selling_price=input_value("selling_price", cost.get("selling_price")),
        purchase_cost=input_value("product_cost", cost.get("purchase_cost")),
        shipping_cost=input_value("shipping_cost", cost.get("shipping_cost")),
        platform_fees_per_unit=_number(cost.get("amazon_fees")),
        net_profit_per_unit=_number(base.get("net_profit_per_unit")),
        profit_margin_pct=_number(base["profit_margin_pct"] if "profit_margin_pct" in base else cost.get("profit_margin_pct")),
        monthly_units=input_value("monthly_units", cost.get("monthly_units")),
        return_rate=input_value("return_rate", cost.get("return_rate")),
        ad_ratio=input_value("ad_spend_ratio", cost.get("ad_ratio")),
        formal_profit_eligible=((assessment.get("evidence_gate") or {}).get("checks") or {}).get("formal_cost", {}).get("status") == "passed",
    )
    if any(result[key] is not None for key in METRICS):
        result["prediction_status"] = "available"
    return result


def compute_review_metrics(
    predicted: dict,
    actual: Union[ActualObservation, dict],
    *,
    expected_sales_unit: dict | None,
    prospective: bool,
    mature: bool = True,
) -> dict:
    observation = actual if isinstance(actual, ActualObservation) else ActualObservation.model_validate(actual)
    start = observation.period_start.astimezone(timezone.utc)
    end = observation.period_end.astimezone(timezone.utc)
    seconds = Decimal(str((end - start).total_seconds()))
    days = seconds / Decimal(86400)
    values = {key: _number(getattr(observation, key)) for key in METRICS if key not in {"profit_margin_pct", "monthly_units"}}
    statement = observation.settlement
    reconciliation = None
    if statement:
        gross = _decimal(statement.gross_sales)
        deductions = sum(_decimal(getattr(statement, key)) for key in (
            "refunds", "goods_cost", "shipping", "platform_fees", "advertising", "other_costs"))
        net = gross - deductions
        units = observation.sold_units
        reconciliation = dict(currency="USD", gross_sales=float(gross), deductions=float(deductions),
                              net_profit=float(net), sold_units=units, returned_units=statement.returned_units)
        if units:
            for key, amount in (("selling_price", gross), ("purchase_cost", statement.goods_cost),
                                ("shipping_cost", statement.shipping), ("platform_fees_per_unit", statement.platform_fees),
                                ("net_profit_per_unit", net), ("return_rate", statement.returned_units)):
                values[key] = _rounded(_decimal(amount) / units, 6)
            values["ad_ratio"] = _rounded(_decimal(statement.advertising) / gross, 6) if gross else None
    derived_errors = set()
    normalized = None
    if observation.sold_units is not None:
        normalized = _rounded(Decimal(observation.sold_units) * Decimal(30) / days)
        if normalized is None:
            derived_errors.add("monthly_units")
    margin = None
    if observation.selling_price not in (None, 0) and observation.net_profit_per_unit is not None:
        margin = _rounded(_decimal(observation.net_profit_per_unit) / _decimal(observation.selling_price) * Decimal(100))
        if margin is None:
            derived_errors.add("profit_margin_pct")
    if statement and gross and observation.sold_units:
        margin = _rounded(net / gross * 100)
    values.update(monthly_units=normalized, profit_margin_pct=margin)
    if observation.sold_units == 0:
        for key in NO_SALES_METRICS:
            values[key] = None
    actual_unit = _unit(observation.sales_unit.model_dump())
    expected_unit = _unit(expected_sales_unit)
    same_unit = expected_unit is not None and actual_unit == expected_unit
    observed = observation.data_mode == "observed"
    common = []
    if not observed:
        common.append("UNOBSERVED_DATA")
    if expected_unit is None:
        common.append("MISSING_SALES_UNIT")
    elif not same_unit:
        common.append("SALES_UNIT_MISMATCH")
    learning_limits = []
    if not prospective:
        learning_limits.append("NON_PROSPECTIVE_BASELINE")
    if not mature:
        learning_limits.append("INCOMPLETE_HORIZON")
    variance = {}
    for key in METRICS:
        baseline, measured = _number(predicted.get(key)), values[key]
        reasons = list(common)
        if key in NO_SALES_METRICS and observation.sold_units == 0:
            reasons.append("NO_SALES")
        if key in derived_errors:
            reasons.append("DERIVED_OUT_OF_RANGE")
        if measured is None:
            reasons.append("ACTUAL_MISSING")
        if baseline is None:
            reasons.append("PREDICTION_MISSING")
        comparable = observed and same_unit and baseline is not None and measured is not None
        delta = _rounded(_decimal(measured) - _decimal(baseline)) if comparable else None
        if comparable and delta is None:
            comparable = False
            reasons.append("DERIVED_OUT_OF_RANGE")
        delta_pct = (
            _rounded((_decimal(measured) - _decimal(baseline)) / abs(_decimal(baseline)) * Decimal(100), 2)
            if comparable and baseline != 0 else None
        )
        delta_pp = (
            _rounded((_decimal(measured) - _decimal(baseline)) * Decimal(100))
            if key in RATIO_METRICS and comparable else delta if key == "profit_margin_pct" else None
        )
        eligible = comparable and prospective and mature
        reasons.extend(learning_limits)
        if key in PROFIT_METRICS and not predicted.get("formal_profit_eligible"):
            eligible = False
            reasons.append("UNCONFIRMED_PROFIT_BASELINE")
        source_type = (
            ("DERIVED" if statement or key in {"monthly_units", "profit_margin_pct"} else "OBSERVED")
            if observed else "INFERRED" if observation.data_mode == "estimated" else "UNKNOWN"
        )
        if measured is None:
            source_type = "UNKNOWN"
        unit = "USD/sales_unit" if key not in {"profit_margin_pct", "monthly_units", *RATIO_METRICS} else {
            "profit_margin_pct": "percent", "monthly_units": "sales_units_per_30d",
            "return_rate": "ratio", "ad_ratio": "ratio",
        }[key]
        variance[key] = {
            "predicted": baseline, "actual": measured, "delta": delta, "delta_pct": delta_pct,
            "delta_pp": delta_pp, "unit": unit, "actual_source_type": source_type,
            "comparable": comparable, "eligible_for_learning": eligible,
            "reasons": list(dict.fromkeys(reasons)),
            "reason_messages": [REVIEW_REASON_LABELS[reason] for reason in dict.fromkeys(reasons)],
        }
    summary_reasons = list(dict.fromkeys(reason for row in variance.values() for reason in row["reasons"]))
    return {
        "actual_metrics": values, "variance": variance,
        **({"settlement_summary": reconciliation} if reconciliation is not None else {}),
        "eligibility": {
            "data_mode": observation.data_mode, "same_sales_unit": same_unit, "prospective": bool(prospective),
            "mature": bool(mature), "has_observed_values": observed and same_unit and any(value is not None for value in values.values()),
            "has_comparable_values": any(row["comparable"] for row in variance.values()),
            "has_learning_values": any(row["eligible_for_learning"] for row in variance.values()),
            "profit_learning_eligible": any(variance[key]["eligible_for_learning"] for key in PROFIT_METRICS),
            "reasons": summary_reasons, "reason_messages": [REVIEW_REASON_LABELS[reason] for reason in summary_reasons],
        },
        "observation": {
            "period_start": observation.period_start.isoformat(), "period_end": observation.period_end.isoformat(),
            "elapsed_days": float(days), "sold_units": observation.sold_units,
            "monthly_units_method": "sold_units / elapsed_days * 30",
            "relative_error_method": "(actual - predicted) / abs(predicted) * 100; zero baseline is undefined",
        },
    }
