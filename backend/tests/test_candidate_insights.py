import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from app.api.v1 import candidates, settings
from app.core.selection_db import DocumentTransaction
from app.main import app
from app.services import candidate_insight_service as insight
from app.services.candidate_project_service import CandidateProjectStore
from app.services.integration_runtime_service import CANDIDATE_SUMMARY_AI, IntegrationRuntime


@pytest.fixture
async def environment(tmp_path, monkeypatch):
    path = tmp_path / "selection.sqlite3"
    store = CandidateProjectStore(path)
    runtime = IntegrationRuntime(path)
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(settings, "integration_runtime", runtime)
    monkeypatch.setattr(insight, "integration_runtime", runtime)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, store, runtime


def revision(project):
    return {"If-Match": str(project["revision"])}


async def candidate(client, *, offer_id="123456"):
    created = await client.post("/api/v1/candidates/from-1688", json={
        "marketplace": "US", "keyword": "fixture bottle", "category": "general",
        "source": {"kind": "OFFER_URL", "url": f"https://detail.1688.com/offer/{offer_id}.html"},
        "variant": {"name": "500 mL", "attributes": {}},
        "sales_unit": {"label": "retail pack", "units_per_sale": 2},
    })
    assert created.status_code == 200, created.text
    project = created.json()["data"]["project"]
    path = f"/api/v1/candidates/{project['project_id']}"
    demand = await client.post(path + "/demand-evidence", headers=revision(project), json={
        "source": "MANUAL", "data_mode": "observed", "reference": "Fixture merchant keyword report",
        "captured_at": datetime.now(timezone.utc).isoformat(), "marketplace": "US", "keyword": "fixture bottle",
        "observations": {
            "summary": "Recorded and compared five similar listings.",
            "metric": "SEARCH_VOLUME", "value": 120, "period": "October 2026",
            "competition_sample_size": 5, "competition_observation": "Compared five comparable listing prices.",
        },
        "limitations": "A small point-in-time marketplace sample only.",
        "review_reason": "Matched the report site and keyword to this candidate.",
    })
    assert demand.status_code == 200, demand.text
    return path, demand.json()["data"]


def model_transport(monkeypatch, handler):
    def model_client(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(insight, "httpx", SimpleNamespace(AsyncClient=model_client, TimeoutException=httpx.TimeoutException))


def response(output):
    return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(output)}}]})


def sent_facts(request):
    return json.loads(json.loads(request.content)["messages"][1]["content"])["facts"]


async def enable_model(client, daily_limit=1):
    route = "/api/v1/settings/runtime/candidate_summary_ai"
    refused = await client.patch(route, headers={"If-Match": "0"}, json={"enabled": True, "daily_limit": 21})
    assert refused.status_code == 422
    updated = await client.patch(route, headers={"If-Match": "0"}, json={"enabled": True, "daily_limit": daily_limit})
    assert updated.status_code == 200
    assert updated.json()["data"]["budget"]["remaining"] == daily_limit


async def test_evidence_summary_freezes_only_deterministic_facts_without_changing_assessment(environment, monkeypatch):
    client, store, runtime = environment
    path, project = await candidate(client)
    model_transport(monkeypatch, lambda _: pytest.fail("Evidence mode must stay local"))
    changes = await client.get(path + "/changes")
    assert changes.status_code == 200
    assert store.get(project["project_id"])["revision"] == project["revision"]

    endpoint = path + "/evidence-summaries"
    body = {"mode": "evidence", "request_id": "evidence-1"}
    assert (await client.post(endpoint, json=body)).status_code == 428
    created = await client.post(endpoint, headers=revision(project), json=body)
    assert created.status_code == 200, created.text
    result = created.json()["data"]
    summary, saved = result["summary"], result["project"]
    assert not result["reused"] and saved["revision"] == project["revision"] + 1
    assert summary["mode"] == "evidence" and summary["model"] is None
    assert summary["hypotheses"] == summary["questions"] == []
    assert summary["based_on_revision"] == project["revision"]
    assert summary["assessment_id"] == saved["system_assessment"]["assessment_id"] == project["system_assessment"]["assessment_id"]
    assert summary["digest"]["schema"] == "candidate_evidence.v1"
    assert summary["digest"]["facts"] and summary["digest"]["readiness_gaps"] == project["system_assessment"]["readiness_gaps"]
    assert saved["sections"] == project["sections"] and saved["decision_snapshots"] == project["decision_snapshots"]
    assert not runtime.history(CANDIDATE_SUMMARY_AI, 10)
    replay = await client.post(endpoint, headers=revision(project), json=body)
    assert replay.json()["data"]["reused"] is True and replay.json()["data"]["summary"] == summary

    changed = await client.patch(path, headers=revision(saved), json={"keyword": "Changed product scope"})
    assert changed.status_code == 200
    assert (await client.get(endpoint)).json()["data"]["summaries"] == [summary]
    assert (await client.get(endpoint + "/" + summary["summary_id"])).json()["data"] == summary
    assert (await client.post(endpoint, headers=revision(project), json={**body, "mode": "ai"})).json()["detail"]["code"] == "SUMMARY_REQUEST_CONFLICT"


