from datetime import datetime, timedelta, timezone
from importlib import import_module

import httpx
import pytest

from app.api.v1 import settings, supply_chain
from app.integrations import scraper_1688_client, sp_api
from app.main import app
from app.services import amazon_official_evidence_service, integration_runtime_service
from app.services.integration_runtime_service import AMAZON_SP, CANDIDATE_SUMMARY_AI, SCRAPER_1688, IntegrationRuntime, RuntimeDenied, scheduled_runtime_scope


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    runtime = IntegrationRuntime(tmp_path / "selection.sqlite3")
    for module in (settings, supply_chain, scraper_1688_client, sp_api, integration_runtime_service):
        monkeypatch.setattr(module, "integration_runtime", runtime)
    return runtime


def _configured_client(monkeypatch):
    credentials = ["synthetic-app", "synthetic-secret", "synthetic-refresh"]
    monkeypatch.setattr(sp_api, "_load_sp_credentials", lambda: tuple(credentials))
    client = sp_api.SPAPIClient()
    monkeypatch.setattr(sp_api, "sp_api", client)
    monkeypatch.setattr(amazon_official_evidence_service, "sp_api", client)
    monkeypatch.setattr(import_module("app.api.v1.sp_api"), "sp_api_client", client)
    return client, credentials


def _provider(payload, provider=AMAZON_SP):
    return next(item for item in payload["providers"] if item["provider"] == provider)


async def test_runtime_settings_are_local_and_sp_http_retries_count_durably(runtime, monkeypatch):
    amazon, _ = _configured_client(monkeypatch)
    await amazon._client.aclose()
    requests = []

    def transport(request):
        requests.append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "not-a-real-token"})
        if len(requests) == 2:
            return httpx.Response(429, headers={"Retry-After": "0.1"})
        return httpx.Response(200, json={"summaries": []})

    amazon._client = httpx.AsyncClient(transport=httpx.MockTransport(transport))
    async with amazon._client, httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        route = "/api/v1/settings/runtime"
        default = (await client.get(route)).json()["data"]
        assert _provider(default)["capability"] == "configured_unverified"
        assert _provider(default)["budget"]["remaining"] == 0
        assert _provider(default, SCRAPER_1688)["budget"] is None
        assert not _provider(default)["policy"]["enabled"]
        assert (await client.get(route + "/attempts")).json()["data"]["attempts"] == []
        assert (await client.get("/api/v1/sp-api/status")).status_code == 200
        assert not requests

        denied = await client.post("/api/v1/settings/test/amazon_sp")
        assert denied.json()["data"]["error"] == "INTEGRATION_DISABLED"
        assert not requests
        assert (await client.patch(route + "/amazon_sp", json={"enabled": True})).status_code == 428
        updated = await client.patch(route + "/amazon_sp", headers={"If-Match": '"0"'}, json={"enabled": True, "daily_limit": 3})
        assert updated.json()["data"]["policy"]["revision"] == 1
        stale = await client.patch(route + "/amazon_sp", headers={"If-Match": "0"}, json={"enabled": False})
        assert stale.status_code == 409 and stale.json()["detail"]["current_revision"] == 1
        assert (await client.patch(route + "/scraper_1688", headers={"If-Match": "0"}, json={"daily_limit": 2})).status_code == 422

        lwa = await client.post("/api/v1/settings/test/amazon_sp")
        assert lwa.json()["data"]["authenticated"] is True
        assert _provider((await client.get(route)).json()["data"])["capability"] == "configured_unverified"
        assert (await amazon.get_catalog_item_official("B012345678"))["payload"] == {"summaries": []}
        assert len(requests) == 3
        after = _provider((await client.get(route)).json()["data"])
        assert after["capability"] == "verified"
        assert after["verification"]["operation"] == "catalog"
        assert after["verification"]["marketplace"] == "ATVPDKIKX0DER"
        assert after["budget"]["used"] == 3 and after["budget"]["remaining"] == 0
        assert not amazon.get_status()["insights_verified"]
        with pytest.raises(RuntimeDenied, match="额度"):
            await amazon.get_catalog_item_official("B012345678")
        assert len(requests) == 3

        restarted = IntegrationRuntime(runtime.db.path)
        status = _provider(restarted.status({
            AMAZON_SP: (True, amazon.credential_scope), SCRAPER_1688: (True, "local"), CANDIDATE_SUMMARY_AI: (True, "ai"),
        }))
        assert status["budget"]["used"] == 3
        attempts = (await client.get(route + "/attempts", params={"provider": "amazon_sp"})).json()["data"]["attempts"]
        assert [row["status"] for row in reversed(attempts)] == ["succeeded", "failed", "succeeded"]
        assert [row["http_status"] for row in reversed(attempts)] == [200, 429, 200]
        assert "not-a-real-token" not in str(attempts) and amazon.credential_scope not in str(attempts)


