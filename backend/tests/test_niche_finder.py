"""机会发现模块回归测试。"""
import math
from io import BytesIO
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from starlette.datastructures import UploadFile

from app.api.v1 import niche_finder
from app.services import niche_evidence_service
from app.services.competition_service import CompetitionService, CompetitorInput
from app.services.competitor_evidence_store import clear_competitor_evidence, save_competitor_evidence
from app.services import competitor_evidence_store
from app.services.niche_ai_service import (
    _enrich_candidate,
    build_niche_detail,
    discover_niche_candidates,
)
from app.services.ai_product_advisor import (
    AIAdvisorHistoryStore,
    batch_screen_candidates,
    build_ai_product_brief,
    build_niche_validation_plan,
)
from app.services.trend_detector import TrendPoint


def _real_competitors():
    return [
        CompetitorInput(asin="B001", title="Pet Bowl A", brand="A", price=18.99, rating=4.4, review_count=80, bsr_rank=1),
        CompetitorInput(asin="B002", title="Pet Bowl B", brand="B", price=22.99, rating=4.1, review_count=140, bsr_rank=2),
        CompetitorInput(asin="B003", title="Pet Bowl C", brand="C", price=26.99, rating=4.6, review_count=60, bsr_rank=3),
        CompetitorInput(asin="B004", title="Pet Bowl D", brand="D", price=31.99, rating=4.0, review_count=1200, bsr_rank=4),
        CompetitorInput(asin="B005", title="Pet Bowl E", brand="E", price=24.99, rating=4.3, review_count=95, bsr_rank=5),
    ]


@pytest.mark.asyncio
async def test_discover_without_seed_is_marked_as_example_data():
    result = await discover_niche_candidates()

    assert result["source"] == "mock"
    assert "NO_SEED_KEYWORD" in result["meta"]["warnings"]
    assert result["candidates"]

    candidate = result["candidates"][0]
    assert candidate["data_source"] == "mock"
    assert candidate["confidence"] <= 0.25
    assert candidate["evidence"]
    assert candidate["missing_data"]
    assert candidate["final_opportunity"]["decision"] not in ("BUY", "STRONG_BUY")
    assert "供应链质量" in candidate["final_opportunity"]["data_completeness"]["missing"]


def test_niche_detail_is_deterministic_and_not_production_ready():
    first = build_niche_detail("slow feeder dog bowl", "pet_supplies")
    second = build_niche_detail("slow feeder dog bowl", "pet_supplies")

    assert first["data_source"] == "mock"
    assert first["keyword"] == second["keyword"]
    assert first["search_volume"] == second["search_volume"]
    assert first["avg_price"] == second["avg_price"]
    assert len(first["top_products"]) == 5
    assert first["top_products"][0]["url"].startswith("https://www.amazon.com/s?k=")
    assert first["final_opportunity"]["decision"] == "WATCH"
    assert first["final_opportunity"]["evidence_confidence"] < 0.5


def test_niche_candidate_enrichment_filters_non_finite_values():
    candidate = _enrich_candidate(
        {
            "keyword": "pet bowl",
            "search_volume": "nan",
            "avg_price": "inf",
            "margin": "-inf",
            "growth": "nan",
            "competition": "low",
        },
        source="mock",
        confidence=0.3,
    )

    assert math.isfinite(candidate["search_volume"])
    assert math.isfinite(candidate["avg_price"])
    assert math.isfinite(candidate["margin"])
    assert math.isfinite(candidate["growth"])
    assert candidate["avg_price"] > 0
    assert candidate["final_opportunity"]["decision"] == "WATCH"


