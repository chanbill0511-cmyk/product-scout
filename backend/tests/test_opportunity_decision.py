from datetime import datetime, timedelta, timezone

import pytest

from app.services.opportunity_decision import build_opportunity_decision


NOW = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
SCOPE = "opportunity-scope-v1"
ASIN = "B000000001"


def _opportunity(*, references=None, research_results=None, demand_evidence=None):
    return {
        "research_scope": SCOPE,
        "status": "active",
        "user_scenario": "Reusable food storage for meal prep",
        "references": references or [],
        "research_results": research_results or [],
        "demand_evidence": demand_evidence or [],
        "readiness": {"gaps": []},
    }


def _reference(asin=ASIN, *, role="direct", scope=SCOPE, **fields):
    return {"asin": asin, "role": role, "scope": scope, **fields}


def _demand(value, *, captured_at=NOW, scope=SCOPE, evidence_id="demand-1"):
    return {
        "evidence_id": evidence_id,
        "scope": scope,
        "is_demand_evidence": True,
        "metric": "SEARCH_VOLUME",
        "value": value,
        "period": "2026-10",
        "captured_at": captured_at.isoformat(),
        "source_reference": "Fixture monthly report",
    }


def _pricing(*, observed_at=NOW, expires_at=None, asin=ASIN, market_id="ATVPDKIKX0DER",
             status_code=200, indices=None, prices=(19.99,), attempt_at=None, attempt_success=True,
             scope=SCOPE, snapshot_id="pricing-1"):
    body = {
        "asin": asin,
        "marketplaceId": market_id,
        "lowestPricedOffers": [{
            "lowestPricedOffersInput": {"itemCondition": "New", "offerType": "Consumer"},
            "offers": [{"condition": "New", "listingPrice": {"currencyCode": "USD", "amount": price}}
                       for price in prices],
        }],
    }
    response = {"request": {"asin": asin, "marketplaceId": market_id},
                "status": {"statusCode": status_code}, "body": body}
    success = {"observed_at": observed_at.isoformat(), "expires_at": expires_at.isoformat() if expires_at else None,
               "source_evidence_id": "fixture-source", "payload": {"responses": [response]},
               "valid_result_indices": indices if indices is not None else [0]}
    component = {"marketplace": "US", "inputs": {"asins": [asin]},
                 "last_success": success if attempt_success else None,
                 "status": "available" if attempt_success else "unavailable"}
    if attempt_at:
        component["last_attempt"] = {"at": attempt_at.isoformat()}
    return {"snapshot_id": snapshot_id, "scope": scope, "operation": "pricing",
            "components": {"competitive_summary": component}}


def test_only_current_direct_references_receive_current_scope_prices():
    substitutes = [
        _reference(ASIN, role="substitute"),
        _reference("B000000002", role="direct", scope="older-scope"),
    ]
    result = build_opportunity_decision(_opportunity(
        references=substitutes,
        research_results=[_pricing(expires_at=NOW + timedelta(days=1))],
        demand_evidence=[_demand(100)],
    ), now=NOW)

    assert result["competitors"] == []
    assert result["fresh_price_count"] == 0
    assert result["next_step"] == "REFERENCES_MISSING"


