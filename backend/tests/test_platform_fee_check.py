from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest
from app.services.platform_fee_check import compare_fees, matched_result
from app.integrations.sp_api import SPAPIClient
from test_selection_decision_bc import _fee_record

NOW = datetime.now(timezone.utc)
COST = {"estimated_platform_breakdown": {"referral_fee": 2.71, "fba_fee": 3.1},
        "scenarios": {"base": {"net_profit_per_unit": 0.11}}}


def sample():
    comp = _fee_record(amount=11.64,price=18.04)["components"]["product_fees"]
    quote, rows = comp["inputs"]["quotes"][0], comp["last_success"]["payload"]
    estimate = rows[0]["FeesEstimateResult"]["FeesEstimate"]
    estimate.update(TimeOfFeesEstimation=NOW.isoformat(), FeeDetailList=[
        dict(FeeType=name, FinalFee=dict(CurrencyCode="USD",Amount=value))
        for name,value in [("ReferralFee",2.71),("PerItemFee",0),("VariableClosingFee",0),("FBAFees",8.93)]])
    return quote,rows,estimate


def test_exact_fee_pair_preserves_other_costs_and_does_not_score():
    quote, rows, estimate = sample()
    cost = deepcopy(COST)
    result = compare_fees(cost, quote, rows, NOW)
    assert result["adjusted_profit_usd"] == -5.72 and result["increase_usd"] == 5.83
    assert cost == COST and not result["is_scoring_eligible"]
    assert SPAPIClient._valid_fee_indices(rows*2,[quote]) == []
    with pytest.raises(ValueError):
        compare_fees(cost,quote,rows,NOW+timedelta(days=1))
    for key in ["IsAmazonFulfilled","PriceToEstimateFees","MarketplaceId","IdValue","SellerInputIdentifier"]:
        row = deepcopy(rows[0])
        del row["FeesEstimateResult"]["FeesEstimateIdentifier"][key]
        assert matched_result(row,quote) is None


@pytest.mark.parametrize("bad", ["mismatch","currency","duplicate","negative","extra","unknown","missing","subcent"])
def test_uncertain_detail_never_changes_scenario(bad):
    quote, rows, estimate = sample()
    details = estimate["FeeDetailList"]
    if bad=="mismatch": estimate["TotalFeesEstimate"]["Amount"]=11.65
    if bad=="currency": details[0]["FinalFee"]["CurrencyCode"]="CNY"
    if bad=="duplicate": details.append(details[1])
    if bad=="negative": details[0]["FinalFee"]["Amount"]=-1
    if bad=="extra": details[1]["FinalFee"]["Amount"]=1
    if bad=="unknown": details[1]["FeeType"]="Unrecognized"
    if bad=="missing": details.clear()
    if bad=="subcent": details[0]["FinalFee"]["Amount"]=2.715
    assert "adjusted_profit_usd" not in compare_fees(COST,quote,rows,NOW)
