"""Project a frozen concept alongside current candidate scenario and quote facts."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.services.opportunity_decision import _number, _timestamp
from app.services.profit_scenarios import target_purchase_limit, usd


def build_candidate_concept_economics(project, *, now=None):
    from app.services.candidate_project_service import _project_quotes, find_project_quote, project_evidence_scope, quote_qualification_issues

    origin = project.get("opportunity_origin") or {}
    benchmark = origin.get("concept_benchmark")
    if not benchmark:
        return None
    scope = project_evidence_scope(project)
    concept = origin.get("concept_snapshot") or {}
    if (origin.get("candidate_scope") != scope or benchmark.get("version_id") != origin.get("concept_version_id")
            or project.get("variant") != concept.get("variant") or project.get("sales_unit") != concept.get("sales_unit")
            or project.get("target_price") != benchmark.get("target_price_usd")):
        return {"state": "historical", "version_id": benchmark.get("version_id")}

    now = now or datetime.now(timezone.utc)
    context = deepcopy(benchmark)
    context.update(state="current", opportunity_id=origin.get("opportunity_id"),
                   version=(origin.get("concept_snapshot") or {}).get("version"), captured_at=origin.get("converted_at"))
    for row in context.get("prices") or []:
        expiry = _timestamp(row.get("expires_at"))
        if row.get("state") == "observed" and (not expiry or expiry <= now):
            row["state"] = "historical"
    fee = context.get("fee_reference")
    if fee:
        expiry = _timestamp(fee.get("expires_at"))
        fee["historical"] = not expiry or expiry <= now
    cost = (project.get("sections") or {}).get("cost") or {}
    cost_at = _timestamp(cost.get("calculated_at"))
    if cost.get("scope") != scope or not cost.get("scenarios"):
        cost = {}
    quote_id = cost.get("quote_id")
    origin_quote_id = (origin.get("quote_snapshot") or {}).get("quote_id")
    if quote_id:
        quote = find_project_quote(project, quote_id)
    elif origin_quote_id:
        quote = next((item for item in _project_quotes(project)
                      if (item.get("opportunity_origin") or {}).get("quote_id") == origin_quote_id), None)
    else:
        quote = find_project_quote(project)
    if quote:
        context["quote"] = {key: quote.get(key) for key in ("quote_id", "supplier_name", "quoted_price", "quote_currency",
                                                            "moq", "quantity_min", "quantity_max", "quoted_at")}
        quoted_at = _timestamp(quote.get("quoted_at"))
        context["quote"]["historical"] = not quoted_at or not timedelta(0) <= now - quoted_at <= timedelta(days=30)
    if not cost:
        return context

    inputs = cost.get("inputs_snapshot") or {}
    base = cost["scenarios"].get("base") or {}
    selling_price = base.get("selling_price")
    purchase = inputs.get("product_cost")
    target = context.get("target_price_usd")
    ceiling = (cost.get("stress_test") or {}).get("max_purchase_cost_at_10pct_margin")
    quote_match = bool(quote and _number(purchase) and cost.get("quote_id") == quote["quote_id"] and not quote_qualification_issues(
        quote, purchase, inputs.get("moq"), inputs.get("fx_context"), order_units=inputs.get("order_units")))
    recent = bool(cost_at and timedelta(0) <= now - cost_at <= timedelta(days=30))
    current_scenario = recent and _number(target) and target > 0 and selling_price == target
    scenario = {"state": "current" if current_scenario else "review_required", "observed_at": cost.get("calculated_at"),
                "selling_price_usd": selling_price, "purchase_limit_usd": ceiling if current_scenario else None,
                "target_margin_unreachable": bool(current_scenario and (cost.get("stress_test") or {}).get("target_margin_unreachable") and ceiling is None),
                "pessimistic_margin_pct": (cost["scenarios"].get("pessimistic") or {}).get("profit_margin_pct") if current_scenario else None,
                "capital_required_usd": (cost.get("first_order") or {}).get("capital_required") if current_scenario else None,
                "quote_cost_usd": purchase if quote_match and current_scenario else None,
                "quote_over_limit": (purchase > ceiling) if quote_match and current_scenario and _number(ceiling) else None}
    context["scenario"] = scenario

    components = cost.get("estimated_platform_breakdown") or {}
    profit = base.get("net_profit_per_unit")
    duty, capital = inputs.get("duty_tax_ratio"), inputs.get("capital_cost_ratio")
    if (fee and fee.get("fulfillment") == "FBA" and not fee["historical"] and fee.get("replaceable_platform_pair")
            and current_scenario and _number(purchase) and _number(duty) and _number(capital)
            and type(profit) in (int, float) and all(_number(components.get(key)) for key in ("referral_fee", "fba_fee"))):
        adjustment = sum(Decimal(str(components[key])) for key in ("referral_fee", "fba_fee")) - Decimal(str(fee["amount_usd"]))
        adjusted_profit = Decimal(str(profit)) + adjustment
        adjusted_limit = target_purchase_limit(selling_price, purchase, adjusted_profit, duty, capital)
        context["reference_scenario"] = {"purchase_limit_usd": usd(adjusted_limit) if adjusted_limit >= 0 else None,
                                         "net_profit_per_unit_usd": usd(adjusted_profit), "is_scoring_eligible": False}
    return context
