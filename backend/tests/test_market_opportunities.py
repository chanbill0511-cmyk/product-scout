from copy import deepcopy
from datetime import datetime, timezone
import pytest
from pydantic import ValidationError
from app.core.selection_db import RevisionConflict
from app.services.market_opportunity_service import (
    MarketOpportunityStore, OpportunityError, opportunity_research_scope, find_concept_version,
)


@pytest.fixture
def opportunity(tmp_path):
    store = MarketOpportunityStore(tmp_path / "selection.sqlite3")
    value = store.create({"keyword": "silicone bags", "user_scenario": "Reusable food storage"}, request_id="create-1")["opportunity"]
    return store, value


def _reference(store, value, asin="B000000001", **extra):
    return store.add_reference(value["opportunity_id"], {"asin": asin, "role": "direct", **extra},
                               expected_revision=value["revision"], request_id="reference-" + asin)["opportunity"]


def _concept(store, value, *, request_id="concept-1", concept_id=None, units=2):
    return store.add_concept(value["opportunity_id"], {
        "name": "Two bag set", "differentiation": "Test an easier-to-clean seal",
        "reference_ids": [r["reference_id"] for r in value["references"]],
        "variant": {"name": "Food-grade silicone", "attributes": {"material": "silicone"}},
        "sales_unit": {"label": "一套", "units_per_sale": units}, "target_price_usd": 24.0,
    }, expected_revision=value["revision"], request_id=request_id, concept_id=concept_id)["opportunity"]


def _match(store, value, *, request_id="match-1", status="confirmed"):
    return store.add_sourcing_match(value["opportunity_id"], {
        "concept_version_id": value["concepts"][0]["current_version_id"],
        "source": {"kind": "OFFER_URL", "url": "https://detail.1688.com/offer/12345678.html?tracking=discard"},
        "supplier_name": "Factory fixture", "verified_attributes": ["purpose","form","material","size","bundle"], "match_status": status, "match_reason": "已核对每套两件规格",
    }, expected_revision=value["revision"], request_id=request_id)["opportunity"]


def _quote(units=2):
    return {"supplier_name": "Factory fixture", "quoted_price": 12.0, "quote_currency": "CNY", "moq": 100, "sku_id": "pair-a", "freight_terms": "excluded", "quote_source": "supplier_written",
            "quantity_min": 100, "quantity_max": 199, "match_confirmed": True,
            "quoted_at": datetime.now(timezone.utc).isoformat(), "quote_reference": "Supplier written quotation fixture",
            "reason": "Written price for selected sales package", "quote_sales_unit": {"label": "一套", "units_per_sale": units}}


def test_create_and_nested_request_replay_are_atomic_and_do_not_increment_revision(opportunity):
    store, value = opportunity
    original = store.create({"keyword": "silicone bags", "user_scenario": "Reusable food storage"}, request_id="create-1")
    assert original["reused"] and original["opportunity"]["revision"] == 1
    with pytest.raises(OpportunityError):
        store.create({"keyword": "different"}, request_id="create-1")
    changed = _reference(store, value)
    replay = store.add_reference(value["opportunity_id"], {"asin": "B000000001", "role": "direct"},
                                 expected_revision=1, request_id="reference-B000000001")
    assert replay["reused"] and replay["opportunity"]["revision"] == changed["revision"]
    assert len(replay["opportunity"]["references"]) == 1
    with pytest.raises(RevisionConflict): store.update(value["opportunity_id"], {"status": "watch"}, expected_revision=1)


def test_only_us_and_explicit_unknown_financial_preferences(opportunity):
    store, value = opportunity
    assert value["marketplace"] == "US" and value["budget_usd"] is None
    assert value["readiness"]["is_sampling_approved"] is False
    with pytest.raises(ValidationError): store.create({"keyword": "x", "marketplace": "UK"}, request_id="wrong-market")
    with pytest.raises(OpportunityError): store.update(value["opportunity_id"], {"target_price_min": 30, "target_price_max": 10}, expected_revision=1)
    updated = store.update(value["opportunity_id"], {"budget_usd": 0}, expected_revision=1)["opportunity"]
    assert updated["budget_usd"] == 0 and updated["scope_version"] == 1


