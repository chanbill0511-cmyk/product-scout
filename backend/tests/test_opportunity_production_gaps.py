from app.services.market_import_service import MarketImportStore
from app.services.market_opportunity_service import MarketOpportunityStore
from app.services.opportunity_candidate_service import OpportunityCandidateStore
from test_opportunity_backup_integration import backup_module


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
