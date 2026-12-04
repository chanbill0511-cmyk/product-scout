from copy import deepcopy
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.schemas.review import ActualObservation, ReviewCreate
from app.services.review_metrics import METRICS, compute_review_metrics, extract_prediction

UNIT = {"label": "retail pack", "units_per_sale": 2}
SCOPE = {"marketplace": "US", "keyword": "fixture", "source_generation": 1}


def actual(**changes):
    return {
        "period_start": "2026-01-01T00:00:00+00:00", "period_end": "2026-03-02T00:00:00+00:00",
        "currency": "USD", "sales_unit": dict(UNIT), "data_mode": "observed",
        "source_reference": "Period settlement, unit sales and cost records",
        "sold_units": 100, "selling_price": 10, "purchase_cost": 3, "shipping_cost": 1,
        "platform_fees_per_unit": 2, "net_profit_per_unit": -1, "return_rate": 0, "ad_ratio": 0,
        **changes,
    }


def snapshot():
    point = lambda value: {"value": value, "source_type": "INFERRED", "fact_kind": "ASSUMPTION"}
    return {
        "created_at": "2025-12-31T23:59:00+00:00",
        "system_assessment": {
            "evaluation_context": {"candidate_scope": dict(SCOPE)},
            "evidence_gate": {"checks": {"formal_cost": {"status": "passed"}}},
        },
        "sections": {"cost": {
            "scope": dict(SCOPE), "selling_price": point(12), "purchase_cost": point(2),
            "shipping_cost": point(1), "monthly_units": point(100), "return_rate": point(.05),
            "ad_ratio": point(.10), "amazon_fees": point(2),
            "scenarios": {"base": {"net_profit_per_unit": 2, "profit_margin_pct": 16.6667}},
        }},
    }


def calculate(observation=None, prediction=None, **context):
    return compute_review_metrics(extract_prediction(snapshot()) if prediction is None else prediction,
                                  actual() if observation is None else observation,
                                  expected_sales_unit=context.pop("expected_sales_unit", UNIT),
                                  prospective=context.pop("prospective", True), **context)


def test_extract_uses_historical_snapshot_scope_and_unwraps_datapoint_rates():
    original = snapshot()
    before = deepcopy(original)
    predicted = extract_prediction(original)
    assert predicted["return_rate"] == .05
    assert predicted["ad_ratio"] == .1
    assert predicted["formal_profit_eligible"]
    assert predicted["scope"] == SCOPE
    assert original == before
    # Explicit unknown in the input snapshot must not inherit an old point.
    original["sections"]["cost"]["inputs_snapshot"] = {"return_rate": None, "ad_spend_ratio": 0}
    changed = extract_prediction(original)
    assert changed["return_rate"] is None
    assert changed["ad_ratio"] == 0


def test_wrong_snapshot_scope_or_missing_cost_never_borrows_another_prediction():
    original = snapshot()
    original["sections"]["cost"]["scope"]["source_generation"] = 2
    prediction = extract_prediction(original)
    assert prediction["prediction_status"] == "wrong_scope"
    assert all(prediction[key] is None for key in METRICS)
    assert not prediction["formal_profit_eligible"]
    assert extract_prediction({"sections": {}})["prediction_status"] == "missing"


def test_sixty_day_cumulative_sales_are_normalized_and_rates_use_percentage_points():
    result = calculate()
    assert result["observation"]["elapsed_days"] == 60
    assert result["actual_metrics"]["monthly_units"] == 50
    sales = result["variance"]["monthly_units"]
    assert sales["actual_source_type"] == "DERIVED"
    assert sales["unit"] == "sales_units_per_30d"
    assert sales["delta"] == -50  # Never 100 cumulative minus 100 per month.
    assert result["actual_metrics"]["profit_margin_pct"] == -10
    assert result["variance"]["profit_margin_pct"]["actual_source_type"] == "DERIVED"
    assert result["variance"]["return_rate"]["delta"] == -.05
    assert result["variance"]["return_rate"]["delta_pp"] == -5
    assert result["variance"]["ad_ratio"]["delta_pp"] == -10
    assert result["variance"]["profit_margin_pct"]["delta_pp"] == -26.6667
    assert result["eligibility"]["has_observed_values"]
    assert result["eligibility"]["profit_learning_eligible"]


def test_platform_fee_is_an_observation_and_is_not_subtracted_from_net_profit_again():
    result = calculate(actual(platform_fees_per_unit=100, net_profit_per_unit=-1))
    assert result["actual_metrics"]["platform_fees_per_unit"] == 100
    assert result["actual_metrics"]["net_profit_per_unit"] == -1
    assert result["actual_metrics"]["profit_margin_pct"] == -10