async def test_ai_default_off_and_invalid_output_consume_no_retry(environment, monkeypatch):
    client, store, runtime = environment
    path, project = await candidate(client)
    calls = []

    def handler(request):
        calls.append(request.url)
        assert request.url.host == "localhost" and request.url.path == "/v1/chat/completions"
        return response({"hypotheses": [{"text": "Unfounded suggestion", "cited_fact_ids": ["not-sent"]}], "questions": []})

    model_transport(monkeypatch, handler)
    endpoint = path + "/evidence-summaries"
    denied = await client.post(endpoint, headers=revision(project), json={"mode": "ai", "request_id": "default-off"})
    assert denied.status_code == 423 and denied.json()["detail"]["code"] == "INTEGRATION_DISABLED" and not calls
    await enable_model(client)
    same_denial = await client.post(endpoint, headers=revision(project), json={"mode": "ai", "request_id": "default-off"})
    assert same_denial.status_code == 423 and not calls
    body = {"mode": "ai", "request_id": "invalid-citation"}
    failed = await client.post(endpoint, headers=revision(project), json=body)
    assert failed.status_code == 502 and failed.json()["detail"]["code"] == "SUMMARY_AI_OUTPUT_INVALID"
    same = await client.post(endpoint, headers=revision(project), json=body)
    assert same.status_code == 502 and same.json()["detail"] == failed.json()["detail"]
    exhausted = await client.post(endpoint, headers=revision(project), json={**body, "request_id": "new-when-exhausted"})
    assert exhausted.status_code == 429 and exhausted.json()["detail"]["code"] == "INTEGRATION_BUDGET_EXHAUSTED"
    assert len(calls) == 1 and store.get(project["project_id"])["evidence_summaries"] == []
    [attempt] = runtime.history(CANDIDATE_SUMMARY_AI, 10)
    assert attempt["status"] == "failed" and attempt["error_code"] == "SUMMARY_AI_OUTPUT_INVALID"
    assert attempt["project_id"] == project["project_id"]


async def test_valid_ai_hypotheses_only_and_late_cas_preserve_detached_result(environment, monkeypatch):
    client, store, runtime = environment
    path, project = await candidate(client)
    await enable_model(client, daily_limit=2)
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def handler(request):
        actual_ids = [fact["fact_id"] for fact in sent_facts(request)]
        calls.append(actual_ids)
        assert actual_ids
        if len(calls) == 2:
            entered.set()
            await release.wait()
        return response({
            "hypotheses": [{"text": "A packaging change may be worth verifying.", "cited_fact_ids": [actual_ids[0]]}],
            "questions": ["What does the supplier quote include?"],
        })

    model_transport(monkeypatch, handler)
    endpoint = path + "/evidence-summaries"
    first = await client.post(endpoint, headers=revision(project), json={"mode": "ai", "request_id": "valid"})
    assert first.status_code == 200, first.text
    attached = first.json()["data"]
    summary, project = attached["summary"], attached["project"]
    assert summary["model"] == "ollama-qwen" and summary["hypotheses"][0]["cited_fact_ids"] == calls[0][:1]
    assert set(calls[0]) <= {item["fact_id"] for item in summary["digest"]["facts"]}
    assert summary["digest"]["assessment_id"] == project["system_assessment"]["assessment_id"]
    stale = await client.post(endpoint, headers={"If-Match": str(project["revision"] - 1)}, json={"mode": "ai", "request_id": "stale-new"})
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "REVISION_CONFLICT" and len(calls) == 1

    body = {"mode": "ai", "request_id": "late-cas"}
    task = asyncio.create_task(client.post(endpoint, headers=revision(project), json=body))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        pending = await client.post(endpoint, headers=revision(project), json=body)
        assert pending.status_code == 409 and pending.json()["detail"]["code"] == "SUMMARY_REQUEST_IN_PROGRESS"
        updated = await client.patch(path, headers=revision(project), json={"name": "Edited while the model was running"})
        assert updated.status_code == 200
        changed = updated.json()["data"]
    finally:
        release.set()
    conflict = await task
    assert conflict.status_code == 409
    detail = conflict.json()["detail"]
    assert detail["code"] == "REVISION_CONFLICT" and detail["current_revision"] == changed["revision"]
    saved = store.get(project["project_id"])
    assert saved["name"] == "Edited while the model was running" and saved["evidence_summaries"] == [summary]
    replay = await client.post(endpoint, headers=revision(project), json=body)
    assert replay.status_code == 409 and replay.json()["detail"] == detail and len(calls) == 2
    detached = (await client.get(path + "/evidence-summary-results/" + detail["result_id"])).json()["data"]
    assert detached["attachment_status"] == "conflict" and detached["summary"]["based_on_revision"] == project["revision"]
    assert detached["summary"]["hypotheses"][0]["cited_fact_ids"] == calls[1][:1]
    [discovered] = (await client.get(path + "/evidence-summary-results")).json()["data"]["results"]
    assert discovered["result_id"] == detail["result_id"] and discovered["based_on_revision"] == project["revision"]
    assert "digest" not in discovered
    different_path, _ = await candidate(client, offer_id="234567")
    assert (await client.get(different_path + "/evidence-summary-results/" + detail["result_id"])).status_code == 404
    assert (await client.get(different_path + "/evidence-summary-results")).json()["data"]["results"] == []
    assert len(runtime.history(CANDIDATE_SUMMARY_AI, 10)) == 2


