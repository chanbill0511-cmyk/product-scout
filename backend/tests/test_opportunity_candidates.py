from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from threading import Barrier
import httpx
import pytest

from app.core.selection_db import DocumentTransaction, RevisionConflict
from app.services.market_opportunity_service import MarketOpportunityStore, OpportunityError, OPPORTUNITIES, opportunity_research_scope
from app.services.opportunity_candidate_service import OpportunityCandidateStore, REQUESTS, REUSE_REQUESTS
from app.services.candidate_project_service import (
    CandidateProjectStore, CANDIDATE_NAMESPACE, CANDIDATE_SOURCE_INDEX, CandidateSourceConflict,
    quote_qualification_issues, find_project_quote,
)


@pytest.fixture
def work(tmp_path):
    path = tmp_path / "selection.sqlite3"
    opportunities, converter = MarketOpportunityStore(path), OpportunityCandidateStore(path)
    op = opportunities.create({"keyword": "storage bags", "user_scenario": "Reusable kitchen storage"}, request_id="create")["opportunity"]
    op = opportunities.add_reference(op["opportunity_id"], {"asin": "B000000001"}, expected_revision=op["revision"], request_id="ref")["opportunity"]
    op = opportunities.add_concept(op["opportunity_id"], {"name": "Kitchen set", "differentiation": "A washable seal",
        "reference_ids": [op["references"][0]["reference_id"]], "variant": {"name": "Clear", "attributes": {"size": "500ml"}},
        "sales_unit": {"label": "pair", "units_per_sale": 2}}, expected_revision=op["revision"], request_id="concept")["opportunity"]
    return opportunities, converter, op


def selection(op):
    return {"concept_version_id": op["concepts"][0]["current_version_id"], "primary_reference_id": op["references"][0]["reference_id"]}


def with_source(store, op, *, confirmed=True):
    op = store.add_sourcing_match(op["opportunity_id"], {"concept_version_id": op["concepts"][0]["current_version_id"],
        "source": {"kind": "OFFER_URL", "url": "https://detail.1688.com/offer/12345.html"},
        "verified_attributes": ["purpose","form","material","size","bundle"], "match_status": "confirmed" if confirmed else "proposed", "match_reason": "Exact two-piece sales unit confirmed"},
        expected_revision=op["revision"], request_id="source")["opportunity"]
    return store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"], {
        "supplier_name": "Fixture supplier", "quoted_price": 10, "quote_currency": "USD", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
        "quantity_min": 200, "quantity_max": 500, "quoted_at": datetime.now(timezone.utc).isoformat(),
        "quote_reference": "Written fixture quotation", "match_confirmed": confirmed, "reason": "Exact package and price tier",
        "quote_sales_unit": {"label": "pair", "units_per_sale": 2}}, expected_revision=op["revision"], request_id="quote")["opportunity"]


def source_selection(op):
    match = op["sourcing_matches"][0]
    return {**selection(op), "match_id": match["match_id"], "quote_id": match["quotes"][0]["quote_id"]}


def test_minimal_conversion_is_research_only_and_frozen(work):
    store, converter, op = work
    old = deepcopy(op)
    result = converter.convert(op["opportunity_id"], selection(op), request_id="convert", expected_revision=op["revision"])
    project = result["project"]
    assert project["asin"] == "B000000001" and project["sales_unit"]["units_per_sale"] == 2
    assert project["user_decision"] is None and project["tasks"] == [] and project["execution_records"] == []
    assert project["sections"]["cost"] == {} and project["sections"]["supply_chain"] == {}
    assert project["opportunity_origin"]["concept_snapshot"] == old["concepts"][0]["versions"][0]
    assert project["system_assessment"]["evidence_gate"]["checks"]["supplier_match"]["status"] == "missing"
    op = store.update(op["opportunity_id"], {"keyword": "different"}, expected_revision=result["opportunity"]["revision"])["opportunity"]
    replay = converter.convert(op["opportunity_id"], selection(old), request_id="convert", expected_revision=1)
    assert replay["reused"] and replay["project"]["project_id"] == project["project_id"]
    assert replay["project"]["keyword"] == old["keyword"] and len(replay["opportunity"]["conversions"]) == 1
    with pytest.raises(OpportunityError, match="同一请求"):
        converter.convert(op["opportunity_id"], {**selection(old), "name": "changed"}, request_id="convert", expected_revision=1)


def test_confirmed_tier_keeps_original_moq_and_rejects_outside_quantity(work):
    store, converter, op = work
    op = with_source(store, op)
    project = converter.convert(op["opportunity_id"], source_selection(op), request_id="convert", expected_revision=op["revision"])["project"]
    quote = find_project_quote(project)
    assert quote["moq"] == 200 and quote["original_supplier_moq"] == 100
    assert project["concept_economics"]["quote"]["quote_id"] == quote["quote_id"]
    assert project["concept_economics"]["quote"]["moq"] == 200
    assert quote["quantity_min"] == 200 and quote["quantity_max"] == 500
    assert quote["quoted_at"] == op["sourcing_matches"][0]["quotes"][0]["quoted_at"]
    assert quote["opportunity_origin"]["quote_id"] == op["sourcing_matches"][0]["quotes"][0]["quote_id"]
    assert not quote_qualification_issues(quote, 10, 200, None, order_units=200)
    assert not quote_qualification_issues(quote, 10, 200, None, order_units=500)
    assert "CANDIDATE_QUOTE_QUANTITY_OUTSIDE_TIER" in quote_qualification_issues(quote, 10, 200, None, order_units=501)
    assert "CANDIDATE_QUOTE_QUANTITY_OUTSIDE_TIER" in quote_qualification_issues(quote, 10, 200, None, order_units=199)
    assert "CANDIDATE_QUOTE_MOQ_MISMATCH" in quote_qualification_issues(quote, 10, 100, None, order_units=200)


