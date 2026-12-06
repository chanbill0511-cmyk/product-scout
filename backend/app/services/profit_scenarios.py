"""Versioned scenario economics. A scenario is never proof of its assumptions."""
import hashlib
import json
import math
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from app.schemas.common import now_iso
from app.schemas.profit import (
    CALCULATION_VERSION, FEE_MAX_AGE_DAYS, FIELD_LABELS, REVIEW_FIELDS,
    ConfirmedFeeInputs, ProfitCalcRequest, is_current_reference, parse_timestamp,
)
from app.services.amazon_category_taxonomy import ALIASES, normalize_cost_category, resolve_amazon_category
from app.services.cash_plan import build_cash_plan
from app.services.fee_version_service import BUILTIN_VERSION


def _d(value) -> Decimal:
    return Decimal(str(value))


def usd(value) -> float:
    return float(_d(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def total(values) -> float:
    return usd(sum((_d(value) for value in values), Decimal(0)))


def target_purchase_limit(price, purchase, profit, duty_tax_ratio, capital_cost_ratio):
    slack = _d(profit) - _d(price) * Decimal("0.10")
    multiplier = Decimal(1) + _d(duty_tax_ratio) + _d(capital_cost_ratio)
    return _d(purchase) + slack / multiplier


def confirmed_category_scope(value: str) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"general", "general merchandise", "通用商品"}:
        return "general"
    context = resolve_amazon_category(raw)
    exact_alias = any(raw == alias.lower() for aliases in ALIASES.values() for alias in aliases)
    if context.get("match_type") != "exact" and not exact_alias:
        raise ValueError("已确认费用必须选择明确支持的品类，不能用未知品类回退为通用商品")
    # Different product categories can share a historical referral-rate bucket.
    # That does not make a confirmed, product-specific fee quote interchangeable.
    return context["amazon_category_id"]


def resolve_fees(req: ProfitCalcRequest, store) -> tuple:
    # Choosing reference mode must not silently select a globally active,
    # product-specific confirmed version. Inline inputs are self-contained.
    profile = (store.resolve(req.fee_version, marketplace=req.marketplace, currency=req.currency)
               if req.fee_version else deepcopy(BUILTIN_VERSION))
    confirmed = req.confirmed_fees
    if confirmed is None and profile.get("confirmed_fees"):
        confirmed = ConfirmedFeeInputs.model_validate(profile["confirmed_fees"])
    if confirmed is not None:
        if (confirmed.marketplace != req.marketplace or confirmed.currency != req.currency
                or confirmed_category_scope(confirmed.category) != confirmed_category_scope(req.category)
                or confirmed.size_tier != req.size_tier):
            raise ValueError("费用依据的站点、币种、品类或尺寸等级与本次测算不匹配")
        raw = confirmed.model_dump()
        token = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()[:16]
        meta = {
            "fee_version": profile["fee_version"] if not req.confirmed_fees else "user-us-" + token,
            "marketplace": "US", "currency": "USD", "category": confirmed.category,
            "size_tier": confirmed.size_tier, "source": confirmed.source,
            "source_reference": confirmed.source_reference, "last_verified_at": confirmed.verified_at,
            "effective_date": profile.get("effective_date") if req.fee_version else confirmed.verified_at,
            "verification": "user_confirmed_inputs",
            "max_age_days": FEE_MAX_AGE_DAYS, "confirmed_fees": raw,
            "confirmed_fees_provided_fields": sorted(confirmed.model_fields_set),
        }
        missing = [] if is_current_reference(confirmed.verified_at) else ["fees.verification_expired_or_future"]
        if confirmed.referral_minimum_per_unit is None:
            missing.append("fees.referral_minimum_per_unit")
        if req.fee_version and parse_timestamp(profile.get("effective_date")) > datetime.now(timezone.utc):
            missing.append("fees.not_yet_effective")
        basis = {**raw, "referral_minimum_per_unit": confirmed.referral_minimum_per_unit or 0}
        return basis, meta, missing
    tier = (profile.get("fba_fees") or {}).get(req.size_tier)
    rates = profile.get("referral_rates") or {}
    category = normalize_cost_category(req.category)
    if not tier or category not in rates:
        raise ValueError("费用版本不包含该品类或尺寸，请提供匹配的费用依据")
    for value in [*tier.values(), rates[category]]:
        if not math.isfinite(float(value)) or not 0 <= float(value) <= 1e12:
            raise ValueError("费用版本包含非法数值")
    if rates[category] > 1:
        raise ValueError("佣金比例应介于0和1之间")
    weight = req.weight_lb if req.size_tier == "standard_small" else max(req.weight_lb, 1)
    fee = {
        "fba_per_unit": total((tier["pick_pack"], _d(weight) * _d(tier["weight_per_lb"]))),
        "storage_per_unit": usd(_d(tier["storage_per_cuft"]) * _d("0.5") * _d(req.inventory_turn_days) / 30),
        "referral_rate": rates[category], "referral_minimum_per_unit": 0, "other_per_unit": 0,
    }
    meta = {key: profile.get(key) for key in ("fee_version", "marketplace", "currency", "category", "size_tier", "source", "effective_date")}
    meta.update(verification="reference_only", last_verified_at=None, max_age_days=FEE_MAX_AGE_DAYS)
    return fee, meta, ["fees.reference_only"]


def sample_total(req: ProfitCalcRequest) -> float:
    if req.sample_cost_total is not None:
        return usd(req.sample_cost_total)
    return usd(_d(req.sample_units) * sum((_d(value) for value in (
        req.product_cost, req.shipping_cost, req.domestic_shipping_cost, req.packaging_cost,
    )), Decimal(0)))


def fixed_expenses(req: ProfitCalcRequest) -> float:
    # A cash reserve is not an expense and must never reduce economic profit.
    return total((req.inspection_cost_total, req.customs_clearance_cost_total, sample_total(req), req.startup_cost_total))


def input_policy(req: ProfitCalcRequest, fee_missing: list) -> dict:
    missing = list(fee_missing)
    if req.order_units is None or req.order_units < req.moq:
        missing.append("order_units")
    if req.sample_cost_total is None:
        missing.append("sample_cost_total")
    if req.fx_context and not is_current_reference(req.fx_context.captured_at):
        missing.append("fx_context.expired_or_future")
    assumptions = []
    for field in REVIEW_FIELDS:
        value = getattr(req, field)
        provided = field in req.model_fields_set and value is not None
        reviewed = provided and field in req.reviewed_assumptions
        assumptions.append({"field": field, "label": FIELD_LABELS[field], "value": value,
                            "source_type": "INFERRED", "provided": provided, "reviewed": reviewed})
        if not reviewed:
            missing.append("review." + field)
    missing = list(dict.fromkeys(missing))
    labels = {
        "fees.reference_only": "当前使用旧参考费率，需提供有依据的费用输入",
        "fees.packaging_estimate": "当前配送费为方案包装估算，需核对实际费用依据",
        "fees.verification_expired_or_future": "费用核验日期须为过去30天内",
        "fees.referral_minimum_per_unit": "请明确每销售单位最低佣金，没有最低佣金时填写0",
        "fees.not_yet_effective": "所选费用版本尚未生效，当前只能用于未来情景试算",
        "order_units": "请明确首单数量且不低于MOQ",
        "sample_cost_total": "请明确样品全部费用，包括确实为0的情形",
        "fx_context.expired_or_future": "汇率依据须为过去30天内",
    }
    return {
        "mode": "scenario" if missing else "confirmed_inputs", "source_type": "DERIVED",
        "is_scoring_eligible": not missing, "missing_inputs": missing,
        "missing_input_messages": [labels.get(key, "请填写并核对" + FIELD_LABELS.get(key.removeprefix("review."), key)) for key in missing],
        "required_review_fields": list(REVIEW_FIELDS), "assumptions": assumptions,
        "summary": "仅供情景试算，缺失项补齐前不作为正式打样依据" if missing else "费用依据与输入已确认；仍是估算，候选还需核验报价、需求、现金与风险",
    }


def scenario(req: ProfitCalcRequest, fees: dict, *, price: float, purchase: float, shipping: float, ad_ratio: float, returns: float) -> dict:
    price, purchase, shipping = usd(price), usd(purchase), usd(shipping)
    quantity = req.order_units or req.moq
    referral = usd(max(_d(price) * _d(fees["referral_rate"]), _d(fees["referral_minimum_per_unit"])))
    values = {
        "referral_fee": referral, "fba_fee": usd(fees["fba_per_unit"]), "storage_fee": usd(fees["storage_per_unit"]),
        "other_platform_fee": usd(fees["other_per_unit"]), "shipping": shipping, "shipping_cost": shipping,
        "ad_spend": usd(_d(price) * _d(ad_ratio)),
        "return_loss": usd(_d(price) * _d(returns) * _d(req.return_loss_ratio)),
        "packaging_cost": usd(req.packaging_cost), "labeling_qc_cost": usd(req.labeling_qc_cost),
        "duty_tax": usd((_d(purchase) + _d(shipping)) * _d(req.duty_tax_ratio)),
        "loss_cost": usd(_d(price) * _d(req.loss_ratio)), "domestic_shipping_cost": usd(req.domestic_shipping_cost),
        "inbound_cost": usd(req.inbound_cost), "promotion_cost": usd(_d(price) * _d(req.promotion_ratio)),
        "capital_cost": usd((_d(purchase) + _d(shipping)) * _d(req.capital_cost_ratio)),
        "clearance_loss": usd(_d(price) * _d(req.clearance_loss_ratio)),
        "fixed_order_expense_per_unit": usd(_d(fixed_expenses(req)) / quantity),
    }
    non_ad = total(value for key, value in values.items() if key not in {"ad_spend", "shipping_cost"})
    all_fees = total((non_ad, values["ad_spend"]))
    profit = total((price, -purchase, -all_fees))
    margin = usd(_d(profit) * 100 / _d(price)) if price > 0 else None
    variable_rate = sum((_d(value) for value in (
        fees["referral_rate"], ad_ratio, _d(returns) * _d(req.return_loss_ratio),
        req.loss_ratio, req.promotion_ratio, req.clearance_loss_ratio,
    )), Decimal(0))
    fixed_non_price = total((purchase, shipping, values["fba_fee"], values["storage_fee"], values["other_platform_fee"],
                             values["packaging_cost"], values["labeling_qc_cost"], values["duty_tax"],
                             values["domestic_shipping_cost"], values["inbound_cost"], values["capital_cost"], values["fixed_order_expense_per_unit"]))
    break_even = usd(_d(fixed_non_price) / (1 - variable_rate)) if variable_rate < 1 else None
    if break_even is not None:
        without_referral = variable_rate - _d(fees["referral_rate"])
        break_even = max(break_even, usd((_d(fixed_non_price) + _d(fees["referral_minimum_per_unit"])) / (1 - without_referral)))
    acos = round(max(0, (price - purchase - non_ad) / price * 100), 2) if price > 0 else None
    other = total((all_fees, -referral, -values["fba_fee"], -values["storage_fee"], -shipping, -values["ad_spend"], -values["return_loss"]))
    return {
        "revenue": {"selling_price": price, "monthly_units": req.monthly_units, "monthly_revenue": usd(_d(price) * req.monthly_units)},
        "fees": {**values, "non_ad_fees": non_ad, "total_fees": all_fees},
        "profit": {"product_cost": purchase, "net_profit_per_unit": profit, "profit_margin": margin,
                   "profit_margin_pct": margin, "roi": round(profit / purchase * 100, 2) if purchase else None,
                   "monthly_profit": usd(_d(profit) * req.monthly_units), "yearly_profit": usd(_d(profit) * req.monthly_units * 12)},
        "benchmark": {"avg_margin": None, "good_margin": None, "break_even_price": break_even,
                      "break_even_acos": acos, "recommended_price": None},
        "breakdown": [{"name": name, "value": value, "percentage": round(value / price * 100, 2) if price else None}
                      for name, value in (("产品成本", purchase), ("平台佣金", referral), ("FBA与仓储", total((values["fba_fee"], values["storage_fee"]))),
                                          ("头程", shipping), ("广告", values["ad_spend"]), ("退货损失", values["return_loss"]),
                                          ("其他费用与整单分摊", other), ("净利润", profit))],
    }


def calculate_scenarios(req: ProfitCalcRequest, store, *, research_fba=None) -> dict:
    fees, fee_meta, fee_missing = resolve_fees(req, store)
    if research_fba is not None:
        fees = {**fees, "fba_per_unit": research_fba["amount"]}
        fee_meta = {**fee_meta, "verification": "packaging_estimate", "fba_estimate_reference": research_fba["reference"]}
        fee_missing = [*fee_missing, "fees.packaging_estimate"]
    kwargs = dict(price=req.selling_price, purchase=req.product_cost, shipping=req.shipping_cost,
                  ad_ratio=req.ad_spend_ratio, returns=req.return_rate)
    base = scenario(req, fees, **kwargs)
    optimistic = scenario(req, fees, price=_d(req.selling_price) * _d("1.05"), purchase=_d(req.product_cost) * _d("0.95"),
                          shipping=_d(req.shipping_cost) * _d("0.95"), ad_ratio=_d(req.ad_spend_ratio) * _d("0.8"), returns=_d(req.return_rate) * _d("0.75"))
    pessimistic = scenario(req, fees, price=_d(req.selling_price) * _d("0.9"), purchase=_d(req.product_cost) * _d("1.1"),
                           shipping=_d(req.shipping_cost) * _d("1.15"), ad_ratio=min(_d(1), _d(req.ad_spend_ratio) * _d("1.35")), returns=min(_d(1), _d(req.return_rate) * _d("1.5")))
    unit_components = {
        "purchase": req.product_cost, "shipping": req.shipping_cost, "domestic_shipping": req.domestic_shipping_cost,
        "packaging": req.packaging_cost, "labeling_qc": req.labeling_qc_cost, "inbound": req.inbound_cost,
        "duty_tax": base["fees"]["duty_tax"], "advertising_reserve": base["fees"]["ad_spend"],
    }
    fixed_components = {"inspection": req.inspection_cost_total, "customs_clearance": req.customs_clearance_cost_total,
                        "sample_total": sample_total(req), "startup": req.startup_cost_total, "cash_reserve": req.cash_reserve_total}
    cash = build_cash_plan(unit_upfront_cash=total(unit_components.values()), fixed_order_cash=total(fixed_components.values()),
                           moq=req.moq, order_units=req.order_units, budget=req.budget)
    profit = base["profit"]["net_profit_per_unit"]
    recovery_units = math.ceil(cash["capital_required"] / profit) if profit > 0 and cash["capital_required"] > 0 else None
    cash.update({"sample_units": req.sample_units, "sample_cost_total": sample_total(req),
                 "sample_cost_is_assumed": req.sample_cost_total is None, "unit_components": unit_components,
                 "fixed_components": fixed_components, "break_even_units": None, "payback_months": None,
                 "profit_recovery_units_estimate": recovery_units,
                 "profit_recovery_months_estimate": round(recovery_units / req.monthly_units, 2) if recovery_units and req.monthly_units else None,
                 "inventory_turn_days": req.inventory_turn_days, "safety_stock_days": req.safety_stock_days,
                 "reorder_point_units": math.ceil(req.monthly_units / 30 * req.safety_stock_days), "logistics_mode": req.logistics_mode,
                 "stop_loss": "悲观情景利润不为正，继续核验或调整方案" if pessimistic["profit"]["net_profit_per_unit"] <= 0 else "按实际报价、广告和退货结果复算；试算不自动授权下单",
                 "payback_basis": "未建完整回款现金流，不提供盈亏平衡销量或实际回款时间；利润覆盖指标仅表示累计净利润覆盖启动现金的假设"})
    sensitivity = []
    for label, field, value in (("售价下降10%", "price", _d(req.selling_price) * _d("0.9")), ("采购上涨10%", "purchase", _d(req.product_cost) * _d("1.1")),
                                ("头程上涨15%", "shipping", _d(req.shipping_cost) * _d("1.15")), ("广告比例增加5个百分点", "ad_ratio", min(_d(1), _d(req.ad_spend_ratio) + _d("0.05"))),
                                ("退货率增加5个百分点", "returns", min(_d(1), _d(req.return_rate) + _d("0.05")))):
        result = scenario(req, fees, **{**kwargs, field: value})
        sensitivity.append({"scenario": label, "profit_change": usd(_d(result["profit"]["net_profit_per_unit"]) - _d(profit)),
                            "net_profit": result["profit"]["net_profit_per_unit"], "profit_margin_pct": result["profit"]["profit_margin_pct"]})
    policy = input_policy(req, fee_missing)
    inputs = req.model_dump()
    inputs["provided_fields"] = sorted(req.model_fields_set)
    inputs["confirmed_fees_provided_fields"] = sorted(req.confirmed_fees.model_fields_set) if req.confirmed_fees else []
    compact = lambda result, label: {"label": label, "selling_price": result["revenue"]["selling_price"],
                                    **{key: result["profit"][key] for key in ("net_profit_per_unit", "profit_margin_pct", "roi")},
                                    "total_fees": result["fees"]["total_fees"]}
    slack = _d(profit) - _d(req.selling_price) * _d("0.1")
    cost_multiplier = _d(1) + _d(req.duty_tax_ratio) + _d(req.capital_cost_ratio)
    purchase_limit = target_purchase_limit(req.selling_price, req.product_cost, profit, req.duty_tax_ratio, req.capital_cost_ratio)
    shipping_limit = _d(req.shipping_cost) + slack / cost_multiplier
    landed_extras = sum((_d(value) for value in (req.domestic_shipping_cost, req.packaging_cost,
        req.labeling_qc_cost, req.inbound_cost)), Decimal(0)) + _d(req.customs_clearance_cost_total) / (req.order_units or req.moq)
    duty_multiplier = Decimal(1) + _d(req.duty_tax_ratio)
    sample_share = (Decimal(req.sample_units) / (req.order_units or req.moq)
                    if req.sample_cost_total is None else Decimal(0))
    transport_limit = _d(req.product_cost) + _d(req.shipping_cost) + slack / (cost_multiplier + sample_share)
    return {
        **base, "calculation_version": CALCULATION_VERSION, "calculated_at": now_iso(), "currency": "USD", "marketplace": "US",
        "fee_version": fee_meta, "inputs_snapshot": inputs, "fx_context": inputs.get("fx_context"),
        "scenarios": {"optimistic": compact(optimistic, "乐观"), "base": compact(base, "基准"), "pessimistic": compact(pessimistic, "悲观")},
        "scenario_breakdowns": {k: {"fees": v["fees"], "product_cost": v["profit"]["product_cost"],
                                     "selling_price": v["revenue"]["selling_price"]}
                                for k, v in (("optimistic", optimistic), ("base", base), ("pessimistic", pessimistic))},
        "sensitivity": {"scenarios": sensitivity}, "first_order": cash, "data_policy": policy,
        "stress_test": {"profit_margin_range": [pessimistic["profit"]["profit_margin_pct"], optimistic["profit"]["profit_margin_pct"]],
                        "profit_per_unit_range": [pessimistic["profit"]["net_profit_per_unit"], optimistic["profit"]["net_profit_per_unit"]],
                        "break_even_price": base["benchmark"]["break_even_price"], "break_even_acos": base["benchmark"]["break_even_acos"],
                        "max_purchase_cost_at_10pct_margin": usd(purchase_limit) if purchase_limit >= 0 else None,
                        "max_shipping_cost_at_10pct_margin": usd(shipping_limit) if shipping_limit >= 0 else None,
                        "max_landed_cost_at_10pct_margin": usd(transport_limit * duty_multiplier + landed_extras) if transport_limit >= 0 else None,
                        "landed_cost_per_unit": usd((_d(req.product_cost) + _d(req.shipping_cost)) * duty_multiplier + landed_extras),
                        "target_margin_unreachable": purchase_limit < 0 or shipping_limit < 0,
                        "worst_case_loss_per_unit": min(0, pessimistic["profit"]["net_profit_per_unit"]),
                        "sensitivity_ranking": sorted(sensitivity, key=lambda item: abs(item["profit_change"]), reverse=True)},
    }
