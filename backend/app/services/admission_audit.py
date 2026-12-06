"""Read-only arithmetic audit, deliberately separate from approval or classification."""
from decimal import Decimal, DecimalException, ROUND_HALF_UP

FEE_FIELDS = ("referral_fee", "fba_fee", "storage_fee", "other_platform_fee", "shipping", "ad_spend",
              "return_loss", "packaging_cost", "labeling_qc_cost", "duty_tax", "loss_cost",
              "domestic_shipping_cost", "inbound_cost", "promotion_cost", "capital_cost",
              "clearance_loss", "fixed_order_expense_per_unit")
COSTS = ("refunds", "goods_cost", "shipping", "platform_fees", "advertising", "other_costs")


def amount(value):
    if type(value) not in (int,float) or not Decimal(str(value)).is_finite():
        raise ValueError("Missing or non-finite amount")
    return Decimal(str(value))


INVALID = (KeyError, TypeError, ValueError, DecimalException, AttributeError, OverflowError)
CENT = Decimal(".01")


def money(value):
    result = amount(value)
    if result < 0 or result % CENT:
        raise ValueError("Invalid monetary amount")
    return result


def _quote(project, cost):
    from app.services.candidate_project_service import find_project_quote, quote_qualification_issues
    if not cost.get("quote_id"):
        return False, ["CANDIDATE_QUOTE_REQUIRED"]
    try:
        quote = find_project_quote(project, cost["quote_id"])
        if not quote or quote["scope"] != cost["scope"]:
            return False, ["QUOTE_SCOPE_MISMATCH"]
        inputs = cost.get("inputs_snapshot") or {}
        return True, quote_qualification_issues(
            quote, inputs.get("product_cost"), inputs.get("moq"), inputs.get("fx_context"),
            order_units=inputs.get("order_units"))
    except INVALID:
        return False, ["INVALID_QUOTE_EVIDENCE"]


def _scenario(cost, key):
    part = cost["scenario_breakdowns"][key]
    row = cost["scenarios"][key]
    fees = part["fees"]
    total = sum(money(fees[k]) for k in FEE_FIELDS)
    sale = money(part["selling_price"])
    purchase = money(part["product_cost"])
    profit = sale - purchase - total
    if (total != money(fees["total_fees"]) or total != money(row["total_fees"])
            or total - money(fees["ad_spend"]) != money(fees["non_ad_fees"])
            or money(fees["shipping_cost"]) != money(fees["shipping"])
            or sale != money(row["selling_price"]) or profit != amount(row["net_profit_per_unit"])):
        raise ValueError()
    if key == "base":
        inputs = cost["inputs_snapshot"]
        for value, field in ((sale, "selling_price"), (purchase, "product_cost"), (money(fees["shipping"]), "shipping_cost")):
            if value != amount(inputs[field]).quantize(CENT, rounding=ROUND_HALF_UP):
                raise ValueError()


def _order(item, quotes, records, seen):
    from app.services.candidate_fulfillment import Order
    from app.services.candidate_project_service import _is_identified_quote
    facts = item["fulfillment"]
    original = Order.model_validate(item["data"]).model_dump()
    if item["type"] != "ORDER" or type(facts["quantity"]) is not int or any(facts[k] != v for k, v in original.items()):
        raise ValueError()
    parent = records[original["parent_id"]]
    if (parent["type"] != "SAMPLE" or parent["scope"] != item["scope"]
            or parent["fulfillment"]["result"] != "passed"):
        raise ValueError()
    # Historical orders retain their original scope even after a new variant is selected.
    quote = quotes[facts["quote_id"]]
    price = amount(facts["unit_price"])
    if (not _is_identified_quote(quote) or quote["scope"] != item["scope"]
            or quote["quote_currency"] != facts["currency"] or quote["supplier_name"] != facts["supplier"]
            or amount(quote["quoted_price"]) != price or price <= 0
            or (price * facts["quantity"]).quantize(CENT, rounding=ROUND_HALF_UP) != money(facts["goods_total"])):
        raise ValueError()
    keys = {(k, original[k].casefold()) for k in ("reference", "approval_reference")}
    if seen & keys:
        raise ValueError()
    seen.update(keys)


def _settlement(item):
    from app.schemas.review import ActualObservation
    actual = ActualObservation.model_validate(item["actual"])
    statement = actual.settlement.model_dump()
    summary = item["settlement_summary"]
    gross = money(statement["gross_sales"])
    deductions = sum(money(statement[k]) for k in COSTS)
    if (gross != money(summary["gross_sales"]) or deductions != money(summary["deductions"])
            or gross-deductions != amount(summary["net_profit"]) or summary["currency"] != "USD"
            or type(summary["sold_units"]) is not int or actual.sold_units != summary["sold_units"]
            or type(summary["returned_units"]) is not int or statement["returned_units"] != summary["returned_units"]):
        raise ValueError()


def check_project(project):
    sections = project.get("sections") or {}
    cost = sections.get("cost") or {}
    issues = []
    checked = settlements = orders = 0
    linked, quote_issues = _quote(project, cost)
    if cost.get("quote_id") and not linked:
        issues.append("quote")
    if cost.get("scenario_breakdowns"):
        for key in ("optimistic", "base", "pessimistic"):
            try:
                _scenario(cost, key)
                checked += 1
            except INVALID:
                issues.append(key)
    events = project.get("execution_records") or []
    records = {r["record_id"]: r for r in events if isinstance(r, dict) and r.get("record_id")}
    confirmations = (sections.get("supply_chain") or {}).get("supplier_confirmations") or []
    quotes = {r["quote_id"]: r for r in confirmations if isinstance(r, dict) and r.get("quote_id")}
    seen = set()
    for item in events:
        try:
            if "ORDER" not in ((item.get("fulfillment") or {}).get("step"), (item.get("data") or {}).get("step")):
                continue
            _order(item, quotes, records, seen)
            orders += 1
        except INVALID:
            issues.append("order")
    for item in project.get("reviews") or []:
        try:
            if (item.get("actual") or {}).get("settlement") is None and item.get("settlement_summary") is None:
                continue
            _settlement(item)
            settlements += 1
        except INVALID:
            issues.append("settlement")
    return dict(scenarios=checked, orders=orders, settlements=settlements, issues=issues,
                quote_linked=linked, quote_issues=quote_issues, has_breakdown=checked == 3)


def _safe_check(project):
    try:
        return check_project(project)
    except INVALID:
        return dict(scenarios=0, orders=0, settlements=0, issues=["invalid_project"],
                    quote_linked=False, quote_issues=["INVALID_QUOTE_EVIDENCE"], has_breakdown=False)


def audit(db, scope):
    with db.read() as tx:
        rows = [dict(id=doc.id, revision=doc.revision, name=doc.payload.get("name",""),
                     **_safe_check(doc.payload)) for doc in tx.list("candidates")]
    return {"scope":scope, "production_approval":"blocked_test_data" if scope=="test" else "manual_review_required",
            "projects":len(rows), "issues":sum(len(r["issues"]) for r in rows),
            "without_breakdown":sum(not r["has_breakdown"] for r in rows),
            "without_quote":sum(not r["quote_linked"] for r in rows),
            **{k:sum(r[k] for r in rows) for k in ("scenarios","orders","settlements")}, "rows":rows}