async def test_cloud_summary_uses_dedicated_luna_request_and_refusal_is_terminal(environment, monkeypatch):
    client, store, runtime = environment
    path, project = await candidate(client)
    await enable_model(client, daily_limit=2)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-summary-token")
    sent = []

    def handler(request):
        assert request.url == "https://api.openai.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer synthetic-summary-token"
        assert len(request.content) <= 8192
        payload = json.loads(request.content)
        sent.append(payload)
        assert set(payload) == {"model", "messages", "stream", "reasoning_effort", "max_completion_tokens", "response_format", "n"}
        assert payload["model"] == "gpt-6-luna" and payload["stream"] is False and payload["n"] == 1
        assert payload["reasoning_effort"] == "none" and payload["max_completion_tokens"] == 600
        assert payload["response_format"] == {"type": "json_object"}
        assert [item["role"] for item in payload["messages"]] == ["developer", "user"]
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "refusal": "Refusal content must not be persisted or displayed", "content": None,
        }}]})

    model_transport(monkeypatch, handler)
    body = {"mode": "ai", "model": "gpt-6-luna", "request_id": "cloud-refusal"}
    endpoint = path + "/evidence-summaries"
    for _ in range(2):
        denied = await client.post(endpoint, headers=revision(project), json=body)
        assert denied.status_code == 502 and denied.json()["detail"]["code"] == "SUMMARY_AI_OUTPUT_INVALID"
        assert "Refusal content" not in denied.text
    assert len(sent) == 1
    assert store.get(project["project_id"])["evidence_summaries"] == []
    assert runtime.history(CANDIDATE_SUMMARY_AI, 10)[0]["operation"] == "gpt-6-luna"


async def test_interrupted_request_reservation_does_not_resend_after_restart(environment, monkeypatch):
    client, store, runtime = environment
    path, project = await candidate(client)
    await enable_model(client, daily_limit=2)
    outbound = []

    def handler(request):
        outbound.append(request.url)
        return response({"hypotheses": [], "questions": ["What evidence is still missing?"]})

    def lose_result(self, *_args):
        raise RuntimeError("Worker interrupted before saving the response")

    model_transport(monkeypatch, handler)
    request = candidates.CandidateSummaryRequest(mode="ai", request_id="lost-completion")
    with monkeypatch.context() as patch:
        patch.setattr(insight.CandidateInsightService, "_complete", lose_result)
        with pytest.raises(RuntimeError, match="interrupted"):
            await insight.CandidateInsightService(store).create(project["project_id"], project["revision"], request)
    restarted = CandidateProjectStore(store.db.path)
    monkeypatch.setattr(candidates, "candidate_project_store", restarted)
    future = datetime.now(timezone.utc) + timedelta(seconds=insight.REQUEST_LEASE_SECONDS + 1)
    monkeypatch.setattr(insight, "_now", lambda: future)
    replay = await client.post(path + "/evidence-summaries", headers=revision(project), json=request.model_dump())
    assert replay.status_code == 409 and replay.json()["detail"]["code"] == "SUMMARY_REQUEST_INTERRUPTED"
    assert len(outbound) == len(IntegrationRuntime(runtime.db.path).history(CANDIDATE_SUMMARY_AI, 10)) == 1
    assert restarted.get(project["project_id"])["evidence_summaries"] == []


