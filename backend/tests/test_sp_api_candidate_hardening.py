"""Decision-grade official evidence boundaries; all storage is temporary."""
from copy import deepcopy

import pytest

from app.services.candidate_project_service import CandidateProjectStore


@pytest.fixture
def candidate(tmp_path):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    project = store.create({"name": "Research bottle", "keyword": "water bottle", "target_market": "US", "asin": "B012345678"})
    return store, project


def _topic(label="Leaks", version="payload-v1"):
    return {"kind": "return", "sentiment": "not_applicable", "topic": label,
            "topic_id": "topic-" + label, "evidence_version": version,
            "source_evidence_id": "evidence-" + version,
            "endpoint": "browse_node_return_topics", "entity_type": "browse_node", "entity_id": "123"}


def _snapshot(sid, topics=None, *, status="complete", marketplace="US"):
    return {"schema": "amazon_official_bundle.v2", "snapshot_id": sid,
            "marketplace": marketplace, "seller_account_alias": "default", "status": status,
            "review_topics": [], "return_topics": topics or [], "listing_requirements": [],
            "components": {"browse_node_return_topics": {
                "requested": True, "status": "available" if topics else "failed" if status == "partial" else "empty",
            }}}


def _tasks(snapshot):
    return [{"type": "QC", "title": "核对退货主题：" + t["topic"],
             "details": {**deepcopy(t), "topic": deepcopy(t),
                         "source_snapshot_id": snapshot["snapshot_id"], "deliverable": "return_inspection"}}
            for t in snapshot["return_topics"]]


def _bind(store, project, snapshot):
    return store.add_amazon_api_snapshot(project["project_id"], snapshot, _tasks(snapshot), expected_revision=project["revision"])


def _gate(project):
    return project["system_assessment"]["evidence_gate"]["checks"]["return_risk_review"]


@pytest.mark.parametrize("status", ["partial", "complete"])
def test_failed_or_empty_refresh_never_clears_known_pending_return_risk(candidate, status):
    store, project = candidate
    project = _bind(store, project, _snapshot("old", [_topic()]))
    original_task = project["tasks"][0]["task_id"]
    assert _gate(project)["status"] == "failed"
    project = _bind(store, project, _snapshot("new", status=status))
    assert _gate(project)["status"] == "failed"
    assert _gate(project)["task_ids"] == [original_task]
    assert _gate(project)["source_snapshot_ids"] == ["old"]
    project = store.update_task(project["project_id"], original_task, {"status": "DONE"}, expected_revision=project["revision"])
    assert _gate(project)["status"] == "passed"


def test_rewrapping_same_evidence_reuses_tasks_and_completed_state(candidate):
    store, project = candidate
    project = _bind(store, project, _snapshot("wrap-1", [_topic()]))
    task_id = project["tasks"][0]["task_id"]
    project = store.update_task(project["project_id"], task_id, {"status": "DONE"}, expected_revision=project["revision"])
    project = _bind(store, project, _snapshot("wrap-2", [_topic()]))
    assert len(project["tasks"]) == 1
    assert project["tasks"][0]["task_id"] == task_id
    assert project["tasks"][0]["status"] == "DONE"
    assert project["tasks"][0]["details"]["source_snapshot_ids"] == ["wrap-1", "wrap-2"]
    assert _gate(project)["status"] == "passed"
    assert len(_gate(project)["obligations"]) == 1


def test_new_evidence_version_requires_new_qc_without_rewriting_old_task(candidate):
    store, project = candidate
    project = _bind(store, project, _snapshot("old", [_topic()]))
    first_task = project["tasks"][0]["task_id"]
    project = store.update_task(project["project_id"], first_task, {"status": "DONE"}, expected_revision=project["revision"])
    project = _bind(store, project, _snapshot("updated", [_topic(version="payload-v2")]))
    assert len(project["tasks"]) == 2
    assert [t["status"] for t in project["tasks"]] == ["DONE", "PENDING"]
    assert _gate(project)["status"] == "failed"
    assert len(_gate(project)["obligations"]) == 2


def test_all_known_return_topics_need_matching_completed_tasks(candidate):
    store, project = candidate
    snapshot = _snapshot("many", [_topic("Leaks"), _topic("Broken")])
    project = _bind(store, project, snapshot)
    project = store.update_task(project["project_id"], project["tasks"][0]["task_id"], {"status": "DONE"})
    assert _gate(project)["status"] == "failed"
    project = store.update_task(project["project_id"], project["tasks"][1]["task_id"], {"status": "DONE"})
    assert _gate(project)["status"] == "passed"


def test_exact_bind_replay_is_read_only_even_with_original_stale_revision(candidate):
    store, project = candidate
    original_revision = project["revision"]
    snapshot = _snapshot("idempotent", [_topic()])
    bound = _bind(store, project, snapshot)
    replay = store.add_amazon_api_snapshot(project["project_id"], snapshot, _tasks(snapshot), expected_revision=original_revision)
    assert replay["revision"] == bound["revision"]
    assert replay["updated_at"] == bound["updated_at"]
    assert len(replay["amazon_official"]["api_snapshots"]) == 1
    assert replay["tasks"] == bound["tasks"]
    altered = {**snapshot, "status": "partial"}
    with pytest.raises(ValueError, match="相同官方快照"):
        store.add_amazon_api_snapshot(project["project_id"], altered, expected_revision=replay["revision"])


def test_current_scope_excludes_old_product_and_account_without_deleting_history(candidate):
    store, project = candidate
    project = _bind(store, project, _snapshot("old-scope", [_topic()]))
    project = store.update(project["project_id"], {"asin": "B099999999"}, expected_revision=project["revision"])
    gate = project["system_assessment"]["evidence_gate"]
    assert gate["active_api_snapshot_id"] is None
    assert _gate(project)["source_snapshot_ids"] == []
    assert len(project["amazon_official"]["api_snapshots"]) == 1
    assert project["tasks"][0]["status"] == "PENDING"


