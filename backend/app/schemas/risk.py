"""风险 Schema"""
from pydantic import BaseModel, Field
from typing import Optional


class RiskScanRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    description: Optional[str] = ""
    category: str = Field(..., description="产品类别")
    target_market: str = Field(default="US", pattern="^(US|EU|JP|UK|CA|GLOBAL)$")
    asin: Optional[str] = None
    features: list[str] = []
    price: Optional[float] = None
    supplier_count: int = Field(default=1, ge=0)
    supplier_rating: Optional[float] = Field(default=0.0, ge=0, le=5)
    image_url: Optional[str] = ""
    image_base64: Optional[str] = ""
    enable_design_patent_scan: bool = False


class DesignPatentScanRequest(BaseModel):
    title: Optional[str] = Field(default="", max_length=500)
    category: str = Field(default="general", description="产品类别")
    target_market: str = Field(default="US", pattern="^(US|EU|JP|UK|CA|GLOBAL)$")
    image_url: Optional[str] = ""
    image_base64: Optional[str] = ""
    image_filename: Optional[str] = ""
    max_results: int = Field(default=12, ge=1, le=30)


class RiskDimension(BaseModel):
    score: float
    label: str
    detail: str


class RiskReportResponse(BaseModel):
    risk_score: float
    risk_level: str  # LOW / MEDIUM / HIGH / BLOCKED
    is_blocked: bool
    dimensions: dict = {}
    warning_flags: list[str] = []
    summary: str
    patent_matches: list = []
    missing_certs: list = []
    tariff_info: dict = {}