def test_unconfirmed_quote_remains_unknown(work):
    store, converter, op = work
    op = with_source(store, op, confirmed=False)
    project = converter.convert(op["opportunity_id"], source_selection(op), request_id="convert", expected_revision=op["revision"])["project"]
    assert find_project_quote(project) is None
    assert "purchase_cost" not in project["sections"]["supply_chain"]
    assert project["sections"]["supply_chain"]["supplier_confirmations"][0]["quote_id"] is None


@pytest.mark.parametrize("new_quote_kind", ["confirmed", "unconfirmed", "none"])
def test_explicit_reuse_preserves_history_and_invalidates_old_quote(work, new_quote_kind):
    store, converter, op = work
    op = with_source(store, op)
    old_selection = source_selection(op)
    first = converter.convert(op["opportunity_id"], old_selection, request_id="convert-a", expected_revision=op["revision"])
    candidate = first["project"]
    candidate_store = CandidateProjectStore(store.path)
    candidate = candidate_store.update(candidate["project_id"], {"sections": {"cost": {
        "quote_id": candidate["sections"]["supply_chain"]["supplier_confirmations"][0]["quote_id"],
        "scenarios": {"pessimistic": {"profit_margin_pct": 4.5}}, "calculated_at": datetime.now(timezone.utc).isoformat(),
        "first_order": {"budget_status": "unknown"},
    }}}, expected_revision=candidate["revision"])
    candidate = candidate_store.evaluate(candidate["project_id"], expected_revision=candidate["revision"])
    candidate = candidate_store.add_execution_record(candidate["project_id"], {
        "type": "INQUIRY", "request_id": "inquiry-a", "notes": "Fixture inquiry only; no purchase or launch",
    }, expected_revision=candidate["revision"])
    candidate = candidate_store.update(candidate["project_id"], {"user_decision": {
        "decision": "WATCH", "reason": "Wait for supplier quotation review",
    }}, expected_revision=candidate["revision"])
    old_cost = deepcopy(candidate["sections"]["cost"])
    old_snapshots = deepcopy(candidate["decision_snapshots"])
    old_execution = deepcopy(candidate["execution_records"])
    old_overrides = deepcopy(candidate["overrides"])
    assert old_cost and old_snapshots and old_execution and old_overrides and candidate["user_decision"]
    op = store.get(op["opportunity_id"])
    selection_b = {**old_selection, "quote_id": None}
    if new_quote_kind != "none":
        payload = {"supplier_name": "Fixture supplier", "quoted_price": 9, "quantity_min": 100, "quote_currency": "USD", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
                   "quoted_at": datetime.now(timezone.utc).isoformat(), "quote_reference": "New written fixture quotation",
                   "match_confirmed": new_quote_kind == "confirmed", "reason": "Exact package and tier",
                   "quote_sales_unit": {"label": "pair", "units_per_sale": 2} if new_quote_kind == "confirmed" else None}
        op = store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"], payload,
                             expected_revision=op["revision"], request_id="quote-b")["opportunity"]
        selection_b["quote_id"] = op["sourcing_matches"][0]["quotes"][-1]["quote_id"]
    preview = converter.reuse_preview(op["opportunity_id"], {**selection_b, "candidate_id": candidate["project_id"]},
                                      expected_revision=op["revision"])
    assert preview["changes"]["quote"] and preview["same_source_identity"]
    confirmed = converter.reuse(op["opportunity_id"], {**selection_b, "candidate_id": candidate["project_id"],
        "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
        request_id="reuse-b", expected_revision=op["revision"])
    current = confirmed["project"]
    assert current["sections"]["cost"] == {} and current["user_decision"] is None
    assert current["decision_snapshots"][:len(old_snapshots)] == old_snapshots
    assert current["execution_records"] == old_execution
    assert current["overrides"] == old_overrides
    assert current["opportunity_origin_history"][0]["quote_snapshot"]["quote_id"] == old_selection["quote_id"]
    assert current["opportunity_origin"]["quote_snapshot"] == (None if new_quote_kind == "none" else op["sourcing_matches"][0]["quotes"][-1])
    assert len(current["sections"]["supply_chain"]["supplier_confirmations"]) >= 1
    from app.services.candidate_project_service import find_project_quote
    active_quote = find_project_quote(current)
    assert (active_quote is not None) == (new_quote_kind == "confirmed")
    assert active_quote is None or active_quote["opportunity_origin"]["quote_id"] == selection_b["quote_id"]
    replay = converter.reuse(op["opportunity_id"], {**selection_b, "candidate_id": candidate["project_id"],
        "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
        request_id="reuse-b", expected_revision=op["revision"])
    assert replay["project"]["project_id"] == candidate["project_id"]
    assert len(store.get(op["opportunity_id"])["conversions"]) == 2
    if new_quote_kind == "confirmed":
        import importlib.util
        from pathlib import Path
        backend = Path(__file__).parents[1]
        module_path = backend / "support_scripts" / "workbench_backup.py"
        if not module_path.exists():
            module_path = backend.parent / "scripts" / "workbench_backup.py"
        spec = importlib.util.spec_from_file_location("isolated_reuse_backup", module_path)
        backup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(backup)
        backup.inspect_database(store.path)
        archive = store.path.parent / "reused-backup.sqlite3"
        restored = store.path.parent / "reused-restored.sqlite3"
        backup.create_backup(store.path, archive)
        backup.restore_backup(archive, restored)
        assert OpportunityCandidateStore(restored).candidates.get(candidate["project_id"])["opportunity_origin_history"]


def test_reuse_stale_preview_and_cross_opportunity_are_rejected(work):
    store, converter, op = work
    op = with_source(store, op)
    first = converter.convert(op["opportunity_id"], source_selection(op), request_id="convert-a", expected_revision=op["revision"])
    project = first["project"]
    op = store.get(op["opportunity_id"])
    op = store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"], {
        "supplier_name": "Fixture supplier", "quoted_price": 9, "quantity_min": 100, "quote_currency": "USD", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
        "quoted_at": datetime.now(timezone.utc).isoformat(), "quote_reference": "Written fixture quotation B",
        "match_confirmed": True, "reason": "Same item and sales unit", "quote_sales_unit": {"label": "pair", "units_per_sale": 2},
    }, expected_revision=op["revision"], request_id="quote-b")["opportunity"]
    new_selection = {**source_selection(op), "quote_id": op["sourcing_matches"][0]["quotes"][-1]["quote_id"]}
    preview = converter.reuse_preview(op["opportunity_id"], {**new_selection, "candidate_id": project["project_id"]}, expected_revision=op["revision"])
    changed = CandidateProjectStore(store.path).update(project["project_id"], {"name": "Edited during preview"}, expected_revision=project["revision"])
    with pytest.raises(OpportunityError, match="候选已更新"):
        converter.reuse(op["opportunity_id"], {**new_selection, "candidate_id": project["project_id"],
            "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
            request_id="stale", expected_revision=op["revision"])
    assert changed["revision"] > preview["candidate_revision"]
    other = store.create({"keyword": "different"}, request_id="other-op")['opportunity']
    with pytest.raises(OpportunityError, match="本机会"):
        converter.reuse_preview(other["opportunity_id"], {**new_selection, "candidate_id": project["project_id"]}, expected_revision=other["revision"])
    moved = CandidateProjectStore(store.path).replace_source(project["project_id"],
        {"kind": "OFFER_URL", "offer_id": "99999", "offer_url": "https://detail.1688.com/offer/99999.html"},
        changed["variant"], changed["sales_unit"], expected_revision=changed["revision"])
    assert moved["source"]["offer_id"] == "99999"
    with pytest.raises(OpportunityError) as drift:
        converter.reuse_preview(op["opportunity_id"], {**new_selection, "candidate_id": project["project_id"]}, expected_revision=op["revision"])
    assert drift.value.code == "REUSE_CANDIDATE_SOURCE_DRIFT"


def test_reuse_old_selection_requires_review_and_distinct_variant_gets_new_candidate(work):
    store, converter, op = work
    op = with_source(store, op)
    old_selection = source_selection(op)
    first = converter.convert(op["opportunity_id"], old_selection, request_id="convert-a", expected_revision=op["revision"])
    candidate_id = first["project"]["project_id"]
    op = store.get(op["opportunity_id"])
    op = store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"], {
        "supplier_name": "Fixture supplier", "quoted_price": 9, "quantity_min": 100, "quote_currency": "USD", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
        "quoted_at": datetime.now(timezone.utc).isoformat(), "quote_reference": "Second written fixture quotation",
        "match_confirmed": True, "reason": "Same selected package", "quote_sales_unit": {"label": "pair", "units_per_sale": 2},
    }, expected_revision=op["revision"], request_id="quote-b")["opportunity"]
    new_selection = {**old_selection, "quote_id": op["sourcing_matches"][0]["quotes"][-1]["quote_id"]}
    preview = converter.reuse_preview(op["opportunity_id"], {**new_selection, "candidate_id": candidate_id}, expected_revision=op["revision"])
    converter.reuse(op["opportunity_id"], {**new_selection, "candidate_id": candidate_id,
        "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
        request_id="reuse-b", expected_revision=op["revision"])
    op = store.get(op["opportunity_id"])
    with pytest.raises(OpportunityError, match="显式重新采用"):
        converter.convert(op["opportunity_id"], old_selection, request_id="convert-a", expected_revision=op["revision"])
    with pytest.raises(OpportunityError, match="显式重新采用"):
        converter.convert(op["opportunity_id"], old_selection, request_id="new-click-a", expected_revision=op["revision"])
    back = converter.reuse_preview(op["opportunity_id"], {**old_selection, "candidate_id": candidate_id}, expected_revision=op["revision"])
    converter.reuse(op["opportunity_id"], {**old_selection, "candidate_id": candidate_id,
        "candidate_revision": back["candidate_revision"], "preview_token": back["preview_token"]},
        request_id="reuse-a-again", expected_revision=op["revision"])
    op = store.get(op["opportunity_id"])
    original_replay = converter.convert(op["opportunity_id"], old_selection, request_id="convert-a", expected_revision=1)
    assert original_replay["request_replayed"] and original_replay["selection_current"]
    with pytest.raises(OpportunityError) as stale_b:
        converter.reuse(op["opportunity_id"], {**new_selection, "candidate_id": candidate_id,
            "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
            request_id="reuse-b", expected_revision=1)
    assert stale_b.value.code == "REUSE_SELECTION_NEEDS_REVIEW"
    assert stale_b.value.details["request_replayed"] and not stale_b.value.details["selection_current"]
    assert stale_b.value.details["requested_selection"]["quote_id"] == new_selection["quote_id"]
    assert stale_b.value.details["current_selection"]["quote_id"] == old_selection["quote_id"]
    assert len(store.get(op["opportunity_id"])["conversions"]) == 3
    assert converter.convert(op["opportunity_id"], old_selection, request_id="latest-a", expected_revision=op["revision"])["reused"]
    old_concept_id = op["concepts"][0]["concept_id"]
    op = store.add_concept(op["opportunity_id"], {"name": "Distinct package", "variant": {"name": "Blue", "attributes": {"size": "750ml"}},
        "sales_unit": {"label": "pair", "units_per_sale": 2}}, expected_revision=op["revision"], request_id="new-version", concept_id=old_concept_id)["opportunity"]
    new_version_id = op["concepts"][0]["current_version_id"]
    op = store.add_sourcing_match(op["opportunity_id"], {"concept_version_id": new_version_id,
        "source": {"kind": "OFFER_URL", "url": "https://detail.1688.com/offer/12345.html"},
        "match_status": "proposed"}, expected_revision=op["revision"], request_id="new-variant-match")["opportunity"]
    with pytest.raises(OpportunityError) as stale_version:
        converter.reuse_preview(op["opportunity_id"], {**old_selection, "candidate_id": candidate_id}, expected_revision=op["revision"])
    assert stale_version.value.code == "CONCEPT_SCOPE_STALE"
    distinct = {"concept_version_id": new_version_id, "match_id": op["sourcing_matches"][-1]["match_id"]}
    with pytest.raises(OpportunityError, match="独立候选"):
        converter.reuse_preview(op["opportunity_id"], {**distinct, "candidate_id": candidate_id}, expected_revision=op["revision"])
    created = converter.convert(op["opportunity_id"], distinct, request_id="new-variant-candidate", expected_revision=op["revision"])
    assert created["project"]["project_id"] != candidate_id


def test_research_refs_freeze_and_legacy_hydration_uses_only_original_ids(work):
    import hashlib
    import json
    import importlib.util
    from pathlib import Path
    store, converter, op = work
    asin = op["references"][0]["asin"]
    scope = opportunity_research_scope(op)
    for operation, key, inputs in (
        ("pricing", "competitive_summary", {"asins": [asin]}),
        ("fees", "product_fees", {"quotes": [{"asin": asin, "selling_price": 19.99, "shipping_price": 0, "fulfillment": "FBA"}]}),
        ("restrictions", "restrictions_" + asin, {"asin": asin, "seller_id": "fixture-seller"}),
    ):
        raw_payload = {"fixture": operation}
        payload_hash = hashlib.sha256(json.dumps(raw_payload, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        record = {"snapshot_id": "research-" + operation, "operation": operation, "scope": scope,
                  "components": {key: {"status": "available", "inputs": inputs, "last_success": {
                      "payload": raw_payload, "observed_at": "2026-11-01T00:00:00Z",
                      "source_evidence_id": "evidence-" + operation, "payload_hash": payload_hash,
                      "evidence_version": payload_hash}}},
                  "limitations": ["Reference object only"], "references": []}
        op = store.attach_research_result(op["opportunity_id"], record, expected_revision=op["revision"])
    project = converter.convert(op["opportunity_id"], selection(op), request_id="convert", expected_revision=op["revision"])["project"]
    refs = converter.research_refs(op["opportunity_id"], project["project_id"])
    assert not refs["hydrated_legacy"] and len(refs["refs"]) == 3
    assert all(not item["is_cost_fact"] and not item["is_risk_clearance"] for item in refs["refs"])
    assert next(item for item in refs["refs"] if item["operation"] == "restrictions")["account_scope"] == {"seller_id": "fixture-seller", "marketplace": "US"}
    assert all(item["account_scope"] is None for item in refs["refs"] if item["operation"] in {"pricing", "fees"})
    backend = Path(__file__).parents[1]
    module_path = backend / "support_scripts" / "workbench_backup.py"
    if not module_path.exists():
        module_path = backend.parent / "scripts" / "workbench_backup.py"
    spec = importlib.util.spec_from_file_location("isolated_refs_backup", module_path)
    backup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup)
    backup.inspect_database(store.path)
    with store.db.write() as tx:
        doc = tx.get(CANDIDATE_NAMESPACE, project["project_id"])
        legacy = deepcopy(doc.payload)
        legacy.pop("opportunity_research_refs")
        tx.replace(CANDIDATE_NAMESPACE, project["project_id"], legacy,
                   expected_revision=doc.revision, updated_at=datetime.now(timezone.utc).isoformat())
    op = store.get(op["opportunity_id"])
    later = {"snapshot_id": "research-later", "operation": "pricing", "scope": opportunity_research_scope(op),
             "components": {"competitive_summary": {"status": "available", "inputs": {"asins": [asin]},
                 "last_success": {"payload": {"fixture": "later"}, "observed_at": "2026-11-02T00:00:00Z"}}}, "references": []}
    store.attach_research_result(op["opportunity_id"], later, expected_revision=op["revision"])
    hydrated = converter.research_refs(op["opportunity_id"], project["project_id"])
    assert hydrated["hydrated_legacy"] and len(hydrated["refs"]) == 3
    assert "research-later" not in {item["snapshot_id"] for item in hydrated["refs"]}


def test_first_legacy_reuse_freezes_hydrated_prior_research_refs(work):
    store, converter, op = work
    asin = op["references"][0]["asin"]
    record = {"snapshot_id": "prior-pricing", "operation": "pricing", "scope": opportunity_research_scope(op),
              "components": {"competitive_summary": {"status": "available", "inputs": {"asins": [asin]},
                  "last_success": {"payload": {"observed_price": 12.99}, "observed_at": "2026-11-01T00:00:00Z",
                                   "source_evidence_id": "price-original", "payload_hash": "price-hash"}}}, "references": []}
    op = store.attach_research_result(op["opportunity_id"], record, expected_revision=op["revision"])
    op = with_source(store, op)
    old_selection = source_selection(op)
    candidate = converter.convert(op["opportunity_id"], old_selection, request_id="convert-a", expected_revision=op["revision"])["project"]
    with store.db.write() as tx:
        doc = tx.get(CANDIDATE_NAMESPACE, candidate["project_id"])
        legacy = deepcopy(doc.payload)
        legacy.pop("opportunity_research_refs")
        tx.replace(CANDIDATE_NAMESPACE, candidate["project_id"], legacy,
                   expected_revision=doc.revision, updated_at=datetime.now(timezone.utc).isoformat())
    op = store.get(op["opportunity_id"])
    op = store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"], {
        "supplier_name": "Fixture supplier", "quoted_price": 9, "quantity_min": 100, "quote_currency": "USD", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
        "quoted_at": datetime.now(timezone.utc).isoformat(), "quote_reference": "Second written quotation",
        "match_confirmed": True, "reason": "Same selected item", "quote_sales_unit": {"label": "pair", "units_per_sale": 2},
    }, expected_revision=op["revision"], request_id="quote-b")["opportunity"]
    new_selection = {**old_selection, "quote_id": op["sourcing_matches"][0]["quotes"][-1]["quote_id"]}
    preview = converter.reuse_preview(op["opportunity_id"], {**new_selection, "candidate_id": candidate["project_id"]}, expected_revision=op["revision"])
    current = converter.reuse(op["opportunity_id"], {**new_selection, "candidate_id": candidate["project_id"],
        "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
        request_id="reuse-b", expected_revision=op["revision"])["project"]
    prior = current["opportunity_origin_history"][0]
    assert [item["snapshot_id"] for item in prior["research_refs"]] == ["prior-pricing"]
    assert prior["research_refs_missing_snapshot_ids"] == []


@pytest.mark.parametrize("result", ["BLOCKED", "CLEARED"])
def test_same_identity_reuse_preserves_known_manual_risk_review(work, result):
    store, converter, op = work
    op = with_source(store, op)
    old = source_selection(op)
    project = converter.convert(op["opportunity_id"], old, request_id="convert-a", expected_revision=op["revision"])["project"]
    candidate_store = CandidateProjectStore(store.path)
    project = candidate_store.add_risk_review(project["project_id"], {"checks": {
        key: {"result": result, "reference": "Fixture review record", "reason": "Checked selected product scope"}
        for key in ("patent", "trademark", "compliance", "platform")}}, expected_revision=project["revision"])
    old_review = deepcopy(project["sections"]["risk"]["manual_reviews"][-1])
    op = store.get(op["opportunity_id"])
    op = store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"], {
        "supplier_name": "Fixture supplier", "quoted_price": 9, "quantity_min": 100, "quote_currency": "USD", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
        "quoted_at": datetime.now(timezone.utc).isoformat(), "quote_reference": "Second written quotation",
        "match_confirmed": True, "reason": "Same selected product", "quote_sales_unit": {"label": "pair", "units_per_sale": 2},
    }, expected_revision=op["revision"], request_id="quote-b")["opportunity"]
    new = {**old, "quote_id": op["sourcing_matches"][0]["quotes"][-1]["quote_id"]}
    preview = converter.reuse_preview(op["opportunity_id"], {**new, "candidate_id": project["project_id"]}, expected_revision=op["revision"])
    assert "risk_review" not in preview["invalidated"]
    changed = converter.reuse(op["opportunity_id"], {**new, "candidate_id": project["project_id"],
        "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
        request_id="reuse-b", expected_revision=op["revision"])["project"]
    assert changed["sections"]["risk"]["manual_reviews"][-1] == old_review
    if result == "BLOCKED":
        assert changed["system_assessment"]["hard_blockers"]
    else:
        assert not any("人工复核阻断" in item for item in changed["system_assessment"]["hard_blockers"])


def test_reuse_same_selection_applies_previewed_candidate_scope_change(work):
    store, converter, op = work
    op = with_source(store, op)
    chosen = source_selection(op)
    project = converter.convert(op["opportunity_id"], chosen, request_id="convert", expected_revision=op["revision"])["project"]
    edited = CandidateProjectStore(store.path).update(project["project_id"], {"keyword": "temporary changed keyword"},
                                                   expected_revision=project["revision"])
    op = store.get(op["opportunity_id"])
    preview = converter.reuse_preview(op["opportunity_id"], {**chosen, "candidate_id": edited["project_id"]}, expected_revision=op["revision"])
    assert preview["old_selection"] == preview["new_selection"] and preview["changes"]["keyword"]
    applied = converter.reuse(op["opportunity_id"], {**chosen, "candidate_id": edited["project_id"],
        "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
        request_id="reuse-scope", expected_revision=op["revision"])
    assert applied["project"]["keyword"] == op["keyword"]
    assert len(applied["project"]["opportunity_origin_history"]) == 1
    assert len(applied["opportunity"]["conversions"]) == 2


def test_atomic_rollback_after_candidate_insert(work, monkeypatch):
    store, converter, op = work
    op = with_source(store, op)
    insert = DocumentTransaction.insert
    def fail_request(self, namespace, *args, **kwargs):
        if namespace == REQUESTS:
            raise RuntimeError("Injected final write failure")
        return insert(self, namespace, *args, **kwargs)
    monkeypatch.setattr(DocumentTransaction, "insert", fail_request)
    with pytest.raises(RuntimeError):
        converter.convert(op["opportunity_id"], source_selection(op), request_id="convert", expected_revision=op["revision"])
    assert store.get(op["opportunity_id"])["revision"] == op["revision"]
    with store.db.read() as tx:
        assert not tx.list(CANDIDATE_NAMESPACE) and not tx.list(CANDIDATE_SOURCE_INDEX) and not tx.list(REQUESTS)


def test_reuse_rolls_back_candidate_and_opportunity_on_final_index_failure(work, monkeypatch):
    store, converter, op = work
    op = with_source(store, op)
    first = converter.convert(op["opportunity_id"], source_selection(op), request_id="convert-a", expected_revision=op["revision"])
    original_project = first["project"]
    op = store.get(op["opportunity_id"])
    op = store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"], {
        "supplier_name": "Fixture supplier", "quoted_price": 9, "quantity_min": 100, "quote_currency": "USD", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
        "quoted_at": datetime.now(timezone.utc).isoformat(), "quote_reference": "Second written quotation",
        "match_confirmed": True, "reason": "Same selected item", "quote_sales_unit": {"label": "pair", "units_per_sale": 2},
    }, expected_revision=op["revision"], request_id="quote-b")["opportunity"]
    selected = {**source_selection(op), "quote_id": op["sourcing_matches"][0]["quotes"][-1]["quote_id"]}
    preview = converter.reuse_preview(op["opportunity_id"], {**selected, "candidate_id": original_project["project_id"]}, expected_revision=op["revision"])
    insert = DocumentTransaction.insert
    def fail_last(self, namespace, *args, **kwargs):
        if namespace == REUSE_REQUESTS:
            raise RuntimeError("Injected reuse request index failure")
        return insert(self, namespace, *args, **kwargs)
    monkeypatch.setattr(DocumentTransaction, "insert", fail_last)
    with pytest.raises(RuntimeError, match="Injected"):
        converter.reuse(op["opportunity_id"], {**selected, "candidate_id": original_project["project_id"],
            "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
            request_id="reuse-b", expected_revision=op["revision"])
    assert store.get(op["opportunity_id"])["revision"] == op["revision"]
    assert converter.candidates.get(original_project["project_id"])["revision"] == original_project["revision"]
    assert converter.candidates.get(original_project["project_id"])["opportunity_origin"]["quote_snapshot"]["quote_id"] == source_selection(op)["quote_id"]


def test_concurrent_same_request_and_new_request_same_selection_reuse(work):
    store, converter, op = work
    barrier = Barrier(2)
    def convert(_):
        barrier.wait()
        return converter.convert(op["opportunity_id"], selection(op), request_id="same", expected_revision=op["revision"])
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(convert, range(2)))
    assert sorted(r["reused"] for r in results) == [False, True]
    current = store.get(op["opportunity_id"])
    replay = converter.convert(op["opportunity_id"], selection(op), request_id="second-click", expected_revision=current["revision"])
    assert replay["reused"] and len(replay["opportunity"]["conversions"]) == 1
    with store.db.read() as tx:
        assert len(tx.list(CANDIDATE_NAMESPACE)) == 1 and len(tx.list(REQUESTS)) == 2


