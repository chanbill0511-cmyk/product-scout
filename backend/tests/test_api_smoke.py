from datetime import datetime, timezone

import httpx

from app.api.v1 import candidates, profit_calc, supply_chain
from app.main import app
from app.services.candidate_project_service import CandidateProjectStore
from app.services.fee_version_service import FeeVersionStore
from app.services.integration_runtime_service import IntegrationRuntime, SCRAPER_1688


async def test_core_candidate_and_profit_api_smoke(tmp_path, monkeypatch):
    monkeypatch.setattr(candidates, "candidate_project_store", CandidateProjectStore(tmp_path / "candidates.sqlite3"))
    monkeypatch.setattr(profit_calc, "fee_version_store", FeeVersionStore(tmp_path / "fees.json"))

    async def fake_radar(**_kwargs):
        return {
            "keyword_signal": {"source": "real", "search_volume": 8200, "demand_strength": 72},
            "competition_evidence": {
                "status": "present",
                "source": "real_competitor_csv",
                "saved_at": "2026-07-29T00:00:00Z",
                "competition_intensity": 48,
                "evidence_id": "scoped-comp-1",
                "report": {
                    "total_competitors": 10,
                    "avg_price": 29.99,
                    "avg_rating": 4.3,
                    "avg_reviews": 900,
                },
            },
            "supply_chain": {"status": "missing", "source": "missing"},
            "risk": {"risk_gate": "NEEDS_REVIEW", "source": "inferred", "confidence": 0.4},
            "evidence_used": {"records": []},
            "data_source": "mixed",
        }

    monkeypatch.setattr(candidates, "build_opportunity_radar", fake_radar)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        health = await client.get("/health")
        assert health.status_code == 200

        created = await client.post("/api/v1/candidates/from-1688", json={
            "name": "Smoke Product",
            "keyword": "neck fan",
            "marketplace": "US",
            "source": {"kind": "OFFER_URL", "url": "https://detail.1688.com/offer/123456.html"},
            "variant": {"name": "Black model with retail box"},
            "sales_unit": {"label": "retail box", "units_per_sale": 1},
        })
        assert created.status_code == 200
        project = created.json()["data"]["project"]
        assert project["status"] == "INSUFFICIENT_DATA"

        task = await client.post(
            f"/api/v1/candidates/{project['project_id']}/tasks",
            headers={"If-Match": "1"},
            json={"type": "INQUIRY", "title": "联系供应商"},
        )
        assert task.status_code == 200
        assert task.json()["data"]["tasks"][0]["status"] == "PENDING"

        analyzed = await client.post(
            f"/api/v1/candidates/{project['project_id']}/analyze",
            headers={"If-Match": "2"},
            json={"include_ai": False},
        )
        assert analyzed.status_code == 200
        analyzed_project = analyzed.json()["data"]
        assert analyzed_project["sections"]["market"]["competitor_count"]["value"] == 10
        assert len(analyzed_project["decision_snapshots"]) == 1

        supplier = await client.post(
            f"/api/v1/candidates/{project['project_id']}/supplier-confirmations",
            headers={"If-Match": "3"},
            json={
                "supplier_name": "Factory A",
                "role": "PRIMARY",
                "match_confirmed": True,
                "quoted_price": 5.2,
                "quote_currency": "CNY",
                "sku_id": "fixture-SKU", "quantity_min": 100, "freight_terms": "excluded", "quote_source": "supplier_written",
                "quote_reference": "Supplier written quote A-1",
                "quoted_at": datetime.now(timezone.utc).isoformat(),
                "variant": "Black model with retail box",
                "quote_sales_unit": {"label": "retail box", "units_per_sale": 1},
                "moq": 100,
                "reason": "规格和包装已书面确认",
            },
        )
        assert supplier.status_code == 200
        assert supplier.json()["data"]["sections"]["supply_chain"]["purchase_cost"]["value"] == 5.2

        risk_review = await client.post(
            f"/api/v1/candidates/{project['project_id']}/risk-relevance",
            headers={"If-Match": "4"},
            json={
                "subject_type": "PATENT",
                "subject_id": "USD123456",
                "relevance": "RELEVANT",
                "reason": "核心外观轮廓一致",
            },
        )
        assert risk_review.status_code == 200
        assert risk_review.json()["data"]["status"] == "BLOCKED"

        launched = await client.post(
            f"/api/v1/candidates/{project['project_id']}/execution-records",
            headers={"If-Match": "5"},
            json={"type": "LAUNCH", "request_id": "launch-fixture", "occurred_at": "2026-01-01T00:00:00+00:00"},
        )
        assert launched.status_code == 200
        assert launched.json()["data"]["workflow_stage"] == "LAUNCHED"
        assert launched.json()["data"]["system_assessment"]["decision"] == "BLOCKED"
        reminders = await client.get("/api/v1/candidates/reminders/due")
        assert reminders.status_code == 200
        assert reminders.json()["data"]["records"][0]["project_id"] == project["project_id"]

        profit = await client.post("/api/v1/profit-calc/calculate", json={
            "product_cost": 5,
            "selling_price": 29.99,
            "budget": 1000,
            "moq": 100,
        })
        assert profit.status_code == 200
        assert set(profit.json()["data"]["scenarios"]) == {"optimistic", "base", "pessimistic"}