def test_catalog_references_keep_family_dedup_and_unknown_relationship_separate(opportunity):
    store, value = opportunity
    record = {"snapshot_id": "research-1", "operation": "catalog_search", "scope": opportunity_research_scope(value),
        "observed_at": datetime.now(timezone.utc).isoformat(), "components": {}, "limitations": [], "references": [
            {"asin": asin, "title": "Fixture item", "parent_asins": ["B000000010"], "child_asins": [],
             "variation_role": "child", "source_type": "OBSERVED", "is_demand_evidence": False}
            for asin in ("B000000001", "B000000002")]}
    value = store.attach_research_result(value["opportunity_id"], record, expected_revision=1)
    value = _reference(store, value, "B000000001", research_result_id="research-1")
    value = _reference(store, value, "B000000002", research_result_id="research-1")
    value = _reference(store, value, "B000000003")
    assert value["summary"]["selected_reference_count"] == 3
    assert value["summary"]["known_family_count"] == 1
    assert value["summary"]["unresolved_relationship_count"] == 1
    assert all(r["is_demand_evidence"] is False for r in value["references"])
    assert any(gap["code"] == "DEMAND_UNVERIFIED" for gap in value["readiness"]["gaps"])


def test_scope_change_preserves_old_research_but_blocks_current_binding(opportunity):
    store, value = opportunity
    record = {"snapshot_id": "research-1", "scope": opportunity_research_scope(value), "operation": "catalog_search", "references": []}
    value = store.attach_research_result(value["opportunity_id"], record, expected_revision=1)
    replay = store.attach_research_result(value["opportunity_id"], record, expected_revision=1)
    assert replay["revision"] == value["revision"]
    value = store.update(value["opportunity_id"], {"keyword": "A different search"}, expected_revision=value["revision"])["opportunity"]
    assert value["scope_version"] == 2 and len(value["research_results"]) == 1
    with pytest.raises(OpportunityError, match="研究范围"):
        store.attach_research_result(value["opportunity_id"], {**record, "snapshot_id": "late"}, expected_revision=value["revision"])
    with pytest.raises(OpportunityError):
        store.attach_research_result(value["opportunity_id"], {**record, "references": [{"changed": True}]}, expected_revision=value["revision"])


def test_reference_reselection_replaces_current_evidence_but_preserves_frozen_concept(opportunity):
    store, value = opportunity
    record = {"snapshot_id": "official-reference", "scope": opportunity_research_scope(value),
        "references": [{"asin": "B000000001", "title": "Official title", "brand": "Observed brand",
            "source_evidence_id": "official-evidence", "source_type": "OBSERVED",
            "variation_role": "child", "parent_asins": ["B000000010"], "child_asins": []}]}
    value = store.attach_research_result(value["opportunity_id"], record, expected_revision=1)
    value = _reference(store, value, research_result_id=record["snapshot_id"])
    value = _concept(store, value)
    frozen = deepcopy(value["concepts"][0]["versions"][0])
    reference_id = value["references"][0]["reference_id"]
    value = store.add_reference(value["opportunity_id"], {"asin": "B000000001", "title": "Manual note"},
        expected_revision=value["revision"], request_id="manual-reselection")["opportunity"]
    reference = value["references"][0]
    assert reference["reference_id"] == reference_id and reference["source_type"] == "UNKNOWN"
    assert "brand" not in reference and "source_evidence_id" not in reference
    assert reference["evidence_history"][0]["source_evidence_id"] == "official-evidence"
    assert value["summary"]["known_family_count"] == 0
    assert value["concepts"][0]["versions"][0] == frozen


