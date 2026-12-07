"""Official keyword observations and the existing opportunity matrix API."""
from typing import Union
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.schemas.common import APIResponse
from app.services.keyword_outlook import evidence_matrix, google_history

from app.services.amazon_keyword_reports import keyword_report_evidence
from app.services.market_import_service import market_import_store, normalize_keyword
router = APIRouter()


class KeywordRequest(BaseModel):
    keyword: str = Field(..., min_length=2, max_length=200)
    marketplace: str = Field(default="US")


class KeywordOpportunityMatrixRequest(BaseModel):
    keyword: str = Field(..., min_length=2, max_length=200)
    search_volume: int | None = Field(default=None, ge=0)
    competition_index: Union[float, str, None] = None
    cpc: float | None = Field(default=None, ge=0)
    trend_points: list[dict] = Field(default_factory=list)
    related_keywords: list[dict] = Field(default_factory=list, max_length=30)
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
    keyword = normalize_keyword(req.keyword)
    if len(keyword)<2:
        raise HTTPException(422, detail="请输入完整关键词")
    matrix = await evidence_matrix(keyword,[row.get("keyword") for row in req.related_keywords],req.limit)
    matrix["ignored_unverified_inputs"] = any(v is not None for v in (req.search_volume,req.competition_index,req.cpc)) or bool(
        req.trend_points or any(set(r)-{"keyword"} for r in req.related_keywords))
    return APIResponse(data=matrix, source=matrix["data_source"])


@router.post("/weekly-outlook")
def weekly_outlook(req: KeywordRequest, refresh: bool=False):
    keyword = normalize_keyword(req.keyword)
    if len(keyword)<2 or req.marketplace.upper()!="US":
        raise HTTPException(422, detail="仅支持完整美国站关键词")
    result = google_history(keyword,refresh=refresh)
    return APIResponse(data=result,source="real" if result["snapshot"] else "missing",
                       data_timestamp=(result["snapshot"] or {}).get("captured_at"))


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