async def test_scraper_status_reports_live_source(monkeypatch):
    class FakeScraper:
        base_url = "http://127.0.0.1:8002"

        async def refresh_availability(self):
            return True

        async def get_health(self):
            return {"browser_ready": True}

        async def get_store_profile_status(self):
            return {"status": "ready"}

        async def get_product_detail_status(self):
            return {"status": "ready"}

        async def get_latest_success(self):
            return {"run":{"status":"succeeded","finished_at":"2026-12-01T00:00:00Z"},"result":{"products":[{},{}]}}

        async def runtime_request(self, method, path):
            if path.endswith("site-session"):
                return {"state":"unknown"}
            return {"budget":{"used":200},"rate":{"limit":6,"used":6,"wait_seconds":15},"waiting_seconds":15,"policy":{"enabled":True}}

    from app.integrations import scraper_1688_client

    monkeypatch.setattr(scraper_1688_client, "scraper_1688", FakeScraper())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/supply-chain/scraper-status")
    assert response.status_code == 200
    assert response.json()["source"] == "real"
    assert response.json()["data"]["mode"] == "live"
    assert response.json()["data"]["daily_visits"] == 200
    assert response.json()["data"]["rate"]["limit"] == 6
    assert response.json()["data"]["waiting_seconds"] == 15
    assert "remaining" not in response.json()["data"]
    assert response.json()["data"]["last_success"]["count"] == 2


async def test_1688_task_reuses_matching_persistent_history(monkeypatch):
    class FakeScraper:
        submit_called = False

        async def refresh_availability(self):
            return True

        async def get_latest_success(self, keyword=None):
            assert keyword == "硅胶保鲜袋"
            return {
                "result": {"quality": {"pipeline_version": "independent_search.v1"}},
                "run": {
                    "task_id": "history-task-1",
                    "keyword": keyword,
                    "status": "succeeded",
                    "finished_at": "2099-07-29T01:00:00Z",
                    "captured_at": datetime.now(timezone.utc).isoformat(),
                    "request": {
                        "keyword": keyword,
                        "page": 1,
                        "page_size": 20,
                        "sort": "sales",
                        "price_min": 2,
                        "tags": ["yanxuan", "new_product"],
                    },
                },
            }

        async def submit_search_task(self, *_args, **_kwargs):
            self.submit_called = True
            return {"task_id": "unexpected", "status": "pending"}

    from app.integrations import scraper_1688_client

    fake = FakeScraper()
    monkeypatch.setattr(scraper_1688_client, "scraper_1688", fake)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/supply-chain/search/1688-task", json={
            "keyword": "硅胶保鲜袋",
            "page": 1,
            "page_size": 20,
            "sort": "sales",
            "price_min": 2,
            "tags": ["new_product", "yanxuan"],
        })

    assert response.status_code == 200
    payload = response.json()
    assert payload["data"]["task_id"] == "history-task-1"
    assert payload["data"]["reused"] is True
    assert payload["data"]["reuse_source"] == "persistent_history"
    assert fake.submit_called is False


