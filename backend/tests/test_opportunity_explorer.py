from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone

import pytest
import httpx

from app.main import app
from app.services.amazon_official_evidence_service import (
    AmazonOfficialEvidenceService,
    build_official_followup_tasks,
)
from app.services.candidate_project_service import CandidateProjectStore
from app.services.opportunity_explorer_service import (
    parse_opportunity_explorer_report,
    preview_opportunity_explorer_report,
)
from app.integrations.sp_api import SPAPIClient


def _official_csv() -> bytes:
    return (
        "Niche ID,Niche Name,Search Term,Search Volume,Search Volume Growth,"
        "Conversion Rate,Product Count,Competition Saturation,Unmet Demand,AI Summary,Report Date,ASIN,Browse Node ID\n"
        "N-1,Insulated Bottle,water bottle,12000,18%,8%,420,62%,leak proof lid,"
        "Customers seek easier cleaning,2026-07-20,B012345678,12345\n"
        "N-1,Insulated Bottle,insulated bottle,8000,12%,9%,420,62%,dishwasher safe,"
        "Customers seek easier cleaning,2026-07-20,B012345678,12345\n"
    ).encode()


def test_opportunity_explorer_archive_is_atomic(tmp_path, monkeypatch):
    import app.services.opportunity_explorer_service as opportunity_module

    original_replace = opportunity_module.os.replace
    writes = []

    def fail_replace(temporary, archive):
        assert temporary.parent == archive.parent
        assert temporary.read_bytes() == _official_csv()
        assert not archive.exists()
        writes.append(temporary)
        raise OSError("archive replacement failed")

    with monkeypatch.context() as patch:
        patch.setattr(opportunity_module.os, "replace", fail_replace)
        with pytest.raises(OSError, match="archive replacement failed"):
            parse_opportunity_explorer_report(
                _official_csv(), filename="opportunity.csv", project_id="fixture", marketplace="US", archive_dir=tmp_path,
            )
    assert writes and all(not path.exists() for path in writes)
    assert list(tmp_path.rglob("*.csv")) == []
    assert opportunity_module.os.replace is original_replace
    snapshot = parse_opportunity_explorer_report(
        _official_csv(), filename="opportunity.csv", project_id="fixture", marketplace="US", archive_dir=tmp_path,
    )
    assert (tmp_path / "fixture" / Path(snapshot["raw_archive_path"]).name).read_bytes() == _official_csv()


def test_opportunity_explorer_report_is_versioned_and_ai_text_is_not_scored(tmp_path):
    snapshot = parse_opportunity_explorer_report(
        _official_csv(),
        filename="opportunity.csv",
        project_id="project-1",
        marketplace="US",
        archive_dir=tmp_path,
    )

    assert snapshot["source_type"] == "AMAZON_OPPORTUNITY_EXPLORER_EXPORT"
    assert snapshot["metrics"]["search_volume"] == 20000
    assert snapshot["unmet_demand"] == ["leak proof lid", "dishwasher safe"]
    assert snapshot["related_asins"] == ["B012345678"]
    assert snapshot["browse_node_ids"] == ["12345"]
    assert snapshot["amazon_ai_summaries"] == ["Customers seek easier cleaning"]
    assert snapshot["score"]["total"] is not None
    assert all(
        component["evidence"] != "ai_summary"
        for component in snapshot["score"]["components"].values()
    )
    assert snapshot["raw_archive_path"].endswith(".csv")
    assert snapshot["raw_file_hash"].startswith("sha256:")


def test_report_preview_exposes_mapping_before_import():
    preview = preview_opportunity_explorer_report(
        _official_csv(),
        filename="opportunity.csv",
    )
    assert preview["ready"] is True
    assert preview["detected_mapping"]["search_volume"] == "Search Volume"
    assert preview["row_count"] == 2
    assert len(preview["sample_rows"]) == 2


