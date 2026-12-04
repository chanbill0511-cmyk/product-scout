"""Focused fixtures for evidence-backed selection decision projections."""

from datetime import datetime, timedelta, timezone
import json

import pytest

from app.services.amazon_official_normalizer import normalize_topics
from app.services.opportunity_concept_analysis import (
    _fee_reference,
    build_concept_benchmark,
    build_feedback_hypotheses,
)
from app.services.candidate_concept_economics import build_candidate_concept_economics
from app.services.candidate_project_service import project_evidence_scope
from app.services.candidate_decision_brief import build_decision_brief, decision_review_reasons
from app.services.candidate_insight_service import SummaryError, _validated_output


NOW = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
SCOPE = "opportunity-scope-v1"


def _reference(asin, family, *, scope=SCOPE, verified=True):
    return {
        "asin": asin,
        "role": "direct",
        "scope": scope,
        "relationship_verified": verified,
        "parent_asins": [family] if family != asin else [],
        "variation_role": "parent" if family == asin else "child",
    }


def _research(asin, topic, *, observed_at=NOW, scope=SCOPE, browse_topic=None):
    topics = {"negativeTopics": [{"topic": topic, "asinMetrics": {"numberOfMentions": 4}}]}
    component = {
        "status": "available",
        "entity_type": "asin",
        "entity_id": asin,
        "marketplace": "US",
        "last_success": {
            "observed_at": observed_at.isoformat(),
            "payload": {"topics": topics},
            "source_evidence_id": f"feedback-{asin}",
            "evidence_version": "fixture-v1",
            "payload_hash": f"hash-{asin}",
        },
    }
    bundle_components = {"item_review_topics": component}
    if browse_topic:
        browse_component = {
            "status": "available",
            "entity_type": "browse_node",
            "entity_id": "12345",
            "marketplace": "US",
            "last_success": {
                "observed_at": observed_at.isoformat(),
                "payload": {"topics": {"negativeTopics": [{"topic": browse_topic}]}},
                "source_evidence_id": "browse-feedback",
            },
        }
        bundle_components["browse_node_review_topics"] = browse_component
    bundle = {"asin": asin, "marketplace": "US", "components": bundle_components}
    bundle["review_topics"] = normalize_topics(bundle_components, "review")
    return {
        "snapshot_id": f"snapshot-{asin}",
        "operation": "reference_enrichment",
        "scope": scope,
        "components": {
            f"reference_{asin}": {
                "status": "partial",
                "last_success": {"observed_at": observed_at.isoformat(), "payload": bundle},
            }
        },
    }


def _opportunity(references, research_results=None, *, scope=SCOPE):
    return {
        "research_scope": scope,
        "status": "active",
        "references": references,
        "research_results": research_results or [],
    }


def test_repeated_negative_normalized_topic_across_distinct_verified_families_is_promoted():
    references = [_reference("B000000001", "B000000001"), _reference("B000000002", "B000000002")]
    results = [_research(asin, "Seal leakage", browse_topic="Browse-only complaint") for asin in ("B000000001", "B000000002")]

    hypotheses = build_feedback_hypotheses(_opportunity(references, results), now=NOW)

    assert len(hypotheses) == 1
    hypothesis = hypotheses[0]
    assert hypothesis["topic"] == "Seal leakage"
    assert set(hypothesis["asins"]) == {"B000000001", "B000000002"}
    assert len(hypothesis["selections"]) == 2
    assert all(selection["collection"] == "review_topics" for selection in hypothesis["selections"])
    assert all(selection["component_key"].startswith("reference_") for selection in hypothesis["selections"])
    assert all(selection["topic_id"] for selection in hypothesis["selections"])
    assert "Browse-only complaint" not in {hypothesis["topic"]}


def test_unknown_relationship_is_not_counted_as_a_verified_family():
    references = [_reference("B000000001", "B000000001"), _reference("B000000002", "B000000002", verified=False)]
    results = [_research(asin, "Seal leakage") for asin in ("B000000001", "B000000002")]

    assert build_feedback_hypotheses(_opportunity(references, results), now=NOW) == []


