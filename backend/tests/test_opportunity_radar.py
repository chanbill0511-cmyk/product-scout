"""首页选品雷达测试。"""
import pytest

from app.config import settings
from app.services import external_market_sources
from app.services.external_market_sources import build_market_source_readiness
from app.services.opportunity_audit import build_radar_decision_record, compare_radar_decisions
from app.services.opportunity_radar_service import build_opportunity_radar


@pytest.fixture(autouse=True)
def disable_external_market_network(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_EXTERNAL_MARKET_SIGNALS", False)


async def _fake_ai(*_args, **_kwargs):
    return {
        "source": "mock",
        "model": None,
        "confidence": 0.35,
        "cache_hit": False,
        "data": {
            "headline": "规则建议",
            "verdict": "WATCH",
            "why": ["测试"],
            "next_actions": ["补数据"],
            "data_confidence": "低",
        },
    }


@pytest.mark.asyncio
async def test_opportunity_radar_caps_decision_when_supply_chain_missing(monkeypatch):
    async def fake_full_estimate(*_args, **_kwargs):
        raise TimeoutError("slow")

    monkeypatch.setattr(
        "app.services.opportunity_radar_service.SupplyChainServiceV2.full_estimate",
        fake_full_estimate,
    )
    monkeypatch.setattr("app.services.opportunity_radar_service.build_ai_product_brief", _fake_ai)

    radar = await build_opportunity_radar(
        keyword="neck fan",
        category="electronics",
        target_market="US",
        include_ai=True,
    )

    assert radar["summary_decision"]["decision"] in {"INSUFFICIENT_DATA", "BLOCKED", "REJECT"}
    assert "1688 供应链实时估价" in radar["missing_data"]
    assert radar["product_directions"]
    assert radar["evidence_status"]["supply_chain"]["status"] == "missing"


@pytest.mark.asyncio
async def test_opportunity_radar_uses_supply_profit_and_supplier_quality(monkeypatch):
    async def fake_full_estimate(*_args, **_kwargs):
        return {
            "supplier_search": {
                "source": "1688",
                "data_quality": {"usable_for_recommendation": True},
                "total_results": 8,
                "quality_gate": {"passed": True, "score": 82, "warnings": []},
                "results": [{"name": "Factory A", "price_rmb": 12}],
            },
            "selected_supplier": {
                "name": "Factory A",
                "price_rmb": 12,
                "quality_score": 84,
                "effective_confidence": 0.86,
            },
            "supplier_scoring": [],
            "cost_breakdown": {"profit_margin_pct": 28.5},
        }

    monkeypatch.setattr(
        "app.services.opportunity_radar_service.SupplyChainServiceV2.full_estimate",
        fake_full_estimate,
    )
    monkeypatch.setattr("app.services.opportunity_radar_service.build_ai_product_brief", _fake_ai)

    radar = await build_opportunity_radar(
        keyword="portable blender",
        category="kitchen_dining",
        target_price=29.99,
        include_ai=True,
    )

    assert radar["supply_chain"]["status"] == "present"
    assert radar["supply_chain"]["quality_score"] == 84
    assert radar["final_opportunity"]["score_breakdown"]["supply_chain"] > 0
    assert radar["product_directions"][0]["estimated_purchase_rmb"] == 12


@pytest.mark.asyncio
async def test_opportunity_radar_uses_real_competitor_csv_evidence(monkeypatch):
    async def fake_full_estimate(*_args, **_kwargs):
        return {
            "supplier_search": {
                "source": "1688",
                "data_quality": {"usable_for_recommendation": True},
                "total_results": 4,
                "quality_gate": {"passed": True, "score": 78, "warnings": []},
                "results": [{"name": "Factory A", "price_rmb": 9}],
            },
            "selected_supplier": {
                "name": "Factory A",
                "price_rmb": 9,
                "quality_score": 78,
                "effective_confidence": 0.82,
            },
            "supplier_scoring": [],
            "cost_breakdown": {"profit_margin_pct": 24},
        }

    async def fake_load(_keyword, *, platform, marketplace):
        assert (platform, marketplace) == ("amazon", "US")
        return {
            "keyword": "slow feeder dog bowl",
            "source": "competition.csv_import",
            "saved_at": "2026-06-29T00:00:00Z",
            "competition_captured_at": "2026-06-29T00:00:00Z",
            "traffic_captured_at": "2026-06-29T00:00:00Z",
            "traffic_evidence_id": "ev-1",
            "competition_evidence_id": "ev-1",
            "report": {
                "total_competitors": 6,
                "opportunity_score": 76,
                "low_review_ratio": 0.33,
                "top3_review_share": 0.22,
                "brand_hhi": 850,
                "price_dispersion": 0.31,
                "amazon_brand_share": 0,
                "market_dominance": "FRAGMENTED",
            },
            "competitors": [
                {"asin": "B0A1", "title": "Slow Feeder Dog Bowl", "brand": "A", "price": 16.99, "rating": 4.1, "review_count": 120},
                {"asin": "B0A2", "title": "Slow Feeder Dog Bowl", "brand": "B", "price": 18.99, "rating": 4.3, "review_count": 240},
            ],
            "traffic_keywords": [
                {"keyword": "slow feeder dog bowl", "search_volume": 8200, "click_share": 0.18, "conversion_share": 0.11}
            ],
        }

    monkeypatch.setattr(
        "app.services.opportunity_radar_service.SupplyChainServiceV2.full_estimate",
        fake_full_estimate,
    )
    monkeypatch.setattr("app.services.opportunity_radar_service.load_competitor_evidence", fake_load)
    async def fake_load_evidence_records(*_args, **_kwargs):
        return [
            {
                "record_id": "ev-1",
                "entity_type": "keyword",
                "entity_id": "slow feeder dog bowl",
                "source": "competition.csv_import",
                "source_type": "real_csv",
                "confidence": 0.9,
                "freshness": "current",
                "tags": ["traffic_keywords", "competition_structure"],
                "created_at": "2026-06-29T00:00:00+00:00",
                "normalized_payload": {
                    "evidence_type": "traffic_keywords",
                    "keyword_count": 1,
                    "summary": "真实流量词 1 条",
                },
            }
        ]

    monkeypatch.setattr("app.services.opportunity_radar_service.load_evidence_records", fake_load_evidence_records)
    monkeypatch.setattr("app.services.opportunity_radar_service.build_ai_product_brief", _fake_ai)

    radar = await build_opportunity_radar(
        keyword="slow feeder dog bowl",
        category="pet_supplies",
        target_price=19.99,
        include_ai=True,
    )

    assert radar["keyword_signal"]["source"] == "real"
    assert radar["keyword_signal"]["search_volume"] == 8200
    assert radar["competition_evidence"]["source"] == "real_competitor_csv"
    assert radar["competition_evidence"]["review_barrier"]["level"] == "LOW"
    assert radar["evidence_used"]["hub_summary"]["record_count"] == 1
    assert radar["evidence_used"]["records"][0]["source"] == "competition.csv_import"
    assert "真实流量词/搜索量证据" not in radar["evidence_used"]["missing_evidence"]
    assert radar["evidence_quality"]["real_count"] >= 3
    assert radar["evidence_quality"]["dimensions"]["demand"]["status"] == "real"
    assert radar["evidence_quality"]["dimensions"]["competition"]["status"] == "real"
    assert radar["evidence_quality"]["score_inputs"]
    assert any("评论门槛 LOW" in evidence for evidence in radar["product_directions"][0]["evidence"])


def test_build_radar_decision_record_preserves_evidence_and_actions():
    record = build_radar_decision_record(
        radar={
            "keyword": "neck fan",
            "category": "electronics",
            "target_market": "US",
            "target_price": 29.99,
            "summary_decision": {"decision": "WATCH", "label": "观察/补数据", "headline": "需补风险证据"},
            "final_opportunity": {"opportunity_score": 62, "confidence": 0.58},
            "score_breakdown": {"demand": 70},
            "missing_data": ["正式专利/商标/合规复核"],
            "next_actions": ["执行风险扫描"],
            "evidence_used": {
                "hub_summary": {"record_count": 2, "real_record_count": 1},
                "records": [
                    {
                        "record_id": "ev-1",
                        "source": "competition.csv_import",
                        "source_type": "real_csv",
                        "confidence": 0.9,
                        "summary": "竞品结构 10 个 ASIN",
                    }
                ],
                "missing_evidence": ["真实专利/商标/合规证据"],
            },
            "competition_evidence": {"status": "present", "source": "real_competitor_csv"},
            "supply_chain": {"status": "present", "source": "real", "quality_score": 82, "selected_supplier": {"name": "Factory A"}},
            "risk": {"risk_level": "MEDIUM", "risk_gate": "NEEDS_REVIEW"},
            "product_directions": [{"name": "方向 1", "keyword": "neck fan", "recommendation": "WATCH"}],
        },
        request_params={"include_ai": True},
    )

    assert record["schema_version"] == "opportunity_radar_decision.v1"
    assert record["decision"] == "WATCH"
    assert record["evidence_summary"]["record_count"] == 2
    assert record["evidence_records"][0]["source"] == "competition.csv_import"
    assert record["missing_evidence"] == ["真实专利/商标/合规证据"]
    assert record["next_actions"] == ["执行风险扫描"]


def test_compare_radar_decisions_reports_score_and_evidence_changes():
    latest = {
        "record_id": "latest",
        "decision": "BUY",
        "opportunity_score": 72,
        "confidence": 0.72,
        "missing_evidence": ["真实专利/商标/合规证据"],
        "evidence_summary": {"record_count": 4},
    }
    previous = {
        "record_id": "previous",
        "decision": "WATCH",
        "opportunity_score": 60,
        "confidence": 0.58,
        "missing_evidence": ["真实专利/商标/合规证据", "真实竞品结构证据"],
        "evidence_summary": {"record_count": 2},
    }

    comparison = compare_radar_decisions([latest, previous])

    assert comparison["status"] == "present"
    assert comparison["direction"] == "IMPROVED"
    assert comparison["decision_changed"] is True
    assert comparison["score_delta"] == 12
    assert comparison["evidence_record_delta"] == 2
    assert comparison["resolved_missing_evidence"] == ["真实竞品结构证据"]


def test_first_wave_source_readiness_tracks_credentials(monkeypatch):
    for name in [
        "EBAY_CLIENT_ID",
        "EBAY_CLIENT_SECRET",
        "ETSY_API_KEY",
        "ETSY_CLIENT_SECRET",
        "KEEPA_API_KEY",
        "PRODUCT_HUNT_CLIENT_ID",
        "PRODUCT_HUNT_CLIENT_SECRET",
    ]:
        monkeypatch.setattr(settings, name, None)

    readiness = build_market_source_readiness()
    by_key = {source["key"]: source for source in readiness["sources"]}

    assert by_key["hacker_news"]["status"] == "ready"
    assert by_key["ebay"]["status"] == "blocked"
    assert "EBAY_CLIENT_ID" in by_key["ebay"]["missing_required"]
    assert by_key["keepa"]["status"] == "blocked"
    assert readiness["summary"]["total"] == 5

    monkeypatch.setattr(settings, "EBAY_CLIENT_ID", "client-id")
    monkeypatch.setattr(settings, "EBAY_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(settings, "KEEPA_API_KEY", "keepa-key")

    readiness = build_market_source_readiness()
    by_key = {source["key"]: source for source in readiness["sources"]}
    assert by_key["ebay"]["status"] == "ready"
    assert by_key["keepa"]["status"] == "ready"
    assert readiness["summary"]["ready"] >= 3


@pytest.mark.asyncio
async def test_first_wave_external_signal_uses_fresh_and_stale_cache(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_EXTERNAL_MARKET_SIGNALS", True)
    external_market_sources._EXTERNAL_SIGNAL_CACHE.clear()
    calls = {"count": 0}

    async def fake_hn_signal(_keyword, *, timeout_seconds):
        calls["count"] += 1
        return {
            "source": "HN Algolia API",
            "status": "present",
            "heat_score": 42,
            "hit_count": 3,
            "top_hits": [{"title": "HN discussion", "points": 20, "comments": 11}],
            "summary": "HN 命中 3 条，社区热度 42。",
        }

    monkeypatch.setattr(external_market_sources, "_fetch_hn_algolia_signal", fake_hn_signal)
    live = await external_market_sources.fetch_first_wave_market_signals("ai agent")
    fresh = await external_market_sources.fetch_first_wave_market_signals("ai agent")

    assert live["status"] == "present"
    assert live["cache_state"] == "live"
    assert fresh["cache_hit"] is True
    assert fresh["cache_state"] == "fresh"
    assert calls["count"] == 1

    async def fake_hn_missing(_keyword, *, timeout_seconds):
        return {
            "source": "HN Algolia API",
            "status": "missing",
            "missing_reason": "HN_FETCH_FAILED:TimeoutException",
            "heat_score": 0,
            "top_hits": [],
        }

    external_market_sources._EXTERNAL_SIGNAL_CACHE["ai agent"] = (0, live)
    monkeypatch.setattr(external_market_sources, "_fetch_hn_algolia_signal", fake_hn_missing)
    stale = await external_market_sources.fetch_first_wave_market_signals("ai agent")

    assert stale["cache_hit"] is True
    assert stale["cache_state"] == "stale"
    assert stale["warning"] == "HN_FETCH_FAILED:TimeoutException"


@pytest.mark.asyncio
async def test_opportunity_radar_fuses_first_wave_external_signal(monkeypatch):
    async def fake_full_estimate(*_args, **_kwargs):
        return {
            "supplier_search": {
                "source": "1688",
                "data_quality": {"usable_for_recommendation": True},
                "total_results": 3,
                "quality_gate": {"passed": True, "score": 76, "warnings": []},
                "results": [{"name": "Factory A", "price_rmb": 12}],
            },
            "selected_supplier": {
                "name": "Factory A",
                "price_rmb": 12,
                "quality_score": 76,
                "effective_confidence": 0.72,
            },
            "supplier_scoring": [],
            "cost_breakdown": {"profit_margin_pct": 22},
        }

    async def fake_external_signal(_keyword):
        return {
            "status": "present",
            "source": "first_wave_external",
            "ready_sources_used": ["HN Algolia API"],
            "community_heat": 64,
            "signals": [
                {
                    "source": "HN Algolia API",
                    "status": "present",
                    "heat_score": 64,
                    "hit_count": 12,
                    "summary": "HN 命中 12 条，社区热度 64。",
                    "top_hits": [{"title": "Portable pet bowl discussion", "points": 80, "comments": 12}],
                }
            ],
            "top_hits": [{"title": "Portable pet bowl discussion", "points": 80, "comments": 12}],
            "summary": "HN Algolia API 已返回真实社区/趋势信号，综合热度 64。",
            "missing_reason": None,
        }

    monkeypatch.setattr(
        "app.services.opportunity_radar_service.SupplyChainServiceV2.full_estimate",
        fake_full_estimate,
    )
    monkeypatch.setattr("app.services.opportunity_radar_service.fetch_first_wave_market_signals", fake_external_signal)
    monkeypatch.setattr("app.services.opportunity_radar_service.build_ai_product_brief", _fake_ai)

    radar = await build_opportunity_radar(
        keyword="pet bowl",
        category="pet_supplies",
        target_price=24.99,
        include_ai=True,
    )

    exploration = radar["market_exploration"]
    external_signal = next(item for item in exploration["signals"] if item["key"] == "external_market")
    assert external_signal["status"] == "present"
    assert external_signal["value"] == 64
    assert radar["external_market_signals"]["ready_sources_used"] == ["HN Algolia API"]
    assert radar["evidence_status"]["external_market"]["status"] == "real"
    assert radar["evidence_quality"]["dimensions"]["external_market"]["status"] == "real"
    assert any(source["component"] == "external_market" for source in radar["evidence_used"]["runtime_sources"])
    assert "第一批外部市场信号" not in radar["evidence_used"]["missing_evidence"]


@pytest.mark.asyncio
async def test_opportunity_radar_applies_review_signal_to_score_and_directions(monkeypatch):
    async def fake_full_estimate(*_args, **_kwargs):
        return {
            "supplier_search": {
                "source": "1688",
                "data_quality": {"usable_for_recommendation": True},
                "total_results": 5,
                "quality_gate": {"passed": True, "score": 80, "warnings": []},
                "results": [{"name": "Factory A", "price_rmb": 10}],
            },
            "selected_supplier": {
                "name": "Factory A",
                "price_rmb": 10,
                "quality_score": 80,
                "effective_confidence": 0.82,
            },
            "supplier_scoring": [],
            "cost_breakdown": {"profit_margin_pct": 25},
        }

    async def fake_load_evidence_records(*_args, **_kwargs):
        return [
            {
                "record_id": "review-1",
                "entity_type": "keyword",
                "entity_id": "neck fan",
                "source": "import_center.review_csv",
                "source_type": "real_csv",
                "confidence": 0.75,
                "freshness": "current",
                "tags": ["reviews", "review_signals"],
                "created_at": "2026-06-29T00:00:00+00:00",
                "normalized_payload": {
                    "evidence_type": "review_signals",
                    "review_count": 42,
                    "average_rating": 4.1,
                    "negative_pct": 22.0,
                    "sentiment_risk": "MEDIUM",
                    "top_negative_terms": [
                        {"term": "noise", "count": 8},
                        {"term": "battery", "count": 5},
                        {"term": "cheap", "count": 4},
                    ],
                    "summary": "评论 42 条，均分 4.1，负面 22.0%",
                },
            }
        ]

    monkeypatch.setattr(
        "app.services.opportunity_radar_service.SupplyChainServiceV2.full_estimate",
        fake_full_estimate,
    )
    monkeypatch.setattr("app.services.opportunity_radar_service.load_evidence_records", fake_load_evidence_records)
    monkeypatch.setattr("app.services.opportunity_radar_service.build_ai_product_brief", _fake_ai)

    radar = await build_opportunity_radar(
        keyword="neck fan",
        category="electronics",
        target_price=29.99,
        include_ai=True,
    )

    assert radar["review_signal"]["status"] == "present"
    assert radar["review_signal"]["score_adjustment"] > 0
    assert "review_signal" in radar["final_opportunity"]["score_breakdown"]
    assert "REVIEW_PAINPOINT_DIFFERENTIATION" in radar["final_opportunity"]["reason_codes"]
    assert any("评论信号 MEDIUM" in evidence for evidence in radar["product_directions"][0]["evidence"])
    assert "评论痛点改款" in radar["product_directions"][0]["differentiation"][0]