async def test_budget_reservation_is_concurrent_restart_safe_and_disable_keeps_history(tmp_path):
    now = datetime(2026, 1, 1, 23, 59, tzinfo=timezone.utc)
    first = IntegrationRuntime(tmp_path / "selection.sqlite3", clock=lambda: now)
    second = IntegrationRuntime(tmp_path / "selection.sqlite3", clock=lambda: now)
    first.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 3}, expected_revision=0)
    async with first.attempt(AMAZON_SP, "catalog"):
        with pytest.raises(RuntimeDenied) as busy:
            async with second.attempt(AMAZON_SP, "catalog"):
                pytest.fail("Only one outbound request may execute per provider")
        assert busy.value.code == "INTEGRATION_BUSY"
        first.update_policy(AMAZON_SP, {"enabled": False}, expected_revision=1)
        with pytest.raises(RuntimeDenied) as disabled:
            async with second.attempt(AMAZON_SP, "catalog"):
                pytest.fail("Disabling must forbid a new request")
        assert disabled.value.code == "INTEGRATION_DISABLED"
    assert len(second.history(AMAZON_SP, 50)) == 1
    first.update_policy(AMAZON_SP, {"enabled": True}, expected_revision=2)
    interrupted = first._begin(AMAZON_SP, "catalog", None)
    now += timedelta(minutes=2)
    assert next(row for row in second.history(AMAZON_SP, 50) if row["attempt_id"] == interrupted.attempt_id)["status"] == "interrupted"
    async with second.attempt(AMAZON_SP, "catalog"):
        pass
    configs = {AMAZON_SP: (True, "account"), SCRAPER_1688: (True, "local"), CANDIDATE_SUMMARY_AI: (True, "ai")}
    assert _provider(second.status(configs))["budget"] == {
        "day_utc": "2026-01-02", "unit": "http_attempts", "used": 1, "remaining": 2,
    }
    assert len(second.history(AMAZON_SP, 50)) == 3


async def test_scheduled_attempt_rechecks_project_scope_and_conflicts_can_be_read(runtime):
    runtime.update_policy(AMAZON_SP, {
        "enabled": True, "daily_limit": 2, "scheduled_enabled": True, "scheduled_project_ids": ["project-a"],
    }, expected_revision=0)
    with scheduled_runtime_scope("project-b"), pytest.raises(RuntimeDenied) as outside:
        async with runtime.attempt(AMAZON_SP, "catalog"):
            pytest.fail("Unselected projects cannot spend the schedule budget")
    assert outside.value.code == "INTEGRATION_SCHEDULE_SCOPE"
    with scheduled_runtime_scope("project-a"):
        async with runtime.attempt(AMAZON_SP, "catalog", marketplace="ATVPDKIKX0DER"):
            runtime.update_policy(AMAZON_SP, {"scheduled_enabled": False}, expected_revision=1)
        with pytest.raises(RuntimeDenied):
            async with runtime.attempt(AMAZON_SP, "customer_feedback"):
                pytest.fail("A later request must recheck the schedule policy")
    [attempt] = runtime.history(AMAZON_SP, 5)
    assert attempt["project_id"] == "project-a" and attempt["trigger"] == "scheduled"
    assert attempt["marketplace"] == "ATVPDKIKX0DER"

    detached = runtime.save_detached_result("project-a", 7, {"snapshot_id": "test-frozen-result"})
    path = "/api/v1/settings/runtime/results"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        [metadata] = (await client.get(path)).json()["data"]["results"]
        assert metadata["result_id"] == detached and metadata["project_id"] == "project-a"
        assert metadata["expected_revision"] == 7 and "snapshot" not in metadata
        full = (await client.get(f"{path}/{detached}")).json()["data"]
        assert full["snapshot"] == {"snapshot_id": "test-frozen-result"}


