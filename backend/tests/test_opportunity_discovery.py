import pytest

from app.schemas.opportunity import CoverTarget
from app.services.market_opportunity_service import MarketOpportunityStore, OpportunityError
from app.services.opportunity_discovery import OpportunityDiscovery, amazon_research_jobs
from app.services import opportunity_discovery_jobs as discovery_jobs
from app.services.amazon_research_jobs import ResearchJobError
from test_amazon_market_research import research
from test_opportunity_backup_integration import backup_module


async def test_discovery_reports_unconfigured_amazon_before_attempting_lookup(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(amazon_research_jobs, "_service", SimpleNamespace(client=SimpleNamespace(is_configured=False)))
    with pytest.raises(OpportunityError) as error:
        await OpportunityDiscovery().discover("desk fan", [])
    assert error.value.code == "SP_API_UNCONFIGURED"


async def test_discovery_is_read_before_save_and_keeps_evidence_trace(research):
    _, _, calls, store, _, service, _, _ = research
    count = len(store.list_opportunities())
    result = await OpportunityDiscovery(store, service).discover("Desk Fan", [])
    assert len(calls) == 2
    assert len(store.list_opportunities()) == count
    selected = dict(kind="catalog", result_id=result["result_id"], asins=["B012345678"])
    with pytest.raises(OpportunityError, match="关键词"):
        store.create({"keyword": "different", "selection": selected}, request_id="wrong-scope")
    with pytest.raises(OpportunityError, match="ASIN"):
        store.create({"keyword": "desk fan", "selection": {**selected, "asins": ["B000000000"]}}, request_id="forged")
    saved = store.create({"keyword": "desk fan", "selection": selected}, request_id="save-discovery")
    row = saved["opportunity"]
    assert len(row["references"]) == 1 and row["references"][0]["is_demand_evidence"] is False
    assert row["presentation"]["image"]["url"] == "https://m.media-amazon.com/images/I/synthetic.jpg"
    replay = store.create({"keyword": "desk fan", "selection": selected}, request_id="save-discovery")
    assert replay["reused"] and replay["opportunity"]["opportunity_id"] == row["opportunity_id"]
    backup_module().inspect_database(store.db.path)


async def test_cover_batch_deduplicates_and_refuses_stale_revisions(research):
    _, _, calls, store, first, service, _, _ = research
    other = store.create({"keyword": "other term"}, request_id="other")["opportunity"]
    rows = [store.add_reference(row["opportunity_id"], {"asin": "B012345678"}, expected_revision=row["revision"],
                                request_id="new-ref")["opportunity"] for row in (first, other)]
    targets = [CoverTarget(opportunity_id=row["opportunity_id"], revision=row["revision"]) for row in rows]
    result = await OpportunityDiscovery(store, service).fill_covers(targets)
    assert {row["status"] for row in result.values()} == {"filled"}
    assert len(calls) == 2  # LWA plus one deduplicated Catalog query
    assert calls[-1].url.params["identifiers"] == "B012345678"
    assert all(store.get(row["opportunity_id"])["presentation"]["image"] for row in rows)
    assert set(row["status"] for row in (await OpportunityDiscovery(store, service).fill_covers(targets)).values()) == {"changed"}
    assert len(calls) == 2
    backup_module().inspect_database(store.db.path)


async def test_queued_discovery_is_owner_bound_reusable_and_archivable(research, monkeypatch):
    client, runtime, calls, store, _, service, _, _ = research
    monkeypatch.setattr(discovery_jobs, "integration_runtime", runtime)
    queue = discovery_jobs.OpportunityDiscoveryJobs(store.db.path, store=store, service=service, client=client)
    first = queue.submit_discovery("owner-a", "Desk Fan", [], "lookup-1")
    assert queue.submit_discovery("owner-a", "desk fan", [], "lookup-2")["job_id"] == first["job_id"]
    assert not calls
    with pytest.raises(ResearchJobError, match="NOT_FOUND"):
        queue.get("owner-b", first["job_id"])
    completed = await queue.run_one(first["job_id"])
    assert completed["status"] == "succeeded" and len(calls) == 2
    assert queue.get("owner-a", first["job_id"])["catalog"] == completed["catalog"]
    saved = store.create({"keyword": "desk fan", "selection": {"kind": "catalog",
        "result_id": completed["catalog"]["result_id"], "asins": ["B012345678"]}}, request_id="save-job")
    assert saved["opportunity"]["references"][0]["asin"] == "B012345678"
    later = queue.submit_discovery("owner-a", "desk fan", [], "lookup-cancel")
    assert (await queue.cancel("owner-a", later["job_id"]))["status"] == "cancelled"
    assert await queue.run_one(later["job_id"]) is None
    backup_module().inspect_database(store.db.path)


def test_create_from_report_binds_original_metric_transactionally(tmp_path):
    from datetime import datetime, timedelta, timezone
    from app.services.market_import_service import MarketImportStore
    store = MarketOpportunityStore(tmp_path / "selection.sqlite3")
    report = MarketImportStore(store.db.path, tmp_path / "originals").commit(
        b"keyword,search_volume,period\ndesk fan,44,2026-10\n", filename="traffic.csv", import_type="traffic_keywords",
        keyword="desk fan", report_date=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        data_mode="observed", source_reference="Test report",
    )["record"]
    metric = report["available_metrics"][0]
    result = store.create({"keyword": "desk fan", "selection": {"kind": "report", "import_id": report["import_id"],
                          "metric_id": metric["metric_id"]}}, request_id="file-discovery")["opportunity"]
    assert result["demand_evidence"][0]["metric_snapshot"] == metric
    assert result["demand_evidence"][0]["value"] == 44
    backup_module().inspect_database(store.db.path)
