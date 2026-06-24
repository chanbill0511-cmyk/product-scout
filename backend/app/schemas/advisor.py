"""AI 顾问 Schema"""
from pydantic import BaseModel, Field
from typing import Optional


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    conversation_id: Optional[str] = None
    context: Optional[dict] = None


class AnalyzeRequest(BaseModel):
    asin: Optional[str] = None
    title: Optional[str] = None
    category: Optional[str] = None
    price: Optional[float] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None
    bsr_rank: Optional[int] = None
    include_risk: bool = True