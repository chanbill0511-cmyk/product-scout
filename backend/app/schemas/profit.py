"""Explicit US economic inputs: observed references and reviewed assumptions."""
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

CALCULATION_VERSION = "profit-v2"
FEE_MAX_AGE_DAYS = 30
REVIEW_FIELDS = (
    "product_cost", "selling_price", "monthly_units", "shipping_cost", "packaging_cost",
    "labeling_qc_cost", "domestic_shipping_cost", "inbound_cost", "ad_spend_ratio",
    "return_rate", "return_loss_ratio", "duty_tax_ratio", "loss_ratio", "promotion_ratio",
    "capital_cost_ratio", "clearance_loss_ratio", "inspection_cost_total",
    "customs_clearance_cost_total", "sample_cost_total", "startup_cost_total", "cash_reserve_total",
)
FIELD_LABELS = dict(zip(REVIEW_FIELDS, (
    "每销售单位采购价", "每销售单位预计售价", "预计月销量（销售单位）", "每销售单位头程", "每销售单位包装", "每销售单位贴标",
    "每销售单位国内运输", "每销售单位入库", "广告比例", "退货率", "每次退货损失比例", "税费比例",
    "损耗比例", "促销比例", "资金成本比例", "清仓损失比例", "整单验货费", "整单清关费",
    "样品全部费用", "其他启动费用", "现金预留",
)))


def parse_timestamp(value: str) -> datetime:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise ValueError("日期须为有效ISO日期或时间")
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


def is_current_reference(value: str) -> bool:
    age = datetime.now(timezone.utc) - parse_timestamp(value)
    return 0 <= age.total_seconds() <= FEE_MAX_AGE_DAYS * 86400


