from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.v1 import profit_calc
from app.api.v1.profit_calc import ProfitCalcRequest, calculate_profit
from app.schemas.profit import REVIEW_FIELDS
from app.core.selection_db import SelectionDatabaseError
from app.services.fee_version_service import FeeVersionStore


@pytest.fixture(autouse=True)
def isolated_fees(tmp_path, monkeypatch):
    monkeypatch.setattr(profit_calc, "fee_version_store", FeeVersionStore(tmp_path / "fees.json"))


def confirmed_payload(**changes):
    payload = ProfitCalcRequest(product_cost=5, selling_price=30).model_dump()
    payload.update(order_units=100, moq=100, budget=2000, sample_cost_total=10)
    payload["reviewed_assumptions"] = list(REVIEW_FIELDS)
    payload["confirmed_fees"] = {
        "fba_per_unit": 3, "storage_per_unit": 0.2, "referral_rate": 0.15, "referral_minimum_per_unit": 0,
        "other_per_unit": 0, "source": "手工核对的测试费用", "source_reference": "fixture:fee-preview-us",
        "verified_at": datetime.now(timezone.utc).date().isoformat(),
        "marketplace": "US", "currency": "USD", "category": "general", "size_tier": "standard_large",
    }
    payload.update(changes)
    return payload


async def test_profit_calculator_returns_versioned_three_scenarios():
    response = await calculate_profit(ProfitCalcRequest(
        product_cost=5,
        selling_price=29.99,
        shipping_cost=3,
        ad_spend_ratio=0.12,
        return_rate=0.04,
        packaging_cost=0.5,
        duty_tax_ratio=0.05,
        budget=1200,
        moq=100,
    ))
    data = response.data
    assert data["fee_version"]["fee_version"] == "US-FBA-2024-reference-v1"
    assert set(data["scenarios"]) == {"optimistic", "base", "pessimistic"}
    assert data["scenarios"]["optimistic"]["profit_margin_pct"] > data["scenarios"]["pessimistic"]["profit_margin_pct"]
    assert data["first_order"]["suggested_order_units"] == 0
    assert data["first_order"]["budget_shortfall"] > 0
    assert data["data_policy"]["source_type"] == "DERIVED"
    assert data["data_policy"]["is_scoring_eligible"] is False
    assert "fees.reference_only" in data["data_policy"]["missing_inputs"]


async def test_fee_version_upgrade_is_reproducible(tmp_path, monkeypatch):
    store = FeeVersionStore(tmp_path / "fee_versions.json")
    custom = store.create({
        "fee_version": "US-FBA-test-v2",
        "effective_date": "2026-08-01",
        "marketplace": "US",
        "source": "test fixture",
        "last_verified_at": "2026-07-29",
        "active": True,
        "referral_rates": {"general": 0.20},
    })
    store.activate(custom["fee_version"])
    monkeypatch.setattr(profit_calc, "fee_version_store", store)

    request = ProfitCalcRequest(product_cost=5, selling_price=30, fee_version="US-FBA-test-v2")
    first = await calculate_profit(request)
    second = await calculate_profit(request)

    assert first.data["fee_version"]["fee_version"] == "US-FBA-test-v2"
    assert first.data["fees"]["referral_fee"] == 6
    assert first.data["profit"] == second.data["profit"]
    assert first.data["data_policy"]["is_scoring_eligible"] is False


async def test_confirmed_inputs_preserve_references_and_assumptions():
    payload = confirmed_payload(quote_id="quote-1", evidence_ids=["market-1"])
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert data["data_policy"]["mode"] == "confirmed_inputs"
    assert data["data_policy"]["is_scoring_eligible"] is True
    assert all(point["source_type"] == "INFERRED" for point in data["data_policy"]["assumptions"])
    assert data["fee_version"]["verification"] == "user_confirmed_inputs"
    assert data["fee_version"]["source_reference"] == "fixture:fee-preview-us"
    assert data["inputs_snapshot"]["quote_id"] == "quote-1"
    assert data["inputs_snapshot"]["evidence_ids"] == ["market-1"]
    assert data["calculation_version"] == "profit-v2"


@pytest.mark.parametrize("days", [-1, 31])
async def test_future_or_stale_fee_reference_cannot_qualify(days):
    payload = confirmed_payload()
    payload["confirmed_fees"]["verified_at"] = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert data["data_policy"]["mode"] == "scenario"
    assert "fees.verification_expired_or_future" in data["data_policy"]["missing_inputs"]


async def test_reviewing_an_omitted_default_does_not_confirm_it():
    payload = confirmed_payload()
    payload.pop("shipping_cost")
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert "review.shipping_cost" in data["data_policy"]["missing_inputs"]
    assert not data["data_policy"]["is_scoring_eligible"]


