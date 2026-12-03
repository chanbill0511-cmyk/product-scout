from datetime import datetime, timezone

import httpx
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from app.api.v1.opportunities import router
from app.main import validation_exception_handler
from app.services.market_import_service import MarketImportStore
from app.services.market_opportunity_service import MarketOpportunityStore
from app.services.opportunity_candidate_service import OpportunityCandidateStore
from app.services.opportunity_profit_screen import preview_cost_threshold
from test_opportunity_backup_integration import backup_module
from test_amazon_market_research import research


def test_profit_screen_carries_only_as_research_and_ages_after_context_change(tmp_path):
    path = tmp_path / "selection.sqlite3"
    store = MarketOpportunityStore(path)
    opportunity = store.create({"keyword": "desk fan", "fulfillment": "FBA"}, request_id="create")["opportunity"]
    identity = opportunity["opportunity_id"]
    concept = store.add_concept(identity, {"name": "Small fan", "variant": {"name": "White"},
        "sales_unit": {"label": "unit", "units_per_sale": 1}, "target_price_usd": 24},
        expected_revision=1, request_id="concept")
    version = concept["entity_id"]
    screened = store.save_profit_screen(identity, {"concept_version_id": version, "selling_price": 24,
        "purchase": 20, "shipping": 2, "weight_lb": 1, "size_tier": "standard_large",
        "package": "30 × 16 × 4 cm", "units": 50, "advertising_rate": 0.18,
        "fba_estimate": 5.25, "fba_reference": "Package estimate in test"},
        expected_revision=2, request_id="screen")["opportunity"]
    assert screened["profit_screen_summary"]["base"] < 0
    converted = OpportunityCandidateStore(path).convert(identity, {"concept_version_id": version},
        request_id="candidate", expected_revision=3)
    cost = converted["project"]["sections"]["cost"]
    assert cost["data_policy"]["is_scoring_eligible"] is False
    assert cost["fee_version_meta"]["verification"] == "packaging_estimate"
    assert cost["scenarios"] == screened["profit_screens"][version]["result"]["scenarios"]
    changed = store.update(identity, {"fulfillment": "FBM"}, expected_revision=converted["opportunity"]["revision"])
    assert changed["opportunity"]["profit_screen_summary"]["stale"]
    backup_module().inspect_database(path)


def test_report_monthly_gaps_and_90_day_total_stay_distinct(tmp_path):
    store = MarketOpportunityStore(tmp_path / "selection.sqlite3")
    imports = MarketImportStore(store.db.path, tmp_path / "originals")
    report = imports.commit(b"niche,search_volume,top_asin_click_share,period\ndesk fan,45,42%,2025-11\ndesk fan,55,,2025-09\ndesk fan,120,,last 90 days\n",
        filename="traffic.csv", keyword="desk fan", import_type="traffic_keywords",
        report_date="2025-11-30T12:00:00+00:00", data_mode="observed", source_reference="Test report")["record"]
    opportunity = store.create({"keyword": "desk fan"}, request_id="create")["opportunity"]
    result = store.bind_demand_series(opportunity["opportunity_id"], {"import_id": report["import_id"],
        "metric_id": report["available_metrics"][0]["metric_id"]}, expected_revision=1, request_id="bind")["opportunity"]
    series = result["demand_series"][0]
    assert series["coverage"] == 2
    assert [point["value"] for point in series["monthly"][-3:]] == [55, None, 45]
    assert series["aggregates"][0]["value"] == 120
    share = next(row for row in report["available_metrics"] if row["metric"] == "TOP_ASIN_CLICK_SHARE")
    assert share["value"] == 0.42 and not share["is_scoring_eligible"]
    assert not result["demand_evidence"]
    backup_module().inspect_database(store.db.path)


async def test_scenario_edits_preserve_references_and_scope_change_can_reuse_catalog(research):
    _, _, _, store, opportunity, _, jobs, _ = research
    oid = opportunity["opportunity_id"]
    job = jobs.submit(oid, opportunity["revision"], "catalog_search", {}, request_id="catalog")
    await jobs.run_one(job["job_id"])
    snapshot = jobs.result(oid, job["job_id"])
    current = store.get(oid)
    ref = store.add_reference(oid, {"asin": "B012345678", "research_result_id": snapshot["snapshot_id"]},
                              expected_revision=current["revision"], request_id="reference")
    updated = store.update(oid, {"user_scenario": "Home office", "recommendation_reason": "A compact layout"},
                           expected_revision=ref["opportunity"]["revision"])["opportunity"]
    assert updated["research_scope"] == current["research_scope"]
    assert updated["summary"]["reference_count"] == 1
    edited = store.update(oid, {"keyword": "Compact desk fan"}, expected_revision=updated["revision"])["opportunity"]
    assert edited["summary"]["reference_count"] == 0
    payload = {"reference_id": ref["entity_id"]}
    resumed = store.reuse_historical_reference(oid, payload, expected_revision=edited["revision"], request_id="reuse")
    assert resumed["opportunity"]["summary"]["reference_count"] == 1
    assert resumed["opportunity"]["references"][0]["evidence_history"][0]["scope"] == current["research_scope"]
    assert store.reuse_historical_reference(oid, payload, expected_revision=edited["revision"], request_id="reuse")["reused"]
    backup_module().inspect_database(store.db.path)