async def test_1688_task_delegates_without_starting_chrome(tmp_path, monkeypatch):
    class FakeScraper:
        async def get_latest_success(self, keyword=None):
            return None

        async def submit_search_task(self, keyword, **_kwargs):
            return {"task_id": "on-demand-task", "status": "pending", "keyword": keyword}

    from app.api.v1 import supply_chain
    from app.integrations import scraper_1688_client

    fake = FakeScraper()
    service_calls = 0
    runtime = IntegrationRuntime(tmp_path / "selection.sqlite3")
    runtime.update_policy(SCRAPER_1688, {"enabled": True}, expected_revision=0)

    async def fake_service(_scraper):
        nonlocal service_calls
        service_calls += 1
        return {"ready": True, "started": True}

    def unexpected_browser():
        raise AssertionError("Main app must not start Chrome before delegating a crawl")

    monkeypatch.setattr(scraper_1688_client, "scraper_1688", fake)
    monkeypatch.setattr(supply_chain, "_ensure_scraper_service", fake_service)
    monkeypatch.setattr(supply_chain, "_ensure_persistent_cdp_browser", unexpected_browser)
    monkeypatch.setattr(supply_chain, "integration_runtime", runtime)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/supply-chain/search/1688-task", json={
            "keyword": "硅胶保鲜袋",
        })

    assert response.status_code == 200
    assert response.json()["data"]["task_id"] == "on-demand-task"
    assert service_calls == 1


async def test_1688_history_endpoint_marks_recent_success_reusable(monkeypatch):
    class FakeScraper:
        async def refresh_availability(self):
            return True

        async def list_crawl_runs(self, keyword=None, limit=30):
            assert keyword == "保鲜袋"
            assert limit == 12
            return [{
                "task_id": "history-task-2",
                "keyword": "硅胶保鲜袋",
                "status": "succeeded",
                "finished_at": "2099-07-29T01:00:00Z",
                "captured_at": datetime.now(timezone.utc).isoformat(),
                "quality_score": 86,
            }]

    from app.integrations import scraper_1688_client

    monkeypatch.setattr(scraper_1688_client, "scraper_1688", FakeScraper())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/api/v1/supply-chain/search/1688-history",
            params={"keyword": "保鲜袋", "limit": 12},
        )

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["count"] == 1
    assert payload["reuse_window_hours"] == 24
    assert payload["records"][0]["reusable"] is True


def test_1688_history_can_open_low_quality_capture_without_recommending_it():
    captured = {
        "run": {
            "task_id": "history-low-quality",
            "keyword": "收纳袋",
            "finished_at": "2026-07-29T01:00:00Z",
        },
        "result": {
            "keyword": "收纳袋",
            "total_results": 1,
            "quality": {
                "score": 50,
                "warnings": ["LOW_MOQ_COVERAGE"],
                "usable_for_recommendation": False,
            },
            "products": [{
                "offer_id": "1688-1",
                "title": "旅行收纳袋",
                "price_range": {"min": 3.5, "max": 5.0},
                "moq": 0,
                "sales_volume": 20,
                "supplier": {"name": "测试工厂"},
                "product_url": "https://detail.1688.com/offer/1688-1.html",
            }],
        },
    }

    assert supply_chain.build_1688_snapshot_payload(captured, "收纳袋") is None
    snapshot = supply_chain.build_1688_snapshot_payload(
        captured,
        "收纳袋",
        allow_unusable=True,
    )
    assert snapshot is not None
    assert snapshot["results"][0]["name"] == "测试工厂"
    assert snapshot["data_quality"]["usable_for_recommendation"] is False
