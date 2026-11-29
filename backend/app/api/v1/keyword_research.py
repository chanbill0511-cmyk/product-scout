"""Official keyword observations and the existing opportunity matrix API."""
from typing import Union
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.schemas.common import APIResponse, now_iso
from app.services.keyword_opportunity_service import (
    build_keyword_opportunity_matrix_for_keyword,
)

from app.services.amazon_keyword_reports import keyword_report_evidence
from app.services.market_import_service import market_import_store, normalize_keyword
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
def search_keyword(req: KeywordRequest):
    """Read immutable official-report observations for the exact US keyword."""
    keyword = normalize_keyword(req.keyword)
    if len(keyword) < 2 or req.marketplace.upper() != "US":
        raise HTTPException(422, detail="请填写美国站的完整搜索词")
    evidence = keyword_report_evidence(market_import_store.list("US", keyword))
    return APIResponse(data={"keyword": keyword, "marketplace": "US", **evidence}, source="manual")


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