def test_scope_change_invalidates_reference_match_quote_and_demand_current_use(opportunity):
    store, value = opportunity
    value = _match(store, _concept(store, _reference(store, value)))
    match = value["sourcing_matches"][0]
    value = store.add_quote(value["opportunity_id"], match["match_id"], _quote(),
        expected_revision=value["revision"], request_id="historic-quote")["opportunity"]
    value = store.add_demand_evidence(value["opportunity_id"], {"source": "manual", "summary": "Source observation",
        "source_reference": "Monthly report fixture", "captured_at": datetime.now(timezone.utc).isoformat(),
        "period": "2026-10", "metric": "SEARCH_VOLUME", "value": 100, "data_mode": "observed"},
        expected_revision=value["revision"], request_id="historic-demand")["opportunity"]
    historical = deepcopy({k: value[k] for k in ("references", "concepts", "sourcing_matches", "demand_evidence")})
    value = store.update(value["opportunity_id"], {"keyword": "different use"}, expected_revision=value["revision"])["opportunity"]
    assert all(value[k] == item for k, item in historical.items())
    assert all(value["summary"][k] == 0 for k in ("selected_reference_count", "concept_count", "match_count", "confirmed_quote_count", "demand_record_count"))
    assert value["readiness"]["can_create_research_candidate"] is False
    with pytest.raises(OpportunityError, match="当前范围"):
        _concept(store, value, request_id="stale-references")
    with pytest.raises(OpportunityError, match="旧范围"):
        store.add_quote(value["opportunity_id"], match["match_id"], _quote(), expected_revision=value["revision"], request_id="stale-quote")
    with pytest.raises(OpportunityError, match="当前研究范围"):
        store.add_sourcing_match(value["opportunity_id"], {"concept_version_id": match["concept_version_id"],
            "source": {"kind": "OFFER_URL", "url": match["offer_url"]}}, expected_revision=value["revision"], request_id="stale-match")


def test_concept_versions_and_quote_package_identity_do_not_float(opportunity):
    store, value = opportunity
    value = _concept(store, _reference(store, value))
    initial_version = deepcopy(value["concepts"][0]["versions"][0])
    value = _match(store, value)
    match_id = value["sourcing_matches"][0]["match_id"]
    assert value["sourcing_matches"][0]["offer_url"] == "https://detail.1688.com/offer/12345678.html"
    value = store.add_quote(value["opportunity_id"], match_id, _quote(), expected_revision=value["revision"], request_id="quote-1")["opportunity"]
    value = _concept(store, value, request_id="concept-2", concept_id=value["concepts"][0]["concept_id"], units=4)
    assert value["concepts"][0]["versions"][0] == initial_version
    assert value["sourcing_matches"][0]["concept_version_id"] == initial_version["version_id"]
    assert value["summary"]["confirmed_quote_count"] == 0
    assert find_concept_version(value, initial_version["version_id"])["sales_unit"]["units_per_sale"] == 2
    with pytest.raises(OpportunityError, match="销售单位"):
        store.add_quote(value["opportunity_id"], match_id, _quote(units=4), expected_revision=value["revision"], request_id="wrong-package")


def test_confirmed_quote_requires_real_fields_and_confirmed_match(opportunity):
    store, value = opportunity
    value = _match(store, _concept(store, value), status="proposed")
    match_id = value["sourcing_matches"][0]["match_id"]
    with pytest.raises(OpportunityError): store.add_quote(value["opportunity_id"], match_id, _quote(), expected_revision=value["revision"], request_id="bad")
    with pytest.raises(ValidationError): store.add_quote(value["opportunity_id"], match_id, {"supplier_name": "Factory", "reason": "unknown", "match_confirmed": True}, expected_revision=value["revision"], request_id="bad2")
    value = store.add_quote(value["opportunity_id"], match_id, {"supplier_name": "Factory", "reason": "Awaiting written quote"}, expected_revision=value["revision"], request_id="research")["opportunity"]
    assert value["sourcing_matches"][0]["quotes"][0]["quoted_price"] is None
    assert value["summary"]["confirmed_quote_count"] == 0
    assert value["readiness"]["is_sampling_approved"] is False


