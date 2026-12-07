"""Persist a research estimate with its opportunity and package assumptions."""

from datetime import datetime, timedelta, timezone

from pydantic import Field, model_validator
from typing import Literal, Optional

from app.schemas.opportunity import OpportunityModel, RequestIdentity
from app.schemas.profit import ProfitCalcRequest
from app.services.fee_version_service import fee_version_store
from app.services.opportunity_concept_analysis import build_concept_benchmark, comparable_concept_asins
from app.services.profit_scenarios import calculate_scenarios


class ProfitScreenInputs(OpportunityModel):
    concept_version_id: Optional[str] = None
    selling_price: float = Field(gt=0, le=100000)
    weight_lb: float = Field(gt=0, le=1000)
    size_tier: Literal["standard_small", "standard_large", "oversize"]
    package: str = Field(min_length=1, max_length=200)
    units: int = Field(ge=1, le=100000)
    advertising_rate: float = Field(ge=0, le=1)
    fba_estimate: Optional[float] = Field(default=None, ge=0, le=100000)
    fba_reference: Optional[str] = Field(default=None, max_length=300)
    supplier_moq: Optional[int] = Field(default=None, ge=1, le=100000)
    quote_basis: Optional[str] = Field(default=None, max_length=500)
    duty_rate: Optional[float] = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def require_basis(self):
        if self.fba_estimate is not None and not self.fba_reference:
            raise ValueError("填写包装配送费估算时须提供依据")
        return self


class ProfitScreenWrite(ProfitScreenInputs, RequestIdentity):
    purchase: float = Field(ge=0, le=100000)
    shipping: float = Field(ge=0, le=100000)

    @model_validator(mode="after")
    def require_order_quantity(self):
        if self.supplier_moq is not None and self.units < self.supplier_moq:
            raise ValueError("首单套数不能低于供应商 MOQ")
        return self


def screen_context(value, version_id):
    from app.services.market_opportunity_service import opportunity_research_scope
    scope = opportunity_research_scope(value)
    version = next((row for concept in value["concepts"] if concept["current_version_id"] == version_id
                    for row in concept["versions"] if row["version_id"] == version_id and row["scope"] == scope), None)
    if version_id and version is None:
        return None, None
    quotes = sorted(quote["quote_id"] for match in value["sourcing_matches"]
                    if match.get("scope") == scope and match.get("concept_version_id") == version_id
                    and match.get("match_status") == "confirmed" for quote in match["quotes"] if quote.get("match_confirmed"))
    return {"scope": scope, "fulfillment": value["fulfillment"], "version_id": version_id,
            "target": version.get("target_price_usd") if version else [value.get("target_price_min"), value.get("target_price_max")],
            "quotes": quotes}, version


def active_profit_screen(value, version_id=None, *, latest=False):
    screens = value.get("profit_screens") or {}
    record = max(screens.values(), key=lambda row: row["at"], default=None) if latest else screens.get(version_id or "draft")
    if not record:
        return None
    from app.services.amazon_comparable import frozen_conflicts
    context, version = screen_context(value, record["context"]["version_id"])
    if version and frozen_conflicts(version, value):
        return {**record, "stale": True, "benchmark": None}
    fresh = datetime.now(timezone.utc) - datetime.fromisoformat(record["at"]) <= timedelta(days=30)
    return {**record, "stale": not fresh or context != record["context"]}