async def test_unknown_sample_cost_is_not_a_known_zero():
    unknown = (await calculate_profit(ProfitCalcRequest(**confirmed_payload(sample_cost_total=None)))).data
    zero = (await calculate_profit(ProfitCalcRequest(**confirmed_payload(sample_cost_total=0)))).data
    assert unknown["first_order"]["sample_cost_is_assumed"]
    assert not unknown["data_policy"]["is_scoring_eligible"]
    assert zero["first_order"]["sample_cost_total"] == 0
    assert zero["data_policy"]["is_scoring_eligible"]


async def test_unknown_fee_minimum_remains_unknown_through_saved_version():
    from app.schemas.profit import FeeVersionCreate

    payload = confirmed_payload()
    fees = payload.pop("confirmed_fees")
    fees.pop("referral_minimum_per_unit")
    created = await profit_calc.create_fee_version(FeeVersionCreate(
        fee_version="us-minimum-unknown", effective_date=fees["verified_at"], source="fixture",
        confirmed_fees=fees,
    ))
    assert "referral_minimum_per_unit" not in created.data["confirmed_fees"]
    payload["fee_version"] = "us-minimum-unknown"
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert "fees.referral_minimum_per_unit" in data["data_policy"]["missing_inputs"]
    assert not data["data_policy"]["is_scoring_eligible"]
    assert data["fee_version"]["confirmed_fees"]["referral_minimum_per_unit"] is None


async def test_reference_mode_does_not_silently_adopt_active_confirmed_fees():
    payload = confirmed_payload()
    fees = payload.pop("confirmed_fees")
    profit_calc.fee_version_store.create({
        "fee_version": "active-confirmed", "effective_date": fees["verified_at"],
        "confirmed_fees": fees, "active": True,
    })
    profit_calc.fee_version_store.activate("active-confirmed")
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert data["fee_version"]["fee_version"] == "US-FBA-2024-reference-v1"
    assert not data["data_policy"]["is_scoring_eligible"]


async def test_future_fee_version_is_not_formal_even_with_recent_verification():
    payload = confirmed_payload()
    fees = payload.pop("confirmed_fees")
    profit_calc.fee_version_store.create({
        "fee_version": "future-confirmed", "effective_date": (datetime.now(timezone.utc) + timedelta(days=30)).date().isoformat(),
        "confirmed_fees": fees,
    })
    payload["fee_version"] = "future-confirmed"
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert "fees.not_yet_effective" in data["data_policy"]["missing_inputs"]
    assert not data["data_policy"]["is_scoring_eligible"]


async def test_sample_and_order_fees_are_charged_once_and_reserve_is_not_expense():
    payload = confirmed_payload(order_units=20, moq=10, sample_units=99, sample_cost_total=30,
                                inspection_cost_total=40, customs_clearance_cost_total=50, startup_cost_total=10)
    plain = (await calculate_profit(ProfitCalcRequest(**payload))).data
    reserve = (await calculate_profit(ProfitCalcRequest(**{**payload, "cash_reserve_total": 100}))).data
    assert plain["fees"]["fixed_order_expense_per_unit"] == 6.5
    assert plain["first_order"]["fixed_order_cash"] == 130
    assert reserve["first_order"]["fixed_order_cash"] == 230
    assert reserve["first_order"]["capital_required"] - plain["first_order"]["capital_required"] == 100
    assert plain["profit"] == reserve["profit"]


async def test_cash_includes_startup_advertising_and_all_known_upfront_items():
    payload = confirmed_payload(product_cost=10, selling_price=30, shipping_cost=2, domestic_shipping_cost=1,
                                packaging_cost=0.5, labeling_qc_cost=0.5, inbound_cost=1, duty_tax_ratio=0.1,
                                ad_spend_ratio=0.1, sample_cost_total=20, inspection_cost_total=5,
                                customs_clearance_cost_total=5, startup_cost_total=10, cash_reserve_total=10,
                                order_units=10, moq=10, budget=200)
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    # 10 + 2 + 1 + .5 + .5 + 1 + 1.2 duty + 3 advertising = 19.2 per unit.
    assert data["first_order"]["unit_cash_need"] == 19.2
    assert data["first_order"]["capital_required"] == 242
    assert data["first_order"]["budget_shortfall"] == 42
    assert data["first_order"]["suggested_order_units"] == 0


async def test_sales_fees_do_not_silently_double_count_as_upfront_cash():
    payload = confirmed_payload()
    low = (await calculate_profit(ProfitCalcRequest(**payload))).data
    payload["confirmed_fees"]["fba_per_unit"] = 100
    high = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert low["first_order"]["capital_required"] == high["first_order"]["capital_required"]
    assert high["profit"]["net_profit_per_unit"] < low["profit"]["net_profit_per_unit"]


async def test_fee_scope_mismatch_is_rejected_instead_of_replaced():
    payload = confirmed_payload()
    payload["confirmed_fees"]["size_tier"] = "oversize"
    with pytest.raises(HTTPException) as exc:
        await calculate_profit(ProfitCalcRequest(**payload))
    assert exc.value.status_code == 422