@pytest.mark.asyncio
async def test_score_endpoint_keeps_source_contract_when_using_fallback(monkeypatch):
    async def fake_cache_get(_key):
        return None

    async def fake_cache_set(_key, _value, _ttl):
        return None

    async def fake_get_trend_points(_keyword):
        today = date.today()
        points = [
            TrendPoint(date=today - timedelta(days=6 - i), value=35 + i)
            for i in range(7)
        ]
        return points, False

    async def fake_analyze_keyword_trend(_keyword, _points, _source, _summary):
        return {
            "source": "fallback",
            "confidence": 0.35,
            "warnings": ["AI_UNAVAILABLE"],
            "data": {
                "headline": "趋势证据不足，仅可观察",
                "actions": ["补充真实趋势数据"],
                "risk_notes": ["当前为本地估算趋势"],
            },
        }

    monkeypatch.setattr(niche_finder.cache, "get", fake_cache_get)
    monkeypatch.setattr(niche_finder.cache, "set", fake_cache_set)
    monkeypatch.setattr(niche_finder, "_get_trend_points", fake_get_trend_points)
    monkeypatch.setattr(niche_finder, "analyze_keyword_trend", fake_analyze_keyword_trend)
    monkeypatch.setattr(niche_finder, "enrich_niche_with_evidence", _fake_enrich_detail)

    response = await niche_finder.score_niche(keyword="pet bowl", category="pet_supplies")

    assert response.source == "mock"
    assert response.data["data_source"] == "mock"
    assert response.data["trends"]["source"] == "AI/本地趋势模型"
    assert response.data["final_opportunity"]["decision"] == "WATCH"
    assert response.data["validation_plan"]["steps"]


def test_detail_source_prefers_mixed_when_real_evidence_exists():
    detail = {
        "data_source": "mock",
        "evidence_layers": {
            "supply_chain": {"source": "supply_chain_v2.1688"},
            "risk": {"source": "risk_service.quick_check"},
        },
    }

    assert niche_finder._resolve_detail_source(detail, "ai") == "mixed"


@pytest.mark.asyncio
async def test_competitor_evidence_recovers_from_persistent_evidence_hub(monkeypatch):
    competitor_evidence_store._MEMORY_STORE.clear()

    async def fake_cache_get(_key):
        return None

    async def fake_cache_set(_key, _value, _ttl):
        return None

    async def fake_load_evidence_records(*_args, **_kwargs):
        return [
            {
                "source": "import_center.csv",
                "is_scoring_eligible": True,
                "created_at": "2026-06-29T00:00:00+00:00",
                "tags": ["traffic_keywords", "keyword_demand"],
                "raw_payload": {
                    "traffic_keywords": [
                        {"keyword": "neck fan", "search_volume": 12500, "click_share": 0.2},
                    ],
                },
                "normalized_payload": {"evidence_type": "traffic_keywords", "keyword_count": 1},
            }
        ]

    monkeypatch.setattr(competitor_evidence_store.cache, "get", fake_cache_get)
    monkeypatch.setattr(competitor_evidence_store.cache, "set", fake_cache_set)
    monkeypatch.setattr(competitor_evidence_store, "load_evidence_records", fake_load_evidence_records)

    recovered = await competitor_evidence_store.load_competitor_evidence("neck fan")

    assert recovered["recovered_from"] == "evidence_hub"
    assert recovered["traffic_keywords"][0]["search_volume"] == 12500


async def _fake_enrich_detail(detail):
    return detail


@pytest.mark.asyncio
async def test_ai_product_brief_fallback_is_structured(monkeypatch):
    async def fake_get(_key):
        return None

    async def fake_set(_key, _value, _ttl):
        return None

    monkeypatch.setattr("app.services.ai_product_advisor.cache.get", fake_get)
    monkeypatch.setattr("app.services.ai_product_advisor.cache.set", fake_set)
    monkeypatch.setattr("app.services.ai_product_advisor.ai_task_service._get_provider", lambda: None)

    result = await build_ai_product_brief(
        {
            "keyword": "makeup bag",
            "supplier_search": {
                "total_results": 8,
                "quality_gate": {"passed": True, "warnings": []},
                "suppliers": [{"name": "义乌箱包厂", "price_rmb": 8.5, "moq": 100}],
            },
            "selected_supplier": {"name": "义乌箱包厂", "quality_score": 78},
            "cost_breakdown": {"profit_margin_pct": 24.5},
            "final_opportunity": {"decision": "WATCH"},
        },
        mode="full_chain",
    )

    assert result["source"] == "fallback"
    assert result["data"]["verdict"] in {"TEST_SAMPLE", "WATCH", "REJECT", "SCALE_READY"}
    assert result["data"]["next_actions"]
    assert result["data"]["supplier_strategy"]["questions_to_ask"]


