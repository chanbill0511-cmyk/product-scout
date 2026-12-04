"""Deterministic USD cash planning, separate from per-sale profitability.

Order-level cash is charged once. Per-unit startup cash is charged for the
explicit order quantity. Selling fees deducted from proceeds belong in the
profit view unless the user explicitly includes a cash reserve for them.
"""
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP
from typing import Any, Optional


CASH_CALCULATION_VERSION = "cash-plan-v2"
CENT = Decimal("0.01")


def money(value: Any, field: str = "amount") -> Decimal:
    """Validate and normalize an amount to USD cents, without float arithmetic."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a finite non-negative amount")
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field} must be a finite non-negative amount")
    try:
        return amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise ValueError(f"{field} is outside the supported monetary range")


def build_cash_plan(
    *,
    unit_upfront_cash: Any,
    fixed_order_cash: Any,
    moq: int,
    order_units: Optional[int],
    budget: Any = None,
) -> dict:
    """Assess the requested order without silently replacing its quantity.

Without an explicit order quantity, show the MOQ scenario but leave the order
unconfirmed. Unknown budget is distinct from a known zero budget. A proposed
quantity that exceeds the budget remains visible with its full shortfall.
    """
    if isinstance(moq, bool) or not isinstance(moq, int) or moq < 1:
        raise ValueError("moq must be a positive integer")
    if order_units is not None and (
        isinstance(order_units, bool) or not isinstance(order_units, int) or order_units < 1
    ):
        raise ValueError("order_units must be a positive integer or null")

    unit = money(unit_upfront_cash, "unit_upfront_cash")
    fixed = money(fixed_order_cash, "fixed_order_cash")
    available = money(budget, "budget") if budget is not None else None
    quantity = order_units if order_units is not None else moq
    minimum = money(fixed + unit * moq)
    requested = money(fixed + unit * quantity)

    affordable = None
    if available is not None and unit > 0:
        affordable = max(0, int(((available - fixed) / unit).to_integral_value(rounding=ROUND_FLOOR)))
    elif available is not None and available < fixed:
        affordable = 0
    # Zero per-unit cash does not establish a meaningful maximum quantity.
    shortfall = max(Decimal(0), requested - available) if available is not None else None
    minimum_shortfall = max(Decimal(0), minimum - available) if available is not None else None
    if available is None:
        status = "unknown"
        suggested = None
    elif quantity < moq:
        status = "below_moq"
        suggested = 0
    elif available <= 0 or shortfall > 0:
        status = "insufficient"
        suggested = 0
    else:
        status = "within_budget"
        suggested = quantity

    return {
        "calculation_version": CASH_CALCULATION_VERSION,
        "currency": "USD",
        "rounding": "USD cents; ROUND_HALF_UP",
        "budget": float(available) if available is not None else None,
        "budget_status": status,
        "moq": moq,
        "requested_order_units": order_units,
        "assessed_order_units": quantity,
        "order_quantity_confirmed": order_units is not None,
        "unit_cash_need": float(unit),
        "fixed_order_cash": float(fixed),
        "minimum_capital_required": float(minimum),
        "capital_required": float(requested),
        "affordable_units": affordable,
        "suggested_order_units": suggested,
        "budget_shortfall": float(shortfall) if shortfall is not None else None,
        "minimum_budget_shortfall": float(minimum_shortfall) if minimum_shortfall is not None else None,
    }
