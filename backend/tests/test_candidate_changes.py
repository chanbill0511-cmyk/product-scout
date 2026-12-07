from copy import deepcopy
import json

from app.services.candidate_change_service import build_candidate_changes, build_evidence_digest
from app.services.candidate_project_service import project_evidence_scope


def candidate():
    p = {
        "project_id": "candidate-test", "revision": 1, "target_market": "US", "keyword": "bottle",
        "asin": "", "source_1688_url": "", "category": "general",
        "sections": {"market": {}, "supply_chain": {}, "cost": {}, "risk": {}},
        "decision_snapshots": [],
        "system_assessment": {"assessment_id": "a1", "evidence_gate": {}, "readiness_gaps": [{"key": "supply", "label": "待确认报价"}]},
    }
    p["system_assessment"]["evaluation_context"] = {"candidate_scope": project_evidence_scope(p)}
    return p


def demand(p, value, *, period="2026-10", mode="observed", reference="merchant report", identity="bundle-1"):
    source = {"observed": "OBSERVED", "estimated": "INFERRED", "unknown": "UNKNOWN"}[mode]
    bundle = {
        "bundle_id": identity, "scope": project_evidence_scope(p), "source": "MANUAL", "data_mode": mode,
        "source_type": source, "is_scoring_eligible": mode == "observed", "reference": reference,
        "captured_at": "2026-11-01T00:00:00+00:00",
        "observations": {"metric": "SEARCH_VOLUME", "value": value, "period": period},
    }
    p["sections"]["market"].setdefault("demand_bundles", []).append(bundle)
    p["system_assessment"]["evidence_gate"]["active_demand_bundle_id"] = identity
    return bundle


def freeze(p, identity="snap-1"):
    p["decision_snapshots"].append({
        "snapshot_id": identity, "system_assessment": deepcopy(p["system_assessment"]),
        "sections": deepcopy(p["sections"]), "created_at": "2026-11-01T00:00:00+00:00",
    })
    p["revision"] += 1
    p["system_assessment"]["assessment_id"] = "a" + str(p["revision"])


def test_active_zero_unknown_preserved_no_favourable_fallback_and_no_mutation():
    p = candidate()
    demand(p, 120)
    freeze(p)
    demand(p, 0, identity="bundle-2")
    original = deepcopy(p)
    digest = build_evidence_digest(p)
    change = build_candidate_changes(p)["items"][0]
    assert p == original
    assert digest["facts"][0]["value"] == 0
    assert change["status"] == "observed_change" and change["delta"] == -120
    assert change["before"]["evidence_refs"][0]["id"] == "bundle-1"
    assert change["after"]["evidence_refs"][0]["id"] == "bundle-2"
    freeze(p, "snap-2")
    demand(p, None, mode="unknown", identity="bundle-3")
    digest = build_evidence_digest(p)
    assert digest["facts"][0]["value"] is None and digest["facts"][0]["source_type"] == "UNKNOWN"
    change = build_candidate_changes(p)["items"][0]
    assert change["status"] == "not_comparable" and change["delta"] is None


def test_months_can_compare_but_ambiguous_or_different_length_periods_cannot():
    p = candidate()
    demand(p, 120)
    freeze(p)
    demand(p, 200, period="2026-11", identity="bundle-2")
    assert build_candidate_changes(p)["items"][0]["delta"] == 80
    for ambiguous in ("November 2026", "", "2026-99", "2026-11-01 / 2026-11-07"):
        p["sections"]["market"]["demand_bundles"][-1]["observations"]["period"] = ambiguous
        change = build_candidate_changes(p)["items"][0]
        assert change["status"] == "not_comparable" and change["delta"] is None


def test_different_source_method_is_not_market_movement():
    p = candidate()
    demand(p, 120)
    freeze(p)
    demand(p, 200, reference="different tool and method", identity="bundle-2")
    change = build_candidate_changes(p)["items"][0]
    assert change["status"] == "not_comparable"
    assert change["reason_codes"] == ["BASIS_CHANGED"]