def calculate_profit_screen(value, data, context, version):
    from app.services.market_opportunity_service import OpportunityError
    if context["fulfillment"] == "FBM":
        raise OpportunityError("FBA_SCREEN_ONLY", "此试算按 FBA 计算，请先确认履约方式。")
    request = ProfitCalcRequest(category=value["category"], selling_price=data["selling_price"],
        product_cost=data["purchase"], shipping_cost=data["shipping"], weight_lb=data["weight_lb"],
        size_tier=data["size_tier"], moq=data.get("supplier_moq") or data["units"], order_units=data["units"],
        monthly_units=data["units"], ad_spend_ratio=data["advertising_rate"],
        **({"duty_tax_ratio": data["duty_rate"]} if data.get("duty_rate") is not None else {}))
    comparable = None
    if version:
        from app.services.amazon_comparable import guard_benchmark
        guard_benchmark(version, value)
        scoped = {**value, "research_scope": context["scope"]}
        asins = sorted(comparable_concept_asins(scoped, version, context["scope"]))
        comparable = build_concept_benchmark(scoped, version, reference={"asin": asins[0]} if asins else None)
        comparable["prices"] = [row for row in comparable["prices"] if row["state"] == "observed"]
    try:
        research_fee = {"amount": data["fba_estimate"], "reference": data["fba_reference"]} if data.get("fba_estimate") is not None else None
        result = calculate_scenarios(request, fee_version_store, research_fba=research_fee)
    except ValueError as exc:
        raise OpportunityError("PROFIT_SCREEN_UNAVAILABLE", str(exc)) from exc
    return {"at": result["calculated_at"], "context": context, "package": data["package"],
            "result": result, "benchmark": comparable, "fba_estimate": research_fee,
            **{key: data[key] for key in ("supplier_moq", "quote_basis", "duty_rate") if data.get(key) is not None}}


class ProfitThresholdWrite(ProfitScreenInputs, RequestIdentity):
    pass


def preview_cost_threshold(value, data):
    from app.services.market_opportunity_service import OpportunityError
    context, version = screen_context(value, data.get("concept_version_id"))
    if context is None:
        raise OpportunityError("CONCEPT_SCOPE_STALE", "请选择当前范围的最新方案")
    screen = calculate_profit_screen(value, {**data, "purchase": 0, "shipping": 0}, context, version)
    result = screen["result"]
    fee = result["fee_version"]
    missing = ["对应数量档的采购报价", "头程及入库杂费"]
    if data.get("duty_rate") is None:
        missing.append("关税")
    if fee["verification"] != "packaging_estimate":
        missing.append("实际 FBA 配送费")
    return {"at": screen["at"], "context": context, "package": screen["package"], "weight_lb": data["weight_lb"],
            "size_tier": data["size_tier"], "units": data["units"], "advertising_rate": data["advertising_rate"],
            "duty_rate": data.get("duty_rate"), "selling_price": result["revenue"]["selling_price"],
            "fba_fee": result["fees"]["fba_fee"], "limit": result["stress_test"]["max_landed_cost_at_10pct_margin"],
            "fee_version": fee["fee_version"], "fee_verification": fee["verification"],
            "fee_estimate": screen["fba_estimate"], "missing": missing}


def profit_threshold_views(value):
    views = {}
    now = datetime.now(timezone.utc)
    for key, record in (value.get("profit_thresholds") or {}).items():
        from app.services.amazon_comparable import frozen_conflicts
        context, version = screen_context(value, record["context"]["version_id"])
        if version and frozen_conflicts(version, value):
            context = None
        age = now - datetime.fromisoformat(record["at"])
        views[key] = {**record, "stale": context != record["context"] or not timedelta(0) <= age <= timedelta(days=30)}
    return views


def profit_screen_summary(record):
    if not record:
        return None
    result = record["result"]
    return {"stale": record.get("stale", False), "at": record["at"],
            "base": result["scenarios"]["base"]["net_profit_per_unit"],
            "pessimistic": result["scenarios"]["pessimistic"]["net_profit_per_unit"]}


def inherited_cost(record, scope):
    if not record or record["stale"]:
        return None
    result = record["result"]
    return {key: result[key] for key in ("scenarios", "stress_test", "first_order", "inputs_snapshot", "fees",
            "calculation_version", "calculated_at")} | {
        "scope": scope, "fee_version_meta": result["fee_version"],
        "profit_margin_pct": result["scenarios"]["base"]["profit_margin_pct"],
        "data_policy": {**result["data_policy"], "mode": "scenario", "is_scoring_eligible": False},
        "opportunity_screen_at": record["at"],
    }
