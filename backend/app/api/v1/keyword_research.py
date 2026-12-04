"""关键词研究 API — 集成 pytrends 获取真实趋势数据 + AI 增强"""
import random
import logging
import urllib.parse
from typing import Union
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.schemas.common import APIResponse, now_iso
from app.services.keyword_opportunity_service import (
    build_keyword_opportunity_matrix_for_keyword,
)

logger = logging.getLogger("productscout.keyword_research")
router = APIRouter()


class KeywordRequest(BaseModel):
    keyword: str = Field(..., min_length=2, max_length=200)
    marketplace: str = Field(default="US")


class KeywordOpportunityMatrixRequest(BaseModel):
    keyword: str = Field(..., min_length=2, max_length=200)
    search_volume: int = Field(default=0, ge=0)
    competition_index: Union[float, str] = Field(default=55)
    cpc: float = Field(default=0.8, ge=0)
    trend_points: list[dict] = Field(default_factory=list)
    related_keywords: list[dict] = Field(default_factory=list)
    limit: int = Field(default=12, ge=3, le=30)


@router.post("/search")
async def search_keyword(req: KeywordRequest):
    """关键词研究 — 搜索量、趋势、竞争度分析（集成 pytrends）"""
    keyword = req.keyword.strip().lower()

    # 模拟关键词数据（搜索量/竞争度/CPC 需接入 Helium 10 / Jungle Scout API）
    base = abs(hash(keyword)) % 100000
    search_volume = base % 50000 + 1000
    competition = round((base % 80 + 5) / 100, 2)
    competition_level = "低" if competition < 0.3 else "中" if competition < 0.6 else "高"
    cpc = round((base % 300 + 50) / 100, 2)
    opportunity = max(0, min(100, round((1 - competition) * 80 + random.randint(0, 20))))

    # 尝试从 pytrends 获取真实趋势数据
    trend_data = None
    is_real = False
    try:
        from app.integrations.google_trends import trends_fetcher
        trend_points = trends_fetcher.fetch(keyword, days=365)
        if trend_points:
            is_real = True
            trend_data = {
                "source": "Google Trends",
                "points": [{"date": str(p.date), "value": p.value} for p in trend_points],
            }
    except Exception:
        pass

    # 尝试 AI 增强
    ai_data = None
    if not is_real:
        try:
            from app.services.ai_enrichment import ai_enrichment
            ai_data = await ai_enrichment.research_keyword(keyword)
            if ai_data:
                logger.info(f"AI 关键词研究成功: {keyword}")
        except Exception as e:
            logger.warning(f"AI 关键词研究失败: {e}")

    # 数据源
    if is_real:
        source = "real"
    elif ai_data:
        source = "ai"
    else:
        source = "mock"

    # 使用 AI 数据或模拟数据
    if ai_data:
        search_volume = ai_data.get("monthly_search_volume", 5000)
        competition = ai_data.get("competition_index", 50)
        cpc = ai_data.get("cpc", 0.8)
        opportunity = ai_data.get("opportunity_score", 60)
        competition_level = ai_data.get("competition_level", "中")
        seasonality = ai_data.get("seasonality", "稳定")
        related_raw = ai_data.get("related_keywords", [])
        # AI 返回的是字符串列表，转为前端期望的对象格式
        if related_raw and isinstance(related_raw[0], str):
            related = [
                {
                    "keyword": kw,
                    "search_volume": random.randint(500, 20000),
                    "competition": round(random.uniform(0.1, 0.8), 2),
                }
                for kw in related_raw
            ]
        else:
            related = related_raw
    else:
        base = sum(ord(c) for c in keyword)
        search_volume = 500 + (base % 50) * 1000
        competition = (base % 70) + 15
        cpc = round(0.3 + (base % 20) * 0.15, 2)
        opportunity = 100 - competition + (base % 20)
        if competition < 30:
            competition_level = "低"
        elif competition < 60:
            competition_level = "中"
        else:
            competition_level = "高"
        related = []
        seasonality = "稳定"

    # 相关关键词
    if not ai_data:
        related = _generate_related_keywords(keyword)

    opportunity_matrix = await build_keyword_opportunity_matrix_for_keyword(
        keyword=keyword,
        search_volume=search_volume,
        competition_index=competition,
        cpc=cpc,
        trend_points=trend_data["points"] if trend_data else [],
        related_keywords=related,
    )

    return APIResponse(data={
        "keyword": keyword,
        "search_volume": search_volume,
        "search_volume_trend": trend_data["points"] if trend_data else [
            {"month": f"{i+1}月", "volume": round(search_volume * (0.7 + 0.3 * random.random()))}
            for i in range(12)
        ],
        "trend_source": trend_data["source"] if trend_data else "模拟数据",
        "competition_index": competition,
        "competition_level": competition_level,
        "cpc": cpc,
        "opportunity_score": opportunity,
        "opportunity_matrix": opportunity_matrix,
        "seasonality": seasonality if ai_data else ("稳定" if base % 3 == 0 else "Q4旺季" if base % 3 == 1 else "轻度季节性"),
        "related_keywords": related,
        "top_products": _build_top_products(keyword, ai_data),
    }, source=source, data_timestamp=now_iso())


