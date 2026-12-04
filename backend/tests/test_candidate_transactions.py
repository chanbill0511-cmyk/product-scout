import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import sqlite3
from threading import Barrier

import httpx
import pytest

from app.api.v1 import candidates
from app.core.selection_db import DocumentTransaction, RevisionConflict, SelectionDatabaseError
from app.main import app
from app.services.candidate_project_service import CANDIDATE_NAMESPACE, CandidateProjectStore


def test_sqlite_candidate_cas_across_two_connections(tmp_path):
    path = tmp_path / "selection.sqlite3"
    left = CandidateProjectStore(path)
    right = CandidateProjectStore(path)
    first = left.create({"name": "Before"})
    second = right.create({"name": "Separate"})

    def race(operations):
        barrier = Barrier(len(operations))

        def edit(store, project, value):
            barrier.wait(timeout=5)
            try:
                return store.update(project["project_id"], {"name": value}, expected_revision=project["revision"])
            except RevisionConflict as exc:
                return exc

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            futures = [pool.submit(edit, *operation) for operation in operations]
            return [future.result(timeout=10) for future in futures]

    outcomes = race([(left, first, "Left"), (right, first, "Right")])
    [winner] = [item for item in outcomes if isinstance(item, dict)]
    [loser] = [item for item in outcomes if isinstance(item, RevisionConflict)]
    assert winner["revision"] == 2
    assert (loser.expected_revision, loser.current_revision) == (1, 2)
    assert left.get(first["project_id"])["name"] == winner["name"]

    edits = race([(left, winner, "Latest first"), (right, second, "Latest second")])
    assert [item["revision"] for item in edits] == [3, 2]
    assert {item["name"] for item in left.list_projects()} == {"Latest first", "Latest second"}