def test_prompt_limit_is_measured_in_actual_utf8_and_unsent_citations_rejected():
    digest = {
        "facts": [
            {"fact_id": "oversize", "label": "Huge", "value": "选" * 10_000, "source_type": "OBSERVED"},
            {"fact_id": "sent", "label": "Measured", "value": 10, "source_type": "OBSERVED"},
            {"fact_id": "simulated", "label": "Synthetic", "value": 20, "source_type": "SIMULATED"},
        ],
        "readiness_gaps": [{"key": "risk", "status": "missing", "label": "补充风险来源"}],
    }
    body, ids = insight._model_payload("ollama-qwen", digest)
    assert len(body) <= 8192 and ids == {"sent"}
    sent = json.loads(json.loads(body)["messages"][1]["content"])["facts"]
    assert [item["fact_id"] for item in sent] == ["sent"]
    raw = response({"hypotheses": [{"text": "Unsent claim", "cited_fact_ids": ["oversize"]}], "questions": []}).content
    with pytest.raises(insight.SummaryError, match="事实引用"):
        insight._validated_output(raw, ids)
    extra = response({"hypotheses": [], "questions": [], "facts": []}).content
    with pytest.raises(insight.SummaryError):
        insight._validated_output(extra, ids)


@pytest.mark.parametrize("choice", [
    {"message": {"content": '{"hypotheses":[],"questions":[]}'}},
    {"finish_reason": "length", "message": {"content": '{"hypotheses":[],"questions":[]}'}},
    {"finish_reason": "stop", "message": {"content": '{"hypotheses":[],"questions":[]}', "refusal": "Denied"}},
])
def test_model_response_requires_explicit_stop_and_no_refusal(choice):
    with pytest.raises(insight.SummaryError):
        insight._validated_output(json.dumps({"choices": [choice]}).encode(), set())


async def test_local_evidence_and_request_index_rollback_together(environment, monkeypatch):
    client, store, _ = environment
    path, project = await candidate(client)
    insert = DocumentTransaction.insert

    def fail_after_insert(self, namespace, *args, **kwargs):
        saved = insert(self, namespace, *args, **kwargs)
        if namespace == insight.SUMMARY_REQUESTS:
            raise RuntimeError("Archive not committed")
        return saved

    payload = candidates.CandidateSummaryRequest(mode="evidence", request_id="rollback")
    service = insight.CandidateInsightService(store)
    with monkeypatch.context() as patch:
        patch.setattr(DocumentTransaction, "insert", fail_after_insert)
        with pytest.raises(RuntimeError, match="Archive not committed"):
            await service.create(project["project_id"], project["revision"], payload)
    unchanged = store.get(project["project_id"])
    assert unchanged["revision"] == project["revision"] and unchanged["evidence_summaries"] == []
    recovered = await client.post(path + "/evidence-summaries", headers=revision(project), json=payload.model_dump())
    assert recovered.status_code == 200 and not recovered.json()["data"]["reused"]


def test_cloud_summary_omits_amazon_and_derived_market_facts():
    digest = {"facts": [
        {"fact_id": "supply", "domain": "supply", "field": "quote.moq", "label": "供应商起订量", "value": 300, "source_type": "OBSERVED"},
        {"fact_id": "amazon", "domain": "research", "field": "research.review.topic", "label": "Amazon 评价", "value": "private-topic", "source_type": "OBSERVED"},
        {"fact_id": "demand", "domain": "market", "field": "demand.SEARCH_VOLUME", "label": "POE 报告", "value": 2500, "source_type": "DERIVED"},
    ], "readiness_gaps": [{"key": "amazon_demand", "status": "missing", "label": "private-report-title"}]}
    body, ids = insight._model_payload("gpt-6-luna", digest)
    assert ids == {"supply"}
    assert b"private-topic" not in body and b"private-report-title" not in body
    user_data = json.loads(json.loads(body)["messages"][1]["content"])
    assert user_data["readiness_gaps"] == [{"key": "amazon_demand", "status": "missing"}]
    _, local_ids = insight._model_payload("ollama-qwen", digest)
    assert local_ids == {"supply", "amazon", "demand"}