def test_price_requires_valid_result_index_us_market_new_consumer_usd_and_success():
    record = _pricing(expires_at=NOW + timedelta(days=1), indices=[2])
    record["components"]["competitive_summary"]["last_success"]["payload"]["responses"] = [
        {"request": {"asin": ASIN, "marketplaceId": "ATVPDKIKX0DER"},
         "status": {"statusCode": 200}, "body": {"asin": ASIN, "marketplaceId": "ATVPDKIKX0DER",
             "lowestPricedOffers": [{"lowestPricedOffersInput": {"itemCondition": "New", "offerType": "Consumer"},
                 "offers": [{"condition": "New", "listingPrice": {"currencyCode": "USD", "amount": 5}}]}]}},
        {"request": {"asin": ASIN, "marketplaceId": "ATVPDKIKX0DER"},
         "status": {"statusCode": 200}, "body": {"asin": ASIN, "marketplaceId": "ATVPDKIKX0DER",
             "lowestPricedOffers": [{"lowestPricedOffersInput": {"itemCondition": "Used", "offerType": "Consumer"},
                 "offers": [{"condition": "Used", "listingPrice": {"currencyCode": "USD", "amount": 1}}]}]}},
        {"request": {"asin": ASIN, "marketplaceId": "ATVPDKIKX0DER"},
         "status": {"statusCode": 200}, "body": {"asin": ASIN, "marketplaceId": "ATVPDKIKX0DER",
             "lowestPricedOffers": [{"lowestPricedOffersInput": {"itemCondition": "New", "offerType": "Consumer"},
                 "offers": [
                     {"condition": "New", "listingPrice": {"currencyCode": "EUR", "amount": 2}},
                     {"condition": "New", "listingPrice": {"currencyCode": "USD", "amount": 17.5}},
                     {"condition": "Used", "listingPrice": {"currencyCode": "USD", "amount": 3}},
                 ]}]}}
    ]
    record["components"]["competitive_summary"]["last_success"]["valid_result_indices"] = [2, 99]
    result = build_opportunity_decision(_opportunity(
        references=[_reference()], research_results=[record], demand_evidence=[_demand(100)]
    ), now=NOW)

    price = result["competitors"][0]["price"]
    assert price["state"] == "observed"
    assert price["price_min_usd"] == 17.5
    assert price["price_max_usd"] == 17.5
    assert price["offer_count"] == 1


def test_failed_refresh_keeps_last_success_as_historical():
    old_success = _pricing(observed_at=NOW - timedelta(days=3), expires_at=NOW - timedelta(days=1))
    failed_refresh = _pricing(observed_at=NOW - timedelta(days=3), attempt_at=NOW, attempt_success=False,
                              snapshot_id="failed-refresh")
    result = build_opportunity_decision(_opportunity(
        references=[_reference()], research_results=[old_success, failed_refresh], demand_evidence=[_demand(100)]
    ), now=NOW)

    price = result["competitors"][0]["price"]
    assert price["state"] == "historical"
    assert price["price_min_usd"] == 19.99
    assert price["refresh_failed"] is True
    assert price["observed_at"] == (NOW - timedelta(days=3)).isoformat()


def test_latest_zero_demand_is_not_replaced_by_older_positive():
    result = build_opportunity_decision(_opportunity(demand_evidence=[
        _demand(120, captured_at=NOW - timedelta(days=2), evidence_id="older-positive"),
        _demand(0, captured_at=NOW - timedelta(days=1), evidence_id="newer-zero"),
    ]), now=NOW)

    assert result["demand"]["evidence_id"] == "newer-zero"
    assert result["demand"]["state"] == "zero"
    assert result["status"] == "watch"
    assert result["next_step"] == "DEMAND_NOT_SUPPORTED"


@pytest.mark.parametrize("captured_at,expected_state,expected_step", [
    (NOW - timedelta(days=5), "positive", "REFERENCES_MISSING"),
    (NOW - timedelta(days=31), "historical", "DEMAND_UNVERIFIED"),
    (NOW + timedelta(minutes=1), "historical", "DEMAND_UNVERIFIED"),
])
def test_demand_current_and_stale_dates_are_classified(captured_at, expected_state, expected_step):
    result = build_opportunity_decision(_opportunity(demand_evidence=[_demand(50, captured_at=captured_at)]), now=NOW)

    assert result["demand"]["state"] == expected_state
    assert result["next_step"] == expected_step


def test_observation_history_keeps_missing_points_and_deduplicates_cached_observations():
    old = _pricing(observed_at=NOW - timedelta(days=2), prices=(20,), snapshot_id="original")
    cache = {**old, "snapshot_id": "cache-read"}
    failed = _pricing(attempt_at=NOW - timedelta(days=1), attempt_success=False, snapshot_id="no-response")
    latest = _pricing(prices=(18,), expires_at=NOW + timedelta(minutes=15), snapshot_id="new")
    foreign = _pricing(scope="unrelated", prices=(1,), snapshot_id="different-scope")
    [row] = build_opportunity_decision(_opportunity(references=[_reference()],
        research_results=[old, cache, failed, latest, foreign]), now=NOW)["competitors"]
    assert [point.get("price_min_usd") for point in row["price_history"]] == [18, None, 20]
    assert row["price_history"][1]["state"] == "unavailable"
    assert row["price"]["snapshot_id"] == "new"