def test_same_value_new_capture_is_not_change_and_prior_differing_baseline_is_retained():
    p = candidate()
    demand(p, 120)
    freeze(p)
    demand(p, 0, identity="bundle-2")
    freeze(p, "snap-2")
    demand(p, 0, identity="bundle-3")
    p["sections"]["market"]["demand_bundles"][-1]["captured_at"] = "2026-11-02T00:00:00+00:00"
    changes = build_candidate_changes(p)
    assert changes["before_snapshot_id"] == "snap-1" and changes["items"][0]["delta"] == -120
    # Repeated current values alone do not invent a baseline.
    p["decision_snapshots"] = p["decision_snapshots"][1:]
    assert build_candidate_changes(p)["items"] == []


def test_changed_scope_and_generation_do_not_reactivate_old_baselines():
    p = candidate()
    demand(p, 120)
    freeze(p)
    p["keyword"] = "another product"
    demand(p, 200, identity="new-scope")
    assert build_candidate_changes(p)["items"] == []
    p["keyword"] = "bottle"
    # Simulate a structured source whose original and current generations differ.
    old_scope = p["decision_snapshots"][0]["system_assessment"]["evaluation_context"]["candidate_scope"]
    old_scope["source_generation"] = 1
    assert build_candidate_changes(p)["items"] == []


def test_estimates_remain_research_and_hash_binds_content():
    p = candidate()
    demand(p, 120, mode="estimated")
    old = build_evidence_digest(p)["facts"][0]
    freeze(p)
    demand(p, 200, mode="estimated", identity="bundle-2")
    new = build_evidence_digest(p)["facts"][0]
    change = build_candidate_changes(p)["items"][0]
    assert old["fact_id"] != new["fact_id"] and old["basis_key"] == new["basis_key"]
    assert new["source_type"] == "INFERRED" and not new["is_scoring_eligible"]
    assert change["status"] == "research_change" and change["delta"] is None


def test_competition_mean_without_fixed_cohort_cannot_claim_trend():
    p = candidate()
    binding = {
        "binding_id": "bind-1", "import_id": "import-1", "scope": project_evidence_scope(p),
        "captured_at": "2026-11-01T00:00:00Z", "source_reference": "same report provider",
        "competition_summary": {"avg_price": 20, "price_currency": "USD", "sample_size": 5,
                                "source_type": "DERIVED", "is_scoring_eligible": True, "input_source_types": ["OBSERVED"]},
    }
    p["sections"]["market"]["market_import_bindings"] = [binding]
    p["system_assessment"]["evidence_gate"]["active_competition_binding_id"] = "bind-1"
    freeze(p)
    binding["competition_summary"]["avg_price"] = 30
    result = build_candidate_changes(p)["items"]
    assert len(result) == 1 and result[0]["status"] == "not_comparable"
    assert result[0]["reason_codes"] == ["COHORT_UNPROVEN"]
    assert {r["kind"] for r in result[0]["after"]["evidence_refs"]} == {"market_import", "market_binding"}


def test_profit_cash_remain_plans_and_old_scope_cost_is_excluded():
    p = candidate()
    p["sections"]["cost"] = {
        "scope": project_evidence_scope(p), "calculation_version": "profit-v1",
        "scenarios": {"base": {"net_profit_per_unit": 2, "profit_margin_pct": 10}},
        "first_order": {"budget": 1000, "capital_required": 1200, "budget_shortfall": 200},
        "data_policy": {"is_scoring_eligible": True, "mode": "confirmed_inputs"},
        "calculated_at": "2026-11-01T00:00:00Z",
    }
    freeze(p)
    p["sections"]["cost"]["scenarios"]["base"]["net_profit_per_unit"] = 3
    freeze(p, "snap-2")
    # The current read has a new time-sensitive assessment but no new snapshot.
    p["system_assessment"]["readiness_gaps"] = [{"key": "cost_freshness", "label": "测算需更新"}]
    changes = build_candidate_changes(p)
    assert changes["items"][0]["status"] == "plan_change" and changes["items"][0]["delta"] == 1
    facts = build_evidence_digest(p)["facts"]
    assert all(f["source_type"] == "INFERRED" and not f["is_scoring_eligible"] for f in facts)
    assert all(f["evidence_refs"][0]["kind"] == "assessment_snapshot" for f in facts)
    assert all(f["evidence_refs"][0]["id"] == "snap-2" for f in facts)
    digest = build_evidence_digest(p)
    assert digest["assessment_id"] == "a3" and digest["readiness_gaps"][0]["key"] == "cost_freshness"
    changed = deepcopy(p)
    changed["sections"]["cost"]["first_order"]["budget"] = 1500
    assert build_evidence_digest(changed)["facts"] == []
    changed = deepcopy(p)
    for snapshot in changed["decision_snapshots"]:
        snapshot["system_assessment"]["evaluation_context"]["candidate_scope"]["keyword"] = "old range"
    assert build_evidence_digest(changed)["facts"] == []
    p["keyword"] = "changed"
    assert build_evidence_digest(p)["facts"] == []