def test_existing_physical_candidate_is_never_overwritten(work):
    store, converter, op = work
    op = with_source(store, op)
    version = op["concepts"][0]["versions"][0]
    original, _ = CandidateProjectStore(store.path).create_from_source({"name": "Existing unrelated research", "keyword": "other", "target_market": "US"},
        {"kind": "OFFER_URL", "offer_id": "12345", "offer_url": "https://detail.1688.com/offer/12345.html"}, version["variant"], version["sales_unit"])
    with pytest.raises(CandidateSourceConflict) as exc:
        converter.convert(op["opportunity_id"], source_selection(op), request_id="convert", expected_revision=op["revision"])
    assert exc.value.project_id == original["project_id"]
    assert converter.candidates.get(original["project_id"])["revision"] == 1
    assert store.get(op["opportunity_id"])["conversions"] == []


def test_stale_scope_primary_reference_and_quote_mismatch_block(work):
    store, converter, op = work
    with pytest.raises(RevisionConflict):
        converter.convert(op["opportunity_id"], selection(op), request_id="bad-rev", expected_revision=1)
    with pytest.raises(OpportunityError, match="主参考"):
        converter.convert(op["opportunity_id"], {**selection(op), "primary_reference_id": "not-in-concept"}, request_id="bad-ref", expected_revision=op["revision"])
    with pytest.raises(OpportunityError, match="报价"):
        converter.convert(op["opportunity_id"], {**selection(op), "quote_id": "not-selected"}, request_id="bad-quote", expected_revision=op["revision"])
    changed = store.update(op["opportunity_id"], {"keyword": "New market keyword"}, expected_revision=op["revision"])["opportunity"]
    with pytest.raises(OpportunityError, match="最新方案"):
        converter.convert(op["opportunity_id"], selection(op), request_id="stale", expected_revision=changed["revision"])