@pytest.mark.asyncio
async def test_ai_product_brief_writes_history(monkeypatch, tmp_path):
    async def fake_get(_key):
        return None

    async def fake_set(_key, _value, _ttl):
        return None

    store = AIAdvisorHistoryStore(tmp_path / "ai_history.jsonl")
    monkeypatch.setattr("app.services.ai_product_advisor.cache.get", fake_get)
    monkeypatch.setattr("app.services.ai_product_advisor.cache.set", fake_set)
    monkeypatch.setattr("app.services.ai_product_advisor.ai_task_service._get_provider", lambda: None)
    monkeypatch.setattr("app.services.ai_product_advisor.ai_advisor_history_store", store)

    result = await build_ai_product_brief(
        {
            "keyword": "makeup bag",
            "supplier_search": {
                "total_results": 3,
                "suppliers": [{"name": "义乌箱包厂", "price_rmb": 8.5, "moq": 100}],
            },
            "selected_supplier": {"name": "义乌箱包厂"},
        },
        mode="supply_chain",
    )

    records = store.list_recent(mode="supply_chain", keyword="makeup", limit=10)
    assert result["data"]["headline"]
    assert len(records) == 1
    assert records[0]["keyword"] == "makeup bag"
    assert records[0]["mode"] == "supply_chain"
    assert records[0]["result"]["data"]["headline"] == result["data"]["headline"]


@pytest.mark.asyncio
async def test_ai_product_brief_history_dedupes_cached_result(monkeypatch, tmp_path):
    cached_value = None

    async def fake_get(_key):
        return cached_value

    async def fake_set(_key, value, _ttl):
        nonlocal cached_value
        cached_value = dict(value)

    store = AIAdvisorHistoryStore(tmp_path / "ai_history.jsonl")
    monkeypatch.setattr("app.services.ai_product_advisor.cache.get", fake_get)
    monkeypatch.setattr("app.services.ai_product_advisor.cache.set", fake_set)
    monkeypatch.setattr("app.services.ai_product_advisor.ai_task_service._get_provider", lambda: None)
    monkeypatch.setattr("app.services.ai_product_advisor.ai_advisor_history_store", store)

    payload = {
        "keyword": "makeup bag",
        "supplier_search": {
            "total_results": 3,
            "suppliers": [{"name": "义乌箱包厂", "price_rmb": 8.5, "moq": 100}],
        },
        "selected_supplier": {"name": "义乌箱包厂"},
    }

    first = await build_ai_product_brief(payload, mode="supply_chain")
    second = await build_ai_product_brief(payload, mode="supply_chain")

    records = store.list_recent(mode="supply_chain", keyword="makeup", limit=10)
    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert len(records) == 1


@pytest.mark.asyncio
async def test_niche_validation_plan_fallback_has_actionable_steps(monkeypatch):
    async def fake_get(_key):
        return None

    async def fake_set(_key, _value, _ttl):
        return None

    monkeypatch.setattr("app.services.ai_product_advisor.cache.get", fake_get)
    monkeypatch.setattr("app.services.ai_product_advisor.cache.set", fake_set)
    monkeypatch.setattr("app.services.ai_product_advisor.ai_task_service._get_provider", lambda: None)

    result = await build_niche_validation_plan({
        "keyword": "slow feeder dog bowl",
        "missing_data": ["缺少供应链验证", "缺少风险扫描"],
    })

    assert result["source"] == "fallback"
    assert len(result["data"]["steps"]) >= 3
    assert result["data"]["steps"][0]["pass_criteria"]


