from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest

from app.api.v1 import supply_chain
from app.integrations import scraper_1688_client
from app.integrations.supplier_fetcher import SupplierFetcher
from app.main import app
from app.services.integration_runtime_service import IntegrationRuntime, SCRAPER_1688


def raw_result():
    return {
        "keyword": "Macmini m4 散热", "source": "1688", "captured_at": "2026-11-08T14:00:00Z",
        "quality": {"score": 99, "usable_for_recommendation": True, "total_source": "page_size",
                    "pipeline_version": "independent_search.v1"},
        "products": [{"offer_id": "123456", "title": "合成 Mac mini M4 散热底座", "price_range": {"min": 10, "max": 10, "currency": "CNY"},
                      "moq": 100, "supplier": {"name": "合成供应商", "years": None},
                      "product_url": "https://detail.1688.com/offer/123456.html"}],
    }


@pytest.mark.parametrize("status", ["running", "partial", "failed", "cancelled", "interrupted"])
async def test_any_available_checkpoint_is_visible_but_not_a_formal_recommendation(monkeypatch, status):
    class Scraper:
        async def get_crawl_task(self, _):
            return {"task": {"task_id": "one", "status": status, "result_available": True}, "result": raw_result()}
    monkeypatch.setattr(scraper_1688_client, "scraper_1688", Scraper())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/api/v1/supply-chain/search/1688-task/one")
        assert response.status_code == 200
        assert response.json()["success"] is (status == "running")
        data = response.json()["data"]
        assert data["task"]["status"] == status
        assert data["result"]["result_count"] == 1 and data["result"]["results"][0]["description"] == "合成 Mac mini M4 散热底座"
        assert data["result"]["captured_at"] == "2026-11-08T14:00:00Z"
        assert data["result"]["data_quality"]["partial"] is True
        assert data["result"]["quality_gate"]["passed"] is False
        assert data["result"]["data_quality"]["usable_for_recommendation"] is False


async def test_search_scope_and_selected_action_forward_only_server_contract(tmp_path, monkeypatch):
    runtime = IntegrationRuntime(tmp_path / "selection.sqlite3")
    runtime.update_policy(SCRAPER_1688, {"enabled": True}, expected_revision=0)
    monkeypatch.setattr(supply_chain, "integration_runtime", runtime)
    searches, enrichments = [], []
    class Scraper:
        async def get_latest_success(self, **_): return None
        async def submit_search_task(self, keyword, **kwargs):
            searches.append((keyword, kwargs)); return {"task_id": "search", "status": "pending"}
        async def submit_enrichment(self, payload):
            enrichments.append(payload); return {"task_id": "enrich", "status": "pending", "reused": False}
    async def available(_): return {"ready": True, "started": False}
    monkeypatch.setattr(supply_chain, "_ensure_scraper_service", available)
    monkeypatch.setattr(scraper_1688_client, "scraper_1688", Scraper())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        response = await c.post("/api/v1/supply-chain/search/1688-task", json={"keyword": "Macmini m4 散热", "max_pages": 2, "target_results": 70})
        assert response.json()["success"]
        assert searches[0][1]["max_pages"] == 2 and searches[0][1]["target_results"] == 70
        bad = await c.post("/api/v1/supply-chain/search/1688-task", json={"keyword": "test", "max_pages": 4})
        assert bad.status_code == 422
        body = {"source_task_id": "search", "offer_id": "123456", "section": "detail", "request_id": "same-request"}
        response = await c.post("/api/v1/supply-chain/enrich/1688-task", json={**body, "arbitrary_url": "https://example.invalid"})
        assert response.json()["success"] and enrichments == [body]
        denied = await c.post("/api/v1/supply-chain/enrich/1688-task", json={**body, "section": "all"})
        assert denied.status_code == 422


@pytest.mark.parametrize("value,proof,expected,source", [
    (None, None, None, "UNKNOWN"),
    (0, None, None, "UNKNOWN"),
    (5, None, 5, "UNKNOWN"),
    (0, {"source_type": "OBSERVED", "basis": "reported_years"}, 0, "OBSERVED"),
    (0, {"source_type": "DERIVED", "basis": "established_year", "established_year": 2026, "as_of_year": 2026}, 0, "DERIVED"),
    (5, {"source_type": "DERIVED", "basis": "established_year", "established_year": 2026, "as_of_year": 2026}, None, "UNKNOWN"),
])
def test_years_unknown_observed_zero_and_derived_zero_are_not_conflated(value, proof, expected, source):
    raw = raw_result()
    raw["products"][0]["supplier"].update(years=value, years_evidence=proof)
    converted = SupplierFetcher()._convert_scraper_result(raw["keyword"], raw)
    result = supply_chain.normalize_supplier_search_payload(supply_chain.supply_service.to_search_payload(converted, "1688"), "1688")
    supplier = result["results"][0]
    assert supplier["years"] == expected
    assert supplier["field_evidence"]["years"]["source_type"] == source