@pytest.mark.parametrize("url", ["https://example.com/offer/1.html", "https://detail.1688.com:bad/offer/1.html", "https://secret@detail.1688.com/offer/1.html"])
def test_invalid_supplier_sources_fail_without_mutating(opportunity, url):
    store, value = opportunity
    value = _concept(store, value)
    with pytest.raises(OpportunityError):
        store.add_sourcing_match(value["opportunity_id"], {"concept_version_id": value["concepts"][0]["current_version_id"], "source": {"kind": "OFFER_URL", "url": url}}, expected_revision=value["revision"], request_id="bad-source")
    assert store.get(value["opportunity_id"])["revision"] == value["revision"]


def test_manual_demand_methods_and_rank_are_never_promoted_to_sales(opportunity):
    store, value = opportunity
    base = {"source": "manual", "summary": "Observed source fixture", "source_reference": "Written research source",
            "captured_at": datetime.now(timezone.utc).isoformat(), "period": "2026-10", "value": 10}
    for number, (mode, metric) in enumerate((("unknown", "SEARCH_VOLUME"), ("estimated", "UNITS_SOLD"), ("observed", "SEARCH_FREQUENCY_RANK"))):
        value = store.add_demand_evidence(value["opportunity_id"], {**base, "data_mode": mode, "metric": metric}, expected_revision=value["revision"], request_id=f"e-{number}")["opportunity"]
    assert all(not e["is_demand_evidence"] for e in value["demand_evidence"])
    value = store.add_demand_evidence(value["opportunity_id"], {**base, "data_mode": "observed", "metric": "SEARCH_VOLUME", "value": 0}, expected_revision=value["revision"], request_id="explicit-zero")["opportunity"]
    assert value["demand_evidence"][-1]["value"] == 0
    assert any(gap["code"] == "DEMAND_NOT_SUPPORTED" for gap in value["readiness"]["gaps"])
    assert value["readiness"]["is_sampling_approved"] is False


