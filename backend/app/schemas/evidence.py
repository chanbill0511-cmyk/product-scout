"""可信数据契约。

所有进入决策层的关键字段都使用同一套来源、置信度和评分资格规则。
旧的 real/ai/mock 标记在服务边界归一化，避免继续向业务模块扩散。
"""
from datetime import datetime, timezone
import math
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, model_validator


class SourceType(str, Enum):
    OBSERVED = "OBSERVED"
    DERIVED = "DERIVED"
    INFERRED = "INFERRED"
    SIMULATED = "SIMULATED"
    UNKNOWN = "UNKNOWN"


LEGACY_SOURCE_TYPE_MAP = {
    "real": SourceType.OBSERVED,
    "real_api": SourceType.OBSERVED,
    "real_csv": SourceType.OBSERVED,
    "real_scraper": SourceType.OBSERVED,
    "manual": SourceType.OBSERVED,
    "observed": SourceType.OBSERVED,
    "derived": SourceType.DERIVED,
    "calculated": SourceType.DERIVED,
    "ai": SourceType.INFERRED,
    "inferred": SourceType.INFERRED,
    "estimate": SourceType.INFERRED,
    "estimated": SourceType.INFERRED,
    "mock": SourceType.SIMULATED,
    "fallback": SourceType.SIMULATED,
    "simulated": SourceType.SIMULATED,
    "unknown": SourceType.UNKNOWN,
    "missing": SourceType.UNKNOWN,
}


def normalize_source_type(value: Any) -> SourceType:
    if isinstance(value, SourceType):
        return value
    token = str(value or "unknown").strip()
    try:
        return SourceType(token.upper())
    except ValueError:
        return LEGACY_SOURCE_TYPE_MAP.get(token.lower(), SourceType.UNKNOWN)


def scoring_eligibility(source_type: Any, confidence: Any) -> tuple[bool, float]:
    normalized = normalize_source_type(source_type)
    try:
        value = float(confidence)
        bounded = max(0.0, min(1.0, value)) if math.isfinite(value) else 0.0
    except (TypeError, ValueError):
        bounded = 0.0
    if normalized == SourceType.INFERRED:
        bounded = min(0.55, bounded)
    eligible = normalized in {
        SourceType.OBSERVED,
        SourceType.DERIVED,
        SourceType.INFERRED,
    } and bounded > 0
    return eligible, round(bounded, 3)


def field_evidence(
    value: Any,
    source_type: SourceType,
    *,
    confidence: float = 1.0,
    eligible: bool = True,
    missing_reason: Optional[str] = None,
    evidence_id: Optional[str] = None,
) -> dict:
    if value is None:
        source_type = SourceType.UNKNOWN
    can_score, confidence = scoring_eligibility(source_type, confidence if value is not None else 0.0)
    return {
        "value": value,
        "source_type": source_type.value,
        "confidence": confidence,
        "is_scoring_eligible": eligible and can_score,
        "missing_reason": missing_reason,
        "evidence_id": evidence_id,
    }


class DataPoint(BaseModel):
    value: Any = None
    unit: Optional[str] = None
    source_type: SourceType = SourceType.UNKNOWN
    source_name: str = "unknown"
    source_url: Optional[str] = None
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    confidence: float = Field(default=0.0, ge=0, le=1)
    freshness_days: Optional[int] = Field(default=None, ge=0)
    is_scoring_eligible: bool = False
    derivation: Optional[str] = None
    notes: str = ""

    @model_validator(mode="after")
    def apply_source_policy(self):
        eligible, confidence = scoring_eligibility(self.source_type, self.confidence)
        self.confidence = confidence
        self.is_scoring_eligible = eligible
        if self.source_type in {SourceType.SIMULATED, SourceType.UNKNOWN}:
            self.is_scoring_eligible = False
        return self
