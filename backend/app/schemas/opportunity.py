"""Input contracts for US opportunities, immutable concepts and sourcing evidence."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Literal, Optional, Union, Annotated
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class OpportunityModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class RequestIdentity(OpportunityModel):
    request_id: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9:_-]+$")


ASIN = Annotated[str, Field(pattern=r"^[A-Za-z0-9]{10}$")]
DiscoveryId = Annotated[str, Field(pattern=r"^[a-f0-9-]{36}$")]


class CatalogSelection(OpportunityModel):
    kind: Literal["catalog"]
    result_id: DiscoveryId
    discovery_job_id: Optional[DiscoveryId] = None
    pricing_job_id: Optional[DiscoveryId] = None
    pricing_jobs: list[DiscoveryId] = Field(default_factory=list, max_length=6)
    asins: list[ASIN] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def pricing_requires_discovery_job(self):
        if (self.pricing_job_id or self.pricing_jobs) and not self.discovery_job_id:
            raise ValueError("保留报价需要绑定目录任务")
        return self


class CatalogSelectionBinding(RequestIdentity):
    discovery_job_id: DiscoveryId
    pricing_job_id: Optional[DiscoveryId] = None
    pricing_jobs: list[DiscoveryId] = Field(default_factory=list, max_length=6)
    asins: list[ASIN] = Field(min_length=1, max_length=20)


class ReportSelection(OpportunityModel):
    kind: Literal["report"]
    import_id: str = Field(min_length=1, max_length=200)
    metric_id: str = Field(min_length=1, max_length=200)


class DiscoverCatalog(OpportunityModel):
    keyword: str = Field(default="", max_length=200)
    asins: list[ASIN] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def has_lookup_input(self):
        if not self.keyword and not self.asins:
            raise ValueError("请输入关键词或 ASIN")
        return self


class CoverTarget(OpportunityModel):
    opportunity_id: str = Field(min_length=1, max_length=100)
    revision: int = Field(ge=1, strict=True)


class CoverBatch(OpportunityModel):
    opportunities: list[CoverTarget] = Field(min_length=1, max_length=20)


class AmazonPurchaseBadge(OpportunityModel):
    asin: ASIN
    label: Optional[str] = Field(default=None, pattern=r"^[1-9][0-9]{0,8}(?:\.[0-9]{1,2})?[KkMm]?\+$", max_length=14)
    regular_price_usd: Optional[float] = Field(default=None, gt=0, le=1e7)
    member_price_usd: Optional[float] = Field(default=None, gt=0, le=1e7)
    promo_price_usd: Optional[float] = Field(default=None, gt=0, le=1e7)

    @model_validator(mode="after")
    def has_observation(self):
        if not any((self.label, self.regular_price_usd, self.member_price_usd, self.promo_price_usd)):
            raise ValueError("至少填写一项页面价格或购买徽标")
        return self


class AmazonPageObservation(OpportunityModel):
    amazon_badge: AmazonPurchaseBadge
    captured_at: AwareDatetime


class OpportunityCreate(RequestIdentity):
    selection: Optional[Union[CatalogSelection, ReportSelection]] = Field(default=None, discriminator='kind')
    name_zh: Optional[str] = Field(default=None, max_length=200)
    marketplace: Literal["US"] = "US"
    keyword: str = Field(min_length=1, max_length=200)
    category: str = Field(default="general", min_length=1, max_length=100)
    user_scenario: str = Field(default="", max_length=2000)
    recommendation_reason: Optional[str] = Field(default=None, max_length=3000)
    budget_usd: Optional[float] = Field(default=None, ge=0, le=1e9)
    target_price_min: Optional[float] = Field(default=None, ge=0, le=1e7)
    target_price_max: Optional[float] = Field(default=None, ge=0, le=1e7)
    fulfillment: Literal["FBA", "FBM", "UNKNOWN"] = "UNKNOWN"
    page_observation: Optional[AmazonPageObservation] = None

    @model_validator(mode="after")
    def price_range(self):
        if self.target_price_min is not None and self.target_price_max is not None and self.target_price_min > self.target_price_max:
            raise ValueError("目标售价下限不能大于上限")
        if self.page_observation:
            if not isinstance(self.selection, CatalogSelection) or self.page_observation.amazon_badge.asin.upper() not in {
                asin.upper() for asin in self.selection.asins
            }:
                raise ValueError("页面观测须对应本次保存的参考商品")
            if self.page_observation.captured_at > datetime.now(timezone.utc):
                raise ValueError("资料时间不能晚于现在")
        return self


class OpportunityUpdate(OpportunityModel):
    name_zh: Optional[str] = Field(default=None, max_length=200)
    keyword: Optional[str] = Field(default=None, min_length=1, max_length=200)
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    user_scenario: Optional[str] = Field(default=None, max_length=2000)
    recommendation_reason: Optional[str] = Field(default=None, max_length=3000)
    budget_usd: Optional[float] = Field(default=None, ge=0, le=1e9)
    target_price_min: Optional[float] = Field(default=None, ge=0, le=1e7)
    target_price_max: Optional[float] = Field(default=None, ge=0, le=1e7)
    fulfillment: Optional[Literal["FBA", "FBM", "UNKNOWN"]] = None
    status: Optional[Literal["active", "watch", "archived"]] = None


class ReferenceCreate(RequestIdentity):
    asin: str = Field(pattern=r"^[A-Za-z0-9]{10}$")
    role: Literal["direct", "substitute", "benchmark", "excluded"] = "direct"
    note: str = Field(default="", max_length=2000)
    research_result_id: Optional[str] = Field(default=None, max_length=200)
    title: Optional[str] = Field(default=None, max_length=500)


class ReferenceUpdate(OpportunityModel):
    role: Optional[Literal["direct", "substitute", "benchmark", "excluded"]] = None
    note: Optional[str] = Field(default=None, max_length=2000)


class HistoricalReferenceReuse(RequestIdentity):
    reference_id: str = Field(min_length=1, max_length=200)


class OpportunityVariant(OpportunityModel):
    name: str = Field(min_length=1, max_length=200)
    attributes: dict[str, str] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def attributes_are_explicit(self):
        normalized = set()
        for key, value in self.attributes.items():
            label = " ".join(key.casefold().split())
            if not label or not value.strip() or len(key) > 80 or len(value) > 200 or label in normalized:
                raise ValueError("规格属性须有唯一名称和明确的值")
            normalized.add(label)
        return self


class OpportunitySalesUnit(OpportunityModel):
    label: str = Field(min_length=1, max_length=100)
    units_per_sale: int = Field(ge=1, le=100000, strict=True)


class OpportunityTopicSelection(OpportunityModel):
    snapshot_id: str = Field(min_length=1, max_length=200)
    component_key: str = Field(min_length=1, max_length=100)
    collection: Literal["review_topics", "return_topics"]
    index: int = Field(ge=0, le=10000, strict=True)
    topic_id: Optional[str] = Field(default=None, min_length=1, max_length=200)


class CloudReviewSelection(OpportunityModel):
    report_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    finding_id: str = Field(pattern=r"^F[1-9][0-9]?$")


class ConceptCreate(RequestIdentity):
    name: str = Field(min_length=1, max_length=200)
    differentiation: str = Field(default="", max_length=3000)
    reference_ids: list[str] = Field(default_factory=list, max_length=50)
    comparable_reference_ids: list[str] = Field(default_factory=list, max_length=50)
    variant: OpportunityVariant
    sales_unit: OpportunitySalesUnit
    target_price_usd: Optional[float] = Field(default=None, ge=0, le=1e7)
    cloud_review_selections: Optional[list[CloudReviewSelection]] = Field(default=None, max_length=30)
    topic_selections: Optional[list[OpportunityTopicSelection]] = Field(default=None, max_length=100)


class OpportunityOfferURL(OpportunityModel):
    kind: Literal["OFFER_URL"]
    url: str = Field(min_length=1, max_length=2000)


class OpportunityCapture(OpportunityModel):
    kind: Literal["CAPTURE"]
    capture_task_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,200}$")
    detail_task_id: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,200}$")
    offer_id: str = Field(pattern=r"^[1-9][0-9]{0,24}$")


class SourcingMatchCreate(RequestIdentity):
    verified_attributes: list[Literal["purpose","form","material","size","bundle"]] = Field(default_factory=list, max_length=5)
    concept_version_id: str = Field(min_length=1, max_length=200)
    source: Annotated[Union[OpportunityOfferURL, OpportunityCapture], Field(discriminator="kind")]
    supplier_name: Optional[str] = Field(default=None, max_length=200)
    match_status: Literal["proposed", "confirmed", "rejected"] = "proposed"
    match_reason: str = Field(default="", max_length=2000)
    source_reference: str = Field(default="", max_length=2000)


class SourcingMatchUpdate(OpportunityModel):
    verified_attributes: list[Literal["purpose","form","material","size","bundle"]] = Field(default_factory=list, max_length=5)
    supplier_name: Optional[str] = Field(default=None, max_length=200)
    match_status: Optional[Literal["proposed", "confirmed", "rejected"]] = None
    match_reason: Optional[str] = Field(default=None, max_length=2000)


class OpportunityQuoteCreate(RequestIdentity):
    sku_id: str = Field(default="", max_length=200)
    freight_terms: Optional[Literal["included","excluded"]] = None
    quote_source: Optional[Literal["supplier_written","supplier_contract"]] = None
    supplier_name: str = Field(min_length=1, max_length=200)
    quoted_price: Optional[float] = Field(default=None, ge=0, le=1e9)
    quote_currency: Optional[Literal["CNY", "USD"]] = None
    moq: Optional[int] = Field(default=None, ge=1, le=100000000, strict=True)
    lead_time_days: Optional[float] = Field(default=None, ge=0, le=10000)
    quoted_at: Optional[AwareDatetime] = None
    quote_reference: str = Field(default="", max_length=2000)
    match_confirmed: bool = False
    reason: str = Field(min_length=2, max_length=2000)
    quote_sales_unit: Optional[OpportunitySalesUnit] = None
    quantity_min: Optional[int] = Field(default=None, ge=1, le=100000000, strict=True)
    quantity_max: Optional[int] = Field(default=None, ge=1, le=100000000, strict=True)
    notes: str = Field(default="", max_length=3000)

    @model_validator(mode="after")
    def valid_quote(self):
        if self.quoted_at and self.quoted_at > datetime.now(timezone.utc):
            raise ValueError("报价时间不能晚于现在")
        if self.quantity_min is not None and self.quantity_max is not None and self.quantity_min > self.quantity_max:
            raise ValueError("报价数量档下限不能大于上限")
        if self.match_confirmed and not (
            self.quoted_price is not None and self.quoted_price > 0 and self.quote_currency
            and self.moq and self.quoted_at and len(self.quote_reference) >= 4 and self.quote_sales_unit
        ):
            raise ValueError("确认报价须提供正数价格、币种、MOQ、日期、依据和销售单位")
        if self.match_confirmed:
            from app.services.supplier_quote import quote_admission_issues
            if quote_admission_issues(self.model_dump(mode="json")):
                raise ValueError("确认报价需供应商书面依据、SKU、数量档下限及运费口径，不能使用展示价")
        return self


class OpportunityDemandCreate(RequestIdentity):
    source: Literal["manual", "market_import", "amazon_badge"] = "manual"
    amazon_badge: Optional[AmazonPurchaseBadge] = None
    summary: str = Field(default="", max_length=3000)
    metric: Optional[Literal["SEARCH_VOLUME", "UNITS_SOLD", "CONVERSION_RATE", "SEARCH_FREQUENCY_RANK"]] = None
    value: Optional[float] = Field(default=None, ge=0, le=1e12)
    period: str = Field(default="", max_length=100)
    data_mode: Literal["unknown", "observed", "estimated"] = "unknown"
    source_reference: str = Field(default="", max_length=2000)
    captured_at: Optional[AwareDatetime] = None
    import_id: Optional[str] = Field(default=None, max_length=200)
    metric_id: Optional[str] = Field(default=None, max_length=200)
    competition_sample_size: Optional[int] = Field(default=None, ge=1, le=1000000, strict=True)
    competition_observation: str = Field(default="", max_length=3000)

    @model_validator(mode="after")
    def evidence_shape(self):
        from app.services.evidence_quality import demand_problem
        if self.source == "manual" and self.data_mode == "observed":
            issue = demand_problem(self.model_dump())
            if issue:
                raise ValueError(issue)
        if self.metric in {"SEARCH_VOLUME", "UNITS_SOLD", "SEARCH_FREQUENCY_RANK"} and self.value is not None and not self.value.is_integer():
            raise ValueError("数量或排名须为整数")
        if self.captured_at and self.captured_at > datetime.now(timezone.utc):
            raise ValueError("资料时间不能晚于现在")
        if self.metric == "CONVERSION_RATE" and self.value is not None and self.value > 1:
            raise ValueError("转化率使用0到1的比例")
        if self.source == "market_import" and not (self.import_id and self.metric_id):
            raise ValueError("选择具名报告及其指标")
        if self.source == "amazon_badge":
            if not self.amazon_badge or not self.captured_at or self.metric is not None or self.value is not None:
                raise ValueError("填写参考商品、页面价格或购买徽标，以及观测日期")
        elif self.amazon_badge is not None:
            raise ValueError("购买徽标须使用 Amazon 页面观测类型")
        if self.source == "manual" and self.data_mode == "observed" and not (
            (self.metric is None and self.value is None or self.metric and self.value is not None) and self.period and self.captured_at
            and len(self.source_reference) >= 4 and len(self.summary) >= 4
        ):
            raise ValueError("实际观察须有指标、数值、周期、时间及来源说明")
        return self