def test_same_verified_family_does_not_create_cross_family_repetition():
    references = [_reference("B000000001", "B000000099"), _reference("B000000002", "B000000099")]
    results = [_research(asin, "Seal leakage") for asin in ("B000000001", "B000000002")]

    assert build_feedback_hypotheses(_opportunity(references, results), now=NOW) == []


def test_archived_last_success_is_used_and_freshness_is_limited_to_seven_days():
    asin_a, asin_b = "B000000001", "B000000002"
    fresh = _research(asin_a, "Seal leakage", observed_at=NOW - timedelta(days=7))
    archived = _research(asin_b, "Seal leakage", observed_at=NOW - timedelta(days=2))
    # A failed/latest component status must not hide its retained archived success.
    archived["components"][f"reference_{asin_b}"]["status"] = "failed"
    stale = _research(asin_b, "Seal leakage", observed_at=NOW - timedelta(days=7, seconds=1))
    references = [_reference(asin_a, asin_a), _reference(asin_b, asin_b)]

    hypotheses = build_feedback_hypotheses(_opportunity(references, [fresh, archived]), now=NOW)
    assert len(hypotheses) == 1
    assert build_feedback_hypotheses(_opportunity(references, [fresh, stale]), now=NOW) == []


def test_only_current_scope_exact_normalized_item_review_topics_are_used():
    asin_a, asin_b = "B000000001", "B000000002"
    references = [_reference(asin_a, asin_a), _reference(asin_b, asin_b)]
    old_scope = _research(asin_b, "Seal leakage", scope="previous-scope")
    different_topic = _research(asin_b, "Seal durability")

    assert build_feedback_hypotheses(
        _opportunity(references, [_research(asin_a, "Seal leakage"), old_scope, different_topic]), now=NOW
    ) == []


def _fee_record(*, amount=6.25, asin="B000000001", marketplace="ATVPDKIKX0DER", price=19.99,
                shipping=0, fulfillment="FBA", status="Success", valid_indices=(0,), scope=SCOPE,
                observed_at=NOW):
    quote = {"quote_id": "quote-1", "asin": asin, "currency": "USD", "selling_price": price,
             "shipping_price": shipping, "fulfillment": fulfillment}
    response = {"FeesEstimateResult": {
        "Status": status,
        "FeesEstimateIdentifier": {
            "SellerInputIdentifier": "quote-1", "IdType": "ASIN", "IdValue": asin,
            "MarketplaceId": marketplace, "IsAmazonFulfilled": fulfillment == "FBA",
            "PriceToEstimateFees": {"ListingPrice": {"CurrencyCode": "USD", "Amount": price},
                                     "Shipping": {"CurrencyCode": "USD", "Amount": shipping}},
        },
        "FeesEstimate": {"TotalFeesEstimate": {"CurrencyCode": "USD", "Amount": amount}},
    }}
    component = {"marketplace": "US", "status": "available", "inputs": {"quotes": [quote]},
                 "last_success": {"observed_at": observed_at.isoformat(), "expires_at": (NOW + timedelta(days=1)).isoformat(),
                                  "source_evidence_id": "fee-source-1", "payload": [response],
                                  "valid_result_indices": list(valid_indices)}}
    return {"snapshot_id": "fee-snapshot-1", "scope": scope, "operation": "fees",
            "components": {"product_fees": component}}


def test_fee_reference_accepts_exact_validated_us_asin_quote_and_zero_amount():
    record = _fee_record(amount=0)

    fee = _fee_reference([record], SCOPE, "B000000001", 19.99, "FBA", NOW)

    assert fee["amount_usd"] == 0
    assert fee["asin"] == "B000000001"
    assert fee["customer_shipping_usd"] == 0
    assert fee["fulfillment"] == "FBA"
    assert fee["source_evidence_id"] == "fee-source-1"


