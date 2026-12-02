from datetime import datetime, timezone

import httpx
import pytest

from app.api.v1 import candidates
from app.core.selection_db import DocumentTransaction
from app.main import app
from app.services import candidate_project_service, candidate_workbench_service
from app.services.candidate_project_service import CandidateProjectStore


@pytest.fixture
async def client(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(candidate_workbench_service, "candidate_project_store", store)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as session:
        yield session


SALES_UNIT = {"label": "retail pack", "units_per_sale": 2}


def source(offer_id):
    return {
        "source": {"kind": "OFFER_URL", "url": f"https://detail.1688.com/offer/{offer_id}.html"},
        "variant": {"name": "Blue", "attributes": {}},
        "sales_unit": SALES_UNIT,
    }


def revision(project):
    return {"If-Match": str(project["revision"])}


async def post(client, path, payload, project=None):
    response = await client.post(path, json=payload, headers=revision(project) if project else {})
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_two_launches_keep_independent_review_heads_and_scope(client, monkeypatch):
    class ReviewClock(datetime):
        @classmethod
        def now(cls, tz=None):
            fixed = cls(2026, 11, 20, 12, tzinfo=timezone.utc)
            return fixed.astimezone(tz) if tz is not None else fixed.replace(tzinfo=None)

    monkeypatch.setattr(candidate_project_service, "datetime", ReviewClock)
    monkeypatch.setattr(candidate_workbench_service, "datetime", ReviewClock)
    project = (await post(client, "/api/v1/candidates/from-1688", {
        **source("123456"), "marketplace": "US", "keyword": "Cohort fixture",
    }))["project"]
    path = f"/api/v1/candidates/{project['project_id']}"
    execution_url, review_url = path + "/execution-records", path + "/reviews"
    base_body = {
        "type": "LAUNCH", "request_id": "launch-1", "timezone": "America/Los_Angeles",
        "occurred_at": "2026-10-03T20:00:00Z",
    }
    for patch in ({"timezone": "Invalid/zone"}, {"occurred_at": "2026-10-03"}, {"request_id": None}, {"type": "MADE_UP"}):
        invalid = await client.post(execution_url, headers=revision(project), json={**base_body, **patch})
        assert invalid.status_code == 422
    first = await post(client, execution_url, base_body, project)
    first_id = first["execution_records"][0]["launch_id"]
    replayed = await post(client, execution_url, base_body, first)
    assert replayed["revision"] == first["revision"] and replayed["execution_records"] == first["execution_records"]
    conflict = await client.post(execution_url, headers=revision(first), json={**base_body, "notes": "Changed"})
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "EXECUTION_REQUEST_CONFLICT"
    stale = await client.post(execution_url, headers=revision(project), json=base_body)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "REVISION_CONFLICT"

    second = await post(client, execution_url, {
        **base_body, "request_id": "launch-2", "occurred_at": "2026-10-05T20:00:00Z",
    }, first)
    second_id = second["execution_records"][-1]["launch_id"]
    assert first_id != second_id
    assert second["execution_records"][0]["assessment_snapshot_id"] != second["execution_records"][1]["assessment_snapshot_id"]
    due = second["system_assessment"]["workflow"]["due_reviews"]
    assert {(item["launch_id"], item["horizon_days"]) for item in due} == {(first_id, 30), (second_id, 30)}
    # Launch-local 13:00 is UTC 20:00 in October and 21:00 after the November fall-back.
    deadline = next(item["due_at"] for item in due if item["launch_id"] == first_id)
    assert deadline == "2026-11-02T21:00:00+00:00"

    actual = {
        "period_start": base_body["occurred_at"], "period_end": deadline, "currency": "USD",
        "sales_unit": SALES_UNIT, "data_mode": "observed", "source_reference": "Merchant settlement report",
        "sold_units": 0, "selling_price": 20, "net_profit_per_unit": -2,
    }
    review_body = {"launch_id": first_id, "horizon_days": 30, "request_id": "early", "actual": actual}
    for patch in ({"launch_id": "other-project"}, {"actual": {**actual, "period_start": "2026-10-02T20:00:00Z"}}):
        invalid = await client.post(review_url, headers=revision(second), json={**review_body, **patch})
        assert invalid.status_code == 422
    early = await post(client, review_url, {
        **review_body, "actual": {**actual, "period_end": "2026-10-13T20:00:00Z"},
    }, second)
    early_review = early["reviews"][-1]
    assert not early_review["horizon_mature"] and not early_review["completed"]
    assert early_review["eligibility"]["has_observed_values"]
    assert early["workflow_stage"] == "LAUNCHED"
    assert len(early["system_assessment"]["workflow"]["due_reviews"]) == 2

    source_change = await client.patch(path + "/source", headers=revision(early), json={
        **source("234567"), "sales_unit": {"label": "case", "units_per_sale": 8},
    })
    assert source_change.status_code == 200, source_change.text
    changed = source_change.json()["data"]
    assert changed["workflow_stage"] == "COLLECTED"
    assert all(not item["current_scope"] for item in changed["system_assessment"]["workflow"]["review_schedule"])
    observed_body = {
        **review_body, "request_id": "mature", "supersedes_review_id": early_review["review_id"],
    }
    observed = await post(client, review_url, observed_body, changed)
    observed_review = observed["reviews"][-1]
    assert observed_review["horizon_mature"] and observed_review["completed"]
    assert observed_review["actual"]["sold_units"] == 0 and observed_review["actual"]["selling_price"] == 20
    assert observed_review["actual_metrics"]["monthly_units"] == 0
    assert observed_review["actual_metrics"]["net_profit_per_unit"] is None
    assert not observed_review["eligibility"]["has_learning_values"]
    assert observed["workflow_stage"] == "COLLECTED"
    assert observed["reviews"][0] == early_review
    assert len(observed["system_assessment"]["workflow"]["due_reviews"]) == 1
    assert observed["system_assessment"]["workflow"]["due_reviews"][0]["launch_id"] == second_id

    replayed = await post(client, review_url, observed_body, observed)
    assert replayed["revision"] == observed["revision"] and replayed["reviews"] == observed["reviews"]
    conflict = await client.post(review_url, headers=revision(observed), json={**observed_body, "lessons": "Changed"})
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "REVIEW_REQUEST_CONFLICT"
    conflict = await client.post(review_url, headers=revision(observed), json={**observed_body, "request_id": "bad-head"})
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "REVIEW_HEAD_CONFLICT"
    research = await post(client, review_url, {
        **review_body, "request_id": "research", "supersedes_review_id": observed_review["review_id"],
        "actual": {**actual, "data_mode": "estimated"},
    }, observed)
    assert research["reviews"][1] == observed_review
    assert research["reviews"][-1]["horizon_mature"] and not research["reviews"][-1]["completed"]
    reminders = (await client.get("/api/v1/candidates/reminders/due")).json()["data"]["records"]
    assert {item["launch_id"] for item in reminders} == {first_id, second_id}
    today = (await client.get("/api/v1/dashboard/today", params={"timezone": "Asia/Shanghai"})).json()["data"]
    review_items = [item for item in today["queue"] if item["kind"] == "review"]
    assert {item["destination"]["launch_id"] for item in review_items} == {first_id, second_id}
    assert len({item["id"] for item in review_items}) == 2


def test_launch_and_its_baseline_roll_back_together(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    project = store.create({"keyword": "Rollback fixture"})
    project_id = project["project_id"]
    replace = DocumentTransaction.replace

    def fail_before_commit(self, *args, **kwargs):
        replace(self, *args, **kwargs)
        raise RuntimeError("launch not committed")

    with monkeypatch.context() as patch:
        patch.setattr(DocumentTransaction, "replace", fail_before_commit)
        with pytest.raises(RuntimeError, match="launch not committed"):
            store.add_execution_record(project_id, {"type": "LAUNCH", "request_id": "atomic"}, expected_revision=1)
    unchanged = store.get(project_id)
    assert unchanged["revision"] == 1 and unchanged["execution_records"] == unchanged["decision_snapshots"] == []
    saved = store.add_execution_record(project_id, {"type": "LAUNCH", "request_id": "atomic"}, expected_revision=1)
    [launch] = saved["execution_records"]
    [snapshot] = saved["decision_snapshots"]
    assert launch["assessment_snapshot_id"] == snapshot["snapshot_id"]
    assert launch["assessment_id"] == snapshot["system_assessment"]["assessment_id"]