@router.post("/opportunity-matrix")
async def keyword_opportunity_matrix(req: KeywordOpportunityMatrixRequest):
    """关键词机会矩阵 — 对主词和相关词统一做选品优先级排序。"""
    matrix = await build_keyword_opportunity_matrix_for_keyword(
        keyword=req.keyword,
        search_volume=req.search_volume,
        competition_index=req.competition_index,
        cpc=req.cpc,
        trend_points=req.trend_points,
        related_keywords=req.related_keywords,
        limit=req.limit,
    )
    return APIResponse(data=matrix, source=matrix.get("data_source", "mock"), data_timestamp=now_iso())


@router.get("/suggestions")
async def keyword_suggestions(q: str = ""):
    """关键词自动补全建议"""
    if not q or len(q) < 2:
        return APIResponse(data={"suggestions": []})

    base_suggestions = {
        "bl": ["blender", "blender portable", "blender bottle", "blender smoothie", "blender juicer"],
        "led": ["led lights", "led strip", "led desk lamp", "led mirror", "led face mask"],
        "pet": ["pet supplies", "pet bed", "pet toy", "pet feeder", "pet carrier"],
        "kit": ["kitchen", "kitchen gadgets", "kitchen scale", "kitchen knife", "kitchen mat"],
        "yo": ["yoga mat", "yoga pants", "yoga blocks", "yoga towel", "yoga socks"],
        "ph": ["phone case", "phone stand", "phone charger", "phone holder", "phone ring"],
        "ca": ["camera", "car accessories", "candle", "camping", "cat toys"],
        "de": ["desk", "desk lamp", "desk organizer", "decor", "desk mat"],
        "st": ["storage", "stanley cup", "sticker", "stainless steel", "stationery"],
        "wa": ["water bottle", "watch", "wall art", "wallet", "washi tape"],
    }

    prefix = q[:2].lower()
    suggestions = base_suggestions.get(prefix, [f"{q} {s}" for s in ["accessories", "set", "kit", "organizer", "storage"]])
    filtered = [s for s in suggestions if q.lower() in s.lower()]

    return APIResponse(data={"suggestions": filtered[:8]})


def _generate_related_keywords(keyword: str) -> list:
    suffixes = ["pro", "premium", "portable", "mini", "set", "kit", "organizer", "accessories", "storage", "holder"]
    prefixes = ["best", "top rated", "cheap", "professional", "small", "large", "foldable", "rechargeable"]

    words = keyword.split()
    related = []
    for s in suffixes[:5]:
        related.append({"keyword": f"{keyword} {s}", "search_volume": random.randint(500, 20000), "competition": round(random.uniform(0.1, 0.8), 2)})
    for p in prefixes[:3]:
        related.append({"keyword": f"{p} {keyword}", "search_volume": random.randint(500, 15000), "competition": round(random.uniform(0.1, 0.8), 2)})

    return related


def _build_top_products(keyword: str, ai_data) -> list:
    """构建头部产品列表 — 优先使用 AI 数据，降级为模拟数据
    
    - AI 生成的 ASIN 不可靠，统一使用亚马逊搜索链接
    - 产品标题、价格、评分、评论数来自 AI 知识库估算
    - 标注数据准确性，提醒用户数据非实时
    """
    search_url = f"https://www.amazon.com/s?k={urllib.parse.quote(keyword)}"

    # 使用 AI 返回的 top_products
    if ai_data and ai_data.get("top_products"):
        ai_products = ai_data["top_products"]
        results = []
        for i, p in enumerate(ai_products[:5]):
            if isinstance(p, dict):
                results.append({
                    "asin": p.get("asin", ""),
                    "title": p.get("title", f"{keyword.title()} 热销产品 {i+1}"),
                    "price": p.get("price", round(15 + random.random() * 30, 2)),
                    "rating": p.get("rating", round(3.8 + random.random() * 1.2, 1)),
                    "reviews": p.get("reviews", random.randint(100, 5000)),
                    "url": search_url,
                    "data_accuracy": "AI 估算",
                })
        if results:
            return results

    # 降级：使用 AI 市场数据生成模拟产品
    if ai_data:
        brands = ai_data.get("top_brands", [])
        avg_price = ai_data.get("avg_price", 29.99)
        if isinstance(avg_price, str):
            try:
                avg_price = float(avg_price.replace("$", "").replace(",", ""))
            except ValueError:
                avg_price = 29.99
        avg_rating = ai_data.get("avg_rating", 4.2)
        avg_reviews = ai_data.get("avg_reviews", 500)
        return [
            {
                "asin": "",
                "title": f"{brands[i % len(brands)] if brands else keyword.title()} {keyword.title()}",
                "price": round(avg_price * random.uniform(0.7, 1.3), 2),
                "rating": round(min(5.0, avg_rating + random.uniform(-0.3, 0.3)), 1),
                "reviews": max(50, int(avg_reviews * random.uniform(0.5, 1.5))),
                "url": search_url,
                "data_accuracy": "AI 估算",
            }
            for i in range(5)
        ]

    # 纯模拟
    return [
        {
            "asin": "",
            "title": f"{keyword.title()} 热销产品 {i+1}",
            "price": round(15 + random.random() * 30, 2),
            "rating": round(3.8 + random.random() * 1.2, 1),
            "reviews": random.randint(100, 5000),
            "url": search_url,
            "data_accuracy": "模拟数据",
        }
        for i in range(5)
    ]