async def test_sp_cache_and_verification_do_not_follow_same_alias_to_different_credentials(runtime, tmp_path, monkeypatch):
    amazon, credentials = _configured_client(monkeypatch)
    await amazon._client.aclose()
    outbound = []

    def respond(request):
        outbound.append(request.url.path)
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "synthetic-token"})
        return httpx.Response(200, json={"topics": []})

    async def feedback(path, **kwargs):
        return await amazon._official_request("GET", path, **kwargs)

    monkeypatch.setattr(amazon, "_feedback_request", feedback)
    amazon._client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    service = amazon_official_evidence_service.AmazonOfficialEvidenceService(tmp_path / "cache.sqlite3")
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 8}, expected_revision=0)
    args = {"asin": "B012345678", "marketplace": "US", "seller_account_alias": "default"}
    async with amazon._client:
        initial = await service.refresh(**args)
        assert initial["status"] == "complete" and len(outbound) == 4
        assert runtime.history(AMAZON_SP, 1)[0]["operation"] == "customer_feedback"
        runtime.update_policy(AMAZON_SP, {"enabled": False}, expected_revision=1)
        cached = await service.refresh(**args)
        assert cached["cache_hits"] == {"catalog": True, "customer_feedback_asin": True, "item_review_topics": True, "item_review_trends": True}
        assert len(outbound) == 4
        credentials[-1] = "different-synthetic-refresh"
        amazon.reload_credentials()
        configurations = {AMAZON_SP: (True, amazon.credential_scope), SCRAPER_1688: (True, "local"), CANDIDATE_SUMMARY_AI: (True, "ai")}
        assert _provider(runtime.status(configurations))["capability"] == "configured_unverified"
        missing = await service.refresh(**args)
        assert missing["status"] == "unavailable" and not any(missing["cache_hits"].values())
        assert {error["message"] for error in missing["errors"]} == {"INTEGRATION_DISABLED"}
        assert len(outbound) == 4


async def test_scraper_default_off_and_proxy_control_are_independent(runtime, monkeypatch):
    scraper = scraper_1688_client.Scraper1688Client("http://127.0.0.1:8002")
    monkeypatch.setattr(scraper_1688_client, "scraper_1688", scraper)
    requests = []
    denials = [(423, "AUTH_REQUIRED"), (429, "CRAWL_QUEUE_FULL")]

    def transport(request):
        requests.append((request.method, request.url.path))
        if request.url.path == "/api/v1/runtime":
            return httpx.Response(200, json={"policy": {"enabled": False, "revision": 0}})
        if request.url.path == "/api/v1/crawl/search":
            status, code = denials.pop(0)
            return httpx.Response(status, json={"detail": {"code": code, "message": "never copy raw response"}})
        return httpx.Response(200, json={"status": "ok"})

    scraper._client = httpx.AsyncClient(base_url=scraper.base_url, transport=httpx.MockTransport(transport))
    async with scraper._client, httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/v1/settings/runtime")).status_code == 200 and not requests
        denied = await client.post("/api/v1/supply-chain/search/1688-task", json={"keyword": "fixture", "force_refresh": True})
        assert denied.json()["error"] == "INTEGRATION_DISABLED" and not requests
        assert (await client.post("/api/v1/supply-chain/scraper-open-login")).json()["error"] == "INTEGRATION_DISABLED"
        with pytest.raises(RuntimeDenied):
            await scraper.get_product("12345")
        with pytest.raises(RuntimeDenied):
            await scraper.get_supplier("12345")
        assert not requests

        remote = await client.get("/api/v1/settings/runtime/scraper-control")
        assert remote.json()["data"]["policy"]["revision"] == 0
        assert requests == [("GET", "/api/v1/runtime")]
        runtime.update_policy(SCRAPER_1688, {"enabled": True}, expected_revision=0)
        rejected = await client.post("/api/v1/supply-chain/search/1688-task", json={"keyword": "fixture", "force_refresh": True})
        assert rejected.json()["error"] == "AUTH_REQUIRED"
        assert "never copy" not in rejected.text
        assert requests == [("GET", "/api/v1/runtime"), ("GET", "/api/v1/health"), ("POST", "/api/v1/crawl/search")]
        full = await client.post("/api/v1/supply-chain/search/1688-task", json={"keyword": "fixture", "force_refresh": True})
        assert full.json()["error"] == "CRAWL_QUEUE_FULL"
        attempts = runtime.history(SCRAPER_1688, 10)
        assert [attempt["http_status"] for attempt in attempts] == [429, 423]
        assert all(attempt["operation"] == "submit_search" for attempt in attempts)
        assert _provider((await client.get("/api/v1/settings/runtime")).json()["data"], SCRAPER_1688)["budget"] is None


def test_scraper_cached_capture_cannot_inherit_fresh_job_finish_time():
    raw = {
        "run": {"task_id": "cached", "captured_at": "2026-11-08T03:00:00Z", "finished_at": "2026-11-08T06:00:00Z"},
        "result": {
            "keyword": "fixture", "source": "cache", "captured_at": None,
            "quality": {"usable_for_recommendation": True},
            "products": [{"offer_id": "12345", "title": "Fixture", "supplier": {"name": "Fixture supplier"}}],
        },
    }
    result = supply_chain.build_1688_snapshot_payload(raw, "fixture")
    assert result["snapshot_finished_at"] == "2026-11-08T06:00:00Z"
    assert result["snapshot_captured_at"] is None and result["crawl_status"]["captured_at"] is None
    assert supply_chain._history_age_hours(raw["run"], raw["result"]) is None
