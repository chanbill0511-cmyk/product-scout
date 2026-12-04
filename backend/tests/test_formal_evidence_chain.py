import httpx
import pytest

from app.api.v1 import candidates, supply_chain
from app.main import app
from app.services import competitor_evidence_store, evidence_service, opportunity_radar_service
from app.services.candidate_project_service import CandidateProjectStore
from app.services.supply_chain_v2 import SupplyChainServiceV2


@pytest.fixture
def app_client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def isolate_radar_dependencies(tmp_path, monkeypatch):
    import app.integrations.scraper_1688_client as scraper_module

    async def no_scraper():
        return False

    async def no_external(_keyword):
        return {}

    async def risk(*_args, **_kwargs):
        return {"status": "present", "source": "inferred", "risk_gate": "NEEDS_REVIEW"}

    monkeypatch.setattr(scraper_module.scraper_1688, "is_available", no_scraper)
    monkeypatch.setattr(opportunity_radar_service, "fetch_first_wave_market_signals", no_external)
    monkeypatch.setattr(opportunity_radar_service, "_safe_risk_assess", risk)
    monkeypatch.setattr(evidence_service.evidence_store, "path", tmp_path / "evidence.jsonl")
    monkeypatch.setattr(evidence_service.evidence_store, "_memory", [])
    monkeypatch.setattr(competitor_evidence_store, "_MEMORY_STORE", {})
    monkeypatch.setattr(candidates, "candidate_project_store", CandidateProjectStore(tmp_path / "candidates.sqlite3"))


async def test_old_mock_supply_never_reaches_candidate_cost_or_ai(app_client, monkeypatch):
    async def simulated_estimate(*_args, **_kwargs):
        return {
            "supplier_search": {"source": "1688", "data_quality": {
                "warnings": ["MOCK_DATA"], "usable_for_recommendation": True,
            }},
            "selected_supplier": {"name": "Demo", "price_rmb": 20},
            "cost_breakdown": {"selling_price": 10, "purchase_cost": 20, "profit_margin_pct": -80},
        }

    async def capture_ai(payload, mode):
        assert payload["cost_breakdown"] == {}
        assert payload["selected_supplier"] == {}
        return {"source": "fallback"}

    monkeypatch.setattr(SupplyChainServiceV2, "full_estimate", simulated_estimate)
    monkeypatch.setattr(opportunity_radar_service, "build_ai_product_brief", capture_ai)
    async with app_client as client:
        project = (await client.post("/api/v1/candidates", json={
            "keyword": "formal-mock-chain", "target_market": "US",
        })).json()["data"]
        response = await client.post(f"/api/v1/candidates/{project['project_id']}/analyze", headers={"If-Match": str(project["revision"])}, json={"include_ai": True})

    assert response.status_code == 200
    project = response.json()["data"]
    assert not project["assessment"]["hard_blockers"]
    cost = project["decision_snapshots"][-1]["sections"]["cost"]
    assert cost.get("selling_price") is None
    assert cost.get("purchase_cost") is None
    assert cost.get("profit_margin_pct") is None
    assert project["sections"]["supply_chain"]["primary_supplier"] is None


async def test_cached_mock_1688_is_flagged_at_search_api_boundary(app_client, monkeypatch):
    async def old_cache(_key):
        return {
            "source": "1688",
            "total_results": 2000,
            "results": [{"name": "Demo", "price_rmb": 12, "moq": 100, "monthly_sales": 888}],
            "data_quality": {"usable_for_recommendation": True, "warnings": ["MOCK_DATA"]},
        }

    monkeypatch.setattr(supply_chain.cache, "get_supplier", old_cache)
    async with app_client as client:
        response = (await client.get("/api/v1/supply-chain/search/1688", params={"keyword": "formal-old-cache"})).json()

    assert response["source"] == "mock"
    assert response["data"]["quality_gate"]["passed"] is False
    assert response["data"]["result_count"] == 1
    assert response["data"]["total_results"] is None
    offer = response["data"]["results"][0]
    assert offer["monthly_sales"] is None
    assert offer["field_evidence"]["price_rmb"]["source_type"] == "SIMULATED"
    assert offer["field_evidence"]["price_rmb"]["is_scoring_eligible"] is False


