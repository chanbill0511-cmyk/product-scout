from decimal import Decimal

import pytest

from app.services.cash_plan import build_cash_plan, money


def test_sample_cash_changes_an_otherwise_affordable_moq():
    result = build_cash_plan(unit_upfront_cash=10, fixed_order_cash=10, moq=10, order_units=10, budget=100)
    assert result["minimum_capital_required"] == 110
    assert result["capital_required"] == 110
    assert result["budget_shortfall"] == 10
    assert result["affordable_units"] == 9
    assert result["suggested_order_units"] == 0
    assert result["budget_status"] == "insufficient"


def test_requested_order_does_not_silently_shrink_to_affordable_moq():
    result = build_cash_plan(unit_upfront_cash=10, fixed_order_cash=20, moq=10, order_units=20, budget=150)
    assert result["minimum_budget_shortfall"] == 0
    assert result["requested_order_units"] == 20
    assert result["capital_required"] == 220
    assert result["budget_shortfall"] == 70
    assert result["affordable_units"] == 13
    assert result["suggested_order_units"] == 0


def test_plan_never_spends_unused_budget_by_increasing_an_order():
    result = build_cash_plan(unit_upfront_cash=10, fixed_order_cash=20, moq=10, order_units=12, budget=1000)
    assert result["capital_required"] == 140
    assert result["affordable_units"] == 98
    assert result["suggested_order_units"] == 12


def test_known_zero_budget_is_not_an_unlimited_budget():
    unknown = build_cash_plan(unit_upfront_cash=10, fixed_order_cash=0, moq=10, order_units=10)
    zero = build_cash_plan(unit_upfront_cash=10, fixed_order_cash=0, moq=10, order_units=10, budget=0)
    assert unknown["budget_status"] == "unknown"
    assert unknown["budget_shortfall"] is None
    assert unknown["suggested_order_units"] is None
    assert zero["budget_status"] == "insufficient"
    assert zero["budget_shortfall"] == 100
    assert zero["suggested_order_units"] == 0


def test_moq_preview_does_not_claim_a_confirmed_order_quantity():
    result = build_cash_plan(unit_upfront_cash=10, fixed_order_cash=0, moq=10, order_units=None, budget=100)
    assert result["assessed_order_units"] == 10
    assert result["order_quantity_confirmed"] is False
    assert result["requested_order_units"] is None


def test_exact_cent_boundary_is_affordable():
    result = build_cash_plan(unit_upfront_cash="0.10", fixed_order_cash=0, moq=3, order_units=3, budget="0.30")
    assert result["affordable_units"] == 3
    assert result["budget_shortfall"] == 0
    assert result["budget_status"] == "within_budget"
    assert money("1.005") == Decimal("1.01")


def test_below_moq_is_not_approved_by_sufficient_budget():
    result = build_cash_plan(unit_upfront_cash=10, fixed_order_cash=0, moq=10, order_units=3, budget=1000)
    assert result["budget_status"] == "below_moq"
    assert result["suggested_order_units"] == 0


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "-0.01", None, "bad"])
def test_nonfinite_or_negative_cash_is_rejected(value):
    with pytest.raises(ValueError):
        build_cash_plan(unit_upfront_cash=value, fixed_order_cash=0, moq=1, order_units=1, budget=100)