@pytest.mark.parametrize("mode,amount,expected", [("observed", 50, "OBSERVED"), ("estimated", 50, "INFERRED"), ("unknown", 50, "UNKNOWN"), ("observed", 0, "OBSERVED")])
def test_demand_preserves_method_time_and_zero_does_not_pass(work, mode, amount, expected):
    store, converter, op = work
    stamp = datetime.now(timezone.utc).isoformat()
    op = store.add_demand_evidence(op["opportunity_id"], {"source": "manual", "summary": "Recorded research observation", "metric": "SEARCH_VOLUME",
        "value": amount, "period": "2026-11", "data_mode": mode, "source_reference": "Actual fixture report", "captured_at": stamp},
        expected_revision=op["revision"], request_id="demand")["opportunity"]
    project = converter.convert(op["opportunity_id"], selection(op), request_id="convert", expected_revision=op["revision"])["project"]
    bundle = project["sections"]["market"]["demand_bundles"][0]
    assert bundle["source_type"] == expected and bundle["captured_at"] == op["demand_evidence"][0]["captured_at"] and bundle["observations"]["value"] == amount
    gate = project["system_assessment"]["evidence_gate"]["checks"]
    if mode != "observed" or amount == 0:
        assert gate["amazon_demand"]["status"] != "passed"


