import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from app.api.v1 import opportunities
from app.services import catalog_market_metrics as market
from app.services.amazon_market_research_service import normalize_references
from app.services.amazon_catalog_tracking import AmazonCatalogTracking
from app.services.amazon_research_jobs import ResearchJobError
from app.services.market_opportunity_service import OpportunityError
from test_amazon_market_research import research
from test_opportunity_pool import ASINS, MARKET, pool, run_lookup


async def test_preview_routes_use_only_the_selected_catalog_asin(pool, monkeypatch):
    queue, store, calls, _ = pool
    completed = await run_lookup(queue)
    old_record = queue._owned_result("owner", completed["job_id"])
    old_record["catalog"]["products"][0].pop("item_count")
    cached_item = old_record["result"]["components"]["catalog_search"]["last_success"]["payload"]["items"][0]
    cached_item["attributes"] = {"number_of_items": [{"marketplace_id": MARKET, "value": 6}]}
    assert queue.public(old_record)["catalog"]["products"][0]["item_count"] == 6
    owner = SimpleNamespace(id="owner")
    seen = []

    async def fake_metrics(row):
        seen.append(row["asin"])
        return {"keepa_status": "unconfigured", "sellersprite_status": "unconfigured"}

    app = FastAPI()
    app.include_router(opportunities.router, prefix="/api/v1/opportunities")
    app.dependency_overrides[opportunities.require_owner] = lambda: owner
    monkeypatch.setattr(opportunities, "opportunity_discovery_jobs", queue)
    monkeypatch.setattr(opportunities, "amazon_catalog_tracking", AmazonCatalogTracking(store.db.path))
    monkeypatch.setattr(opportunities.catalog_market_metrics, "lookup", fake_metrics)
    root = f'/api/v1/opportunities/discover/jobs/{completed["job_id"]}/asins'
    batch_url = root.removesuffix("/asins") + "/preview-prices"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        price = (await client.post(f"{root}/{ASINS[1]}/price")).json()["data"]
        assert (price["state"], price["price_min_usd"], price["price_max_usd"], price["offer_count"]) == ("observed", 15, 35, 2)
        assert price["observed_at"] and price["source_evidence_id"]
        await client.post(f"{root}/{ASINS[1]}/price")
        assert sum("competitiveSummary" in request.url.path for request in calls) == 1
        assert (await client.post(f"{root}/{ASINS[2]}/price")).json()["data"]["state"] == "no_price"
        assert (await client.post(f"{root}/{ASINS[3]}/price")).json()["data"]["error_code"] == "HTTP_403"
        before_batch = len(calls)
        compared = (await client.post(batch_url, json={"asins": [ASINS[1], ASINS[3]]})).json()["data"]
        assert len(calls) == before_batch + 1
        assert compared[ASINS[1]]["price_min_usd"] == 15
        assert compared[ASINS[3]] == {"state": "unavailable", "error_code": "HTTP_403"}
        assert (await client.post(batch_url, json={"asins": [ASINS[1], "B000000000"]})).status_code == 422
        assert (await client.post(f"{root}/B000000000/price")).status_code == 422
        assert (await client.post(f"{root}/{ASINS[1]}/market-metrics")).json()["data"]["keepa_status"] == "unconfigured"
        assert (await client.post(f"{root}/B000000000/market-metrics")).status_code == 422
        owner.id = "other"
        assert (await client.post(f"{root}/{ASINS[1]}/market-metrics")).status_code == 404
        assert (await client.post(batch_url, json={"asins": [ASINS[1], ASINS[3]]})).status_code == 404
    assert seen == [ASINS[1]]


async def test_asin_only_allows_save_background_while_preserving_catalog_membership(pool):
    queue, store, calls, _ = pool
    search = queue.submit_discovery("owner", "", [ASINS[0]], "asin-only")
    completed = await queue.run_one(search["job_id"])
    assert completed["status"] == "succeeded" and completed["parameters"]["identifier_only"]
    assert calls[-1].url.params.get("identifiers") == ASINS[0]
    assert "keywords" not in calls[-1].url.params
    selection = {"kind": "catalog", "result_id": completed["catalog"]["result_id"],
                 "discovery_job_id": completed["job_id"], "asins": [ASINS[0]]}
    with pytest.raises(ResearchJobError, match="NOT_FOUND"):
        store.create({"keyword": "bathroom organizer", "selection": selection}, request_id="other-owner",
                     catalog_owner="other", queue=queue)
    with pytest.raises(OpportunityError, match="ASIN"):
        store.create({"keyword": "bathroom organizer", "selection": {**selection, "asins": [ASINS[1]]}},
                     request_id="out-of-batch", catalog_owner="owner", queue=queue)
    value = store.create({"keyword": "bathroom organizer", "selection": selection},
                         request_id="save-asin", catalog_owner="owner", queue=queue)["opportunity"]
    assert value["research_scope"]["keyword"] == "bathroom organizer"
    assert value["references"][0]["asin"] == ASINS[0]
    assert value["research_results"][0]["discovery_job_id"] == completed["job_id"]
    assert store.list_opportunities()[0]["decision_next_step"] == value["decision_analysis"]["next_step"]


