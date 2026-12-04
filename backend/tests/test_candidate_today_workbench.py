from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from app.api.v1 import candidates
from app.main import app
from app.services import candidate_workbench_service
from app.services.candidate_project_service import CandidateProjectStore


async def test_today_queue_projects_current_evidence_tasks_and_review_without_writes(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(candidate_workbench_service, "candidate_project_store", store)
    now = datetime.now(timezone.utc)
    blocked = store.create({"name": "Risk", "keyword": "fixture risk"})
    blocked = store.add_risk_review(blocked["project_id"], {
        "checks": {"patent": {"result": "BLOCKED", "reason": "Confirmed design conflict", "reference": "fixture"}},
    }, expected_revision=blocked["revision"])

    supplying = store.create({"name": "Supply", "keyword": "fixture supply"})
    supplying = store.add_task(supplying["project_id"], {
        "title": "Confirm matching quote", "type": "SUPPLIER_INQUIRY", "action_key": "gate:supply",
        "due_at": (now - timedelta(days=1)).isoformat(),
    }, expected_revision=supplying["revision"])
    supply_task_id = supplying["tasks"][-1]["task_id"]
    supplying = store.add_task(supplying["project_id"], {
        "title": "Collect other evidence", "type": "DATA",
    }, expected_revision=supplying["revision"])
    supplying = store.update_task(
        supplying["project_id"], supplying["tasks"][-1]["task_id"], {"status": "DONE"},
        expected_revision=supplying["revision"],
    )

    launched, _ = store.create_from_source(
        {"name": "Review", "keyword": "fixture review"},
        {"kind": "OFFER_URL", "offer_id": "123456", "offer_url": "https://detail.1688.com/offer/123456.html"},
        {"name": "retail", "attributes": {}}, {"label": "retail pack", "units_per_sale": 2},
    )
    launched = store.add_execution_record(launched["project_id"], {
        "type": "LAUNCH", "request_id": "launch-fixture", "occurred_at": (now - timedelta(days=65)).isoformat(),
    }, expected_revision=launched["revision"])
    launch_id = launched["execution_records"][-1]["launch_id"]
    launched = store.add_review(launched["project_id"], {
        "horizon_days": 30, "launch_id": launch_id, "request_id": "review-fixture",
        "actual": {
            "period_start": (now - timedelta(days=65)).isoformat(), "period_end": (now - timedelta(days=35)).isoformat(),
            "currency": "USD", "sales_unit": {"label": "retail pack", "units_per_sale": 2},
            "data_mode": "observed", "source_reference": "Fixture settlement report", "sold_units": 0,
        },
    }, expected_revision=launched["revision"])

    original = {item["project_id"]: (item["revision"], item["tasks"]) for item in store.list_projects()}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        first_response = await client.get("/api/v1/dashboard/today")
        second_response = await client.get("/api/v1/dashboard/today")
    assert first_response.status_code == 200
    first, second = first_response.json()["data"], second_response.json()["data"]
    assert first["queue"] == second["queue"]
    assert first["summary"]["projects"] == 3
    assert first["summary"]["blocked_projects"] == 1
    assert first["summary"]["active_tasks"] == 1
    assert first["summary"]["due_reviews"] == 1
    assert first["summary"]["overdue_items"] == 2
    assert first["summary"]["queue_items"] == len(first["queue"])
    assert first["queue"][0]["kind"] == "blocker"
    assert "Confirmed design conflict" in first["queue"][0]["reasons"][0]["label"]
    task = next(item for item in first["queue"] if item["kind"] == "task")
    assert task["destination"] == {"workspace": "execution", "task_id": supply_task_id}
    assert task["priority"] == "overdue"
    assert {"supplier_match", "supplier_freshness"} <= {reason["key"] for reason in task["reasons"]}
    assert not any(
        item["project_id"] == supplying["project_id"] and item["kind"] == "gate_gap"
        and item["destination"]["workspace"] == "supply"
        for item in first["queue"]
    )
    review = next(item for item in first["queue"] if item["kind"] == "review")
    assert review["destination"] == {"workspace": "review", "horizon": 60, "launch_id": launch_id}
    assert "打样" not in " ".join(item["title"] for item in first["queue"] if item["project_id"] == launched["project_id"])
    assert {item["project_id"]: (item["revision"], item["tasks"]) for item in store.list_projects()} == original


async def test_today_groups_risk_and_economics_separately_and_respects_paused_intent(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(candidate_workbench_service, "candidate_project_store", store)
    now = datetime.now(timezone.utc)
    project = store.create({"name": "Fixture", "keyword": "fixture"})
    project_id = project["project_id"]
    project = store.add_task(project_id, {
        "title": "Risk investigation without an explicit action link", "type": "RISK_REVIEW",
    }, expected_revision=1)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        async def queue():
            response = await client.get("/api/v1/dashboard/today")
            assert response.status_code == 200
            return response.json()["data"]["queue"]

        initial = await queue()
        by_id = {item["id"]: item for item in initial}
        risk = by_id[f"{project_id}:gate:risk"]
        economics = by_id[f"{project_id}:gate:economics"]
        assert risk["destination"] == {"workspace": "profit-risk", "anchor": "risk-review"}
        assert economics["destination"] == {"workspace": "profit-risk", "anchor": "profit-scenarios"}
        assert {reason["key"] for reason in risk["reasons"]} == {"risk_review"}

        local_zone = ZoneInfo("Asia/Shanghai")
        project = store.add_task(project_id, {
            "title": "Risk review due today", "action_key": "gate:risk",
            "due_at": datetime.combine(now.astimezone(local_zone).date(), time.max, local_zone).isoformat(),
        }, expected_revision=project["revision"])
        linked_id = project["tasks"][-1]["task_id"]
        linked = {item["id"]: item for item in await queue()}
        assert risk["id"] not in linked and economics["id"] in linked
        assert linked[f"{project_id}:task:{linked_id}"]["priority"] == "due"
        assert "risk_review" in {reason["key"] for reason in linked[f"{project_id}:task:{linked_id}"]["reasons"]}

        project = store.add_override(project_id, {
            "decision": "WATCH", "reason": "Wait for reviewed evidence.",
        }, expected_revision=project["revision"])
        paused = await queue()
        assert [item["id"] for item in paused] == [f"{project_id}:task:{linked_id}"]

        project = store.add_execution_record(project_id, {
            "type": "LAUNCH", "request_id": "launch-fixture", "occurred_at": (now - timedelta(days=32)).isoformat(),
        }, expected_revision=project["revision"])
        project = store.add_risk_review(project_id, {
            "checks": {"patent": {"result": "BLOCKED", "reference": "Fixture", "reason": "Confirmed real risk"}},
        }, expected_revision=project["revision"])
        launched = await queue()
        assert launched[0]["kind"] == "blocker"
        assert any(item["kind"] == "review" for item in launched)
        assert any(
            item["id"] == f"{project_id}:task:{linked_id}"
            and "risk_review" in {reason["key"] for reason in item["reasons"]}
            for item in launched
        )
        assert not any(item["id"] == economics["id"] for item in launched)
        assert project["user_decision"]["decision"] == "WATCH"


def test_negative_base_profit_blocker_links_to_profit_not_risk_review():
    queue = candidate_workbench_service.build_today_workbench([{
        "project_id": "fixture", "name": "Fixture", "revision": 2,
        "system_assessment": {"hard_blockers": ["基准场景利润率为负"]},
    }])["queue"]
    [blocker] = queue
    assert blocker["destination"] == {"workspace": "profit-risk", "anchor": "profit-scenarios"}


async def test_today_deadlines_use_local_date_and_aware_instants(tmp_path, monkeypatch):
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 8, 18, tzinfo=timezone.utc).astimezone(tz)

    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(candidate_workbench_service, "candidate_project_store", store)
    monkeypatch.setattr(candidate_workbench_service, "datetime", FrozenDatetime)
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    project = store.create({"name": "Time", "keyword": "fixture time"})
    project_id = project["project_id"]
    for legacy in ("2026-11-08", "2026-11-08T12:30:00"):
        project = store.add_task(project_id, {"title": legacy, "due_at": legacy}, expected_revision=project["revision"])
    project = store.add_execution_record(project_id, {
        "type": "LAUNCH", "request_id": "launch-fixture", "occurred_at": "2026-10-09T20:00:00Z",
    }, expected_revision=project["revision"])
    task_url = f"/api/v1/candidates/{project_id}/tasks"
    today_url = "/api/v1/dashboard/today"
    headers = {"If-Match": str(project["revision"])}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for invalid in ("2026-11-08", "2026-11-08T20:00:00", "1794163200", 1794163200):
            assert (await client.post(task_url, headers=headers, json={"title": "Invalid", "due_at": invalid})).status_code == 422
        created = await client.post(task_url, headers=headers, json={"title": "Explicit", "due_at": "2026-11-09T03:00:00+08:00"})
        assert created.status_code == 200
        project = created.json()["data"]
        task = project["tasks"][-1]
        assert task["due_at"] == "2026-11-09T03:00:00+08:00"
        east = (await client.get(today_url)).json()["data"]
        west = (await client.get(today_url, params={"timezone": "America/Los_Angeles"})).json()["data"]
        utc = (await client.get(today_url, params={"timezone": "UTC"})).json()["data"]
        assert (await client.get(today_url, params={"timezone": "invalid/zone"})).status_code == 422
        assert (east["timezone"], west["timezone"]) == ("Asia/Shanghai", "America/Los_Angeles")
        for data in (east, west, utc):
            items = {item["title"]: item for item in data["queue"]}
            assert items["Explicit"]["due_at"] == "2026-11-08T19:00:00+00:00"
            assert items["Explicit"]["priority"] == "due"
            for legacy in ("2026-11-08", "2026-11-08T12:30:00"):
                assert items[legacy]["due_at"] is None and not items[legacy]["overdue"]
                assert legacy in items[legacy]["deadline_warning"]
            assert any(item["kind"] == "review" and item["priority"] == "due" for item in data["queue"])
        # The same instant is tomorrow in UTC and today in Shanghai.
        task_url += f"/{task['task_id']}"
        headers = {"If-Match": str(project["revision"])}
        changed = await client.patch(task_url, headers=headers, json={"due_at": "2026-11-09T01:00:00Z"})
        assert changed.status_code == 200
        project = changed.json()["data"]
        for zone, priority in (("Asia/Shanghai", "due"), ("UTC", "normal")):
            data = (await client.get(today_url, params={"timezone": zone})).json()["data"]
            assert next(item for item in data["queue"] if item["title"] == "Explicit")["priority"] == priority
        stale = await client.patch(task_url, headers=headers, json={"due_at": None})
        assert stale.status_code == 409
        headers = {"If-Match": str(project["revision"])}
        assert (await client.patch(task_url, headers=headers, json={"due_at": "2026-11-09T01:00:00"})).status_code == 422
        cleared = await client.patch(task_url, headers=headers, json={"due_at": None})
        assert cleared.status_code == 200 and cleared.json()["data"]["tasks"][-1]["due_at"] is None


def test_today_filters_generated_tasks_to_the_active_scoped_snapshot(tmp_path):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    project = store.create({"name": "Official task", "keyword": "fixture", "asin": "B000000001"})
    project_id = project["project_id"]
    for source in ("old", "current"):
        project = store.add_amazon_api_snapshot(project_id, {
            "snapshot_id": source, "marketplace": "US", "return_topics": [{"topic": source}],
        }, generated_tasks=[{
            "type": "QC", "title": f"QC {source}", "details": {"source_snapshot_id": source},
            "due_at": "2026-11-08T16:00:00Z",
        }], expected_revision=project["revision"])
    assert len(project["tasks"]) == 2
    now = datetime(2026, 11, 8, 18, tzinfo=timezone.utc)
    today = candidate_workbench_service.build_today_workbench([project], now=now)
    assert today["summary"]["active_tasks"] == 1
    [task] = [item for item in today["queue"] if item["kind"] == "task"]
    assert task["title"] == "QC current" and task["overdue"]
    assert "return_risk_review" in {reason["key"] for reason in task["reasons"]}
    project = store.update(project_id, {"keyword": "different scope"}, expected_revision=project["revision"])
    assert len(project["tasks"]) == 2
    today = candidate_workbench_service.build_today_workbench([project], now=now)
    assert today["summary"]["active_tasks"] == 0
    assert not any(item["kind"] == "task" for item in today["queue"])
