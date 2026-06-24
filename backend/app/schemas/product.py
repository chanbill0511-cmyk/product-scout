"""产品 Schema"""
from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime


class ProductSearchRequest(BaseModel):
    keyword: str = Field(..., min_length=1, max_length=500)
    category: Optional[str] = None
    market: str = Field(default="US", pattern="^(US|EU|JP)$")
    min_price: Optional[float] = None
    max_price: Optional[float] = None
    min_rating: Optional[float] = Field(default=None, ge=1, le=5)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class ProductResponse(BaseModel):
    id: str
    asin: Optional[str] = None
    title: str
    brand: Optional[str] = None
    category: Optional[str] = None
    price: Optional[float] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None
    bsr_rank: Optional[int] = None
    image_url: Optional[str] = None
    listing_url: Optional[str] = None


class ScoreResponse(BaseModel):
    composite_score: float
    market_score: float
    competition_score: float
    profit_score: float
    trend_score: float
    barrier_score: float
    grade: str
    summary: str = ""


class ProductDetailResponse(BaseModel):
    product: ProductResponse
    score: Optional[ScoreResponse] = None
    risk_summary: Optional[dict] = None