async def test_conversion_http_requires_if_match(work, monkeypatch):
    from app.api.v1 import opportunity_candidates
    from app.main import app
    store, converter, op = work
    monkeypatch.setattr(opportunity_candidates, "opportunity_candidate_store", converter)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        endpoint = "/api/v1/opportunities/" + op["opportunity_id"] + "/candidates"
        body = {**selection(op), "request_id": "convert"}
        assert (await client.post(endpoint, json=body)).status_code == 428
        response = await client.post(endpoint, json=body, headers={"If-Match": str(op["revision"])})
        assert response.status_code == 200, response.text
        assert response.json()["data"]["project"]["opportunity_origin"]["opportunity_id"] == op["opportunity_id"]


async def test_reuse_http_preview_confirm_and_read_only_refs(work, monkeypatch):
    from fastapi import FastAPI
    from app.api.v1 import opportunity_candidates as api
    store, converter, op = work
    op = with_source(store, op)
    first = converter.convert(op["opportunity_id"], source_selection(op), request_id="convert-a", expected_revision=op["revision"])
    op = store.get(op["opportunity_id"])
    op = store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"], {
        "supplier_name": "Fixture supplier", "quoted_price": 9, "quantity_min": 100, "quote_currency": "USD", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
        "quoted_at": datetime.now(timezone.utc).isoformat(), "quote_reference": "Second written quotation",
        "match_confirmed": True, "reason": "Same selected product", "quote_sales_unit": {"label": "pair", "units_per_sale": 2},
    }, expected_revision=op["revision"], request_id="quote-b")["opportunity"]
    selection_b = {**source_selection(op), "quote_id": op["sourcing_matches"][0]["quotes"][-1]["quote_id"]}
    monkeypatch.setattr(api, "opportunity_candidate_store", converter)
    app = FastAPI(); app.include_router(api.router, prefix="/api/v1/opportunities")
    endpoint = f"/api/v1/opportunities/{op['opportunity_id']}/candidates"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        body = {**selection_b, "candidate_id": first["project"]["project_id"]}
        assert (await client.post(endpoint + "/reuse-preview", json=body)).status_code == 428
        preview_response = await client.post(endpoint + "/reuse-preview", json=body, headers={"If-Match": str(op["revision"])})
        assert preview_response.status_code == 200, preview_response.text
        preview = preview_response.json()["data"]
        assert "_entities" not in preview and preview["changes"]["quote"]
        confirmed = await client.post(endpoint + "/reuse", json={**body, "request_id": "reuse-http",
            "candidate_revision": preview["candidate_revision"], "preview_token": preview["preview_token"]},
            headers={"If-Match": str(op["revision"])})
        assert confirmed.status_code == 200, confirmed.text
        read = await client.get(endpoint + f"/{first['project']['project_id']}/research-refs")
        assert read.status_code == 200 and read.json()["data"]["candidate_revision"] == confirmed.json()["data"]["project"]["revision"]