def test_new_account_scope_does_not_reuse_prior_account_completed_task(candidate):
    store, project = candidate
    project = _bind(store, project, _snapshot("account-a", [_topic()]))
    project = store.update_task(project["project_id"], project["tasks"][0]["task_id"], {"status": "DONE"})
    project = store.update(project["project_id"], {"seller_account_alias": "second"})
    assert project["system_assessment"]["evidence_gate"]["active_api_snapshot_id"] is None
    new_account = {**_snapshot("account-b", [_topic()]), "seller_account_alias": "second"}
    project = _bind(store, project, new_account)
    assert len(project["tasks"]) == 2
    assert [t["status"] for t in project["tasks"]] == ["DONE", "PENDING"]
    assert _gate(project)["status"] == "failed"
    assert _gate(project)["source_snapshot_ids"] == ["account-b"]


def test_generated_provenance_cannot_be_rewritten_through_task_details(candidate):
    store, project = candidate
    project = _bind(store, project, _snapshot("original", [_topic()]))
    task = deepcopy(project["tasks"][0])
    project = store.update_task(project["project_id"], task["task_id"], {"details": {
        "kind": "review", "topic_id": "fake", "evidence_version": "fake",
        "source_snapshot_ids": ["fake"], "candidate_scope": {}, "inspection_notes": "Checked seal against source",
    }}, expected_revision=project["revision"])
    changed = project["tasks"][0]["details"]
    for key in ("kind", "topic_id", "evidence_version", "source_snapshot_ids", "candidate_scope"):
        assert changed[key] == task["details"][key]
    assert changed["inspection_notes"] == "Checked seal against source"


def test_manual_only_path_has_no_invented_cf_requirement(candidate):
    _, project = candidate
    assert _gate(project)["status"] == "passed"
    assert _gate(project)["obligations"] == []
    feedback = project["system_assessment"]["evidence_gate"]["checks"]["customer_feedback"]
    assert feedback["required"] is False and feedback["status"] == "missing"


def test_partial_component_is_not_complete_feedback_evidence(candidate):
    store, project = candidate
    snap = _snapshot("partial", status="partial")
    snap["components"]["item_review_topics"] = {"requested": True, "status": "available"}
    project = _bind(store, project, snap)
    feedback = project["system_assessment"]["evidence_gate"]["checks"]["customer_feedback"]
    assert feedback["status"] == "failed" and feedback["coverage"] == "partial"
    assert feedback["required"] is False


def test_actual_v2_normalizer_and_task_builder_preserve_polarity_and_idempotency(candidate):
    from app.services.amazon_official_evidence_service import extract_feedback_topics, build_official_followup_tasks
    store, project = candidate
    reviews = extract_feedback_topics({"item_review_topics": {
        "asin": "B012345678", "marketplaceId": "ATVPDKIKX0DER", "topics": {
            "positiveTopics": [{"topic": "Durability", "asinMetrics": {"numberOfMentions": 90},
                                "browseNodeMetrics": {"starRatingImpact": 0.3}}],
            "negativeTopics": [{"topic": "Durability", "asinMetrics": {"numberOfMentions": 12}}],
        }}}, "review")
    returns = extract_feedback_topics({"browse_node_return_topics": {
        "browseNodeId": "123", "marketplaceId": "ATVPDKIKX0DER",
        "topics": [{"topic": "Leaks"}],
    }}, "return")
    assert len(reviews) == 2 and {t["sentiment"] for t in reviews} == {"positive", "negative"}
    assert next(t for t in reviews if t["sentiment"] == "positive")["star_rating_impact"] is None
    assert len(returns) == 1
    snapshot = {**_snapshot("real-contract", returns), "review_topics": reviews}
    tasks = build_official_followup_tasks(snapshot)
    assert len(tasks) == 4  # One return QC plus three negative-review actions.
    assert not any(t["details"].get("sentiment") == "positive" for t in tasks)
    project = store.add_amazon_api_snapshot(project["project_id"], snapshot, tasks)
    assert _gate(project)["status"] == "failed"
    return_task = next(t for t in project["tasks"] if t["details"]["kind"] == "return")
    project = store.update_task(project["project_id"], return_task["task_id"], {"status": "DONE"})
    assert _gate(project)["status"] == "passed"  # Unrelated review QC isn't a return obligation.
    new_wrapper = {**snapshot, "snapshot_id": "real-contract-rewrapped"}
    project = store.add_amazon_api_snapshot(project["project_id"], new_wrapper, build_official_followup_tasks(new_wrapper))
    assert len(project["tasks"]) == 4
    assert _gate(project)["status"] == "passed"


def test_listing_requirement_task_is_deduplicated_by_schema_evidence_version(candidate):
    store, project = candidate
    for sid in ("schema-wrap-1", "schema-wrap-2"):
        snapshot = _snapshot(sid)
        task = {"type": "COMPLIANCE", "title": "核对 Amazon 上架属性", "details": {
            "source_snapshot_id": sid, "evidence_version": "same-schema-content",
            "topic_id": None, "kind": "listing", "deliverable": "listing_requirements",
            "required_fields": ["brand"], "schema_status": "unresolved",
        }}
        project = store.add_amazon_api_snapshot(project["project_id"], snapshot, [task])
    assert len(project["tasks"]) == 1
    assert project["tasks"][0]["details"]["source_snapshot_ids"] == ["schema-wrap-1", "schema-wrap-2"]
