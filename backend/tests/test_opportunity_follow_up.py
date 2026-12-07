from copy import deepcopy
from datetime import datetime, timezone, timedelta

import httpx
import pytest

from app.api.v1 import opportunities
from app.main import app
from app.services.market_opportunity_service import MarketOpportunityStore, OPPORTUNITIES
from app.services.opportunity_follow_up import elapsed_changes
from test_opportunity_backup_integration import backup_module


@pytest.fixture
def ledger(tmp_path,monkeypatch):
    store = MarketOpportunityStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(opportunities, "market_opportunity_store", store)
    value = store.create({"keyword":"spice rack"}, request_id="initial")["opportunity"]
    return store, value["opportunity_id"]


async def test_manual_replay_conflict_and_system_reassessment_have_independent_histories(ledger,tmp_path):
    store, identity = ledger
    base = "/api/v1/opportunities"
    route = base + "/" + identity + "/follow-up"
    data = {"request_id":"follow-A", "status":"pending_inquiry","reason":"需要询问一百套的含税报价"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(route,json=data)).status_code == 428
        headers = {"If-Match":'"1"'}
        for bad in [{"reason":"  "},{"status":"arbitrary"}]:
            assert (await client.post(route,json={**data,**bad},headers=headers)).status_code == 422
        result = (await client.post(route,json=data,headers=headers)).json()["data"]["opportunity"]
        assert result["revision"] == 2 and result["follow_up"]["status"] == "pending_inquiry"
        assert result["status"] == "active" and not result["readiness"]["is_sampling_approved"]
        assert (await client.post(route,json=data,headers=headers)).json()["data"]["reused"]
        assert (await client.post(route,json={**data,"reason":"变更理由"},headers=headers)).status_code == 409
        other = {**data,"request_id":"follow-B","status":"pending_quote","reason":"已收到报价，待复核运费"}
        assert (await client.post(route,json=other,headers=headers)).status_code == 409
        assert (await client.post(route,json=other,headers={"If-Match":"2"})).status_code == 200
        row=(await client.get(base+"?compact=true")).json()["data"]["opportunities"][0]
        assert row["follow_up"]["reason"] == other["reason"] and "decision_history" not in row
    value=store.update(identity,{"user_scenario":"整理抽屉"},expected_revision=3)["opportunity"]
    history=value["decision_history"]
    assert [e["kind"] for e in history] == ["automatic","manual","manual","automatic"]
    assert history[2]["previous_status"]=="pending_inquiry" and history[2]["status"]=="pending_quote"
    assert history[-1]["previous_step"]=="SCENARIO_UNKNOWN" and history[-1]["next_step"]=="DEMAND_UNVERIFIED"
    assert all(e["reason"] and datetime.fromisoformat(e["at"]).tzinfo for e in history)
    assert value["follow_up"]["reason"]==other["reason"]
    module=backup_module()
    module.create_backup(store.db.path,tmp_path/"copy.sqlite3")
    module.restore_backup(tmp_path/"copy.sqlite3",tmp_path/"restored.sqlite3")
    assert MarketOpportunityStore(tmp_path/"restored.sqlite3").get(identity)["decision_history"]==history


def test_legacy_read_does_not_mutate_or_fabricate_past_decisions(ledger):
    store,identity=ledger
    with store.db.write() as tx:
        doc=tx.get(OPPORTUNITIES,identity)
        payload=deepcopy(doc.payload)
        del payload["follow_up"],payload["decision_history"]
        tx.replace(OPPORTUNITIES,identity,payload,expected_revision=1,updated_at=doc.updated_at)
    old=store.get(identity)
    assert old["follow_up"]["status"]=="pending_review" and old["decision_history"]==[]
    with store.db.read() as tx:
        assert "follow_up" not in tx.get(OPPORTUNITIES,identity).payload
    updated=store.follow_up(identity,dict(status="pending_sample",reason="待核实样品包装"),
                            expected_revision=2,request_id="first")["opportunity"]
    assert [row["trigger"] for row in updated["decision_history"]]==["legacy_baseline","follow_up"]
    assert not updated["readiness"]["is_sampling_approved"]


def test_evidence_expiration_is_deterministic_even_when_page_stays_closed(ledger):
    store,identity=ledger
    now=datetime.now(timezone.utc)
    store.update(identity,{"user_scenario":"整理抽屉"},expected_revision=1)
    value=store.add_demand_evidence(identity,dict(source="manual",summary="Monthly demand report",
        source_reference="Archived seller report",captured_at=now.isoformat(),period="2026-10",
        metric="SEARCH_VOLUME",value=100,data_mode="observed"),expected_revision=2,request_id="report")["opportunity"]
    assert value["decision_history"][-1]["next_step"]=="REFERENCES_MISSING"
    elapsed_changes(value,now+timedelta(days=32))
    event=value["decision_history"][-1]
    assert event["trigger"]=="expiry" and event["next_step"]=="DEMAND_UNVERIFIED"
    assert datetime.fromisoformat(event["at"])==now+timedelta(days=30,microseconds=1)
    assert "30 天" in event["reason"]
    elapsed_changes(value,now+timedelta(days=33))
    assert value["decision_history"].count(event)==1