def test_partial_reference_topics_are_selected_from_archived_original_and_preserved(opportunity):
    from app.services.amazon_official_normalizer import normalize_topics
    store, value = opportunity
    asin = "B000000001"
    value = _reference(store, value, asin)
    raw = {"topics": {"positiveTopics": [{"topic": "Original seal praise", "asinMetrics": {"numberOfMentions": 7}}],
                      "negativeTopics": [{"topic": "Original seal complaint", "asinMetrics": {"numberOfMentions": 3}}]}}
    component = {"status": "available", "entity_type": "asin", "entity_id": asin, "marketplace": "US",
                 "last_success": {"payload": raw, "source_evidence_id": "official-fixture-1", "evidence_version": "v1",
                                  "payload_hash": "fixture-hash", "report_period": [{"start_date": "2026-10-01", "end_date": "2026-10-31"}]}}
    bundle = {"asin": asin, "marketplace": "US", "status": "partial",
              "components": {"item_review_topics": component, "item_review_trends": {"status": "failed"}}}
    bundle["review_topics"] = normalize_topics(bundle["components"], "review")
    bundle["return_topics"] = []
    research = {"snapshot_id": "partial-reference", "operation": "reference_enrichment",
                "scope": opportunity_research_scope(value), "components": {"reference_" + asin: {
                    "status": "partial", "last_success": {"payload": bundle}}}, "references": [], "limitations": []}
    value = store.attach_research_result(value["opportunity_id"], research, expected_revision=value["revision"])
    selection = {"snapshot_id": "partial-reference", "component_key": "reference_" + asin,
                 "collection": "review_topics", "index": 1}
    fields = {"name": "Seal study", "reference_ids": [value["references"][0]["reference_id"]],
              "variant": {"name": "Clear", "attributes": {}}, "sales_unit": {"label": "pair", "units_per_sale": 2}}
    value = store.add_concept(value["opportunity_id"], fields,
                              expected_revision=value["revision"], request_id="old-shape-concept")["opportunity"]
    concept_id = value["concepts"][0]["concept_id"]
    old_version = deepcopy(value["concepts"][0]["versions"][0])
    assert "topic_selections" not in old_version and "topic_evidence" not in old_version
    unchanged = store.add_concept(value["opportunity_id"], fields,
                                  expected_revision=value["revision"], request_id="same-old-shape", concept_id=concept_id)
    assert unchanged["reused"] and unchanged["opportunity"]["revision"] == value["revision"]
    assert unchanged["opportunity"]["concepts"][0]["versions"] == [old_version]
    ui_unchanged = store.add_concept(value["opportunity_id"], {**fields, "topic_selections": []},
                                     expected_revision=value["revision"], request_id="same-old-shape-ui", concept_id=concept_id)
    assert ui_unchanged["reused"] and ui_unchanged["opportunity"]["revision"] == value["revision"]
    assert ui_unchanged["opportunity"]["concepts"][0]["versions"] == [old_version]
    value = store.add_concept(value["opportunity_id"], {**fields, "topic_selections": [selection]},
                              expected_revision=value["revision"], request_id="topic-concept", concept_id=concept_id)["opportunity"]
    concept = value["concepts"][0]
    assert len(concept["versions"]) == 2 and concept["versions"][0] == old_version
    frozen = concept["versions"][-1]["topic_evidence"][0]
    assert frozen["topic"]["topic"] == "Original seal complaint"
    assert frozen["topic"]["entity_type"] == "asin" and frozen["interpretation"] == "RESEARCH_CUE_ONLY"
    assert frozen["topic"]["report_period"][0]["start_date"] == "2026-10-01"
    with pytest.raises(OpportunityError, match="主题身份"):
        store.add_concept(value["opportunity_id"], {**fields, "topic_selections": [{**selection, "topic_id": "forged"}]},
                          expected_revision=value["revision"], request_id="forged", concept_id=concept["concept_id"])
    value = store.add_concept(value["opportunity_id"], {**fields, "differentiation": "New packaging"},
                              expected_revision=value["revision"], request_id="next-version", concept_id=concept["concept_id"])["opportunity"]
    assert value["concepts"][0]["versions"][-1]["topic_evidence"] == [frozen]
    value = store.add_concept(value["opportunity_id"], {**fields, "topic_selections": []},
                              expected_revision=value["revision"], request_id="clear-topics", concept_id=concept["concept_id"])["opportunity"]
    assert value["concepts"][0]["versions"][-1]["topic_evidence"] == []
    assert len(value["concepts"][0]["versions"]) == 4


def test_scope_change_requires_explicit_topic_disposition(opportunity):
    from app.services.amazon_official_normalizer import normalize_topics
    store, value = opportunity
    asin = "B000000001"
    value = _reference(store, value, asin)
    raw = {"topics": {"negativeTopics": [{"topic": "Observed original complaint"}]}}
    component = {"status": "available", "entity_type": "asin", "entity_id": asin, "marketplace": "US",
                 "last_success": {"payload": raw, "source_evidence_id": "evidence-1", "evidence_version": "v1"}}
    bundle = {"asin": asin, "marketplace": "US", "components": {"item_review_topics": component}}
    bundle["review_topics"] = normalize_topics(bundle["components"], "review")
    snapshot = {"snapshot_id": "topic-snapshot", "operation": "reference_enrichment", "scope": opportunity_research_scope(value),
                "components": {"reference_" + asin: {"status": "partial", "last_success": {"payload": bundle}}}, "references": []}
    value = store.attach_research_result(value["opportunity_id"], snapshot, expected_revision=value["revision"])
    fields = {"name": "Seal", "variant": {"name": "Clear", "attributes": {}}, "sales_unit": {"label": "pair", "units_per_sale": 2},
              "reference_ids": [value["references"][0]["reference_id"]]}
    selected = {"snapshot_id": "topic-snapshot", "component_key": "reference_" + asin,
                "collection": "review_topics", "index": 0}
    value = store.add_concept(value["opportunity_id"], {**fields, "topic_selections": [selected]},
                              expected_revision=value["revision"], request_id="concept-topic")["opportunity"]
    concept_id = value["concepts"][0]["concept_id"]
    value = store.update(value["opportunity_id"], {"category": "Office Products"}, expected_revision=value["revision"])["opportunity"]
    with pytest.raises(OpportunityError) as stale:
        store.add_concept(value["opportunity_id"], {**fields, "reference_ids": []}, expected_revision=value["revision"],
                          request_id="scope-implicit", concept_id=concept_id)
    assert stale.value.code == "TOPIC_SCOPE_STALE"
    cleared = store.add_concept(value["opportunity_id"], {**fields, "reference_ids": [], "topic_selections": []},
                                expected_revision=value["revision"], request_id="scope-cleared", concept_id=concept_id)["opportunity"]
    assert cleared["concepts"][0]["versions"][-1]["topic_evidence"] == []


