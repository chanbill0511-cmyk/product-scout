"""评论分析机会信号测试。"""
import pytest

from app.api.v1 import review_analyzer


@pytest.mark.asyncio
async def test_review_analyzer_returns_opportunity_signals(monkeypatch):
    async def fake_run_json_task(**_kwargs):
        return {
            "source": "mock",
            "model": "test",
            "confidence": 0.8,
            "generated_at": "2026-06-28T00:00:00Z",
            "warnings": [],
            "data": {
                "pros": ["容易清洁"],
                "cons": ["盖子松动导致漏水", "塑料气味明显", "说明书不清楚"],
                "feature_requests": ["加强密封结构", "更换无味材料"],
                "summary": "评论显示存在可改款痛点。",
                "recommendation": "先验证密封和材料改款。",
            },
        }

    monkeypatch.setattr(review_analyzer.ai_task_service, "run_json_task", fake_run_json_task)

    response = await review_analyzer.analyze_reviews(
        review_analyzer.ReviewAnalyzeRequest(
            asin="B0REVIEW001",
            reviews=[
                {"rating": 1, "title": "Leaks", "content": "The lid leaks and smells bad.", "date": "2026-01-01"},
                {"rating": 2, "title": "Poor", "content": "Instructions are unclear.", "date": "2026-01-02"},
                {"rating": 5, "title": "Good", "content": "Easy to clean.", "date": "2026-01-03"},
            ],
        )
    )

    signals = response.data["opportunity_signals"]
    assert response.success is True
    assert signals["painpoint_score"] >= 60
    assert signals["differentiation_score"] > 0
    assert signals["sentiment_risk"] == "HIGH"
    assert "STRONG_REVIEW_PAINPOINT" in signals["reason_codes"]
    assert signals["next_actions"]