@pytest.mark.asyncio
async def test_batch_screen_candidates_fallback_prioritizes_by_score(monkeypatch):
    async def fake_get(_key):
        return None

    async def fake_set(_key, _value, _ttl):
        return None

    monkeypatch.setattr("app.services.ai_product_advisor.cache.get", fake_get)
    monkeypatch.setattr("app.services.ai_product_advisor.cache.set", fake_set)
    monkeypatch.setattr("app.services.ai_product_advisor.ai_task_service._get_provider", lambda: None)

    result = await batch_screen_candidates([
        {"keyword": "low score", "opportunity_score": 35, "confidence": 0.4},
        {"keyword": "high score", "opportunity_score": 82, "confidence": 0.7},
    ])

    assert result["source"] == "fallback"
    assert result["data"]["items"][0]["keyword"] == "high score"
    assert result["data"]["items"][0]["recommendation"] == "PRIORITIZE"


@pytest.mark.asyncio
async def test_stored_competitors_feed_niche_competition_layer(monkeypatch):
    keyword = "stored pet bowl"
    await clear_competitor_evidence(keyword)
    competitors = _real_competitors()
    report = CompetitionService().analyze_competitors(keyword, competitors, top_n=5)
    await save_competitor_evidence(
        keyword=keyword,
        report=report,
        competitors=competitors,
        source="test.real_serp",
        top_n=5,
    )
    monkeypatch.setattr(
        niche_evidence_service,
        "quick_risk_assess",
        lambda *_args, **_kwargs: SimpleNamespace(
            data_source="mock",
            confidence=0.3,
            risk_level="LOW",
            risk_score=20,
            risk_gate="PASS",
            compliance_status="待确认",
            warning_flags=[],
            action_items=[],
        ),
    )

    detail = build_niche_detail(keyword, "pet_supplies")
    enriched = await niche_evidence_service.enrich_niche_with_evidence(detail, include_supply_chain=False)

    competition = enriched["evidence_layers"]["competition"]
    assert competition["status"] == "present"
    assert competition["source"] == "competitor_evidence_store.test.real_serp"
    assert competition["confidence"] >= 0.85
    assert competition["metrics"]["total_competitors"] == 5
    await clear_competitor_evidence(keyword)


@pytest.mark.asyncio
async def test_niche_competition_evidence_endpoint_saves_and_recomputes(monkeypatch):
    keyword = "endpoint pet bowl"
    await clear_competitor_evidence(keyword)

    class FakeSupplyChainService:
        async def full_estimate(self, *_args, **_kwargs):
            return {
                "supplier_search": {"suppliers": [], "crawl_status": {"status": "empty"}},
                "cost_breakdown": {"profit_margin_pct": 0},
                "selected_supplier": {
                    "selection_status": "NO_ELIGIBLE_SUPPLIER",
                    "data_quality_usable": False,
                    "selection_reason": "测试中不执行供应链",
                },
                "supplier_scoring": [],
            }

    monkeypatch.setattr(niche_evidence_service, "SupplyChainServiceV2", FakeSupplyChainService)
    monkeypatch.setattr(
        niche_evidence_service,
        "quick_risk_assess",
        lambda *_args, **_kwargs: SimpleNamespace(
            data_source="mock",
            confidence=0.3,
            risk_level="LOW",
            risk_score=20,
            risk_gate="PASS",
            compliance_status="待确认",
            warning_flags=[],
            action_items=[],
        ),
    )

    req = niche_finder.NicheCompetitionEvidenceRequest(
        keyword=keyword,
        category="pet_supplies",
        competitors=[
            niche_finder.NicheCompetitorItem(
                asin=c.asin,
                title=c.title,
                brand=c.brand,
                price=c.price,
                rating=c.rating,
                review_count=c.review_count,
                bsr_rank=c.bsr_rank,
                is_amazon_brand=c.is_amazon_brand,
            )
            for c in _real_competitors()
        ],
        top_n=5,
    )
    response = await niche_finder.import_competition_evidence(req)

    assert response.source == "mixed"
    assert response.data["competition_evidence"]["keyword"] == keyword
    competition = response.data["detail"]["evidence_layers"]["competition"]
    assert competition["status"] == "present"
    assert "niche_finder.competition_evidence" in competition["source"]
    assert response.data["detail"]["final_opportunity"]["decision"] == "WATCH"
    await clear_competitor_evidence(keyword)


