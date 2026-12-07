"""关键词机会矩阵回归测试。"""
import pytest

from app.api.v1 import keyword_research
from app.services.keyword_opportunity_service import build_keyword_opportunity_matrix


def test_keyword_opportunity_matrix_prioritizes_low_competition_long_tail():
    matrix = build_keyword_opportunity_matrix(
        keyword="dog bowl",
        search_volume=18000,
        competition_index=82,
        cpc=2.8,
        trend_points=[
            {"value": 40}, {"value": 45}, {"value": 50},
            {"value": 60}, {"value": 68}, {"value": 75},
        ],
        related_keywords=[
            {"keyword": "slow feeder dog bowl", "search_volume": 6200, "competition": 28, "cpc": 0.9},
            {"keyword": "dog bowl", "search_volume": 18000, "competition": 82, "cpc": 2.8},
            {"keyword": "luxury dog bowl", "search_volume": 500, "competition": 70, "cpc": 2.2},
        ],
    )

    top = matrix["items"][0]
    assert top["keyword"] == "slow feeder dog bowl"
    assert top["priority"] in {"PRIORITIZE", "TEST"}
    assert "LONG_TAIL_ENTRY" in top["reason_codes"]
    assert top["score_breakdown"]["competition"] > matrix["items"][-1]["score_breakdown"]["competition"]


def test_keyword_opportunity_matrix_uses_competitor_signal():
    competitor_record = {
        "source": "competition.csv_import",
        "saved_at": "2026-06-28T00:00:00Z",
        "report": {
            "total_competitors": 10,
            "opportunity_score": 78,
            "low_review_ratio": 0.35,
            "top3_review_share": 0.25,
            "brand_hhi": 900,
        },
    }

    matrix = build_keyword_opportunity_matrix(
        keyword="makeup bag",
        search_volume=9000,
        competition_index=42,
        cpc=1.1,
        related_keywords=[
            {"keyword": "travel makeup bag organizer", "search_volume": 3600, "competition": 30, "cpc": 0.8},
        ],
        competitor_evidence=competitor_record,
    )

    assert matrix["signals"]["competitor"]["status"] == "present"
    assert matrix["items"][0]["score_breakdown"]["competitor"] is not None
    assert "REAL_COMPETITOR_SIGNAL" in matrix["items"][0]["reason_codes"]
    assert matrix["data_source"] == "mixed"


@pytest.mark.asyncio
async def test_keyword_opportunity_matrix_endpoint(monkeypatch):
    async def fake_load(_keyword, **kwargs):
        return None

    monkeypatch.setattr("app.services.keyword_opportunity_service.load_competitor_evidence", fake_load)

    response = await keyword_research.keyword_opportunity_matrix(
        keyword_research.KeywordOpportunityMatrixRequest(
            keyword="desk organizer",
            search_volume=5000,
            competition_index=35,
            cpc=0.7,
            related_keywords=[
                {"keyword": "small desk organizer", "search_volume": 2200, "competition": 25, "cpc": 0.6},
            ],
        )
    )

    assert response.data["ignored_unverified_inputs"]
    assert all(r["rank"] is None and r["priority"] is None and r["opportunity_score"] is None for r in response.data["items"])
    assert response.success is True
    assert response.data["items"]
    assert response.data["items"][0]["keyword"] in {"desk organizer", "small desk organizer"}


@pytest.mark.asyncio
async def test_keyword_suggestions_response_shape():
    response = await keyword_research.keyword_suggestions(q="pet")

    assert response.success is True
    assert isinstance(response.data["suggestions"], list)
    assert response.data["suggestions"]