def test_fee_reference_requires_exact_price_asin_marketplace_shipping_fulfillment_and_validated_result():
    cases = [
        (_fee_record(price=20.00), "B000000001", 19.99, "FBA"),
        (_fee_record(asin="B000000002"), "B000000001", 19.99, "FBA"),
        (_fee_record(marketplace="A1PA6795UKMFR9"), "B000000001", 19.99, "FBA"),
        (_fee_record(shipping=1), "B000000001", 19.99, "FBA"),
        (_fee_record(fulfillment="FBM"), "B000000001", 19.99, "FBA"),
        (_fee_record(valid_indices=()), "B000000001", 19.99, "FBA"),
    ]

    for record, asin, price, fulfillment in cases:
        assert _fee_reference([record], SCOPE, asin, price, fulfillment, NOW) is None


def _price_research(asin, *, scope=SCOPE, snapshot_id="price-snapshot"):
    response = {"request": {"asin": asin, "marketplaceId": "ATVPDKIKX0DER"},
                "status": {"statusCode": 200}, "body": {"asin": asin, "marketplaceId": "ATVPDKIKX0DER",
                "lowestPricedOffers": [{"lowestPricedOffersInput": {"itemCondition": "New", "offerType": "Consumer"},
                "offers": [{"condition": "New", "listingPrice": {"currencyCode": "USD", "amount": 17.5}}]}]}}
    component = {"marketplace": "US", "status": "available", "inputs": {"asins": [asin]},
                 "last_success": {"observed_at": NOW.isoformat(), "expires_at": (NOW + timedelta(days=1)).isoformat(),
                                  "source_evidence_id": "price-evidence", "payload": {"responses": [response]},
                                  "valid_result_indices": [0]}}
    return {"snapshot_id": snapshot_id, "scope": scope, "operation": "pricing",
            "components": {"competitive_summary": component}}


def test_candidate_benchmark_uses_only_version_confirmed_frozen_current_direct_references():
    ref_a = {"reference_id": "ref-a", "asin": "B000000001", "role": "direct", "scope": SCOPE}
    ref_b = {"reference_id": "ref-b", "asin": "B000000002", "role": "direct", "scope": SCOPE}
    replacement = {"reference_id": "ref-c", "asin": "B000000003", "role": "direct", "scope": SCOPE}
    old_scope = {"reference_id": "ref-d", "asin": "B000000004", "role": "direct", "scope": "old-scope"}
    version = {
        "version_id": "version-1",
        "scope": SCOPE,
        "target_price_usd": 24.0,
        "variant": {"name": "Clear"},
        "sales_unit": {"label": "pair", "units_per_sale": 2},
        "comparable_reference_ids": ["ref-a", "ref-b", "ref-c", "ref-d"],
        "reference_snapshots": [
            {"reference_id": "ref-a", "asin": "B000000001"},
            {"reference_id": "ref-b", "asin": "B999999999"},  # A replaced ASIN cannot inherit eligibility.
            {"reference_id": "ref-c", "asin": "B000000003"},
            {"reference_id": "ref-d", "asin": "B000000004"},
        ],
    }
    opportunity = {
        "research_scope": SCOPE,
        "fulfillment": "FBA",
        "references": [ref_a, ref_b, replacement, old_scope],
        "research_results": [_price_research(asin) for asin in
                              ("B000000001", "B000000002", "B000000003", "B000000004")],
    }

    benchmark = build_concept_benchmark(opportunity, version, reference=ref_a, now=NOW)

    assert [row["asin"] for row in benchmark["prices"]] == ["B000000001", "B000000003"]
    project = {
        "target_market": "US", "keyword": "seal storage", "category": "Kitchen",
        "target_price": 24.0, "variant": version["variant"],
        "sales_unit": version["sales_unit"],
        "opportunity_origin": {
            "opportunity_id": "opportunity-1", "candidate_scope": None,
            "concept_version_id": version["version_id"], "concept_snapshot": version,
            "primary_reference_snapshot": ref_a, "converted_at": NOW.isoformat(),
            "concept_benchmark": benchmark,
        },
    }
    project["opportunity_origin"]["candidate_scope"] = project_evidence_scope(project)
    projected = build_candidate_concept_economics(project, now=NOW)
    assert projected["state"] == "current"
    assert [row["asin"] for row in projected["prices"]] == ["B000000001", "B000000003"]
    assert project["opportunity_origin"]["primary_reference_snapshot"] == ref_a

    # A reference omitted from the confirmed comparable set cannot become the fee reference.
    selected_reference = {"reference_id": "ref-b", "asin": "B000000002"}
    assert build_concept_benchmark(opportunity, version, reference=selected_reference, now=NOW)["fee_reference"] is None


