import httpx
import pytest

from app.api.v1 import candidates
from app.main import app
from app.services import candidate_workbench_service
from app.services.candidate_project_service import CandidateProjectStore


@pytest.fixture
async def client(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(candidate_workbench_service, "candidate_project_store", store)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as session:
        yield session


def direction(**overrides):
    return {
        "marketplace": "US", "entrypoint": "opportunity_radar", "direction_id": "portable-fan-travel",
        "keyword": "portable fan", "title": "Travel fans", "category": "electronics",
        "summary": "A direction to validate manually.",
        "assumptions": ["Customers may prefer compact packaging."],
        "source_reference": "Saved opportunity report fixture",
        **overrides,
    }


async def post(client, path, body, *, revision=None):
    headers = {"If-Match": str(revision)} if revision is not None else {}
    response = await client.post(path, json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_research_creates_or_reuses_by_direction_scope_and_keeps_notes_ineligible(client):
    endpoint = "/api/v1/candidates/from-research"
    original = (await post(client, endpoint, direction()))["project"]
    [note] = original["sections"]["evidence"]["research_notes"]
    assert note["source_type"] == "INFERRED" and note["is_scoring_eligible"] is False
    assert note["recorded_revision"] == 1
    assert original["system_assessment"]["evidence_gate"]["checks"]["amazon_demand"]["status"] == "missing"

    reused = await post(client, endpoint, direction(keyword="  PORTABLE  FAN ", summary="A later version to review."))
    assert reused["reused"] is True
    assert reused["project"]["project_id"] == original["project_id"]
    assert reused["project"]["revision"] == 1
    assert reused["project"]["sections"]["evidence"]["research_notes"] == [note]

    separate = [await post(client, endpoint, direction(**change)) for change in (
        {"keyword": "travel cup"}, {"category": "home"}, {"title": "Desk fans"},
        {"offer_id": "123456"}, {"offer_id": "987654"}, {"entrypoint": "competition"},
    )]
    assert all(not item["reused"] for item in separate)
    assert len({item["project"]["project_id"] for item in separate}) == 6
    rejected = await client.post(endpoint, json={**direction(), "search_volume": 10000, "source_type": "OBSERVED"})
    assert rejected.status_code == 422

    path = f"/api/v1/candidates/{original['project_id']}"
    attached_body = {key: value for key, value in direction(
        entrypoint="competition", keyword="laptop fan", title="Compare adjacent category",
    ).items() if key not in {"marketplace", "category"}}
    attached = await post(client, path + "/research-notes", attached_body, revision=1)
    assert attached["reused"] is False
    assert attached["project"]["revision"] == 2
    attached_note = attached["project"]["sections"]["evidence"]["research_notes"][-1]
    assert attached_note["keyword"] == "laptop fan"
    assert attached_note["source_type"] == "INFERRED"
    assert attached_note["is_scoring_eligible"] is False
    duplicate = await post(client, path + "/research-notes", attached_body, revision=2)
    assert duplicate["reused"] and duplicate["project"]["revision"] == 2
    assert len(duplicate["project"]["sections"]["evidence"]["research_notes"]) == 2
    stale = await client.post(path + "/research-notes", headers={"If-Match": "1"}, json=attached_body)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "REVISION_CONFLICT"

    edited = await client.patch(path, headers={"If-Match": "2"}, json={"keyword": "different candidate"})
    edited_project = edited.json()["data"]
    assert edited_project.get("research_identity") is None
    assert len(edited_project["sections"]["evidence"]["research_notes"]) == 2
    regenerated = await post(client, endpoint, direction())
    assert regenerated["reused"] is False
    assert regenerated["project"]["project_id"] != original["project_id"]


async def test_task_request_and_active_action_are_idempotent_without_closing_gates(client):
    candidate = await post(client, "/api/v1/candidates", {"keyword": "fixture task"})
    project_id = candidate["project_id"]
    path = f"/api/v1/candidates/{project_id}"
    task_body = {"title": "Confirm the current quote", "type": "INQUIRY",
                 "request_id": "request-first", "action_key": "gate:supply"}
    created = await post(client, path + "/tasks", task_body, revision=1)
    [task] = created["tasks"]
    assert created["revision"] == 2
    replay = await post(client, path + "/tasks", task_body, revision=2)
    assert replay["revision"] == 2 and replay["tasks"] == [task]
    conflict = await client.post(path + "/tasks", headers={"If-Match": "2"}, json={**task_body, "title": "Different"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == {"code": "TASK_REQUEST_CONFLICT", "task_id": task["task_id"]}
    stale = await client.post(path + "/tasks", headers={"If-Match": "1"}, json=task_body)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "REVISION_CONFLICT"
    active_repeat = await post(client, path + "/tasks", {**task_body, "request_id": "request-next"}, revision=2)
    assert active_repeat["revision"] == 2 and active_repeat["tasks"] == [task]

    completed = await client.patch(
        path + f"/tasks/{task['task_id']}", headers={"If-Match": "2"}, json={"status": "DONE"},
    )
    complete_project = completed.json()["data"]
    assert complete_project["revision"] == 3
    assert complete_project["system_assessment"]["evidence_gate"]["checks"]["supplier_match"]["status"] == "missing"
    queue = (await client.get("/api/v1/dashboard/today")).json()["data"]["queue"]
    assert any(item["id"] == f"{project_id}:gate:supply" for item in queue)
    original_again = await post(client, path + "/tasks", task_body, revision=3)
    assert original_again["revision"] == 3 and len(original_again["tasks"]) == 1
    fresh = await post(client, path + "/tasks", {**task_body, "request_id": "request-future"}, revision=3)
    assert fresh["revision"] == 4 and len(fresh["tasks"]) == 2
    assert [task["status"] for task in fresh["tasks"]] == ["DONE", "PENDING"]
