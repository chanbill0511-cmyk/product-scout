"""AI 评论分析 API"""
import random
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.schemas.common import APIResponse

router = APIRouter()


class ReviewAnalyzeRequest(BaseModel):
    asin: str = Field(default="")
    reviews: list = Field(default_factory=list)  # [{rating, title, content, date}]
    analyze_sentiment: bool = Field(default=True)
    extract_features: bool = Field(default=True)


@router.post("/analyze")
async def analyze_reviews(req: ReviewAnalyzeRequest):
    """AI 评论情感分析 + 特征提取"""
    reviews = req.reviews or _mock_reviews()
    total = len(reviews)

    if total == 0:
        return APIResponse(data={"error": "没有评论数据"})

    # 情感分析
    positive = sum(1 for r in reviews if r.get("rating", 0) >= 4)
    negative = sum(1 for r in reviews if r.get("rating", 0) <= 2)
    neutral = total - positive - negative
    avg_rating = round(sum(r.get("rating", 0) for r in reviews) / total, 1)

    # 提取关键词
    keywords = _extract_keywords(reviews)

    # 模拟 AI 分析
    analysis = _mock_ai_analysis(reviews)

    return APIResponse(data={
        "overview": {
            "total_reviews": total,
            "average_rating": avg_rating,
            "sentiment": {
                "positive": positive,
                "positive_pct": round(positive / total * 100, 1),
                "neutral": neutral,
                "negative": negative,
                "negative_pct": round(negative / total * 100, 1),
            },
        },
        "keywords": keywords,
        "pros": analysis["pros"],
        "cons": analysis["cons"],
        "feature_requests": analysis["feature_requests"],
        "summary": analysis["summary"],
        "recommendation": analysis["recommendation"],
    })


def _mock_reviews():
    return [
        {"rating": 5, "title": "Great product", "content": "Excellent quality and fast shipping. Perfect for daily use.", "date": "2024-06-01"},
        {"rating": 4, "title": "Good value", "content": "Works well for the price. Could be more durable though.", "date": "2024-05-28"},
        {"rating": 5, "title": "Love it!", "content": "Best purchase I've made this year. Highly recommend!", "date": "2024-05-25"},
        {"rating": 3, "title": "Okay", "content": "Average product. Nothing special but gets the job done.", "date": "2024-05-20"},
        {"rating": 2, "title": "Disappointed", "content": "Color doesn't match the picture. Material feels cheap.", "date": "2024-05-15"},
        {"rating": 5, "title": "Perfect gift", "content": "Bought as a gift and they loved it. Great packaging too.", "date": "2024-05-12"},
        {"rating": 4, "title": "Solid product", "content": "Good build quality. Minor issues with instructions.", "date": "2024-05-10"},
        {"rating": 1, "title": "Broke after a week", "content": "Stopped working after 7 days. Very disappointed.", "date": "2024-05-05"},
        {"rating": 5, "title": "Amazing quality", "content": "Surpassed expectations. The material is premium.", "date": "2024-05-01"},
        {"rating": 4, "title": "Nice", "content": "Good product overall. Would buy again.", "date": "2024-04-28"},
    ]


def _extract_keywords(reviews):
    mock_keywords = [
        {"keyword": "quality", "count": 5, "sentiment": "positive"},
        {"keyword": "price", "count": 4, "sentiment": "positive"},
        {"keyword": "durable", "count": 3, "sentiment": "neutral"},
        {"keyword": "packaging", "count": 3, "sentiment": "positive"},
        {"keyword": "color", "count": 2, "sentiment": "negative"},
        {"keyword": "material", "count": 3, "sentiment": "neutral"},
        {"keyword": "instructions", "count": 2, "sentiment": "negative"},
        {"keyword": "shipping", "count": 3, "sentiment": "positive"},
        {"keyword": "size", "count": 2, "sentiment": "neutral"},
        {"keyword": "value", "count": 3, "sentiment": "positive"},
    ]
    return mock_keywords


def _mock_ai_analysis(reviews):
    return {
        "pros": [
            "产品质量普遍获得好评，多数用户认为物超所值",
            "包装和物流体验良好",
            "适合送礼，外观设计受欢迎",
        ],
        "cons": [
            "部分用户反馈颜色与图片存在色差",
            "说明书不够清晰，新手使用有困难",
            "个别产品存在耐用性问题",
        ],
        "feature_requests": [
            "增加更多颜色选择",
            "改进说明书的清晰度和多语言支持",
            "提升产品材质耐用性",
        ],
        "summary": "该产品整体好评率较高（80%），用户主要关注产品质量和性价比。主要投诉集中在色差和耐用性方面，属于可优化的问题。建议改进产品说明和材质，同时增加颜色选项以满足不同用户需求。",
        "recommendation": "**推荐选品**，但需注意：\n1. 确保供应商提供准确的色卡\n2. 要求供应商提供材质耐用性测试报告\n3. 优化说明书（多语言、图文并茂）\n4. 考虑差异化颜色策略",
    }