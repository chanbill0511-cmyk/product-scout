from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.admission_audit import COSTS, FEE_FIELDS, audit, check_project
from app.services.candidate_project_service import project_evidence_scope

pytestmark = pytest.mark.owner_auth_boundary


def example():
    unit = dict(label="box", units_per_sale=1)
    p = dict(source={"offer_id": "123"}, variant=dict(name="red", attributes={}), sales_unit=unit)
    scope = project_evidence_scope(p)
    q = dict(scope=scope, quote_id="q", quote_currency="USD", supplier_name="Supplier", quoted_price=2,
             moq=1, quoted_at=datetime.now(timezone.utc).isoformat(), match_confirmed=True,
             sku_id="SKU-1", quantity_min=1, freight_terms="excluded", quote_source="supplier_written",
             quote_reference="Q123", offer_id="123", variant="red", quote_sales_unit=unit)
    inputs = dict(product_cost=2, selling_price=7, shipping_cost=1, moq=1)
    cost = dict(quote_id="q", scope=scope, inputs_snapshot=inputs, scenarios={}, scenario_breakdowns={})
    for key in ("optimistic", "base", "pessimistic"):
        fees = dict.fromkeys(FEE_FIELDS, 0)
        fees.update(shipping=1, shipping_cost=1, non_ad_fees=1, total_fees=1)
        cost["scenario_breakdowns"][key] = dict(fees=fees, product_cost=2, selling_price=7)
        cost["scenarios"][key] = dict(selling_price=7, total_fees=1, net_profit_per_unit=4)
    p["sections"] = dict(cost=cost, supply_chain=dict(supplier_confirmations=[q]))
    data = dict(step="ORDER", reference="ord", approval_reference="approval", parent_id="s", quantity=3)
    p["execution_records"] = [
        dict(record_id="s", type="SAMPLE", scope=scope, fulfillment=dict(step="SAMPLE", result="passed")),
        dict(type="ORDER", scope=scope, data=data, fulfillment=dict(**data, quote_id="q", unit_price=2,
             currency="USD", goods_total=6, supplier="Supplier"))]
    statement = dict.fromkeys(COSTS, 0)
    statement.update(returned_units=1, gross_sales=9.51, goods_cost=2.01)
    actual = dict(period_start="2020-01-01T00:00:00Z", period_end="2020-02-01T00:00:00Z",
                  currency="USD", sales_unit=unit, sold_units=2, settlement=statement)
    p["reviews"] = [dict(actual=actual, settlement_summary=dict(currency="USD", sold_units=2, returned_units=1,
                          gross_sales=9.51, deductions=2.01, net_profit=7.5))]
    return p


def test_valid_and_historical_scope():
    p = example()
    row = check_project(p)
    assert row["quote_linked"] and row["quote_issues"] == [] and row["issues"] == []
    assert row["scenarios"] == 3 and row["orders"] == row["settlements"] == 1
    p["variant"]["name"] = "blue"
    row = check_project(p)
    assert not row["quote_linked"] and row["orders"] == 1 and row["issues"] == ["quote"]


def test_scenario_and_quote():
    p = example()
    cost = p["sections"]["cost"]
    cost["quote_id"] = "missing"
    cost["scenario_breakdowns"]["base"]["fees"]["shipping_cost"] = 2
    del cost["scenario_breakdowns"]["optimistic"]["fees"]["ad_spend"]
    cost["scenarios"]["pessimistic"]["net_profit_per_unit"] = float("nan")
    row = check_project(p)
    assert not row["has_breakdown"] and not row["quote_linked"]
    assert row["issues"] == ["quote", "optimistic", "base", "pessimistic"]


@pytest.mark.parametrize("change", [dict(quantity=True), dict(goods_total=6.01), dict(currency="CNY"),
                                    dict(quote_id="other"), dict(unit_price=3, goods_total=9)])
def test_invalid_order(change):
    p = example()
    p["execution_records"][1]["fulfillment"].update(change)
    assert check_project(p)["issues"] == ["order"]


@pytest.mark.parametrize("change", [dict(returned_units=3), dict(goods_cost=-1), dict(gross_sales=9.511)])
def test_invalid_settlement(change):
    p = example()
    p["reviews"][0]["actual"]["settlement"].update(change)
    assert check_project(p)["issues"] == ["settlement"]


def test_missing_statement_and_damaged_project_cannot_pass():
    p = example()
    p["reviews"][0]["actual"].pop("settlement")
    docs = [SimpleNamespace(id=str(i), revision=1, payload=v) for i, v in enumerate([p, {"sections": [1]}])]
    db = SimpleNamespace(read=lambda: nullcontext(SimpleNamespace(list=lambda namespace: docs)))
    result = audit(db, "test")
    assert result["issues"] == 2 and result["settlements"] == 0
    assert result["production_approval"] == "blocked_test_data"
