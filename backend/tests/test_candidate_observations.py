from datetime import timedelta

from app.services.candidate_observations import reference_price_changes, supplier_quote_expiry
from app.services.candidate_workbench_service import build_today_workbench
from app.services.market_opportunity_service import opportunity_research_scope
from test_opportunity_decision import ASIN, NOW, _pricing


def _fixture():
    opportunity = {"opportunity_id": "research-one", "keyword": "desk fan", "status": "active", "fulfillment": "FBA"}
    scope = opportunity_research_scope(opportunity)
    reference = {"reference_id": "one", "asin": ASIN, "role": "direct", "scope": scope}
    version = {"version_id": "v1", "scope": scope, "reference_snapshots": [reference], "comparable_reference_ids": ["one"]}
    opportunity.update(concepts=[{"current_version_id": "v1", "versions": [version]}], references=[reference],
                       research_results=[_pricing(observed_at=NOW - timedelta(hours=1), expires_at=NOW - timedelta(minutes=30),
                                                  prices=(18,), scope=scope, snapshot_id="after")])
    before = {"asin": ASIN, "price_min_usd": 20, "observed_at": (NOW - timedelta(days=2)).isoformat(), "snapshot_id": "before"}
    candidate = {"project_id": "candidate-one", "revision": 1, "name": "Desk fan",
                 "opportunity_origin": {"opportunity_id": "research-one", "opportunity_scope": scope, "concept_version_id": "v1"},
                 "concept_economics": {"state": "current", "fulfillment": "FBA", "prices": [before]}}
    return candidate, opportunity


def test_current_matching_reference_price_drop_has_two_sources_and_one_today_item():
    candidate, opportunity = _fixture()
    changes = reference_price_changes(candidate, opportunity, now=NOW)
    [change] = changes
    assert (change["before"], change["after"], change["drop_pct"]) == (20, 18, 10)
    assert (change["before_snapshot_id"], change["after_snapshot_id"]) == ("before", "after")
    [task] = build_today_workbench([candidate], now=NOW, price_changes={"candidate-one": changes})["queue"]
    assert task["destination"]["anchor"] == "evidence-changes" and len(task["reasons"]) == 1

    opportunity["references"][0]["role"] = "substitute"
    assert reference_price_changes(candidate, opportunity, now=NOW) == []


def test_supplier_expiry_enriches_existing_supply_task_without_a_second_task():
    quoted_at = (NOW - timedelta(days=31)).isoformat()
    candidate, _ = _fixture()
    candidate["system_assessment"] = {
        "evidence_gate": {"checks": {"supplier_freshness": {"captured_at": quoted_at, "status": "failed"}}},
        "readiness_gaps": [{"key": "supplier_freshness", "status": "failed", "label": "报价已过期"}],
    }
    expiry = supplier_quote_expiry(candidate, now=NOW)
    assert expiry["due_at"] == (NOW - timedelta(days=1)).isoformat()
    [task] = build_today_workbench([candidate], now=NOW)["queue"]
    assert task["destination"]["anchor"] == "supplier-confirmations"
    assert "30 天有效期" in task["reasons"][0]["label"]
