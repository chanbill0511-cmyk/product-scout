"""竞品关键词反查与市场容量卡测试。"""
import pytest

from app.api.v1 import competition
from app.services.competition_insight_service import (
    build_market_capacity_card,
    build_reverse_keywords,
)


def _record():
    return {
        "keyword": "slow feeder dog bowl",
        "source": "competition.csv_import",
        "saved_at": "2026-06-28T00:00:00Z",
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
            {
                "asin": "B0A1",
                "title": "Slow Feeder Dog Bowl Non Slip Puzzle Insert",
                "brand": "A",
                "price": 16.99,
                "rating": 4.1,
                "review_count": 240,
            },
            {
                "asin": "B0A2",
                "title": "Stainless Slow Feeder Dog Bowl for Medium Dogs",
                "brand": "B",
                "price": 18.99,
                "rating": 4.3,
                "review_count": 410,
            },
            {
                "asin": "B0A3",
                "title": "Non Slip Slow Feeder Dog Bowl Puzzle Design",
                "brand": "C",
                "price": 14.99,
                "rating": 3.9,
                "review_count": 120,
            },
        ],
    }


def _traffic_record():
    record = _record()
    record["traffic_keywords"] = [
        {
            "keyword": "slow feeder dog bowl",
            "search_volume": 8200,
            "search_frequency_rank": 1200,
            "click_share": 0.18,
            "conversion_share": 0.11,
            "organic_rank": 8,
            "ranked_asin_count": 6,
            "source": "sellersprite_export",
        },
        {
            "keyword": "puzzle dog bowl insert",
            "search_volume": 1800,
            "click_share": 0.08,
            "conversion_share": 0.04,
            "organic_rank": 12,
            "ranked_asin_count": 3,
            "source": "sellersprite_export",
        },
    ]
    return record


def test_reverse_keywords_extracts_multi_competitor_long_tail():
    data = build_reverse_keywords(_record(), "dog bowl")

    assert data["status"] == "present"
    assert data["items"]
    keywords = {item["keyword"]: item for item in data["items"]}
    assert "slow feeder" in keywords
    assert keywords["slow feeder"]["competitor_count"] >= 3
    assert "MULTI_COMPETITOR_SIGNAL" in keywords["slow feeder"]["reason_codes"]


def test_reverse_keywords_prefers_real_traffic_keywords():
    data = build_reverse_keywords(_traffic_record(), "dog bowl")

    assert data["status"] == "present"
    assert data["data_source"] == "real_traffic"
    assert data["items"][0]["keyword"] == "slow feeder dog bowl"
    assert data["items"][0]["search_volume"] == 8200
    assert "REAL_TRAFFIC_KEYWORD" in data["items"][0]["reason_codes"]
    assert "CLICK_CONVERSION_SHARE_PRESENT" in data["items"][0]["reason_codes"]


def test_parse_csv_to_traffic_keywords_accepts_sellersprite_style_columns():
    csv_text = """Keyword,Search Volume,ABA Rank,Click Share,Conversion Share,Organic Rank,ASIN
slow feeder dog bowl,8200,1200,18%,11%,8,B0A1
puzzle dog bowl insert,1800,4500,0.08,0.04,12,B0A2
"""

    items, warnings = competition._parse_csv_to_traffic_keywords(csv_text)

    assert warnings == []
    assert len(items) == 2
    assert items[0]["keyword"] == "slow feeder dog bowl"
    assert items[0]["click_share"] == 0.18
    assert items[0]["conversion_share"] == 0.11


def test_market_capacity_card_exposes_entry_window_and_actions():
    data = build_market_capacity_card(_record(), "slow feeder dog bowl")

    assert data["status"] == "present"
    assert data["capacity_score"] >= 60
    assert data["entry_window"] in {"OPEN", "TESTABLE"}
    assert data["price_band"]["median"] == 16.99
    assert data["review_barrier"]["level"] == "LOW"
    assert data["next_actions"]


@pytest.mark.asyncio
async def test_competition_insights_endpoint_uses_saved_evidence(monkeypatch):
    async def fake_load(_keyword, *, platform, marketplace):
        assert (platform, marketplace) == ("amazon", "")
        return _record()

    monkeypatch.setattr("app.services.competition_insight_service.load_competitor_evidence", fake_load)

    response = await competition.competition_insights(keyword="slow feeder dog bowl")

    assert response.success is True
    assert response.data["reverse_keywords"]["status"] == "present"
    assert response.data["market_capacity"]["status"] == "present"