async def test_cancel_accepts_existing_enrichment_identifiers_without_allowing_arbitrary_paths(monkeypatch):
    seen = []
    class Scraper:
        async def runtime_request(self, method, path):
            seen.append((method, path))
            return {"cancelled": False, "task": {"status": "succeeded"}}
    monkeypatch.setattr(scraper_1688_client, "scraper_1688", Scraper())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        identity = "crawl_123_enrich:abcd_5678"
        result = await c.post("/api/v1/supply-chain/search/1688-task/" + identity + "/cancel")
        assert result.status_code == 200 and result.json()["success"]
        assert seen == [("POST", "/crawl/tasks/" + identity + "/cancel")]
        bad = await c.post("/api/v1/supply-chain/search/1688-task/bad.dot/cancel")
        assert bad.status_code == 422 and len(seen) == 1


async def test_sync_refresh_failure_preserves_history_separately(monkeypatch):
    cached = supply_chain.supply_service.to_search_payload(
        SupplierFetcher()._convert_scraper_result("fixture", raw_result()))
    before = deepcopy(cached)

    async def read(_):
        return deepcopy(cached)

    async def failed(*args, **kwargs):
        return {"source": "missing", "results": [], "crawl_status": {"status": "failed", "error": "SCRAPER_UNAVAILABLE"}}

    async def unexpected_write(*args):
        pytest.fail("failed refresh must not overwrite cached suppliers")

    monkeypatch.setattr(supply_chain.cache, "get_supplier", read)
    monkeypatch.setattr(supply_chain.cache, "set_supplier", unexpected_write)
    monkeypatch.setattr(supply_chain.supply_service, "search_1688", failed)
    response = await supply_chain.search_1688("fixture", force_refresh=True)
    assert not response.success and response.error == "SCRAPER_UNAVAILABLE"
    assert response.data["results"] == [] and response.data["historical_snapshot"]["stale"]
    assert response.data["historical_snapshot"]["results"][0]["offer_id"] == "123456"
    assert cached == before
    assert (await supply_chain.search_1688("fixture")).cache_hit


@pytest.mark.parametrize("result", [None, {"products": []}, {"products": [{"title": "x"}], "quality": {"partial": True}}])
async def test_successful_task_without_usable_products_is_not_search_success(monkeypatch, result):
    async def read(_):
        return {"task": {"task_id": "one", "status": "succeeded"}, "result": result}
    monkeypatch.setattr(scraper_1688_client.scraper_1688, "get_crawl_task", read)
    response = await supply_chain.get_1688_search_task("one")
    assert not response.success and response.error in {"SCRAPER_EMPTY_RESULT", "SCRAPER_LOW_QUALITY"}


def test_observed_listing_price_and_moq_never_claim_formal_cost():
    raw = raw_result()
    converted = SupplierFetcher()._convert_scraper_result("fixture", raw)
    payload = supply_chain.supply_service.to_search_payload(converted)
    for key in ("price_rmb", "moq"):
        point = payload["results"][0]["field_evidence"][key]
        assert point["source_type"] == "OBSERVED" and point["fact_kind"] == "LISTING_OBSERVATION"
        assert not point["is_scoring_eligible"]
    raw["source"] = "mock"
    converted = SupplierFetcher()._convert_scraper_result("fixture", raw)
    assert supply_chain.supply_service.to_search_payload(converted)["source"] == "mock"


@pytest.mark.parametrize("price,extra", [
    ({"unit": "元"}, {}), ({}, {}), ({"currency": "BRL"}, {}),
    ({"currency": "CNY", "unit": "R$"}, {}), ({"currency": "CNY"}, {"price_text": "R$ 12,99"}),
])
def test_currency_cannot_be_inferred_from_a_number_or_historical_default(price, extra):
    raw = raw_result()
    raw["products"][0].update(price_range={**price, "min": 13, "max": 14}, **extra)
    result = SupplierFetcher()._convert_scraper_result("fixture", raw)
    payload = supply_chain.normalize_supplier_search_payload(supply_chain.supply_service.to_search_payload(result), "1688")
    assert payload["results"][0]["price_rmb"] is None
    assert payload["avg_price_rmb"] is None
    assert payload["results"][0]["price_currency"] != "CNY"


@pytest.mark.asyncio
async def test_http_status_distinguishes_unavailable_from_empty_and_quota(monkeypatch):
    async def offline(*args,**kwargs):
        return {"source":"missing","results":[],"crawl_status":{"status":"failed","error":"SCRAPER_UNAVAILABLE"}}
    async def missing(*args,**kwargs):
        return None
    async def down(*args,**kwargs):
        return {"ready":False,"message":"offline"}
    monkeypatch.setattr(supply_chain.cache,"get_supplier",missing)
    monkeypatch.setattr(supply_chain.supply_service,"search_1688",offline)
    monkeypatch.setattr(supply_chain,"_ensure_scraper_service",down)
    from app.main import app
    import httpx
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
        path="/api/v1/supply-chain/search/1688"
        for r in [await c.get(path,params={"keyword":"桌下理线槽"}),await c.post(path+"-task",json={"keyword":"桌下理线槽"})]:
            assert r.status_code==503 and r.json()["error"]=="SCRAPER_UNAVAILABLE" and not r.json()["success"]
        for code,status in [("PAGE_BUDGET_EXCEEDED",429),("SCRAPER_DISABLED",423)]:
            async def denied(*args,**kwargs):
                return {"source":"missing","results":[],"crawl_status":{"status":"failed","error":code}}
            monkeypatch.setattr(supply_chain.supply_service,"search_1688",denied)
            assert (await c.get(path,params={"keyword":"桌下理线槽"})).status_code==status
