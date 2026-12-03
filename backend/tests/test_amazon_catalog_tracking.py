from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from app.api.v1 import opportunities
from app.services.amazon_catalog_tracking import AmazonCatalogTracking, authorization
from app.services.integration_runtime_service import AMAZON_SP
from app.services.opportunity_discovery import preview_price
from test_amazon_market_research import research
from test_opportunity_pool import ASINS, MARKET, pool, run_lookup


async def test_owner_can_record_page_counts_and_control_tracking(pool, research, monkeypatch):
    queue, store, calls, _ = pool
    runtime = research[1]
    tracker = AmazonCatalogTracking(store.db.path, runtime=runtime)
    completed = await run_lookup(queue)
    root = f'/api/v1/opportunities/discover/jobs/{completed["job_id"]}/asins/{ASINS[1]}/observations'
    owner = SimpleNamespace(id="owner")
    app = FastAPI()
    app.include_router(opportunities.router, prefix="/api/v1/opportunities")
    app.dependency_overrides[opportunities.require_owner] = lambda: owner
    monkeypatch.setattr(opportunities, "opportunity_discovery_jobs", queue)
    monkeypatch.setattr(opportunities, "amazon_catalog_tracking", tracker)
    await preview_price(queue, "owner", completed["job_id"], ASINS[1])
    before = len(calls)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        initial = (await client.get(root)).json()["data"]
        assert initial["review"] is None and initial["tracking"]["enabled"] is False and not initial["days"]
        assert (await client.put(f"{root}/review", json={})).status_code == 422
        assert (await client.put(f"{root}/review", json={"review_count": 1.3})).status_code == 422
        written = await client.put(f"{root}/review", json={"scope": "variation", "rating": 4.7, "review_count": 0})
        review = written.json()["data"]["review"]
        assert review["rating"] == 4.7 and review["rating_count"] is None and review["review_count"] == 0
        assert review["source_url"] == f"https://www.amazon.com/dp/{ASINS[1]}" and review["observed_at"]
        started = (await client.put(f"{root}/tracking", json={"enabled": True})).json()["data"]
        assert started["tracking"]["status"] == "pending" and started["tracking"]["enabled"]
        assert started["days"][0]["quote"]["price_min_usd"] == 15
        paused = (await client.put(f"{root}/tracking", json={"enabled": False})).json()["data"]
        assert paused["tracking"]["status"] == "paused" and started["days"] == paused["days"]
        assert (await client.get(root.replace(ASINS[1], "B010101010"))).status_code == 422
        owner.id = "someone-else"
        assert (await client.get(root)).status_code == 404
        assert (await client.put(f"{root}/tracking", json={"enabled": True})).status_code == 404
    assert len(calls) == before


async def test_daily_refresh_uses_official_calls_only_for_enabled_asin_and_stops_on_account_change(pool, research):
    queue, store, calls, account = pool
    runtime = research[1]
    current = datetime.now(timezone.utc) + timedelta(seconds=2)
    tracker = AmazonCatalogTracking(store.db.path, runtime=runtime, clock=lambda: current)
    completed = await run_lookup(queue)
    _, target = queue.catalog_reference("owner", completed["job_id"], ASINS[0])
    initial = len(calls)
    assert not await tracker.refresh_due(queue.service)
    tracker.set_tracking("owner", target, True, authorization(queue.service))
    assert await tracker.refresh_due(queue.service)
    assert len(calls) == initial + 2
    assert calls[-2].url.params["identifiers"] == ASINS[0]
    result = tracker.get("owner", ASINS[0])
    assert result["days"][0]["quote"]["price_min_usd"] == 25
    assert all(item["trigger"] == "catalog_tracking" for item in runtime.history(AMAZON_SP, 2))
    assert not await tracker.refresh_due(queue.service)
    account["seller_id"] = "DIFFERENT"
    current += timedelta(days=1, seconds=1)
    assert not await tracker.refresh_due(queue.service)
    assert tracker.get("owner", ASINS[0])["tracking"]["status"] == "account_changed"
    assert len(calls) == initial + 2


async def test_pausing_during_refresh_blocks_the_next_official_request(pool, research, monkeypatch):
    queue, store, calls, _ = pool
    tracker = AmazonCatalogTracking(store.db.path, runtime=research[1])
    completed = await run_lookup(queue)
    _, target = queue.catalog_reference("owner", completed["job_id"], ASINS[0])
    auth = authorization(queue.service)
    tracker.set_tracking("owner", target, True, auth)
    original = queue.service.research

    async def pause_after_catalog(operation, inputs, scope):
        assert operation == "catalog_search"
        result = await original(operation, inputs, scope)
        tracker.set_tracking("owner", target, False, auth)
        return result

    monkeypatch.setattr(queue.service, "research", pause_after_catalog)
    initial = len(calls)
    assert await tracker.refresh_due(queue.service)
    assert len(calls) == initial + 1
    assert tracker.get("owner", ASINS[0])["tracking"]["status"] == "paused"


def test_sparse_history_keeps_real_dates_and_separate_rank_categories(tmp_path):
    now = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
    tracker = AmazonCatalogTracking(tmp_path / "selection.sqlite3", clock=lambda: now)
    asin = ASINS[0]

    def row(at, rank):
        return {"asin": asin, "observed_at": at.isoformat(), "source_evidence_id": "official",
                "sales_ranks": [{"marketplaceId": MARKET, "classificationRanks": [
                    {"classificationId": "123", "title": "Storage", "rank": rank},
                ], "displayGroupRanks": [
                    {"websiteDisplayGroup": "home", "title": "Storage", "rank": rank * 20},
                ]}]}

    tracker.set_tracking("owner", row(now - timedelta(days=3), 20), True, "scope")
    tracker.observe_preview("owner", row(now - timedelta(days=3, hours=1), 99), None, "scope")
    tracker.observe_preview("owner", row(now + timedelta(hours=1), 5), None, "scope")
    tracker.observe_preview("owner", row(now - timedelta(days=90), 15), None, "scope")
    tracker.observe_preview("owner", row(now, 10),
                            {"state": "observed", "price_min_usd": 16, "price_max_usd": 25,
                             "observed_at": (now - timedelta(days=1)).isoformat(), "source_evidence_id": "price"}, "scope")
    days = tracker.get("owner", asin)["days"]
    assert [x["day"] for x in days] == ["2026-11-30", "2026-12-02", "2026-12-03"]
    assert {rank["category_id"]: rank["rank"] for rank in days[0]["ranks"]} == {"category:123": 20, "department:home": 400}
    assert days[1]["quote"]["price_min_usd"] == 16 and not days[1]["ranks"]
    assert not tracker.get("another", asin)["days"]