def test_candidate_rolls_back_after_sql_write_and_keeps_decision_snapshot_reference(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    project = store.create({"keyword": "Fixture"})
    project_id = project["project_id"]
    replace = DocumentTransaction.replace

    def fail_before_commit(self, *args, **kwargs):
        replace(self, *args, **kwargs)
        raise RuntimeError("after replace")

    with monkeypatch.context() as patch:
        patch.setattr(DocumentTransaction, "replace", fail_before_commit)
        with pytest.raises(RuntimeError, match="after replace"):
            store.add_override(project_id, {"decision": "WATCH", "reason": "Wait for input"}, expected_revision=1)
    unchanged = store.get(project_id)
    assert unchanged["revision"] == 1
    assert unchanged["decision_snapshots"] == []
    assert unchanged["overrides"] == []
    assert unchanged["user_decision"] is None

    changed = store.add_override(project_id, {"decision": "WATCH", "reason": "Wait for input"}, expected_revision=1)
    assert changed["revision"] == 2
    saved = CandidateProjectStore(store.path).get(project_id)
    decision = saved["user_decision"]
    [snapshot] = saved["decision_snapshots"]
    [audit] = saved["overrides"]
    assert audit["assessment_snapshot_id"] == decision["assessment_snapshot_id"] == snapshot["snapshot_id"]
    assert decision["assessment_id"] == snapshot["system_assessment"]["assessment_id"]
    assert snapshot["sections"]


def test_candidate_fact_and_assessment_rollback_together(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    project = store.create({"keyword": "Fixture"})
    project_id = project["project_id"]
    checks = {"checks": {
        "patent": {"result": "BLOCKED", "reference": "Fixture patent", "reason": "Matching design"},
    }}
    replace = DocumentTransaction.replace

    def fail_before_commit(self, *args, **kwargs):
        replace(self, *args, **kwargs)
        raise RuntimeError("fact not committed")

    with monkeypatch.context() as patch:
        patch.setattr(DocumentTransaction, "replace", fail_before_commit)
        with pytest.raises(RuntimeError, match="fact not committed"):
            store.add_risk_review(project_id, checks, expected_revision=1)
    unchanged = store.get(project_id)
    assert unchanged["revision"] == 1
    assert unchanged["decision_snapshots"] == []
    assert not unchanged["sections"]["risk"].get("manual_reviews")
    assert unchanged["status"] == "INSUFFICIENT_DATA"

    updated = store.add_risk_review(project_id, checks, expected_revision=1)
    assert updated["revision"] == 2
    assert updated["status"] == "BLOCKED"
    [snapshot] = updated["decision_snapshots"]
    assert snapshot["snapshot_kind"] == "assessment_change"
    assert snapshot["sections"]["risk"]["manual_reviews"] == updated["sections"]["risk"]["manual_reviews"]
    assert snapshot["system_assessment"]["assessment_id"] == updated["system_assessment"]["assessment_id"]


def test_candidate_qc_context_is_versioned_with_assessment_and_user_audit(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    project = store.create({"keyword": "Fixture", "target_market": "US"})
    project_id = project["project_id"]
    project = store.add_amazon_api_snapshot(
        project_id,
        {"snapshot_id": "official-fixture", "marketplace": "US", "return_topics": [{"topic": "Leaking lid"}]},
        generated_tasks=[{
            "type": "QC",
            "title": "Check lid",
            "details": {"source_snapshot_id": "official-fixture", "topic": {"topic": "Leaking lid"}},
        }],
        expected_revision=1,
    )
    task_id = project["tasks"][0]["task_id"]
    project = store.add_task(project_id, {"type": "QC", "title": "Unrelated inspection"}, expected_revision=2)
    project = store.update_task(
        project_id, task_id, {"status": "DONE", "details": {"verification": "first test"}},
        expected_revision=project["revision"],
    )
    first_assessment = project["system_assessment"]
    first_check = first_assessment["evidence_gate"]["checks"]["return_risk_review"]
    assert first_check["status"] == "passed"
    assert first_check["task_ids"] == [task_id]
    assert first_check["source_snapshot_ids"] == ["official-fixture"]
    decision = {"decision": "WATCH", "reason": "Review the completed test"}
    before = store.add_override(project_id, decision, expected_revision=project["revision"])
    first_snapshot_id = before["user_decision"]["assessment_snapshot_id"]
    first_snapshot = next(item for item in before["decision_snapshots"] if item["snapshot_id"] == first_snapshot_id)
    first_context = first_snapshot["system_assessment"]["evaluation_context"]
    assert first_context["candidate_scope"]["marketplace"] == "US"
    [task] = first_context["return_risk_tasks"]
    assert task["task_id"] == task_id and task["status"] == "DONE"
    assert task["details"] == next(item["details"] for item in before["tasks"] if item["task_id"] == task_id)
    assert {key: task["details"][key] for key in ("source_snapshot_id", "topic", "verification")} == {
        "source_snapshot_id": "official-fixture", "topic": {"topic": "Leaking lid"}, "verification": "first test",
    }
    assert task["details"]["candidate_scope"] == first_context["candidate_scope"]
    assert task["details"]["source_snapshot_ids"] == ["official-fixture"]
    assert task["details"]["seller_account_alias"] == "default"
    [reference] = first_context["official_snapshots"]
    [official] = before["amazon_official"][reference["collection"]]
    encoded = json.dumps(official, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    assert reference["snapshot_id"] == official["snapshot_id"]
    assert reference["content_hash"] == f"sha256:{hashlib.sha256(encoded).hexdigest()}"

    replace = DocumentTransaction.replace

    def fail_before_commit(self, *args, **kwargs):
        replace(self, *args, **kwargs)
        raise RuntimeError("QC context not committed")

    changed_tasks = deepcopy(before["tasks"])
    changed_tasks[0]["details"]["verification"] = "second test"
    with monkeypatch.context() as patch:
        patch.setattr(DocumentTransaction, "replace", fail_before_commit)
        with pytest.raises(RuntimeError, match="QC context not committed"):
            store.update(
                project_id, {"tasks": changed_tasks, "user_decision": decision},
                expected_revision=before["revision"],
            )
    unchanged = store.get(project_id)
    for key in ("revision", "tasks", "decision_snapshots", "user_decision", "overrides"):
        assert unchanged[key] == before[key]
    assert unchanged["system_assessment"]["evaluation_context"] == first_context

    updated = store.update_task(
        project_id, task_id, {"details": {"verification": "second test"}}, expected_revision=before["revision"],
    )
    second_assessment = updated["system_assessment"]
    assert second_assessment["assessment_id"] != first_assessment["assessment_id"]
    assert second_assessment["evidence_gate"]["checks"]["return_risk_review"] == first_check
    assert second_assessment["evaluation_context"]["return_risk_tasks"][0]["details"]["verification"] == "second test"
    latest = store.add_override(project_id, decision, expected_revision=updated["revision"])
    second_snapshot_id = latest["user_decision"]["assessment_snapshot_id"]
    assert second_snapshot_id != first_snapshot_id
    history = {item["snapshot_id"]: item for item in latest["decision_snapshots"]}
    assert history[first_snapshot_id] == first_snapshot
    assert history[second_snapshot_id]["system_assessment"]["evaluation_context"] == second_assessment["evaluation_context"]
    assert latest["overrides"][-1]["assessment_snapshot_id"] == second_snapshot_id


def test_candidate_sqlite_bad_db_and_payload_fail_explicitly(tmp_path):
    old_file = tmp_path / "not_a_database.sqlite3"
    old_file.write_text("not sqlite", encoding="utf-8")
    with pytest.raises(SelectionDatabaseError):
        CandidateProjectStore(old_file).list_projects()

    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    project = store.create({"name": "First"})
    with sqlite3.connect(store.path) as connection:
        connection.execute("UPDATE documents SET payload = ? WHERE namespace = ?", ("[]", CANDIDATE_NAMESPACE))
    with pytest.raises(SelectionDatabaseError, match="Invalid stored document"):
        store.get(project["project_id"])
    with pytest.raises(SelectionDatabaseError, match="Invalid stored document"):
        store.list_projects()
    with sqlite3.connect(store.path) as connection:
        connection.execute("UPDATE documents SET payload = '{}' WHERE namespace = ?", (CANDIDATE_NAMESPACE,))
    with pytest.raises(SelectionDatabaseError, match="Invalid candidate document"):
        store.get(project["project_id"])


async def test_candidate_api_uses_if_match_and_rechecks_slow_analysis(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    project = store.create({"keyword": "Fixture"})
    path = f"/api/v1/candidates/{project['project_id']}"
    started, resume = asyncio.Event(), asyncio.Event()

    async def radar(**_kwargs):
        started.set()
        await resume.wait()
        return {}

    monkeypatch.setattr(candidates, "build_opportunity_radar", radar)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        got = await client.get(path)
        assert got.json()["data"]["revision"] == 1
        missing = await client.patch(path, json={"name": "missing revision"})
        assert missing.status_code == 428
        assert missing.json()["detail"]["code"] == "IF_MATCH_REQUIRED"
        for invalid in ("*", "0", '"1', 'W/"1"', "1,2", "9223372036854775808"):
            bad = await client.patch(path, headers={"If-Match": invalid}, json={"name": "invalid"})
            assert bad.status_code == 422
            assert bad.json()["detail"]["code"] == "INVALID_IF_MATCH"

        running = asyncio.create_task(client.post(path + "/analyze", headers={"If-Match": '"1"'}, json={}))
        await asyncio.wait_for(started.wait(), timeout=5)
        edited = await client.patch(path, headers={"If-Match": "1"}, json={"name": "New"})
        assert edited.json()["data"]["revision"] == 2
        resume.set()
        stale = await asyncio.wait_for(running, timeout=5)
        assert stale.status_code == 409
        assert stale.json()["detail"] == {
            "code": "REVISION_CONFLICT", "expected_revision": 1, "current_revision": 2,
        }
        assert store.get(project["project_id"])["decision_snapshots"] == []

        analyzed = await client.post(path + "/analyze", headers={"If-Match": "2"}, json={})
        saved = analyzed.json()["data"]
        assert saved["revision"] == 3
        assert saved["name"] == "New"
        assert len(saved["decision_snapshots"]) == 1
