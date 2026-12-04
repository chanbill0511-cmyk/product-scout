"""Explicit actual observations and immutable cohort review requests."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

NonnegativeAmount = Annotated[float, Field(strict=True, ge=0, le=1_000_000_000_000)]
SignedAmount = Annotated[float, Field(strict=True, ge=-1_000_000_000_000, le=1_000_000_000_000)]
Ratio = Annotated[float, Field(strict=True, ge=0, le=1)]
RequestId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,200}$")]


class ReviewModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class ObservationSalesUnit(ReviewModel):
    label: str = Field(min_length=1, max_length=200)
    units_per_sale: int = Field(strict=True, ge=1, le=1_000_000)


class ActualObservation(ReviewModel):
    period_start: datetime
    period_end: datetime
    currency: Literal["USD"]
    sales_unit: ObservationSalesUnit
    data_mode: Literal["observed", "estimated", "unknown"] = "unknown"
    source_reference: Optional[str] = Field(default=None, max_length=2000)
    sold_units: Optional[int] = Field(default=None, strict=True, ge=0, le=1_000_000_000_000)
    selling_price: Optional[NonnegativeAmount] = Field(default=None, description="期内每售出销售单位实际收入均值，USD")
    purchase_cost: Optional[NonnegativeAmount] = Field(default=None, description="每销售单位已核对采购成本，USD")
    shipping_cost: Optional[NonnegativeAmount] = Field(default=None, description="每销售单位已核对头程费用，USD")
    platform_fees_per_unit: Optional[NonnegativeAmount] = Field(default=None, description="每销售单位实际平台费，USD，不从净利润重复扣除")
    net_profit_per_unit: Optional[SignedAmount] = Field(default=None, description="用户按结算核对的同口径每售出销售单位净利润，USD")
    ad_ratio: Optional[Ratio] = None
    return_rate: Optional[Ratio] = None

    @field_validator("period_start", "period_end", mode="before")
    @classmethod
    def aware_period(cls, value):
        try:
            if isinstance(value, datetime):
                parsed = value
            elif isinstance(value, str):
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            else:
                raise TypeError()
            if parsed.utcoffset() is None:
                raise ValueError()
            return parsed
        except (TypeError, ValueError, OverflowError):
            raise PydanticCustomError("review_period_timezone", "观察期须为含时区的ISO时间，不能仅填写日期")

    @model_validator(mode="after")
    def valid_period_and_source(self):
        if self.period_end.astimezone(timezone.utc) <= self.period_start.astimezone(timezone.utc):
            raise PydanticCustomError("review_period_order", "观察期结束须晚于开始")
        if self.period_end > datetime.now(timezone.utc):
            raise PydanticCustomError("review_period_future", "观察期结束不能晚于现在")
        if self.data_mode != "unknown" and not self.source_reference:
            raise PydanticCustomError("review_source_required", "实测或估算记录需要填写来源及核对依据")
        return self


class ReviewCreate(ReviewModel):
    launch_id: str = Field(min_length=1, max_length=200)
    horizon_days: Literal[30, 60, 90]
    request_id: RequestId
    actual: ActualObservation
    supersedes_review_id: Optional[str] = Field(default=None, min_length=1, max_length=200)
    lessons: str = Field(default="", max_length=4000)
    failure_reasons: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(default_factory=list, max_length=12)
    rule_feedback: str = Field(default="", max_length=4000)
