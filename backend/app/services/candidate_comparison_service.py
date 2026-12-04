"""Read-only comparison of saved candidate plans, with explicit basis differences.

The existing candidate gate owns eligibility. This view neither recalculates
prices nor writes an assessment, and it never declares a highest-score winner.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import math
from typing import Optional

from app.services.candidate_project_service import find_project_quote, normalize_source_label, project_evidence_scope


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _timestamp(value) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except (TypeError, ValueError):
        return None


def _text(value):
    return normalize_source_label(value)


def _economics(project, as_of):
    cost = (project.get("sections") or {}).get("cost") or {}
    inputs = cost.get("inputs_snapshot") or {}
    fees = cost.get("fee_version_meta") or {}
    cash = cost.get("first_order") or {}
    scenarios = cost.get("scenarios") or {}
    base = scenarios.get("base") or {}
    pessimistic = scenarios.get("pessimistic") or {}
    policy = cost.get("data_policy") or {}
    checks = ((project.get("system_assessment") or {}).get("evidence_gate") or {}).get("checks") or {}
    quote = find_project_quote(project, cost.get("quote_id")) if cost.get("quote_id") else None
    dates = [
        cost.get("calculated_at"), fees.get("last_verified_at"), (quote or {}).get("quoted_at"),
        (inputs.get("fx_context") or {}).get("captured_at"),
    ]
    dated_stale = any(
        parsed is not None and not timedelta(0) <= as_of - parsed <= timedelta(days=30)
        for parsed in map(_timestamp, dates)
    )
    currency = inputs.get("currency") or fees.get("currency")
    if not scenarios or not base or any(_number(value) is None for value in (
        base.get("net_profit_per_unit"), base.get("profit_margin_pct"),
        pessimistic.get("profit_margin_pct"), cash.get("capital_required"),
    )):
        status = "missing"
    elif cost.get("scope") != project_evidence_scope(project):
        status = "wrong_scope"
    elif dated_stale:
        status = "stale"
    elif (
        project.get("target_market") == "US" and currency == "USD"
        and (checks.get("formal_cost") or {}).get("status") == "passed"
        and (checks.get("cost_freshness") or {}).get("status") == "passed"
    ):
        status = "confirmed_current"
    else:
        status = "scenario"
    return {
        "status": status, "currency": currency,
        "calculated_at": cost.get("calculated_at"), "calculation_version": cost.get("calculation_version"),
        "fee_version": cost.get("fee_version") or fees.get("fee_version"),
        "fee_method": fees.get("verification"), "fee_source_reference": fees.get("source_reference"),
        "fee_verified_at": fees.get("last_verified_at"), "quote_id": cost.get("quote_id"),
        # Original requested quantity is not silently replaced with MOQ.
        "order_units": _number(inputs.get("order_units")), "moq": _number(inputs.get("moq")),
        "base_margin_pct": _number(base.get("profit_margin_pct")),
        "pessimistic_margin_pct": _number(pessimistic.get("profit_margin_pct")),
        "net_profit_per_unit": _number(base.get("net_profit_per_unit")),
        "capital_required": _number(cash.get("capital_required")),
        "minimum_capital_required": _number(cash.get("minimum_capital_required")),
        "budget": _number(cash.get("budget")), "budget_shortfall": _number(cash.get("budget_shortfall")),
        "assumptions": deepcopy(policy.get("assumptions") or []),
    }


def build_candidate_comparison(projects: list[dict], *, as_of: Optional[datetime] = None) -> dict:
    """Project current candidate assessments into a comparable, non-ranking view."""
    moment = as_of or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise ValueError("Comparison time must include a timezone")
    moment = moment.astimezone(timezone.utc)
    items = []
    for project in projects:
        assessment = project.get("system_assessment") or {}
        items.append({
            **{field: deepcopy(project.get(field)) for field in (
                "project_id", "name", "keyword", "category", "revision", "source",
                "variant", "sales_unit", "workflow_stage", "user_decision",
            )},
            "marketplace": project.get("target_market"), "system_decision": assessment.get("decision"),
            "readiness_gaps": deepcopy(assessment.get("readiness_gaps") or []),
            "economics": _economics(project, moment),
        })
    differences = []
    insufficient = False

    def note(code, label, affected):
        if affected:
            differences.append({"code": code, "label": label, "project_ids": affected})

    ids = [item["project_id"] for item in items]
    missing = [item["project_id"] for item in items if item["economics"]["status"] in {"missing", "wrong_scope"}]
    if missing:
        insufficient = True
        note("MISSING_CURRENT_PLAN", "部分候选缺少当前商品范围的测算，请先补齐或重新测算", missing)
    note("NON_CURRENT_ECONOMICS", "部分测算仅为情景或已过期，不能视为已确认的当前经济方案",
         [item["project_id"] for item in items if item["economics"]["status"] in {"scenario", "stale"}])

    def basis(code, label, values):
        nonlocal insufficient
        unknown = [item["project_id"] for item, value in zip(items, values) if value is None]
        if unknown:
            insufficient = True
            note(code + "_MISSING", label + "尚不明确", unknown)
        known = {value for value in values if value is not None}
        if len(known) > 1:
            note(code + "_DIFFERENT", label + "不同；保留各自方案，不自动换算", ids)

    def unit(item):
        value = item.get("sales_unit") or {}
        count = _number(value.get("units_per_sale"))
        label = _text(value.get("label"))
        return (label, count) if label and count is not None and count > 0 else None

    basis("MARKETPLACE", "站点", [item["marketplace"] or None for item in items])
    basis("CURRENCY", "金额币种", [item["economics"]["currency"] or None for item in items])
    basis("SALES_UNIT", "销售包装与每单位件数", [unit(item) for item in items])
    basis("ORDER_UNITS", "原首单数量", [item["economics"]["order_units"] for item in items])
    basis("FEE_METHOD", "费用依据方法", [item["economics"]["fee_method"] or None for item in items])
    basis("CALCULATION_VERSION", "计算版本", [item["economics"]["calculation_version"] or None for item in items])
    dates = [_timestamp(item["economics"]["calculated_at"]) for item in items]
    basis("CALCULATION_DATE", "UTC测算日", [stamp.date().isoformat() if stamp else None for stamp in dates])
    if any(item["marketplace"] != "US" or item["economics"]["currency"] != "USD" for item in items):
        note("UNSUPPORTED_MARKET_CURRENCY", "当前正式经济比较仅支持美国站与USD，其他口径保留原值供核查",
             [item["project_id"] for item in items if item["marketplace"] != "US" or item["economics"]["currency"] != "USD"])
    return {
        "as_of": moment.isoformat(), "items": items,
        "comparability": {
            "status": "insufficient" if insufficient else "mixed_basis" if differences else "aligned",
            "differences": differences,
            "note": (
                "仅并列已保存的方案，不重新估价或替你决定赢家。对齐表示站点、币种、销售包装、原订单数量、"
                "费用方法、算法与UTC测算日期一致；不同商品仍各用自己的费用版本和假设，具体时点逐项保留。"
                "已确认表示输入依据通过当前门禁，利润仍是预测。"
            ),
        },
    }
