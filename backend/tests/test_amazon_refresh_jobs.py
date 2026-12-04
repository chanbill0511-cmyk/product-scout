"""Durable execution and binding failure windows, using temporary local stores."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.core.selection_db import RevisionConflict
from app.services.amazon_refresh_jobs import AmazonRefreshJobs, OfficialJobError, JOBS
from app.services.candidate_project_service import CandidateProjectStore
from app.services.integration_runtime_service import IntegrationRuntime, AMAZON_SP, RuntimeDenied


def bundle(sid="result-1", status="complete"):
    return {"schema": "amazon_official_bundle.v2", "snapshot_id": sid, "asin": "B012345678",
            "marketplace": "US", "seller_account_alias": "default", "status": status,
            "captured_at": "2026-11-01T00:00:00+00:00", "catalog": {"payload": {"asin": "B012345678"}},
            "review_topics": [], "return_topics": [], "listing_requirements": [],
            "components": {"catalog": {"requested": True, "status": "available",
                "last_success": {"payload": {"asin": "B012345678"}, "observed_at": "2026-11-01T00:00:00+00:00"}},
                "item_review_topics": {"requested": True, "status": "running" if status == "partial" else "empty"}}}


@pytest.fixture
def setup(tmp_path):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    project = store.create({"name": "Research", "asin": "B012345678", "target_market": "US"})
    client = SimpleNamespace(credential_scope="test-credential-generation")
    calls = []

    class Evidence:
        async def refresh(self, **kwargs):
            calls.append({k: v for k, v in kwargs.items() if k != "on_component"})
            await kwargs["on_component"](bundle(status="partial"))
            return bundle()

    jobs = AmazonRefreshJobs(tmp_path / "selection.sqlite3", project_store=store, evidence_service=Evidence(), sp_client=client)
    return jobs, store, project, client, calls


def submit(setup, request_id="submit-1", **request):
    jobs, _, project, *_ = setup
    return jobs.submit(project["project_id"], project["revision"], request, request_id=request_id)["job"]["job_id"]


async def test_submit_queues_without_io_and_exact_replay_survives_new_revision(setup):
    jobs, store, project, _, calls = setup
    jid = submit(setup)
    assert calls == []
    data = await jobs.run_one(jid)
    assert data["job"]["status"] == "succeeded"
    assert data["job"]["binding_status"] == "bound"
    assert data["result"]["job_id"] == jid
    assert data["project"]["revision"] == project["revision"] + 1
    replay = jobs.submit(project["project_id"], project["revision"], {}, request_id="submit-1")
    assert replay["reused"] and replay["job"]["job_id"] == jid
    assert jobs.bind(project["project_id"], jid, project["revision"])["project"]["revision"] == data["project"]["revision"]
    assert len(calls) == 1


def test_distinct_id_reuses_same_active_request_and_changed_request_rejected(setup):
    jobs, _, project, _, _ = setup
    jid = submit(setup)
    assert submit(setup, request_id="submit-2") == jid
    with pytest.raises(OfficialJobError, match="JOB_REQUEST_CONFLICT"):
        submit(setup, asin="B099999999")
    with pytest.raises(RevisionConflict):
        jobs.submit(project["project_id"], project["revision"] + 1, {}, request_id="new-id")
    assert submit(setup, request_id="different", browse_node_id="1234") != jid


async def test_candidate_conflict_keeps_result_and_rebind_makes_no_external_call(setup):
    jobs, store, project, _, calls = setup
    jid = submit(setup)
    changed = store.update(project["project_id"], {"name": "Edited"}, expected_revision=project["revision"])
    data = await jobs.run_one(jid)
    assert data["job"]["status"] == "conflict" and data["result"]
    assert store.get(project["project_id"])["amazon_official"]["api_snapshots"] == []
    data = jobs.bind(project["project_id"], jid, changed["revision"])
    assert data["project"]["name"] == "Edited" and data["job"]["binding_status"] == "bound"
    assert len(calls) == 1


@pytest.mark.parametrize("change", ["scope", "credentials"])
async def test_changed_scope_is_rejected_before_external_work(setup, change):
    jobs, store, project, client, calls = setup
    jid = submit(setup)
    if change == "scope":
        store.update(project["project_id"], {"asin": "B099999999"})
    else:
        client.credential_scope = "new-generation"
    data = await jobs.run_one(jid)
    assert data["job"]["status"] == "failed"
    assert data["job"]["error_code"] == ("JOB_SCOPE_CHANGED" if change == "scope" else "JOB_CREDENTIALS_CHANGED")
    assert calls == []


async def test_checkpoint_survives_deadline_and_rebind_is_explicit(setup):
    jobs, store, project, _, _ = setup
    checkpoints = asyncio.Event()
    class Slow:
        async def refresh(self, **kwargs):
            await kwargs["on_component"](bundle(status="partial"))
            checkpoints.set()
            await asyncio.Event().wait()
    jobs._evidence_service, jobs.deadline_seconds = Slow(), 0.05
    jid = submit(setup)
    result = await jobs.run_one(jid)
    assert checkpoints.is_set()
    assert result["job"]["status"] == "partial"
    assert result["job"]["error_code"] == "JOB_DEADLINE_EXCEEDED"
    assert result["result"]["components"]["item_review_topics"]["status"] == "failed"
    assert result["job"]["binding_status"] == "pending"
    assert jobs.bind(project["project_id"], jid, project["revision"])["job"]["binding_status"] == "bound"


def test_schema_conditions_are_unresolved_not_failed_http_even_for_historical_progress(setup):
    jobs, _, project, _, _ = setup
    jid = submit(setup)
    result = bundle(status="partial")
    result["components"]["item_review_topics"]["status"] = "available"
    result["components"]["product_type_definition"] = {"requested": True, "status": "unresolved",
        "last_attempt": {"http_status": 200}, "last_success": {"payload": {"schema_resolution": {"checksum_verified": True}}}}
    jobs._patch(jid, result=result, progress={"failed": 1, "attempts_used": 3})
    progress = jobs.get(project["project_id"], jid)["job"]["progress"]
    assert progress["failed"] == 0 and progress["unresolved"] == 1 and progress["attempts_used"] == 3


async def test_cancel_queued_does_not_run_and_other_projects_cannot_read_job(setup):
    jobs, _, project, _, calls = setup
    jid = submit(setup)
    data = await jobs.cancel(project["project_id"], jid)
    assert data["cancelled"] and data["job"]["status"] == "cancelled"
    assert await jobs.run_one(jid) is None and not calls
    with pytest.raises(OfficialJobError, match="JOB_NOT_FOUND"):
        jobs.get("another-project", jid)


@pytest.mark.parametrize("cancel", [True, False])
async def test_cancel_or_shutdown_stops_current_work_keeps_checkpoint_and_no_restart_replay(setup, cancel):
    jobs, _, project, _, calls = setup
    ready = asyncio.Event()
    class Slow:
        async def refresh(self, **kwargs):
            calls.append("only-call")
            await kwargs["on_component"](bundle(status="partial"))
            ready.set()
            await asyncio.Event().wait()
    jobs._evidence_service = Slow()
    jid = submit(setup)
    assert await jobs.start()
    await asyncio.wait_for(ready.wait(), 2)
    if cancel:
        await jobs.cancel(project["project_id"], jid)
    await jobs.stop()
    result = jobs.get(project["project_id"], jid)
    assert result["result"]["catalog"]
    assert result["job"]["status"] == ("cancelled" if cancel else "interrupted")
    assert await jobs.start()
    await jobs.stop()
    assert calls == ["only-call"]


async def test_exclusive_worker_and_crash_recovery_do_not_repeat_started_work(setup):
    jobs, store, project, client, calls = setup
    jid = submit(setup)
    jobs._claim(jid)
    jobs._patch(jid, result=bundle(status="partial"), result_available=True)
    assert await jobs.start()
    second = AmazonRefreshJobs(jobs.db.path, project_store=store, sp_client=client)
    assert await second.start() is False
    assert jobs.get(project["project_id"], jid)["job"]["status"] == "interrupted"
    await jobs.stop()
    assert not calls


async def test_crash_after_binding_new_asin_recovers_exact_immutable_result(setup, monkeypatch):
    jobs, store, project, _, calls = setup
    project = store.update(project["project_id"], {"asin": ""})
    jid = jobs.submit(project["project_id"], project["revision"], {"asin": "B012345678"}, request_id="new-asin")["job"]["job_id"]
    original_patch = jobs._patch
    def fail_terminal(job_id, **changes):
        if changes.get("binding_status") == "bound":
            raise RuntimeError("simulated crash after candidate commit")
        return original_patch(job_id, **changes)
    monkeypatch.setattr(jobs, "_patch", fail_terminal)
    await jobs.run_one(jid)
    assert store.get(project["project_id"])["asin"] == "B012345678"
    monkeypatch.setattr(jobs, "_patch", original_patch)
    repaired = jobs.bind(project["project_id"], jid, project["revision"])
    assert repaired["job"]["binding_status"] == "bound"
    assert repaired["project"]["revision"] == project["revision"] + 1
    assert len(repaired["project"]["amazon_official"]["api_snapshots"]) == len(calls) == 1


async def test_job_attempt_limit_preserves_daily_ledger_and_result(setup):
    jobs, _, project, _, calls = setup
    runtime = IntegrationRuntime(jobs.db.path)
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 20}, expected_revision=0)
    class Repeated:
        async def refresh(self, **kwargs):
            for i in range(10):
                async with runtime.attempt(AMAZON_SP, "test_component"):
                    calls.append(i)
                await kwargs["on_component"](bundle(status="partial"))
    jobs._evidence_service, jobs.max_attempts = Repeated(), 2
    jid = submit(setup)
    result = await jobs.run_one(jid)
    assert result["job"]["status"] == "partial"
    assert result["job"]["error_code"] == "INTEGRATION_JOB_BUDGET_EXHAUSTED"
    attempts = runtime.history(AMAZON_SP, 20)
    assert len(attempts) == len(calls) == result["job"]["progress"]["attempts_used"] == 2
    assert all(a["job_id"] == jid for a in attempts)


async def test_restored_session_guard_keeps_queue_policy_and_quota_untouched(setup, monkeypatch):
    jobs, _, project, _, calls = setup
    runtime = IntegrationRuntime(jobs.db.path)
    policy = runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 20}, expected_revision=0)
    jid = submit(setup)
    monkeypatch.setenv("PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS", "1")
    assert await jobs.start() is False
    with pytest.raises(RuntimeDenied, match="恢复会话"):
        async with runtime.attempt(AMAZON_SP, "catalog"):
            pytest.fail("The provider attempt cannot start")
    assert jobs.get(project["project_id"], jid)["job"]["status"] == "queued"
    assert runtime.policy(AMAZON_SP) == policy
    assert runtime.history(AMAZON_SP, 20) == calls == []


async def test_job_api_enqueues_lists_and_reads_without_fetch(setup, monkeypatch):
    import httpx
    from app.main import app
    from app.api.v1 import candidates
    jobs, store, project, _, calls = setup
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(candidates, "amazon_refresh_jobs", jobs)
    path = f"/api/v1/candidates/{project['project_id']}/amazon-official"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(path + "/jobs", json={"request_id": "api-job"}, headers={"If-Match": str(project["revision"])})
        assert response.status_code == 202, response.text
        jid = response.json()["data"]["job"]["job_id"]
        listed = await client.get(path + "/jobs")
        assert listed.status_code == 200 and listed.json()["data"]["jobs"][0]["job_id"] == jid
        detail = await client.get(path + "/jobs/" + jid)
        assert detail.status_code == 200 and detail.json()["data"]["result"] is None
        assert not calls


async def test_insights_are_archived_before_explicit_task_generation_and_missing_qc_stays_failed(setup, monkeypatch):
    jobs, store, project, _, calls = setup
    topic = {"topic": "Seal issue", "kind": "return", "sentiment": "return", "topic_id": "seal",
             "evidence_version": "report-v1", "source_evidence_id": "report-1", "entity_type": "browse_node", "entity_id": "123"}
    class Insight:
        async def refresh(self, **kwargs):
            calls.append("read")
            return {**bundle(), "return_topics": [topic]}
    jobs._evidence_service = Insight()
    completed = await jobs.run_one(submit(setup))
    project = completed["project"]
    assert not project["tasks"]
    assert project["system_assessment"]["evidence_gate"]["checks"]["return_risk_review"]["status"] == "failed"
    import httpx
    from app.main import app
    from app.api.v1 import candidates
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    path = f"/api/v1/candidates/{project['project_id']}/amazon-official/result-1/followup-tasks"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(path, headers={"If-Match": str(project["revision"])})
        assert response.status_code == 200, response.text
        generated = response.json()["data"]
        assert len(generated["tasks"]) == 1
        done = store.update_task(project["project_id"], generated["tasks"][0]["task_id"], {"status": "DONE"}, expected_revision=generated["revision"])
        repeated = await client.post(path, headers={"If-Match": str(done["revision"])})
        assert repeated.json()["data"]["revision"] == done["revision"]
        assert repeated.json()["data"]["tasks"][0]["status"] == "DONE"
        changed = store.update(project["project_id"], {"asin": "B099999999"})
        denied = await client.post(path, headers={"If-Match": str(changed["revision"])})
        assert denied.status_code == 409 and denied.json()["detail"]["code"] == "OFFICIAL_SCOPE_MISMATCH"
    assert calls == ["read"]