async def test_unknown_category_cannot_match_through_general_fallback():
    payload = confirmed_payload(category="unknown-category-a")
    payload["confirmed_fees"]["category"] = "unknown-category-b"
    with pytest.raises(HTTPException) as exc:
        await calculate_profit(ProfitCalcRequest(**payload))
    assert exc.value.status_code == 422


async def test_known_category_aliases_match_an_explicit_fee_scope():
    payload = confirmed_payload(category="kitchen")
    payload["confirmed_fees"]["category"] = "厨房"
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert data["data_policy"]["is_scoring_eligible"] is True


async def test_categories_sharing_a_legacy_rate_bucket_are_not_the_same_scope():
    payload = confirmed_payload(category="dog_supplies")
    payload["confirmed_fees"]["category"] = "pet_food"
    with pytest.raises(HTTPException) as exc:
        await calculate_profit(ProfitCalcRequest(**payload))
    assert exc.value.status_code == 422


async def test_version_market_mismatch_and_unsupported_market_are_rejected(tmp_path):
    path = tmp_path / "mixed.sqlite3"
    store = FeeVersionStore(path)
    with store.db.write() as tx:
        tx.insert("fee_versions", "UK-fees", {"fee_version": "UK-fees", "marketplace": "UK", "currency": "GBP"}, created_at="2026-11-08")
    with pytest.raises(ValueError, match="不匹配"):
        store.resolve("UK-fees", marketplace="US")
    with pytest.raises(ValueError, match="仅支持"):
        store.resolve(marketplace="UK", currency="GBP")
    with pytest.raises(ValidationError):
        ProfitCalcRequest(product_cost=5, selling_price=30, marketplace="UK")


async def test_zero_sales_price_or_purchase_cost_does_not_invent_ratios():
    data = (await calculate_profit(ProfitCalcRequest(**confirmed_payload(product_cost=0, selling_price=0, monthly_units=0)))).data
    assert data["profit"]["roi"] is None
    assert data["profit"]["profit_margin_pct"] is None
    assert data["benchmark"]["break_even_acos"] is None
    assert data["first_order"]["payback_months"] is None
    assert data["profit"]["monthly_profit"] == 0
    assert data["benchmark"]["avg_margin"] is None


async def test_proportional_fees_have_no_arbitrary_commission_cap():
    data = (await calculate_profit(ProfitCalcRequest(**confirmed_payload(selling_price=3000)))).data
    assert data["fees"]["referral_fee"] == 450


async def test_unreachable_margin_is_not_presented_as_a_zero_cost_solution():
    payload = confirmed_payload(selling_price=1)
    payload["confirmed_fees"]["fba_per_unit"] = 100
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert data["stress_test"]["max_purchase_cost_at_10pct_margin"] is None
    assert data["stress_test"]["max_shipping_cost_at_10pct_margin"] is None
    assert data["first_order"]["break_even_units"] is None
    assert data["first_order"]["payback_months"] is None


async def test_break_even_accounts_for_price_dependent_fees():
    payload = confirmed_payload(product_cost=10, shipping_cost=0, return_rate=0, ad_spend_ratio=0.1, sample_cost_total=0)
    payload["confirmed_fees"].update(fba_per_unit=0, storage_per_unit=0, referral_rate=0.2)
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    assert data["benchmark"]["break_even_price"] == 14.29


async def test_scenario_multipliers_round_half_cents_without_float_error():
    payload = confirmed_payload(product_cost=10, selling_price=30, shipping_cost=1.5, sample_cost_total=0,
                                ad_spend_ratio=0, return_rate=0)
    payload["confirmed_fees"].update(fba_per_unit=0, storage_per_unit=0, referral_rate=0)
    data = (await calculate_profit(ProfitCalcRequest(**payload))).data
    shipping_stress = next(item for item in data["sensitivity"]["scenarios"] if item["scenario"] == "头程上涨15%")
    assert shipping_stress["profit_change"] == -0.23
    assert data["scenarios"]["pessimistic"]["total_fees"] == 1.73


def test_ambiguous_standard_size_is_not_silently_confirmed():
    with pytest.raises(ValidationError):
        ProfitCalcRequest(product_cost=5, selling_price=30, size_tier="standard")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, 1e100])
def test_invalid_money_is_rejected_before_calculation(value):
    with pytest.raises(ValidationError):
        ProfitCalcRequest(product_cost=value, selling_price=30)


def test_old_and_new_order_cost_names_are_ambiguous():
    with pytest.raises(ValidationError):
        ProfitCalcRequest(product_cost=5, selling_price=30, inspection_cost=10, inspection_cost_total=10)


def test_corrupt_fee_file_is_not_silently_replaced(tmp_path):
    path = tmp_path / "fees.json"
    path.write_text("{bad")
    with pytest.raises(SelectionDatabaseError):
        FeeVersionStore(path).resolve()
    assert path.read_text() == "{bad"