@pytest.mark.asyncio
async def test_sp_api_429_uses_retry_after_without_mock_fallback(monkeypatch):
    client = SPAPIClient()
    client._configured = True
    calls = 0
    delays = []

    async def fake_request(method, path, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            request = httpx.Request(method, f"https://example.test{path}")
            response = httpx.Response(429, request=request, headers={"Retry-After": "0.2"})
            raise httpx.HTTPStatusError("rate limited", request=request, response=response)
        return {"payload": "official"}

    async def fake_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(client, "_request", fake_request)
    monkeypatch.setattr("app.integrations.sp_api.asyncio.sleep", fake_sleep)
    try:
        result = await client._official_request("GET", "/customerFeedback/test")
    finally:
        await client._client.aclose()

    assert result == {"payload": "official"}
    assert calls == 2
    assert delays == [0.2]


def test_return_topics_are_not_positive_score_and_require_qc_closure(tmp_path):
    content = (
        "Niche Name,Search Volume,Competition Saturation,Return Topic,Report Date\n"
        "Bottle,10000,45%,leaking lid,2026-07-20\n"
    ).encode()
    snapshot = parse_opportunity_explorer_report(
        content,
        filename="returns.csv",
        project_id="return-project",
        marketplace="US",
        archive_dir=tmp_path / "archives",
    )
    assert "review_improvement" not in snapshot["score"]["components"]
    assert snapshot["return_risk"]["score_effect"] == 0
    assert snapshot["return_risk"]["status"] == "review_required"

    store = CandidateProjectStore(tmp_path / "return-candidates.sqlite3")
    project = store.create({"name": "Bottle", "target_market": "US"})
    project = store.add_opportunity_explorer_snapshot(project["project_id"], snapshot)
    qc_task = next(task for task in project["tasks"] if task["type"] == "QC")
    assert project["assessment"]["amazon_official_gate"]["checks"]["return_risk_review"]["status"] == "failed"
    project = store.update_task(project["project_id"], qc_task["task_id"], {"status": "DONE"})
    assert project["assessment"]["amazon_official_gate"]["checks"]["return_risk_review"]["status"] == "passed"


def test_duplicate_report_is_not_appended_and_gate_uses_official_snapshot(tmp_path):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    project, _ = store.create_from_source(
        {"name": "Bottle", "keyword": "water bottle", "target_market": "US"},
        {"kind": "OFFER_URL", "offer_id": "123456", "offer_url": "https://detail.1688.com/offer/123456.html"},
        {"name": "500mL", "attributes": {}}, {"label": "box", "units_per_sale": 1},
    )
    snapshot = parse_opportunity_explorer_report(
        _official_csv(),
        filename="opportunity.csv",
        project_id=project["project_id"],
        marketplace="US",
        archive_dir=tmp_path / "archives",
    )
    store.add_opportunity_explorer_snapshot(project["project_id"], snapshot)
    store.add_opportunity_explorer_snapshot(project["project_id"], snapshot)
    project = store.add_supplier_confirmation(project["project_id"], {
        "supplier_name": "Factory A",
        "role": "PRIMARY",
        "match_confirmed": True,
        "quoted_price": 5,
        "quote_currency": "CNY",
        "sku_id": "fixture-SKU", "quantity_min": 100, "freight_terms": "excluded", "quote_source": "supplier_written",
        "quote_reference": "Written supplier quote fixture",
        "quoted_at": datetime.now(timezone.utc).isoformat(),
        "variant": "500mL",
        "quote_sales_unit": {"label": "box", "units_per_sale": 1},
        "moq": 100,
        "reason": "材质尺寸包装均已确认",
    })
    project = store.update(project["project_id"], {
        "sections": {
            "cost": {
                "scenarios": {
                    "pessimistic": {"profit_margin_pct": 8},
                    "base": {"profit_margin_pct": 18},
                    "optimistic": {"profit_margin_pct": 25},
                },
                "first_order": {
                    "budget": 2000,
                    "moq": 100,
                    "suggested_order_units": 100,
                    "budget_shortfall": 0,
                },
                "calculated_at": datetime.now(timezone.utc).isoformat(),
            },
        },
    })

    assert len(project["amazon_official"]["opportunity_explorer_snapshots"]) == 1
    gate = project["assessment"]["amazon_official_gate"]
    assert gate["checks"]["amazon_demand"]["status"] == "passed"
    assert gate["checks"]["supplier_match"]["status"] == "passed"
    assert gate["checks"]["supplier_freshness"]["status"] == "passed"
    assert gate["checks"]["pessimistic_profit"]["status"] == "missing"
    assert gate["checks"]["cost_freshness"]["status"] == "passed"
    assert gate["checks"]["cash_pressure"]["status"] == "missing"
    assert gate["checks"]["formal_cost"]["status"] == "missing"
    assert gate["passed"] is False


def test_metrics_only_opportunity_explorer_score_does_not_satisfy_competition_gate(tmp_path):
    content = (
        "Niche Name,Search Volume,Conversion Rate,Product Count,Competition Saturation,Unmet Demand,Report Date\n"
        "Bottle,12000,8%,420,100%,,2026-11-20\n"
    ).encode()
    snapshot = parse_opportunity_explorer_report(
        content,
        filename="metrics-only.csv",
        project_id="metrics-only-project",
        marketplace="US",
        archive_dir=tmp_path / "archives",
    )
    assert snapshot["unmet_demand"] == []
    assert "demand_gap" in snapshot["score"]["components"]
    assert "competition_accessibility" in snapshot["score"]["components"]

    store = CandidateProjectStore(tmp_path / "metrics-only-candidates.sqlite3")
    project = store.create({"name": "Bottle", "keyword": "water bottle", "target_market": "US"})
    project = store.add_opportunity_explorer_snapshot(project["project_id"], snapshot)

    gate = project["assessment"]["amazon_official_gate"]
    assert gate["checks"]["amazon_demand"]["status"] == "passed"
    assert gate["checks"]["amazon_gap_or_competition"]["status"] == "missing"


def test_explicit_opportunity_explorer_unmet_demand_satisfies_competition_gate(tmp_path):
    content = (
        "Niche Name,Search Volume,Competition Saturation,Unmet Demand,Report Date\n"
        "Bottle,12000,100%,leak proof lid,2026-11-20\n"
    ).encode()
    snapshot = parse_opportunity_explorer_report(
        content,
        filename="unmet-demand.csv",
        project_id="unmet-demand-project",
        marketplace="US",
        archive_dir=tmp_path / "archives",
    )
    assert snapshot["unmet_demand"] == ["leak proof lid"]

    store = CandidateProjectStore(tmp_path / "unmet-demand-candidates.sqlite3")
    project = store.create({"name": "Bottle", "keyword": "water bottle", "target_market": "US"})
    project = store.add_opportunity_explorer_snapshot(project["project_id"], snapshot)

    gate = project["assessment"]["amazon_official_gate"]
    assert gate["checks"]["amazon_demand"]["status"] == "passed"
    assert gate["checks"]["amazon_gap_or_competition"]["status"] == "passed"


def test_official_pain_points_generate_spec_inquiry_and_inspection_tasks():
    tasks = build_official_followup_tasks({
        "snapshot_id": "feedback-1",
        "review_topics": [{"topic": "lid is difficult to clean", "mentions": 18, "sentiment": "negative"}],
        "return_topics": [],
        "listing_requirements": [],
    })

    assert {task["type"] for task in tasks} == {"PRODUCT_SPEC", "SUPPLIER_INQUIRY", "QC"}
    assert {task["details"]["deliverable"] for task in tasks} == {
        "product_requirement",
        "supplier_question",
        "inspection_check",
    }


def test_gate_blocks_wrong_market_stale_cost_and_cash_shortfall(tmp_path):
    store = CandidateProjectStore(tmp_path / "gated-candidates.sqlite3")
    project = store.create({"name": "Bottle", "keyword": "water bottle", "target_market": "US"})
    snapshot = parse_opportunity_explorer_report(
        _official_csv(),
        filename="opportunity.csv",
        project_id=project["project_id"],
        marketplace="UK",
        archive_dir=tmp_path / "archives",
    )
    store.add_opportunity_explorer_snapshot(project["project_id"], snapshot)
    store.add_supplier_confirmation(project["project_id"], {
        "supplier_name": "Factory A",
        "role": "PRIMARY",
        "match_confirmed": True,
        "quoted_price": 72,
        "moq": 100,
        "reason": "规格匹配",
    })
    project = store.update(project["project_id"], {
        "sections": {
            "cost": {
                "purchase_cost": 20,
                "scenarios": {"pessimistic": {"profit_margin_pct": 8}},
                "first_order": {
                    "budget": 10,
                    "moq": 100,
                    "suggested_order_units": 0,
                    "budget_shortfall": 990,
                    "budget_status": "insufficient",
                },
                "calculated_at": (datetime.now(timezone.utc) - timedelta(days=31)).isoformat(),
            },
        },
    })

    gate = project["assessment"]["amazon_official_gate"]
    assert gate["passed"] is False
    assert gate["checks"]["amazon_demand"]["status"] == "failed"
    assert gate["checks"]["cost_freshness"]["status"] == "failed"
    assert gate["checks"]["cash_pressure"]["status"] == "failed"
    conflict_types = {item["type"] for item in gate["conflicts"]}
    assert "MARKETPLACE_MISMATCH" in conflict_types


@pytest.mark.asyncio
async def test_customer_feedback_uses_separate_weekly_asin_and_browse_node_cache(tmp_path, monkeypatch):
    calls = {"catalog": 0, "feedback": [], "definition": 0}

    class FakeSPAPI:
        credential_scope = "test-account"

        async def get_catalog_item_official(self, asin, marketplace_id):
            calls["catalog"] += 1
            return {"payload": {}, "asin": asin, "marketplace_id": marketplace_id}

        async def get_customer_feedback_component_official(self, operation, *, marketplace_id, entity_id):
            calls["feedback"].append((operation, entity_id))
            return {
                "asin" if operation.startswith("item_") else "browseNodeId": entity_id,
                "marketplaceId": marketplace_id,
                "topics": {"negativeTopics": [{"topic": "leak", "asinMetrics": {"numberOfMentions": 12}}]} if operation.startswith("item_") else [{"topic": "leak", "browseNodeMetrics": {"occurrencePercentage": 12}}],
                "dateRange": {"startDate": "2026-07-01", "endDate": "2026-07-07"},
            }

        async def get_product_type_definition_official(self, product_type, marketplace_id):
            calls["definition"] += 1
            return {"payload": {"schema": {"link": {"resource": "https://synthetic.invalid"}, "checksum": "synthetic"}}}

        async def download_product_type_schema(self, descriptor, *, marketplace_id):
            return {"required": ["item_name"], "properties": {}}

    import app.services.amazon_official_evidence_service as module

    monkeypatch.setattr(module, "sp_api", FakeSPAPI())
    service = AmazonOfficialEvidenceService(tmp_path / "cache.json")
    first = await service.refresh(
        asin="B012345678",
        marketplace="US",
        browse_node_id="12345",
        product_type="BOTTLE",
    )
    second = await service.refresh(
        asin="B012345678",
        marketplace="US",
        browse_node_id="12345",
        product_type="BOTTLE",
    )
    forced = await service.refresh(
        asin="B012345678",
        marketplace="US",
        browse_node_id="12345",
        product_type="BOTTLE",
        force_refresh=True,
    )
    second_account = await service.refresh(
        asin="B012345678",
        marketplace="US",
        seller_account_alias="account-b",
        browse_node_id="12345",
        product_type="BOTTLE",
    )

    expected = [
        ("item_review_topics", "B012345678"), ("item_review_trends", "B012345678"),
        ("browse_node_review_topics", "12345"), ("browse_node_review_trends", "12345"),
        ("browse_node_return_topics", "12345"), ("browse_node_return_trends", "12345"),
    ]
    assert calls["feedback"] == expected * 2
    assert calls["catalog"] == 3
    assert calls["definition"] == 3
    assert first["cache_hits"]["customer_feedback_asin"] is False
    assert first["cache_hits"]["customer_feedback_browse_node"] is False
    assert second["cache_hits"]["customer_feedback_asin"] is True
    assert second["cache_hits"]["customer_feedback_browse_node"] is True
    assert forced["cache_hits"]["customer_feedback_asin"] is True
    assert forced["cache_hits"]["customer_feedback_browse_node"] is True
    assert second_account["cache_hits"]["customer_feedback_asin"] is False
    assert second_account["cache_hits"]["customer_feedback_browse_node"] is False
    assert second_account["seller_account_alias"] == "account-b"
    assert second["customer_feedback"]["refresh_interval_days"] == 7
    assert first["customer_feedback"]["next_refresh_at"] == second["customer_feedback"]["next_refresh_at"]
    assert first["customer_feedback"]["next_refresh_at"] == forced["customer_feedback"]["next_refresh_at"]
    assert second["customer_feedback"]["report_periods"][0]["start_date"] == "2026-07-01"


@pytest.mark.asyncio
async def test_customer_feedback_supports_browse_node_without_asin(tmp_path, monkeypatch):
    calls = []

    class FakeSPAPI:
        credential_scope = "test-account"

        async def get_customer_feedback_component_official(self, operation, *, marketplace_id, entity_id):
            calls.append((operation, entity_id))
            return {"browseNodeId": entity_id, "marketplaceId": marketplace_id,
                    "topics": [{"topic": "wrong size", "browseNodeMetrics": {"occurrencePercentage": 8}}]}

    import app.services.amazon_official_evidence_service as module

    monkeypatch.setattr(module, "sp_api", FakeSPAPI())
    service = AmazonOfficialEvidenceService(tmp_path / "node-only.db")
    first = await service.refresh(
        asin="",
        marketplace="DE",
        seller_account_alias="account-de",
        browse_node_id="54321",
    )
    second = await service.refresh(
        asin="",
        marketplace="DE",
        seller_account_alias="account-de",
        browse_node_id="54321",
    )

    assert calls == [(operation, "54321") for operation in ("browse_node_review_topics", "browse_node_review_trends", "browse_node_return_topics", "browse_node_return_trends")]
    assert first["catalog"] is None
    assert first["customer_feedback"]["browse_node_id"] == "54321"
    assert first["return_topics"][0]["topic"] == "wrong size"
    assert second["cache_hits"]["customer_feedback_browse_node"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrent_edit", [False, True])
async def test_weekly_scheduler_refreshes_only_previously_queried_due_projects(tmp_path, monkeypatch, concurrent_edit):
    store = CandidateProjectStore(tmp_path / "scheduled-candidates.sqlite3")
    due = store.create({"name": "Due", "asin": "B0DUE12345", "target_market": "US"})
    not_due = store.create({"name": "Not due", "asin": "B0FRESH123", "target_market": "US"})
    untouched = store.create({"name": "Never queried", "asin": "B0NEW12345", "target_market": "US"})
    store.add_amazon_api_snapshot(due["project_id"], {
        "snapshot_id": "old-api",
        "asin": "B0DUE12345",
        "marketplace": "US",
        "captured_at": "2026-01-01T00:00:00+00:00",
        "customer_feedback": {
            "refresh_interval_days": 7,
            "next_refresh_at": "2026-01-08T00:00:00+00:00",
        },
        "review_topics": [],
        "return_topics": [],
        "listing_requirements": [],
        "status": "complete",
    })
    store.add_amazon_api_snapshot(not_due["project_id"], {
        "snapshot_id": "fresh-feedback-old-bundle",
        "asin": "B0FRESH123",
        "marketplace": "US",
        # 即使 bundle 看起来很旧，也必须以 Feedback 自身到期时间为准。
        "captured_at": "2026-01-01T00:00:00+00:00",
        "customer_feedback": {
            "refresh_interval_days": 7,
            "next_refresh_at": "2099-01-01T00:00:00+00:00",
        },
        "review_topics": [],
        "return_topics": [],
        "listing_requirements": [],
        "status": "complete",
    })

    calls = []

    class FakeOfficialService:
        async def refresh(self, **kwargs):
            calls.append(kwargs)
            if concurrent_edit:
                store.update(due["project_id"], {"name": "Edited during refresh"}, expected_revision=2)
            return {
                "snapshot_id": "new-api",
                "asin": kwargs["asin"],
                "marketplace": kwargs["marketplace"],
                "captured_at": datetime.now(timezone.utc).isoformat(),
                "customer_feedback": {"refresh_interval_days": 7},
                "review_topics": [],
                "return_topics": [],
                "listing_requirements": [],
                "status": "complete",
            }

    import app.services.candidate_project_service as candidate_module
    import app.services.amazon_refresh_jobs as jobs_module
    from app.services.amazon_refresh_jobs import AmazonRefreshJobs
    from app.core import scheduler
    from app.services.integration_runtime_service import AMAZON_SP, IntegrationRuntime

    monkeypatch.setattr(candidate_module, "candidate_project_store", store)
    jobs = AmazonRefreshJobs(tmp_path / "jobs.sqlite3", project_store=store,
        evidence_service=FakeOfficialService(), sp_client=SimpleNamespace(credential_scope="test"))
    monkeypatch.setattr(jobs_module, "amazon_refresh_jobs", jobs)
    runtime = IntegrationRuntime(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(scheduler, "integration_runtime", runtime)
    assert not (await scheduler.refresh_due_amazon_feedback())["due"] and not calls
    runtime.update_policy(AMAZON_SP, {
        "enabled": True, "daily_limit": 10, "scheduled_enabled": True,
        "scheduled_project_ids": [item["project_id"] for item in (due, not_due, untouched)],
    }, expected_revision=0)
    result = await scheduler.refresh_due_amazon_feedback()
    assert not calls  # Scheduler only submits durable work.
    assert result["due"] == [due["project_id"]]
    [queued] = result["queued"]
    again = await scheduler.refresh_due_amazon_feedback()
    assert again["queued"][0]["job_id"] == queued["job_id"] and again["queued"][0]["reused"]
    completed = await jobs.run_one(queued["job_id"])
    if concurrent_edit:
        assert completed["job"]["status"] == "conflict"
        assert completed["result"]["snapshot_id"] == "new-api"
        saved = store.get(due["project_id"])
        assert saved["name"] == "Edited during refresh"
        assert saved["amazon_official"]["active_api_snapshot_id"] == "old-api"
    else:
        assert completed["job"]["status"] == "succeeded"
        assert completed["job"]["binding_status"] == "bound"
    assert not_due["project_id"] not in result["due"]
    assert untouched["project_id"] not in result["due"]
    assert calls[0]["force_refresh"] is False


@pytest.mark.asyncio
async def test_candidate_api_previews_imports_and_dedupes_official_report(tmp_path, monkeypatch):
    from app.api.v1 import candidates
    import app.services.opportunity_explorer_service as opportunity_module

    store = CandidateProjectStore(tmp_path / "api-candidates.sqlite3")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(opportunity_module, "DEFAULT_ARCHIVE_DIR", tmp_path / "api-archives")
    project = store.create({"name": "Bottle", "keyword": "water bottle", "target_market": "US"})
    transport = httpx.ASGITransport(app=app)
    files = {"file": ("opportunity.csv", _official_csv(), "text/csv")}

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        preview = await client.post(
            f"/api/v1/candidates/{project['project_id']}/opportunity-explorer/preview",
            files=files,
        )
        imported = await client.post(
            f"/api/v1/candidates/{project['project_id']}/opportunity-explorer/import",
            headers={"If-Match": str(project["revision"])},
            files=files,
            data={"marketplace": "US", "report_date": "2026-07-20"},
        )
        duplicate = await client.post(
            f"/api/v1/candidates/{project['project_id']}/opportunity-explorer/import",
            headers={"If-Match": str(imported.json()["data"]["project"]["revision"])},
            files=files,
            data={"marketplace": "US", "report_date": "2026-07-20"},
        )
        snapshot_id = imported.json()["data"]["snapshot"]["snapshot_id"]
        raw = await client.get(
            f"/api/v1/candidates/{project['project_id']}/opportunity-explorer/{snapshot_id}/raw"
        )

    assert preview.status_code == 200
    assert preview.json()["data"]["ready"] is True
    assert imported.status_code == 200
    assert imported.json()["data"]["duplicate"] is False
    assert duplicate.json()["data"]["duplicate"] is True
    assert raw.status_code == 200
    assert raw.content == _official_csv()
    saved = store.get(project["project_id"])
    assert len(saved["amazon_official"]["opportunity_explorer_snapshots"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrent_edit", [False, True])
async def test_opportunity_import_auto_supplements_official_api_when_configured(tmp_path, monkeypatch, concurrent_edit):
    from app.api.v1 import candidates
    import app.integrations.sp_api as sp_api_module
    import app.services.opportunity_explorer_service as opportunity_module

    store = CandidateProjectStore(tmp_path / "auto-candidates.sqlite3")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(opportunity_module, "DEFAULT_ARCHIVE_DIR", tmp_path / "auto-archives")
    monkeypatch.setattr(sp_api_module.sp_api, "_configured", True)
    project = store.create({
        "name": "Bottle",
        "keyword": "water bottle",
        "target_market": "US",
        "seller_account_alias": "account-a",
    })
    calls = []

    class FakeOfficialService:
        async def refresh(self, **kwargs):
            calls.append(kwargs)
            if concurrent_edit:
                store.update(project["project_id"], {"name": "Edited during import"}, expected_revision=2)
            return {
                "snapshot_id": "auto-api",
                "asin": kwargs["asin"],
                "marketplace": kwargs["marketplace"],
                "seller_account_alias": kwargs["seller_account_alias"],
                "captured_at": datetime.now(timezone.utc).isoformat(),
                "customer_feedback": {"refresh_interval_days": 7},
                "review_topics": [],
                "return_topics": [],
                "listing_requirements": [],
                "status": "complete",
            }

    from app.services.amazon_refresh_jobs import AmazonRefreshJobs
    from app.services.integration_runtime_service import IntegrationRuntime, AMAZON_SP
    import app.services.integration_runtime_service as runtime_module
    runtime = IntegrationRuntime(tmp_path / "runtime.sqlite3")
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 10}, expected_revision=0)
    monkeypatch.setattr(runtime_module, "integration_runtime", runtime)
    jobs = AmazonRefreshJobs(tmp_path / "jobs.sqlite3", project_store=store,
        evidence_service=FakeOfficialService(), sp_client=SimpleNamespace(credential_scope="test"))
    monkeypatch.setattr(candidates, "amazon_refresh_jobs", jobs)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            f"/api/v1/candidates/{project['project_id']}/opportunity-explorer/import",
            headers={"If-Match": str(project["revision"])},
            files={"file": ("opportunity.csv", _official_csv(), "text/csv")},
            data={"marketplace": "US", "seller_account_alias": "account-a"},
        )
    assert response.status_code == 200, response.text
    assert not calls
    refresh = response.json()["data"]["official_refresh"]
    assert refresh["status"] == "queued" and refresh["inferred_asin"] is True
    saved = store.get(project["project_id"])
    assert saved["asin"] == "B012345678" and saved["revision"] == 2
    assert len(saved["amazon_official"]["opportunity_explorer_snapshots"]) == 1
    assert not saved["amazon_official"]["api_snapshots"]
    completed = await jobs.run_one(refresh["job_id"])
    assert completed["result"]["snapshot_id"] == "auto-api"
    if concurrent_edit:
        assert completed["job"]["status"] == "conflict"
        saved = store.get(project["project_id"])
        assert saved["name"] == "Edited during import"
        assert len(saved["amazon_official"]["opportunity_explorer_snapshots"]) == 1
        assert not saved["amazon_official"]["api_snapshots"]
    else:
        assert completed["job"]["status"] == "succeeded"
        assert completed["project"]["amazon_official"]["api_snapshots"][0]["snapshot_id"] == "auto-api"
    assert len(calls) == 1
    assert calls[0]["asin"] == "B012345678" and calls[0]["browse_node_id"] == "12345"


@pytest.mark.asyncio
async def test_candidate_api_links_verified_1688_history_record(tmp_path, monkeypatch):
    from app.api.v1 import candidates
    import app.integrations.scraper_1688_client as scraper_module

    store = CandidateProjectStore(tmp_path / "linked-candidates.sqlite3")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    project = store.create({"name": "Bottle", "keyword": "保温杯", "target_market": "US"})

    class FakeScraper:
        async def get_crawl_run(self, task_id):
            return {
                "run": {
                    "task_id": task_id,
                    "keyword": "保温杯",
                    "status": "succeeded",
                    "finished_at": "2026-07-29T00:00:00Z",
                },
                "products": [{"offer_id": "1", "title": "保温杯", "supplier_name": "Factory A"}],
            }

        async def get_crawl_task(self, task_id):
            return None

    monkeypatch.setattr(scraper_module, "scraper_1688", FakeScraper())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            f"/api/v1/candidates/{project['project_id']}/supply-search-links",
            headers={"If-Match": str(project["revision"])},
            json={"task_id": "crawl-test-1", "reused": True},
        )

    assert response.status_code == 200
    records = response.json()["data"]["sections"]["supply_chain"]["search_records"]
    assert records[0]["task_id"] == "crawl-test-1"
    assert records[0]["keyword"] == "保温杯"
    assert records[0]["reused"] is True


async def test_unavailable_optional_refresh_preserves_prior_active_evidence_and_csv_import(tmp_path, monkeypatch):
    from app.api.v1 import candidates
    from app.integrations import sp_api as sp_api_module
    from app.services import opportunity_explorer_service

    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(opportunity_explorer_service, "DEFAULT_ARCHIVE_DIR", tmp_path / "reports")
    monkeypatch.setattr(sp_api_module.sp_api, "_configured", True)
    project = store.create({"name": "Bottle", "keyword": "water bottle", "asin": "B012345678"})
    project = store.add_amazon_api_snapshot(project["project_id"], {
        "snapshot_id": "valid-previous", "asin": "B012345678", "marketplace": "US", "status": "complete",
        "catalog": {"payload": {"summaries": []}}, "seller_account_alias": "default",
    }, expected_revision=1)

    class UnavailableOfficial:
        async def refresh(self, **kwargs):
            return {"snapshot_id": "must-not-attach", "status": "unavailable", "errors": [{"message": "INTEGRATION_DISABLED"}]}

    from app.services.amazon_refresh_jobs import AmazonRefreshJobs
    import app.services.integration_runtime_service as runtime_module
    runtime = runtime_module.IntegrationRuntime(tmp_path / "runtime.sqlite3")
    monkeypatch.setattr(runtime_module, "integration_runtime", runtime)
    jobs = AmazonRefreshJobs(tmp_path / "jobs.sqlite3", project_store=store,
        evidence_service=UnavailableOfficial(), sp_client=SimpleNamespace(credential_scope="test"))
    monkeypatch.setattr(candidates, "amazon_refresh_jobs", jobs)
    path = f"/api/v1/candidates/{project['project_id']}"
    headers = {"If-Match": str(project["revision"])}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        refresh = await client.post(path + "/amazon-official/refresh", headers=headers, json={})
        assert refresh.status_code == 202
        completed = await jobs.run_one(refresh.json()["data"]["job"]["job_id"])
        assert completed["job"]["status"] == "failed"
        assert completed["result"]["errors"][0]["message"] == "INTEGRATION_DISABLED"
        unchanged = store.get(project["project_id"])
        assert unchanged["revision"] == project["revision"]
        assert unchanged["amazon_official"] == project["amazon_official"]

        imported = await client.post(path + "/opportunity-explorer/import", headers=headers, files={
            "file": ("opportunity.csv", _official_csv(), "text/csv"),
        })
        assert imported.status_code == 200, imported.text
        data = imported.json()["data"]
        assert data["official_refresh"]["code"] == "INTEGRATION_DISABLED"
        assert data["official_refresh"]["snapshot_id"] is None
        assert data["project"]["amazon_official"]["active_api_snapshot_id"] == "valid-previous"
        assert len(data["project"]["amazon_official"]["api_snapshots"]) == 1
        assert len(data["project"]["amazon_official"]["opportunity_explorer_snapshots"]) == 1
