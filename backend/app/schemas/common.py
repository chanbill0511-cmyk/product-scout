"""通用 Schema"""
from datetime import datetime, timezone
from pydantic import BaseModel
from typing import Optional, Any


class APIResponse(BaseModel):
    success: bool = True
    data: Optional[Any] = None
    message: str = "ok"
    error: Optional[str] = None
    cache_hit: bool = False
    source: str = "mock"  # "mock" | "real"
    data_timestamp: Optional[str] = None  # ISO 格式时间戳


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PaginatedResponse(BaseModel):
    success: bool = True
    data: list = []
    total: int = 0
    page: int = 1
    page_size: int = 20