def test_zero_sales_is_observed_zero_but_sales_dependent_values_are_undefined():
    raw = actual(sold_units=0, selling_price=0, net_profit_per_unit=0, ad_ratio=0, return_rate=0)
    before = deepcopy(raw)
    result = calculate(raw)
    assert raw == before
    assert result["actual_metrics"]["monthly_units"] == 0
    assert result["variance"]["monthly_units"]["delta"] == -100
    assert result["eligibility"]["has_observed_values"]
    for field in ("selling_price", "net_profit_per_unit", "profit_margin_pct", "ad_ratio", "return_rate"):
        assert result["actual_metrics"][field] is None
        assert result["variance"][field]["delta"] is None
        assert "NO_SALES" in result["variance"][field]["reasons"]
    assert result["actual_metrics"]["purchase_cost"] == 3


def test_zero_cost_advertising_returns_and_profit_survive_with_positive_sales():
    result = calculate(actual(sold_units=2, purchase_cost=0, shipping_cost=0, net_profit_per_unit=0))
    for field in ("purchase_cost", "shipping_cost", "ad_ratio", "return_rate", "net_profit_per_unit", "profit_margin_pct"):
        assert result["actual_metrics"][field] == 0
        assert result["variance"][field]["comparable"]


def test_absent_actual_values_stay_unknown_and_cannot_complete_observation():
    raw = actual()
    for field in ("sold_units", "selling_price", "purchase_cost", "shipping_cost", "platform_fees_per_unit",
                  "net_profit_per_unit", "ad_ratio", "return_rate"):
        raw[field] = None
    result = calculate(raw)
    assert all(value is None for value in result["actual_metrics"].values())
    assert not result["eligibility"]["has_observed_values"]
    assert not result["eligibility"]["has_comparable_values"]
    assert not result["eligibility"]["has_learning_values"]


@pytest.mark.parametrize("mode", ["unknown", "estimated"])
def test_research_inputs_are_retained_but_do_not_produce_formal_errors(mode):
    result = calculate(actual(data_mode=mode))
    assert result["actual_metrics"]["selling_price"] == 10
    assert not result["eligibility"]["has_observed_values"]
    assert not result["eligibility"]["has_learning_values"]
    assert all(row["delta"] is None and not row["comparable"] for row in result["variance"].values())
    assert "UNOBSERVED_DATA" in result["eligibility"]["reasons"]
    assert result["eligibility"]["reason_messages"]


def test_sales_pack_normalization_and_mismatch_do_not_convert_quantities():
    normalized = calculate(actual(sales_unit={"label": " ＲＥＴＡＩＬ　ＰＡＣＫ ", "units_per_sale": 2}))
    assert normalized["eligibility"]["same_sales_unit"]
    mismatch = calculate(actual(sales_unit={"label": "retail pack", "units_per_sale": 4}))
    assert mismatch["actual_metrics"]["monthly_units"] == 50
    assert not mismatch["eligibility"]["same_sales_unit"]
    assert not mismatch["eligibility"]["has_observed_values"]
    assert "SALES_UNIT_MISMATCH" in mismatch["eligibility"]["reasons"]
    missing = calculate(expected_sales_unit=None)
    assert "MISSING_SALES_UNIT" in missing["eligibility"]["reasons"]


def test_missing_prediction_can_complete_observation_without_claiming_forecast_quality():
    result = calculate(prediction=extract_prediction({}))
    assert result["eligibility"]["has_observed_values"]
    assert not result["eligibility"]["has_comparable_values"]
    assert not result["eligibility"]["has_learning_values"]


def test_retrospective_or_early_observation_can_show_descriptive_deltas_but_never_learn():
    retrospective = calculate(prospective=False)
    early = calculate(mature=False)
    for result, reason in ((retrospective, "NON_PROSPECTIVE_BASELINE"), (early, "INCOMPLETE_HORIZON")):
        assert result["eligibility"]["has_observed_values"]
        assert result["variance"]["selling_price"]["delta"] == -2
        assert not result["eligibility"]["has_learning_values"]
        assert reason in result["eligibility"]["reasons"]


