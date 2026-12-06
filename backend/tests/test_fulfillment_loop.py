"""Full in-process candidate journey. All statements, approvals and timestamps are fixtures."""
from datetime import datetime, timedelta, timezone
from app.api.v1 import candidates
from app.services import candidate_project_service as service
from app.schemas import review as schema
from test_candidate_decision_gate import (client, confirmed_cost, create_project, post, quote,
                                          reviewed_demand, revision_header, risk_checks)
from test_opportunity_backup_integration import backup_module


def step(kind, ref, parent=None, **fields):
    data = dict(step=kind, reference=ref, **fields)
    if parent:
        data["parent_id"] = parent
    return dict(type=kind, request_id=ref, notes="Synthetic acceptance", data=data)


async def basis(client, path):
    market = await post(client, path + "/demand-evidence", reviewed_demand())
    bundle = market["sections"]["market"]["demand_bundles"][-1]["bundle_id"]
    supplier = await post(client, path + "/supplier-confirmations", quote())
    qid = supplier["sections"]["supply_chain"]["supplier_confirmations"][-1]["quote_id"]
    risk = await post(client, path + "/risk-review", risk_checks())
    ids = [bundle, risk["sections"]["risk"]["manual_reviews"][-1]["review_id"]]
    req = confirmed_cost(qid, ids)
    saved = await post(client, path + "/profit-scenarios", req)
    assert saved["project"]["status"] == "SAMPLE"
    return req


async def rejected(client, path, body):
    r = await client.post(path, json=body, headers=await revision_header(client, path))
    assert r.status_code == 422, r.text[:150]