@pytest.mark.parametrize("source", ["manual", "market_import"])
def test_frequency_rank_retains_observation_but_never_passes_demand(work, tmp_path, source):
    from app.services.market_import_service import MarketImportStore
    store, converter, op = work
    data = {"source": source, "summary": "Observed keyword popularity rank", "metric": "SEARCH_FREQUENCY_RANK",
        "value": 10, "period": "2026-11", "data_mode": "observed", "source_reference": "Rank report original",
        "captured_at": datetime.now(timezone.utc).isoformat()}
    if source == "market_import":
        imported = MarketImportStore(store.path, tmp_path / "originals").commit(
            b"keyword,search_frequency_rank,period\nstorage bags,10,2026-11\n", filename="rank.csv",
            import_type="traffic_keywords", keyword="storage bags", report_date=data["captured_at"],
            data_mode="observed", source_reference=data["source_reference"])["record"]
        data.update(import_id=imported["import_id"], metric_id=imported["available_metrics"][0]["metric_id"])
    op = store.add_demand_evidence(op["opportunity_id"], data, expected_revision=op["revision"], request_id="rank")["opportunity"]
    project = converter.convert(op["opportunity_id"], selection(op), request_id="convert", expected_revision=op["revision"])["project"]
    assert project["sections"]["evidence"]["opportunity_demand_records"][0]["source_type"] == "OBSERVED"
    assert project["system_assessment"]["evidence_gate"]["checks"]["amazon_demand"]["status"] != "passed"