def test_fact_extraction_is_whitelist_and_risk_is_a_judgement():
    p = candidate()
    p["sections"]["market"]["injected_fact"] = {"value": 999, "source_type": "OBSERVED"}
    p["sections"]["risk"]["manual_reviews"] = [{
        "review_id": "risk-1", "scope": project_evidence_scope(p),
        "reviewed_at": "2026-11-01T00:00:00Z", "checks": {"patent": {"result": "CLEARED", "reference": "patent search"}},
    }]
    facts = build_evidence_digest(p)["facts"]
    assert len(facts) == 1 and facts[0]["field"] == "risk.patent"
    assert facts[0]["source_type"] == "INFERRED" and not facts[0]["is_scoring_eligible"]
    json.dumps(facts, allow_nan=False)


def test_official_export_has_no_invented_measurement_period():
    p = candidate()
    p["amazon_official"] = {"opportunity_explorer_snapshots": [{
        "snapshot_id": "poe-1", "marketplace": "US", "report_date": "2026-10-31",
        "candidate_scope": project_evidence_scope(p),
        "captured_at": "2026-11-01T00:00:00Z", "metrics": {"search_volume": 123},
    }]}
    p["system_assessment"]["evidence_gate"]["active_opportunity_snapshot_id"] = "poe-1"
    facts = build_evidence_digest(p)["facts"]
    assert len(facts) == 1 and facts[0]["period"] is None
    assert facts[0]["source_type"] == "DERIVED"
    assert not facts[0]["is_scoring_eligible"]
    assert facts[0]["evidence_refs"][0]["id"] == "poe-1"


def test_huge_numeric_input_is_unknown_not_non_json_infinity():
    p = candidate()
    demand(p, "1e1000")
    digest = build_evidence_digest(p)
    assert digest["facts"][0]["value"] is None
    json.dumps(digest, allow_nan=False)


def test_supplier_price_does_not_claim_like_for_like_change_when_moq_changes():
    p = candidate()
    p.update(source={"offer_id": "123456"}, variant={"name": "blue", "attributes": {}},
             sales_unit={"label": "pair", "units_per_sale": 2}, source_generation="generation-1")
    scope = project_evidence_scope(p)
    p["system_assessment"]["evaluation_context"]["candidate_scope"] = scope
    quote = {
        "quote_id": "quote-1", "scope": scope, "supplier_name": "Fixture supplier",
        "offer_id": "123456", "variant": "blue", "quote_sales_unit": p["sales_unit"],
        "quoted_price": 12, "quote_currency": "CNY", "moq": 500, "match_confirmed": True,
        "sku_id": "fixture-SKU", "quantity_min": 500, "freight_terms": "excluded", "quote_source": "supplier_written",
        "quoted_at": "2026-11-01T00:00:00Z", "quote_reference": "explicit supplier quote",
    }
    p["sections"]["supply_chain"]["supplier_confirmations"] = [quote]
    freeze(p)
    quote["quoted_price"] = 10
    quote["moq"] = quote["quantity_min"] = 1000
    quote["quote_id"] = "quote-2"
    changes = {x["field"]: x for x in build_candidate_changes(p)["items"]}
    assert changes["quote.quoted_price"]["status"] == "not_comparable"
    assert changes["quote.quoted_price"]["delta"] is None
    assert changes["quote.moq"]["status"] == "observed_change" and changes["quote.moq"]["delta"] == 500