def _fact(fact_id, field, value, *, eligible=False, source_type="OBSERVED"):
    return {"fact_id": fact_id, "field": field, "value": value,
            "is_scoring_eligible": eligible, "source_type": source_type}


def test_deterministic_brief_cites_only_facts_and_keeps_estimates_and_zero_demand_out_of_support():
    digest = {
        "facts": [
            _fact("offer-price", "reference.price_usd", 19.99, eligible=True),
            _fact("zero-volume", "demand.SEARCH_VOLUME", 0, eligible=True),
            _fact("negative-margin", "cost.pessimistic.profit_margin_pct", -3.0),
            _fact("cash-gap", "cash.budget_shortfall", 125.0),
        ],
        "readiness_gaps": [{"key": "amazon_demand", "status": "missing", "label": "需求证据缺失"}],
    }

    brief = build_decision_brief(digest)

    assert brief["support"] == []
    assert [item["cited_fact_ids"] for item in brief["concerns"]] == [["negative-margin"], ["cash-gap"]]
    assert any("需求" in question for question in brief["questions"])
    assert all(set(item["cited_fact_ids"]).issubset({fact["fact_id"] for fact in digest["facts"]})
               for group in (brief["support"], brief["concerns"], brief["inquiry_draft"]) for item in group)


def test_decision_review_reasons_only_report_threshold_crossings_or_increased_gaps():
    previous = {
        "scope": "same-scope",
        "facts": [_fact("margin", "cost.pessimistic.profit_margin_pct", -4),
                  _fact("cash", "cash.budget_shortfall", 100),
                  _fact("over", "plan.comparable_quote_over_limit", True),
                  _fact("fee", "research.fee_reference_historical", 1)],
        "readiness_gaps": [{"key": "amazon_demand", "status": "missing", "label": "Demand evidence"}],
    }
    still_same = {
        **previous,
        "facts": [_fact("margin", "cost.pessimistic.profit_margin_pct", -1),
                  _fact("cash", "cash.budget_shortfall", 10),
                  _fact("over", "plan.comparable_quote_over_limit", True),
                  _fact("fee", "research.fee_reference_historical", 1)],
        "readiness_gaps": list(previous["readiness_gaps"]),
    }
    assert decision_review_reasons(previous, still_same) == []

    crossed = {
        **still_same,
        "facts": [_fact("margin", "cost.pessimistic.profit_margin_pct", 1),
                  _fact("cash", "cash.budget_shortfall", 0),
                  _fact("over", "plan.comparable_quote_over_limit", False)],
        "readiness_gaps": [*previous["readiness_gaps"],
                           {"key": "supplier_match", "status": "blocked", "label": "Supplier match"}],
    }
    reasons = decision_review_reasons(previous, crossed)
    assert {reason["key"] for reason in reasons} == {"pessimistic_margin", "budget_shortfall", "over_limit", "supplier_match"}
    stale_fee = {**still_same, "facts": [*still_same["facts"][:-1],
        _fact("fee", "research.fee_reference_historical", 0)]}
    assert [reason["key"] for reason in decision_review_reasons(still_same, stale_fee)] == ["reference_fee_stale"]


@pytest.mark.parametrize("field", ["hypotheses", "support", "concerns", "inquiry_draft"])
def test_model_output_rejects_unsent_fact_citations_in_every_claim_list(field):
    output = {"hypotheses": [], "questions": [], "support": [], "concerns": [], "inquiry_draft": []}
    output[field] = [{"text": "Unsupported by submitted evidence", "cited_fact_ids": ["not-sent"]}]

    with pytest.raises(SummaryError, match="事实引用"):
        _validated_output(json.dumps({"choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(output)}}]}).encode(), {"sent-fact"})