async def test_tracked_order_rejects_failures_and_freezes_launch(client, monkeypatch, tmp_path):
    path, _ = await create_project(client)
    events = path + "/execution-records"

    async def add(kind, ref, parent=None, **fields):
        value = await post(client, events, step(kind, ref, parent, **fields))
        return value["execution_records"][-1]

    failed = await add("SAMPLE", "bad", result="failed")
    await rejected(client, events, step("ORDER", "order1", failed["record_id"], quantity=10, approval_reference="ok"))
    sample = await add("SAMPLE", "ok", result="passed")
    order = step("ORDER", "order1", sample["record_id"], quantity=10, approval_reference="approval")
    await rejected(client, events, order)
    inputs = await basis(client, path)
    await rejected(client, events, step("ORDER", "wrongqty", sample["record_id"], quantity=11, approval_reference="approval"))
    await post(client, path + "/risk-review", risk_checks("BLOCKED"))
    await rejected(client, events, order)
    await post(client, path + "/risk-review", risk_checks())
    placed = await post(client, events, order)
    assert (await post(client, events, order))["revision"] == placed["revision"]
    row = placed["execution_records"][-1]
    assert row["fulfillment"]["goods_total"] == 200 and row["fulfillment"]["currency"] == "CNY"
    rid = row["record_id"]
    await rejected(client, events, dict(order, request_id="same-reference"))
    await rejected(client, events, step("ORDER", "another", sample["record_id"], quantity=10, approval_reference="Approval"))
    await rejected(client, events, step("PURCHASE", "bad-receipt", rid, quantity=5, rejected=6))
    receipt = await add("PURCHASE", "receipt", rid, quantity=8, rejected=1)
    assert receipt["fulfillment"]["accepted"] == 7
    await rejected(client, events, step("PURCHASE", "excess", rid, quantity=3, rejected=0))
    await add("PURCHASE", "remaining", rid, quantity=2, rejected=0)
    listing = dict(seller_sku="TEST-SKU", listing_asin="B000000001")
    await rejected(client, events, step("LAUNCH", "too-many", receipt["record_id"], quantity=8, **listing))
    launch = await add("LAUNCH", "launch", receipt["record_id"], quantity=7, **listing)
    await rejected(client, events, step("LAUNCH", "duplicate", receipt["record_id"], quantity=1, **listing))
    assert launch["fulfillment"]["order_id"] == rid and launch["predicted"]["formal_profit_eligible"]
    assert launch["predicted"]["selling_price"] == 20
    await post(client, path+"/profit-scenarios", {**inputs, "selling_price": 28})
    start = datetime.fromisoformat(launch["occurred_at"])
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (start + timedelta(days=95)).astimezone(tz)
    monkeypatch.setattr(service, "datetime", Clock)
    monkeypatch.setattr(schema, "datetime", Clock)
    totals = dict(gross_sales=90, refunds=9, goods_cost=15, shipping=10, platform_fees=17.5,
                  advertising=11, other_costs=2.5, returned_units=1)
    actual = dict(period_start=launch["occurred_at"], period_end=(start+timedelta(days=30)).isoformat(),
                  currency="USD", sales_unit=launch["sales_unit"], data_mode="observed",
                  source_reference="fixture only", sold_units=5, settlement=totals)
    reviews = path+"/reviews"
    body = dict(launch_id=launch["launch_id"], horizon_days=30, request_id="review", actual=actual,
                rule_feedback="Check paid traffic assumptions")
    await rejected(client, reviews, dict(body, actual=dict(actual, net_profit_per_unit=45)))
    await rejected(client, reviews, dict(body, actual=dict(actual, sold_units=0)))
    await rejected(client, reviews, dict(body, actual=dict(actual, sold_units=8)))
    await rejected(client, reviews, dict(body, actual=dict(actual, sales_unit={"label":"different","units_per_sale":1})))
    await rejected(client, reviews, dict(body, actual=dict(actual, settlement=dict(totals, refunds=0.005))))
    short = await post(client, reviews, dict(body, request_id="gap", actual=dict(actual,
                        period_start=(start + timedelta(days=29)).isoformat())))
    assert not short["reviews"][-1]["completed"]
    assert not short["reviews"][-1]["eligibility"]["has_learning_values"]
    body["supersedes_review_id"] = short["reviews"][-1]["review_id"]
    result = await post(client, reviews, body)
    head = result["reviews"][-1]
    check = await client.post(path+"/write-check", json={"kind":"reviews","original_revision":result["revision"]-1,"payload":body})
    assert check.json()["data"]["status"] == "committed"
    assert check.json()["data"]["record_id"] == head["review_id"]
    assert head["completed"] and head["settlement_summary"]["net_profit"] == 25
    assert head["actual_metrics"]["net_profit_per_unit"] == 5
    assert head["variance"]["selling_price"]["delta"] == -2
    assert head["eligibility"]["profit_learning_eligible"]
    for horizon in [60, 90]:
        result = await post(client, reviews, dict(body, horizon_days=horizon, request_id=f"day-{horizon}",
            actual=dict(actual, period_end=(start+timedelta(days=horizon)).isoformat()), supersedes_review_id=None))
    assert all(r["status"] == "reviewed" for r in result["system_assessment"]["workflow"]["review_schedule"])
    assert result["workflow_stage"] == "REVIEWED"
    other = (await post(client, "/api/v1/candidates", {"name":"Next", "keyword":"decision gate fixture","category":"general","target_market":"US"}))
    dest = "/api/v1/candidates/" + other["project_id"]
    lessons = (await client.get(dest + "/review-lessons")).json()["data"]
    assert len(lessons) == 3
    url = dest + "/review-lessons/" + result["project_id"] + "/"
    await rejected(client, url + short["reviews"][-1]["review_id"], {})
    adopted = await post(client, url + head["review_id"], {})
    assert adopted["tasks"][-1]["review_origin"]["review_id"] == head["review_id"]
    assert (await post(client, url + head["review_id"], {}))["revision"] == adopted["revision"]
    assert adopted["system_assessment"]["decision"] == other["system_assessment"]["decision"]
    backup = backup_module()
    file = tmp_path/"archive.sqlite3"
    backup.create_backup(candidates.candidate_project_store.db.path, file)
    backup.restore_backup(file, tmp_path/"restored.sqlite3")
    restored = service.CandidateProjectStore(tmp_path/"restored.sqlite3").get(result["project_id"])
    assert restored["reviews"] == result["reviews"] and restored["execution_records"] == result["execution_records"]


async def test_future_receipt_and_untracked_notes_cannot_authorize_order(client):
    path, _ = await create_project(client)
    events = path + "/execution-records"
    await rejected(client, events, dict(step("SAMPLE", "future", result="passed"),
                                      occurred_at=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()))
    p = await post(client, events, {"type":"SAMPLE", "notes":"legacy"})
    await rejected(client, events, step("ORDER", "wrong", p["execution_records"][-1]["record_id"],
                                       quantity=10, approval_reference="ok"))