def test_named_import_uses_stored_method_and_values_not_user_overrides(opportunity):
    from app.services.market_import_service import MarketImportStore
    store, value = opportunity
    imports = MarketImportStore(store.path, archive_dir=store.path.parent / "reports")
    record = imports.commit(b'keyword,search_volume,period\nsilicone bags,120,2026-10\n',
        filename="market.csv", import_type="traffic_keywords", keyword="silicone bags",
        report_date=datetime.now(timezone.utc).isoformat(), data_mode="estimated", source_reference="Estimated provider fixture")["record"]
    changed = store.add_demand_evidence(value["opportunity_id"], {
        "source": "market_import", "import_id": record["import_id"], "metric_id": record["available_metrics"][0]["metric_id"],
        "data_mode": "observed", "value": 999999,
    }, expected_revision=value["revision"], request_id="bind-import")["opportunity"]
    evidence = changed["demand_evidence"][0]
    assert evidence["value"] == 120 and evidence["source_type"] == "INFERRED"
    assert evidence["is_demand_evidence"] is False
    wrong = store.create({"keyword": "different keyword"}, request_id="other-opportunity")["opportunity"]
    with pytest.raises(OpportunityError, match="关键词"):
        store.add_demand_evidence(wrong["opportunity_id"], {"source": "market_import", "import_id": record["import_id"],
            "metric_id": record["available_metrics"][0]["metric_id"]}, expected_revision=1, request_id="wrong-scope")