def test_purchase_badge_and_qualitative_observation_do_not_qualify_as_sales(tmp_path):
    store = MarketOpportunityStore(tmp_path / "selection.sqlite3")
    opportunity = store.create({"keyword": "cable bag"}, request_id="create")["opportunity"]
    oid = opportunity["opportunity_id"]
    store.add_reference(oid, {"asin": "B012345678"}, expected_revision=1, request_id="ref")
    badge = store.add_demand_evidence(oid, {"source": "amazon_badge", "captured_at": datetime.now(timezone.utc),
        "amazon_badge": {"asin": "b012345678", "label": "1k+", "regular_price_usd": 20.99, "member_price_usd": 18.99}},
        expected_revision=2, request_id="badge")["opportunity"]
    recorded = badge["demand_evidence"][0]
    assert recorded["amazon_badge"]["label"] == "1K+" and recorded["source_type"] == "OBSERVED"
    assert recorded["source_reference"] == "https://www.amazon.com/dp/B012345678"
    assert recorded["value"] is None and not recorded["is_demand_evidence"]
    manual = store.add_demand_evidence(oid, {"source": "manual", "data_mode": "observed", "summary": "Qualitative note",
        "captured_at": datetime.now(timezone.utc), "period": "One month", "source_reference": "Observed detail page"},
        expected_revision=3, request_id="qualitative")["opportunity"]
    assert not manual["demand_evidence"][1]["is_demand_evidence"]
    backup_module().inspect_database(store.db.path)


def test_cost_threshold_can_be_checked_before_supplier_quotes(tmp_path):
    store = MarketOpportunityStore(tmp_path / "selection.sqlite3")
    value = store.create({"keyword": "desk fan", "fulfillment": "FBA"}, request_id="create")["opportunity"]
    common = {"selling_price": 24, "weight_lb": 1, "size_tier": "standard_large", "package": "12 × 8 × 4 cm",
              "units": 30, "advertising_rate": 0.18, "fba_estimate": 4.25, "fba_reference": "Packaging estimate", "duty_rate": 0.10}
    preview = preview_cost_threshold(value, common)
    assert preview["fba_fee"] == 4.25 and preview["limit"] > 0
    assert store.get(value["opportunity_id"])["revision"] == 1
    saved = store.save_profit_screen(value["opportunity_id"], {**common, "purchase": 4, "shipping": 2,
        "supplier_moq": 20, "quote_basis": "Supplier trial quote"}, expected_revision=1, request_id="screen")["opportunity"]
    screen = saved["profit_screens"]["draft"]
    assert screen["result"]["stress_test"]["landed_cost_per_unit"] == 6.60
    assert screen["result"]["stress_test"]["max_landed_cost_at_10pct_margin"] == preview["limit"]
    assert screen["supplier_moq"] == 20 and screen["quote_basis"] == "Supplier trial quote"


async def test_cost_threshold_survives_save_and_projection_without_scenario(tmp_path, monkeypatch):
    from app.api.v1 import opportunities
    from app.services.candidate_project_service import CandidateProjectStore

    path = tmp_path / "selection.sqlite3"
    store = MarketOpportunityStore(path)
    monkeypatch.setattr(opportunities, "market_opportunity_store", store)
    value = store.create({"keyword": "desk organizer", "fulfillment": "FBA"}, request_id="create")["opportunity"]
    identity = value["opportunity_id"]
    concept = store.add_concept(identity, {"name": "Desk organizer", "variant": {"name": "Black"},
        "sales_unit": {"label": "unit", "units_per_sale": 1}, "target_price_usd": 24},
        expected_revision=1, request_id="concept")
    version = concept["entity_id"]
    payload = {"request_id": "save-threshold", "concept_version_id": version, "selling_price": 24, "weight_lb": 1,
        "size_tier": "standard_large", "package": "12 × 8 × 4 cm", "units": 30, "advertising_rate": 0.18}
    app = FastAPI()
    app.include_router(router, prefix="/opportunities")
    endpoint = f"/opportunities/{identity}/profit-screen/threshold/save"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(endpoint, json=payload)).status_code == 428
        response = await client.post(endpoint, json=payload, headers={"If-Match": "2"})
        assert response.status_code == 200, response.text
        opportunity = response.json()["data"]["opportunity"]
        retried = await client.post(endpoint, json=payload, headers={"If-Match": "2"})
        assert retried.status_code == 200 and retried.json()["data"]["reused"]
    reference = opportunity["profit_threshold_views"][version]
    assert reference["package"] == payload["package"] and reference["weight_lb"] == 1
    assert reference["limit"] > 0 and reference["fee_version"] and reference["missing"] and not reference["stale"]
    assert not opportunity.get("profit_screens")
    converted = OpportunityCandidateStore(path).convert(identity, {"concept_version_id": version},
        request_id="candidate", expected_revision=opportunity["revision"])
    candidates = CandidateProjectStore(path)
    project = candidates.get(converted["project"]["project_id"])
    assert project["opportunity_cost_threshold"] == reference
    assert not project["sections"].get("cost", {}).get("scenarios")
    store.update(identity, {"fulfillment": "FBM"}, expected_revision=converted["opportunity"]["revision"])
    assert candidates.get(project["project_id"])["opportunity_cost_threshold"]["stale"]
    backup_module().inspect_database(path)


async def test_invalid_observation_returns_displayable_422():
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.include_router(router, prefix="/opportunities")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/opportunities/test/demand-evidence", headers={"If-Match": "1"},
            json={"request_id": "bad-badge", "source": "amazon_badge", "amazon_badge": {"asin": "B012345678", "label": "500+"}})
    assert response.status_code == 422
    assert "观测日期" in response.json()["error"]["details"][0]["msg"]