@pytest.mark.asyncio
async def test_niche_competition_csv_endpoint_validates_and_recomputes(monkeypatch):
    keyword = "csv pet bowl"
    await clear_competitor_evidence(keyword)

    class FakeSupplyChainService:
        async def full_estimate(self, *_args, **_kwargs):
            return {
                "supplier_search": {"suppliers": [], "crawl_status": {"status": "empty"}},
                "cost_breakdown": {"profit_margin_pct": 0},
                "selected_supplier": {
                    "selection_status": "NO_ELIGIBLE_SUPPLIER",
                    "data_quality_usable": False,
                    "selection_reason": "测试中不执行供应链",
                },
                "supplier_scoring": [],
            }

    monkeypatch.setattr(niche_evidence_service, "SupplyChainServiceV2", FakeSupplyChainService)
    monkeypatch.setattr(
        niche_evidence_service,
        "quick_risk_assess",
        lambda *_args, **_kwargs: SimpleNamespace(
            data_source="mock",
            confidence=0.3,
            risk_level="LOW",
            risk_score=20,
            risk_gate="PASS",
            compliance_status="待确认",
            warning_flags=[],
            action_items=[],
        ),
    )
    csv = (
        "asin,title,brand,price,review_count,rating,bsr_rank,is_amazon_brand\n"
        "B001,Pet Bowl A,A,18.99,80,4.4,1,false\n"
        "B002,Pet Bowl B,B,22.99,140,4.1,2,false\n"
        "B003,Pet Bowl C,C,26.99,60,4.6,3,false\n"
    )
    upload = UploadFile(filename="competitors.csv", file=BytesIO(csv.encode("utf-8")))

    response = await niche_finder.import_competition_evidence_csv(
        keyword=keyword,
        category="pet_supplies",
        file=upload,
        top_n=3,
    )

    assert response.success is True
    assert response.data["competition_evidence"]["competitors"][0]["asin"] == "B001"
    assert response.data["detail"]["evidence_layers"]["competition"]["status"] == "present"
    await clear_competitor_evidence(keyword)


@pytest.mark.asyncio
async def test_evidence_layer_caps_missing_supply_and_risk_to_watch(monkeypatch):
    class FakeCompetitionService:
        async def analyze_by_keyword(self, _keyword):
            return SimpleNamespace(
                confidence=0.45,
                total_competitors=12,
                data_source="ai",
                missing_fields=[],
                opportunity_score=62,
                entry_barrier="MEDIUM",
                avg_price=24.99,
                brand_hhi=1800,
                low_review_ratio=0.12,
                amazon_brand_share=0.08,
                top3_review_share=0.42,
                market_dominance="MODERATE",
            )

    monkeypatch.setattr(niche_evidence_service, "CompetitionService", FakeCompetitionService)
    monkeypatch.setattr(
        niche_evidence_service,
        "quick_risk_assess",
        lambda *_args, **_kwargs: SimpleNamespace(
            data_source="mock",
            confidence=0.3,
            risk_level="LOW",
            risk_score=22,
            risk_gate="PASS",
            compliance_status="待确认",
            warning_flags=[],
            action_items=["执行真实专利检索"],
        ),
    )

    detail = build_niche_detail("pet bowl", "pet_supplies")
    enriched = await niche_evidence_service.enrich_niche_with_evidence(detail, include_supply_chain=False)

    assert enriched["evidence_layers"]["competition"]["status"] == "estimated"
    assert enriched["evidence_layers"]["supply_chain"]["status"] == "missing"
    assert enriched["evidence_layers"]["risk"]["status"] == "missing"
    assert enriched["final_opportunity"]["decision"] == "WATCH"
    assert "供应链质量" in enriched["final_opportunity"]["data_completeness"]["missing"]
    assert "风险扫描" in enriched["final_opportunity"]["data_completeness"]["missing"]