def test_capture_without_archive_proof_cannot_be_promoted(work):
    store, converter, op = work
    op = with_source(store, op)
    with store.db.write() as tx:
        doc = tx.get(OPPORTUNITIES, op["opportunity_id"])
        invalid = deepcopy(doc.payload)
        invalid["sourcing_matches"][0]["source"] = {"kind": "CAPTURE", "capture_task_id": "fabricated", "offer_id": "12345"}
        saved = tx.replace(OPPORTUNITIES, doc.id, invalid, expected_revision=doc.revision, updated_at=doc.updated_at)
    with pytest.raises(OpportunityError, match="归档核对"):
        converter.convert(op["opportunity_id"], source_selection(op), request_id="convert", expected_revision=saved.revision)


def test_only_primary_reference_official_bundle_is_transferred(work):
    from app.services.market_opportunity_service import opportunity_research_scope
    store, converter, op = work
    stamp = datetime.now(timezone.utc).isoformat()
    bundles = {asin: {"snapshot_id": "official-" + asin, "asin": asin, "marketplace": "US",
        "seller_account_alias": "default", "schema_version": "amazon_official_evidence.v2", "components": {},
        "status": "partial", "source_type": "OBSERVED", "captured_at": stamp}
        for asin in ("B000000001", "B000000002")}
    research = {"snapshot_id": "research-1", "operation": "reference_enrichment", "scope": opportunity_research_scope(op),
        "references": [], "components": {"reference_" + asin: {"last_success": {"payload": b}} for asin, b in bundles.items()}}
    op = store.attach_research_result(op["opportunity_id"], research, expected_revision=op["revision"])
    project = converter.convert(op["opportunity_id"], selection(op), request_id="convert", expected_revision=op["revision"])["project"]
    assert [x["asin"] for x in project["amazon_official"]["api_snapshots"]] == ["B000000001"]
    assert project["amazon_official"]["api_snapshots"][0]["captured_at"] == stamp
    assert project["tasks"] == []


@pytest.mark.owner_auth_boundary
async def test_new_opportunity_routes_do_not_allow_anonymous_reads_or_writes():
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        cases = [
            ("GET", "/api/v1/opportunities", None),
            ("POST", "/api/v1/opportunities", {"request_id": "anonymous", "keyword": "bags"}),
            ("GET", "/api/v1/opportunities/unknown/research-capabilities", None),
            ("GET", "/api/v1/opportunities/unknown/research-jobs", None),
            ("POST", "/api/v1/opportunities/unknown/candidates", {"request_id": "anonymous", "concept_version_id": "unknown"}),
            ("POST", "/api/v1/opportunities/unknown/candidates/reuse-preview", {"concept_version_id": "unknown", "candidate_id": "unknown"}),
            ("POST", "/api/v1/opportunities/unknown/candidates/reuse", {"request_id": "anonymous", "concept_version_id": "unknown", "candidate_id": "unknown", "candidate_revision": 1, "preview_token": "a" * 64}),
            ("GET", "/api/v1/opportunities/unknown/candidates/unknown/research-refs", None),
        ]
        for method, path, body in cases:
            response = await client.request(method, path, json=body)
            assert response.status_code == 401, (path, response.status_code)