def test_package_quantity_and_rank_remain_catalog_values():
    rank = [{"marketplaceId": MARKET, "classificationRanks": [{"title": "Lidded Storage Bins", "rank": 128}]}]
    item = {
        "asin": ASINS[0], "summaries": [{"marketplaceId": MARKET, "packageQuantity": 1}], "salesRanks": rank,
        "attributes": {"number_of_items": [{"marketplace_id": MARKET, "value": 6}, {"marketplace_id": "CA", "value": 12}]},
    }
    evidence = dict(source_evidence_id="example", evidence_version="test", observed_at="2026-12-03")
    rows = normalize_references({"items": [item, {**item, "attributes": {}}]}, evidence, {"marketplace": "US"})
    assert [row["package_quantity"] for row in rows] == [1, 1]
    assert [row["item_count"] for row in rows] == [6, None]
    assert rows[0]["sales_ranks"] == rank


def test_keepa_history_does_not_mix_rank_categories_or_use_future_points():
    now = datetime(2026, 12, 3, 16, tzinfo=timezone.utc)

    def at(days):
        return int((now - timedelta(days=days) - market.KEEPA_EPOCH).total_seconds() // 60)

    result = market.keepa_metrics({
        "listedSince": 0, "trackingSince": at(120),
        "csv": [None, [at(91), 1000, at(25), 2300, at(0), 2900, at(-1), 4000],
                None, [at(25), 122, at(7), 204, at(0), 128]],
        "salesRankReference": 12,
        "salesRankReferenceHistory": [at(100), 11, at(8), 12],
        "categoryTree": [{"catId": 12, "name": "Lidded Storage Bins"}],
    }, now)
    assert result["listed_on"] is None and result["tracked_on"] == "2026-08-05"
    assert result["rank_category"] == "Lidded Storage Bins"
    assert [point["price_usd"] for point in result["weeks"]] == [29.0, None, 23.0]
    assert [point["rank"] for point in result["weeks"]] == [128, 204, None]


def test_revenue_requires_the_selected_scope_and_latest_complete_us_month():
    now = datetime(2026, 12, 1, 4, tzinfo=timezone.utc)  # Still November in the US Pacific time zone.
    points = [{"month": "2026-11", "childSalesRevenue": 190},
              {"month": "2026-10", "childSalesRevenue": None, "parentSalesRevenue": 700}]
    child = market.sellersprite_metrics({"rating": 4.6, "ratings": 10}, points, "child", now)
    assert child["revenue_month"] == "2026-10" and child["revenue_usd"] is None
    parent = market.sellersprite_metrics({}, points, "parent", now)
    assert parent["revenue_scope"] == "parent" and parent["revenue_usd"] == 700
    points[1]["childSalesRevenue"] = 0
    assert market.sellersprite_metrics({}, points, "child", now)["revenue_usd"] == 0


async def test_optional_providers_isolate_failures_and_deduplicate_paid_requests(monkeypatch):
    service = market.CatalogMarketMetrics()
    calls = []
    monkeypatch.setattr(market, "read_credentials", lambda: {"keepa": {"key": "synthetic"}})

    async def fake_fetch(provider, _, asin):
        calls.append((provider, asin))
        await asyncio.sleep(0)
        return "unavailable", None

    monkeypatch.setattr(service, "_fetch", fake_fetch)
    first, second = await asyncio.gather(service.lookup({"asin": ASINS[0]}), service.lookup({"asin": ASINS[0]}))
    assert first == second == {
        "keepa_status": "unavailable", "sellersprite_status": "unconfigured", "keepa": None, "sellersprite": None,
    }
    assert calls == [("keepa", ASINS[0])]


async def test_sellersprite_uses_exact_store_and_asin_on_sales_and_detail_routes(monkeypatch):
    asin = ASINS[0]
    requests = []

    def respond(request):
        assert request.headers["secret-key"] == "synthetic"
        requests.append(request.url.path)
        if request.url.path.endswith("/sales-trend"):
            return httpx.Response(200, json={"code": "OK", "data": {
                "asin": {"asin": asin, "marketplace": "CA"},
                "salesTrendPoints": [{"month": "2026-11", "childSalesRevenue": 950}],
            }})
        return httpx.Response(200, json={"code": "OK", "data": {"asin": asin, "marketplace": "US", "rating": 4.6}})

    def mock_client(**options):
        return real_client(transport=httpx.MockTransport(respond), **options)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(market.httpx, "AsyncClient", mock_client)
    status, result = await market.CatalogMarketMetrics()._fetch("sellersprite", "synthetic", asin)
    assert requests == [f"/v1/asin/US/{asin}/sales-trend", f"/v1/asin/US/{asin}"]
    assert status == "partial" and result == ({"asin": asin, "marketplace": "US", "rating": 4.6}, None)