@pytest.mark.asyncio
async def test_evidence_layer_uses_verified_supply_and_risk(monkeypatch):
    class FakeCompetitionService:
        async def analyze_by_keyword(self, _keyword):
            return SimpleNamespace(
                confidence=0.86,
                total_competitors=10,
                data_source="real",
                missing_fields=[],
                opportunity_score=74,
                entry_barrier="LOW",
                avg_price=29.99,
                brand_hhi=900,
                low_review_ratio=0.35,
                amazon_brand_share=0.0,
                top3_review_share=0.25,
                market_dominance="FRAGMENTED",
            )

    class FakeSupplyChainService:
        async def full_estimate(self, *_args, **_kwargs):
            return {
                "supplier_search": {
                    "suppliers": [{"name": "Factory A"}],
                    "crawl_status": {"status": "success"},
                },
                "cost_breakdown": {"profit_margin_pct": 31.5},
                "selected_supplier": {
                    "name": "Factory A",
                    "selection_status": "SELECTED",
                    "data_quality_usable": True,
                    "effective_confidence": 0.82,
                    "quality_score": 78,
                    "price_confidence": 0.8,
                    "price_rmb": 18,
                    "moq": 300,
                    "data_quality_score": 84,
                    "capital_pressure": {"level": "LOW"},
                },
                "supplier_scoring": [],
            }

    monkeypatch.setattr(niche_evidence_service, "CompetitionService", FakeCompetitionService)
    monkeypatch.setattr(niche_evidence_service, "SupplyChainServiceV2", FakeSupplyChainService)
    monkeypatch.setattr(
        niche_evidence_service,
        "quick_risk_assess",
        lambda *_args, **_kwargs: SimpleNamespace(
            data_source="real",
            confidence=0.72,
            risk_level="LOW",
            risk_score=18,
            risk_gate="PASS",
            summary="风险扫描通过",
        ),
    )

    detail = build_niche_detail("pet bowl", "pet_supplies")
    enriched = await niche_evidence_service.enrich_niche_with_evidence(detail)
    missing = enriched["final_opportunity"]["data_completeness"]["missing"]

    assert enriched["evidence_layers"]["competition"]["status"] == "present"
    assert enriched["evidence_layers"]["supply_chain"]["status"] == "present"
    assert enriched["evidence_layers"]["risk"]["status"] == "present"
    assert "供应链质量" not in missing
    assert "风险扫描" not in missing
    assert enriched["final_opportunity"]["evidence_confidence"] >= 0.5


@pytest.mark.asyncio
async def test_evidence_layer_uses_imported_traffic_keywords_for_demand(monkeypatch):
    async def fake_load_competitor_evidence(_keyword):
        return {
            "keyword": "neck fan",
            "source": "import_center.csv",
            "saved_at": "2026-06-29T00:00:00+00:00",
            "report": {"total_competitors": 0, "confidence": 0, "opportunity_score": 0},
            "competitors": [],
            "traffic_keywords": [
                {"keyword": "neck fan", "search_volume": 12500, "click_share": 0.2, "conversion_share": 0.12},
            ],
        }

    monkeypatch.setattr(niche_evidence_service, "load_competitor_evidence", fake_load_competitor_evidence)
    monkeypatch.setattr(
        niche_evidence_service,
        "quick_risk_assess",
        lambda *_args, **_kwargs: SimpleNamespace(
            data_source="mock",
            confidence=0.3,
            risk_level="LOW",
            risk_score=22,
            risk_gate="PASS",
            compliance_status="待确认",
            warning_flags=[],
            action_items=["执行真实专利检索"],
        ),
    )

    detail = build_niche_detail("neck fan", "electronics")
    enriched = await niche_evidence_service.enrich_niche_with_evidence(detail, include_supply_chain=False)

    demand = enriched["evidence_layers"]["demand"]
    competition = enriched["evidence_layers"]["competition"]
    quality = enriched["evidence_quality"]

    assert enriched["search_volume"] == 12500
    assert demand["status"] == "present"
    assert demand["source"] == "competitor_evidence_store.traffic_keywords"
    assert demand["metrics"]["traffic_keyword_count"] == 1
    assert competition["status"] == "missing"
    assert "demand" in quality["real_dimensions"]
    assert "competition" in quality["missing_dimensions"]