@pytest.mark.asyncio
async def test_http_contract_cas_and_unknown_quote_validation(tmp_path, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from types import SimpleNamespace
    from app.api.v1 import opportunities as opportunity_api
    store = MarketOpportunityStore(tmp_path / "http.sqlite3")
    monkeypatch.setattr(opportunity_api, "market_opportunity_store", store)
    app = FastAPI()
    app.include_router(opportunity_api.router, prefix="/api/v1/opportunities")
    # This fixture checks the HTTP write contract with an isolated owner identity.
    app.dependency_overrides[opportunity_api.require_owner] = lambda: SimpleNamespace(id="fixture-owner")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        created = await client.post("/api/v1/opportunities", json={"request_id": "http-create", "keyword": "silicone bags"})
        assert created.status_code == 200
        value = created.json()["data"]["opportunity"]
        path = "/api/v1/opportunities/" + value["opportunity_id"]
        assert (await client.patch(path, json={"status": "watch"})).status_code == 428
        patched = await client.patch(path, json={"status": "watch"}, headers={"If-Match": '"1"'})
        assert patched.status_code == 200 and patched.json()["data"]["opportunity"]["revision"] == 2
        assert (await client.patch(path, json={"status": "archived"}, headers={"If-Match": "1"})).status_code == 409
        assert (await client.post(path + "/references", json={"request_id": "ref", "asin": "not-an-asin"}, headers={"If-Match": "2"})).status_code == 422
        assert (await client.get(path)).json()["data"]["opportunity"]["status"] == "watch"


@pytest.mark.asyncio
async def test_capture_match_validates_real_history_before_transaction_and_replays_without_lookup(opportunity, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from app.api.v1 import opportunities as opportunity_api
    from app.integrations.scraper_1688_client import scraper_1688
    store, value = opportunity
    value = _concept(store, value)
    monkeypatch.setattr(opportunity_api, "market_opportunity_store", store)
    calls = []
    async def history(task_id):
        calls.append(task_id)
        if task_id.startswith("detail_"):
            return {"run": {"task_id": task_id, "status": "succeeded", "task_type": "enrich",
                    "source_task_id": "fixture_capture" if task_id == "detail_valid" else "different_list",
                    "selected_offer_id": "12345678", "enrichment_section": "detail"},
                    "result": {"source": "real", "captured_at": "2026-12-03T13:13:33Z", "products": [{
                    "offer_id": "12345678", "supplier": {"name": "Fixture supplier"},
                    "price_range": {"min": 10.2, "max": 10.2, "unit": "元", "currency":"CNY"}, "moq": 1,
                    "quote_evidence": {"source": "sku_dom", "moq_explicit": True}}]}}
        return {"run": {"task_id": task_id, "status": "succeeded"},
                "result": {"source": "real", "products": [{"offer_id": "12345678", "title": "Actual fixture offer"}]}}
    monkeypatch.setattr(scraper_1688, "get_crawl_run", history)
    app = FastAPI(); app.include_router(opportunity_api.router, prefix="/api/v1/opportunities")
    payload = {"request_id": "capture-match", "concept_version_id": value["concepts"][0]["current_version_id"],
               "source": {"kind": "CAPTURE", "capture_task_id": "fixture_capture", "offer_id": "12345678"}}
    with pytest.raises(OpportunityError, match="采集记录"):
        store.add_sourcing_match(value["opportunity_id"], payload, expected_revision=value["revision"], request_id="direct-unverified")
    path = "/api/v1/opportunities/" + value["opportunity_id"] + "/sourcing-matches"
    headers = {"If-Match": str(value["revision"])}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        bad = await client.post(path, json={**payload, "request_id": "mismatch", "source": {**payload["source"], "offer_id": "999999"}}, headers=headers)
        assert bad.status_code == 422
        response = await client.post(path, json=payload, headers=headers)
        assert response.status_code == 200
        match = response.json()["data"]["opportunity"]["sourcing_matches"][0]
        assert match["capture_validated"] is True
        assert match["source_evidence"]["title"] == "Actual fixture offer"
        count = len(calls)
        repeated = await client.post(path, json=payload, headers=headers)
        assert repeated.json()["data"]["reused"] is True and len(calls) == count
        revision = {"If-Match": str(response.json()["data"]["opportunity"]["revision"])}
        attachment = {**payload, "request_id": "with-detail",
                      "source": {**payload["source"], "detail_task_id": "detail_wrong"}}
        rejected = await client.post(path, json=attachment, headers=revision)
        assert rejected.status_code == 422
        attachment["source"]["detail_task_id"] = "detail_valid"
        captured = await client.post(path, json=attachment, headers=revision)
        assert captured.status_code == 200, captured.text
        draft = captured.json()["data"]["opportunity"]["sourcing_matches"][-1]
        detail = draft["source_evidence"]["detail_observation"]
        assert (detail["display_price_cny"], detail["moq"], draft["supplier_name"]) == (10.2, 1, "Fixture supplier")
        assert detail["price"] is None and detail["currency"] is None and not detail["tiers"]
        assert detail["observed_at"] == "2026-12-03T13:13:33+00:00"
        assert not draft["quotes"] and not draft["is_supplier_verified"]


def test_confirmed_tier_cannot_cross_supplier_or_be_relabelled(opportunity):
    store, value = opportunity
    op = _match(store, _concept(store, _reference(store, value)))
    oid = op["opportunity_id"]
    mid = op["sourcing_matches"][0]["match_id"]
    with pytest.raises(OpportunityError) as caught:
        store.add_quote(oid, mid, dict(_quote(), supplier_name="Other"), expected_revision=op["revision"], request_id="wrong")
    assert caught.value.code == "QUOTE_SUPPLIER_MISMATCH"
    op = store.add_quote(oid, mid, _quote(), expected_revision=op["revision"], request_id="valid")["opportunity"]
    for name in ("Elsewhere", None):
        with pytest.raises(OpportunityError) as caught:
            store.update_sourcing_match(oid, mid, {"supplier_name": name}, expected_revision=op["revision"])
        assert caught.value.code == "QUOTE_SUPPLIER_MISMATCH"
    assert store.get(oid)["revision"] == op["revision"]


def test_detail_observation_requires_unambiguous_complete_evidence():
    from app.services.sourcing_detail_observation import detail_observation
    run = dict(task_id="detail", source_task_id="list", selected_offer_id="12345",
               enrichment_section="detail", task_type="enrich", status="succeeded")
    offer = dict(offer_id="12345", price_range=dict(min=10, max=20, unit="元"), moq=5,
                 quote_evidence={"source": "sku_dom", "moq_explicit": False})
    result = dict(source="1688", products=[offer], captured_at="2026-12-03T13:13:33Z")
    def check(**kw):
        return detail_observation(dict(run=run, result={**result, **kw}), "detail", "list", "12345")
    assert check()["price"] is None and check()["moq"] is None
    assert not check(products=[offer, offer]) and not check(quality={"partial": True})
    assert not check(source="unknown") and not check(source="mock")


def test_listing_price_does_not_override_selected_sku_and_detail_time():
    from app.services.sourcing_detail_observation import detail_observation
    run = dict(task_id="detail", source_task_id="list", selected_offer_id="12345",
               enrichment_section="detail", task_type="enrich", status="succeeded")
    offer = dict(offer_id="12345", price_range=dict(min=4.38, max=4.38, unit="元", currency="CNY"), moq=1,
                 detail_enrichment=dict(observed_at="2026-12-06T12:01:00Z", source_task_id="list"),
                 quote_evidence=dict(status="listing_only", source="sku_dom", moq_explicit=True))
    result = dict(source="1688", products=[offer], captured_at="2026-12-06T12:00:00Z")
    def check():
        return detail_observation(dict(run=run, result=result), "detail", "list", "12345")
    assert check()["display_price_cny"] == 4.38 and check()["price"] is None
    assert check()["observed_at"] == "2026-12-06T12:01:00+00:00"
    tier = dict(quantity=10, sku_id="abc", unit="套", unit_price=9.5, currency="CNY")
    offer.update(price_tiers=[tier])
    assert not check()["tiers"]
    offer["quote_evidence"]["status"] = "reviewable"
    assert check()["price"] == 9.5 and check()["tiers"] == [tier]
    offer["price_tiers"].append(dict(tier, quantity=50, unit_price=8.5))
    assert len(check()["tiers"]) == 2 and check()["price"] is None
    offer["price_tiers"].append(tier)
    assert not check()["tiers"] and check()["price"] is None
    offer["detail_enrichment"]["source_task_id"] = "other"
    assert check() is None


def test_detail_link_alone_is_not_a_supplier_quote(opportunity):
    store, value = opportunity
    op = _match(store, _concept(store, _reference(store, value)))
    with pytest.raises(OpportunityError) as caught:
        store.add_quote(op["opportunity_id"], op["sourcing_matches"][0]["match_id"],
                        dict(_quote(), quote_reference="1688 商品详情 https://detail.1688.com/offer/12345678.html · 采集 task · 2026-12-06"),
                        expected_revision=op["revision"], request_id="no-supplier-proof")
    assert caught.value.code == "QUOTE_REFERENCE_REQUIRED"