class FiniteModel(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    @model_validator(mode="after")
    def bounded_numeric_inputs(self):
        for value in self.__dict__.values():
            if isinstance(value, (int, float)) and abs(value) > 1_000_000_000_000:
                raise ValueError("金额或数量超出支持范围")
        return self


class ConfirmedFeeInputs(FiniteModel):
    fba_per_unit: float = Field(ge=0, description="每销售单位FBA配送费，USD")
    storage_per_unit: float = Field(ge=0, description="本次销售周期仓储总额/销售单位，USD")
    referral_rate: float = Field(ge=0, le=1)
    referral_minimum_per_unit: Optional[float] = Field(default=None, ge=0, description="每销售单位最低佣金，USD")
    other_per_unit: float = Field(ge=0, description="每销售单位其他平台费用，USD")
    source: str = Field(min_length=1)
    source_reference: str = Field(min_length=1)
    verified_at: str = Field(min_length=1)
    marketplace: Literal["US"]
    currency: Literal["USD"]
    category: str = Field(min_length=1)
    size_tier: Literal["standard_small", "standard_large", "oversize"]

    @model_validator(mode="after")
    def validate_reference(self):
        if not self.source.strip() or not self.source_reference.strip():
            raise ValueError("费用依据和引用不能为空")
        parse_timestamp(self.verified_at)
        return self


class FxContext(FiniteModel):
    from_currency: Literal["CNY", "USD"]
    to_currency: Literal["USD"]
    rate: float = Field(gt=0, description="1 from_currency = rate USD")
    source_reference: str = Field(min_length=1)
    captured_at: str

    @model_validator(mode="after")
    def validate_rate(self):
        if not self.source_reference.strip():
            raise ValueError("汇率依据不能为空")
        if self.from_currency == self.to_currency and self.rate != 1:
            raise ValueError("同币种汇率必须为1")
        parse_timestamp(self.captured_at)
        return self


class ProfitCalcRequest(FiniteModel):
    marketplace: Literal["US"] = "US"
    currency: Literal["USD"] = "USD"
    product_cost: float = Field(ge=0, description="采购成本/销售单位，USD；一套或一盒按完整包装报价")
    selling_price: float = Field(ge=0, description="预计售价/销售单位，USD")
    weight_lb: float = Field(default=1, ge=0, description="每销售单位含实际包装的重量，lb")
    size_tier: Literal["standard_small", "standard_large", "oversize"] = "standard_large"
    category: str = "general"
    monthly_units: int = Field(default=100, ge=0, description="预计每月售出的销售单位数量，不是组成件数")
    shipping_cost: float = Field(default=3, ge=0, description="每销售单位头程费用，USD")
    ad_spend_ratio: float = Field(default=0.10, ge=0, le=1)
    return_rate: float = Field(default=0.03, ge=0, le=1)
    return_loss_ratio: float = Field(default=0.5, ge=0, le=1)
    packaging_cost: float = Field(default=0, ge=0, description="每销售单位完整包装费用，USD")
    labeling_qc_cost: float = Field(default=0, ge=0, description="每销售单位贴标质检费用，USD")
    domestic_shipping_cost: float = Field(default=0, ge=0, description="每销售单位国内运输费用，USD")
    inbound_cost: float = Field(default=0, ge=0, description="每销售单位入库费用，USD")
    duty_tax_ratio: float = Field(default=0, ge=0, le=1)
    loss_ratio: float = Field(default=0, ge=0, le=1)
    promotion_ratio: float = Field(default=0, ge=0, le=1)
    capital_cost_ratio: float = Field(default=0, ge=0, le=1)
    clearance_loss_ratio: float = Field(default=0, ge=0, le=1)
    budget: Optional[float] = Field(default=None, ge=0)
    moq: int = Field(default=1, ge=1, description="最少起订销售单位数量")
    order_units: Optional[int] = Field(default=None, ge=1, description="请求采购的销售单位数量")
    sample_units: int = Field(default=1, ge=0, description="样品销售单位数量")
    sample_cost_total: Optional[float] = Field(default=None, ge=0)
    inspection_cost_total: float = Field(default=0, ge=0)
    customs_clearance_cost_total: float = Field(default=0, ge=0)
    startup_cost_total: float = Field(default=0, ge=0)
    cash_reserve_total: float = Field(default=0, ge=0)
    fee_version: Optional[str] = None
    confirmed_fees: Optional[ConfirmedFeeInputs] = None
    reviewed_assumptions: list[str] = Field(default_factory=list)
    quote_id: Optional[str] = None
    evidence_ids: list[str] = Field(default_factory=list)
    fx_context: Optional[FxContext] = None
    inventory_turn_days: int = Field(default=60, ge=1, le=365)
    safety_stock_days: int = Field(default=15, ge=0, le=180)
    logistics_mode: str = "air"

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_fields(cls, values):
        if not isinstance(values, dict):
            return values
        values = dict(values)
        for old, new in (("sample_cost", "sample_cost_total"), ("inspection_cost", "inspection_cost_total"),
                         ("customs_clearance_cost", "customs_clearance_cost_total")):
            if old in values:
                if new in values:
                    raise ValueError(f"请只提供 {new}，不要同时提供 {old}")
                values[new] = values.pop(old)
        return values

    @model_validator(mode="after")
    def validate_context(self):
        if self.confirmed_fees and self.fee_version:
            raise ValueError("confirmed_fees与fee_version只能选择一个费用依据")
        unknown = set(self.reviewed_assumptions) - set(REVIEW_FIELDS)
        if unknown:
            raise ValueError("未知的假设确认字段: " + ", ".join(sorted(unknown)))
        return self


class FeeVersionCreate(FiniteModel):
    fee_version: str
    effective_date: str
    marketplace: Literal["US"] = "US"
    currency: Literal["USD"] = "USD"
    category: str = "*"
    size_tier: str = "*"
    source: str
    last_verified_at: Optional[str] = None
    base_version: Optional[str] = None
    active: bool = False
    fba_fees: Optional[dict] = None
    referral_rates: Optional[dict] = None
    confirmed_fees: Optional[ConfirmedFeeInputs] = None

    @model_validator(mode="after")
    def validate_effective_date(self):
        parse_timestamp(self.effective_date)
        return self