def test_profit_learning_requires_confirmed_original_cost_but_other_assumption_errors_are_separate():
    forecast = extract_prediction(snapshot())
    forecast["formal_profit_eligible"] = False
    result = calculate(prediction=forecast)
    assert result["variance"]["net_profit_per_unit"]["delta"] == -3
    assert result["variance"]["net_profit_per_unit"]["comparable"]
    assert not result["eligibility"]["profit_learning_eligible"]
    assert result["variance"]["monthly_units"]["eligible_for_learning"]
    assert "UNCONFIRMED_PROFIT_BASELINE" in result["variance"]["profit_margin_pct"]["reasons"]


def test_relative_error_uses_absolute_negative_baseline_and_zero_is_undefined():
    forecast = extract_prediction(snapshot())
    forecast.update(net_profit_per_unit=-2, ad_ratio=0)
    result = calculate(actual(net_profit_per_unit=1), prediction=forecast)
    assert result["variance"]["net_profit_per_unit"]["delta"] == 3
    assert result["variance"]["net_profit_per_unit"]["delta_pct"] == 150
    assert result["variance"]["ad_ratio"]["delta"] == 0
    assert result["variance"]["ad_ratio"]["delta_pct"] is None


def test_actual_elapsed_time_handles_spring_forward_and_ambiguous_fall_back():
    spring = calculate(actual(period_start="2026-03-08T00:00:00-08:00", period_end="2026-03-09T00:00:00-07:00", sold_units=1))
    assert spring["observation"]["elapsed_days"] == pytest.approx(23/24)
    assert spring["actual_metrics"]["monthly_units"] == 31.3043
    zone = ZoneInfo("America/Los_Angeles")
    fall = calculate(actual(period_start=datetime(2026,11,1,1,15,tzinfo=zone,fold=0),
                            period_end=datetime(2026,11,1,1,45,tzinfo=zone,fold=1), sold_units=1))
    assert fall["observation"]["elapsed_days"] == 1.5/24


@pytest.mark.parametrize("changes", [
    {"period_start":"2026-01-01"}, {"period_end":"2026-03-02T00:00:00"},
    {"period_start":1760000000}, {"period_end":"2025-12-01T00:00:00Z"},
    {"period_end":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()},
    {"sold_units":-1}, {"sold_units":1.5}, {"sold_units":True}, {"selling_price":float("nan")},
    {"net_profit_per_unit":float("inf")}, {"shipping_cost":-1}, {"ad_ratio":1.01}, {"return_rate":-0.1},
    {"currency":"CNY"}, {"source_reference":"   "}, {"profit_margin_pct":10},
])
def test_invalid_period_units_ratios_and_conflicting_manual_margin_are_rejected(changes):
    with pytest.raises(ValidationError):
        ActualObservation.model_validate(actual(**changes))


def test_infinite_or_unrepresentable_derived_metrics_never_leave_nan_or_infinity():
    result = calculate(actual(selling_price=1e-310, net_profit_per_unit=-1))
    assert result["actual_metrics"]["profit_margin_pct"] is None
    assert "DERIVED_OUT_OF_RANGE" in result["variance"]["profit_margin_pct"]["reasons"]
    assert not result["variance"]["profit_margin_pct"]["eligible_for_learning"]


def test_review_request_requires_launch_horizon_and_stable_request_identity():
    valid = {"launch_id":"launch-1", "horizon_days":30, "request_id":"review-1", "actual":actual()}
    model = ReviewCreate.model_validate(valid)
    assert model.actual.data_mode == "observed"
    for field in ("launch_id","horizon_days","request_id"):
        invalid = dict(valid)
        invalid.pop(field)
        with pytest.raises(ValidationError):
            ReviewCreate.model_validate(invalid)


def test_percentage_point_delta_is_not_rounded_before_scaling_the_ratio():
    predicted = extract_prediction(snapshot())
    predicted["return_rate"] = .10001
    result = calculate(actual(return_rate=.10004), prediction=predicted)
    assert result["variance"]["return_rate"]["delta_pp"] == .003


def test_out_of_range_error_is_not_admitted_to_learning_without_a_numeric_delta():
    observation = actual(sold_units=None, selling_price=None, purchase_cost=None, shipping_cost=None,
                         platform_fees_per_unit=None, net_profit_per_unit=1e12, ad_ratio=None, return_rate=None)
    result = calculate(observation, prediction={"net_profit_per_unit":-1e12, "formal_profit_eligible":True})
    row = result["variance"]["net_profit_per_unit"]
    assert row["delta"] is None
    assert not row["comparable"] and not row["eligible_for_learning"]
    assert "DERIVED_OUT_OF_RANGE" in row["reasons"]
    assert not result["eligibility"]["has_learning_values"]