async def test_scoped_import_reads_through_recovery_and_keeps_missing_volume_unknown(app_client, monkeypatch):
    async def cache_miss(*_args):
        return None

    monkeypatch.setattr(competitor_evidence_store.cache, "get", cache_miss)
    keyword = "formal-market-chain"
    async with app_client as client:
        for marketplace, traffic in (
            ("US", f"keyword,search_volume\n{keyword},120\n"),
            ("CA", f"keyword,search_frequency_rank\n{keyword},42\n{keyword} case,1\n"),
            ("", f"keyword,search_volume\n{keyword},99999\n"),
        ):
            uploaded = await client.post("/api/v1/import/center/csv", data={
                "platform": "amazon", "marketplace": marketplace,
                "keyword": keyword, "import_type": "traffic_keywords",
            }, files={"file": ("traffic.csv", traffic, "text/csv")})
            assert uploaded.json()["success"] is True

        original = await competitor_evidence_store.load_competitor_evidence(keyword, marketplace="US")
        uploaded = await client.post("/api/v1/competition/import/csv", data={
            "platform": "amazon", "marketplace": "US", "keyword": keyword,
        }, files={"file": ("competitors.csv",
            "asin,title,brand,price,review_count,rating\n"
            "B0TEST0001,Explicit zero,Test,10,0,4.5\n"
            "B0TEST0002,Blank reviews,Test,10,,4.5\n"
            "B0TEST0003,Invalid price,Test,nan,10,4.5\n"
            "B0TEST0004,Invalid rating,Test,10,10,0\n"
            "B0TEST0005,Fractional reviews,Test,10,1.5,4.5\n",
            "text/csv",
        )})
        imported = uploaded.json()["data"]
        assert uploaded.json()["success"] is True
        assert imported["import_count"] == 1
        assert imported["parsed_competitors"][0]["review_count"] == 0
        assert any("缺少 review_count" in warning for warning in imported["warnings"])
        assert len(imported["warnings"]) == 4

        invalid_paste = await client.post("/api/v1/competition/import/paste", json={
            "platform": "amazon", "marketplace": "US", "keyword": keyword,
            "competitors": [{"asin": "B0TEST0006", "title": "Test", "brand": "Test", "price": 10, "rating": 4.5}],
        })
        assert invalid_paste.status_code == 422
        assert invalid_paste.json()["detail"]["invalid_competitor_rows"][0]["missing"] == ["review_count"]
        competitor_evidence_store._MEMORY_STORE.clear()
        recovered = await competitor_evidence_store.load_competitor_evidence(keyword, marketplace="US")
        assert recovered["competition_evidence_id"]
        assert recovered["traffic_evidence_id"] == original["traffic_evidence_id"]
        assert recovered["traffic_captured_at"] == original["traffic_captured_at"]

        reverse = (await client.get("/api/v1/competition/reverse-keywords", params={
            "keyword": keyword, "platform": "amazon", "marketplace": "US",
        })).json()["data"]
        assert reverse["items"][0]["search_volume"] == 120

        for market, volume in (("US", 120), ("CA", None), ("GB", None)):
            radar = (await client.post("/api/v1/opportunity/radar", json={
                "keyword": keyword, "target_market": market, "include_ai": False,
            })).json()["data"]
            assert radar["target_price"] is None
            assert radar["keyword_signal"]["search_volume"] == volume
            assert radar["keyword_signal"]["cpc"] is None
            assert radar["keyword_signal"]["field_evidence"]["search_volume"]["is_scoring_eligible"] is (volume is not None)
            assert radar["keyword_signal"]["opportunity_matrix"]["items"][0]["search_volume"] == volume
            if market != "US":
                assert radar["keyword_signal"]["competition_index"] is None

        project = (await client.post("/api/v1/candidates", json={
            "keyword": keyword, "target_market": "US",
        })).json()["data"]
        analyzed = await client.post(
            f"/api/v1/candidates/{project['project_id']}/analyze", headers={"If-Match": str(project["revision"])}, json={"include_ai": False},
        )
        sections = analyzed.json()["data"]["decision_snapshots"][-1]["sections"]
        reviews = sections["market"]["competitor_review_count"]
        assert reviews["value"] == 0
        assert reviews["source_type"] == "DERIVED"
        assert reviews["evidence_id"] == recovered["competition_evidence_id"]
        assert sections["market"]["demand_evidence"]["evidence_id"] == recovered["traffic_evidence_id"]


def test_candidate_evaluation_ignores_unknown_and_known_old_automatic_profit():
    from app.services.candidate_project_service import assess_candidate

    assessment = assess_candidate({
        "target_market": "US",
        "sections": {
            "market": {
                "demand_evidence": {"value": 300, "source_type": "OBSERVED", "confidence": 0.9,
                                    "marketplace": "CA", "is_scoring_eligible": True},
                "competitor_price": {"value": 30, "source_type": "UNKNOWN", "is_scoring_eligible": True},
            },
            "cost": {
                "purchase_cost": {"value": 50, "source_type": "DERIVED", "source_name": "supply_chain_cost"},
                "profit_margin_pct": -60,
            },
        },
    })
    assert assessment["hard_blockers"] == []
    assert assessment["dimensions"]["market"]["present"] == []
    assert assessment["dimensions"]["cost"]["present"] == []
