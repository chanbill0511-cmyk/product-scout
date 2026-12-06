"""Read-only US ASIN stress test, isolated from quotes, decisions and confirmed fees."""
from datetime import timedelta
from decimal import Decimal
import re
import uuid

from app.services.opportunity_decision import _number, _timestamp, US_MARKETPLACE_ID


def money(obj):
    if not isinstance(obj, dict) or obj.get("CurrencyCode") != "USD":
        return None
    value = obj.get("Amount")
    if _number(value) and value <= 1e12 and Decimal(str(value)) % Decimal(".01") == 0:
        return value


def matched_result(row, quote):
    """An identifier alone does not establish price, currency or fulfillment."""
    if not isinstance(row, dict):
        return None
    result = row.get("FeesEstimateResult", row)
    if not isinstance(result, dict) or result.get("Status") != "Success":
        return None
    key, estimate = result.get("FeesEstimateIdentifier"), result.get("FeesEstimate")
    if not isinstance(key, dict) or not isinstance(estimate, dict):
        return None
    prices = key.get("PriceToEstimateFees")
    if (key.get("SellerInputIdentifier") != quote["quote_id"] or key.get("IdType") != "ASIN"
            or key.get("IdValue") != quote["asin"] or key.get("MarketplaceId") != US_MARKETPLACE_ID
            or key.get("IsAmazonFulfilled") is not (quote["fulfillment"] == "FBA")
            or not isinstance(prices, dict) or money(prices.get("ListingPrice")) != quote["selling_price"]
            or money(prices.get("Shipping")) != quote["shipping_price"]
            or money(estimate.get("TotalFeesEstimate")) is None):
        return None
    return estimate


def fee_pair(estimate):
    """Only top-level, final fees. Nested FBA detail is already included."""
    details = estimate.get("FeeDetailList")
    if not isinstance(details, list):
        return None
    amounts = {}
    for item in details:
        if not isinstance(item, dict):
            return None
        name, value = item.get("FeeType"), money(item.get("FinalFee"))
        if (not isinstance(name, str) or name in amounts or value is None
                or name not in {"ReferralFee", "FBAFees", "PerItemFee", "VariableClosingFee"}
                or (name in {"PerItemFee", "VariableClosingFee"} and value != 0)):
            return None
        amounts[name] = value
    total = money(estimate.get("TotalFeesEstimate"))
    if (not {"ReferralFee", "FBAFees"} <= amounts.keys() or total is None
            or sum(Decimal(str(v)) for v in amounts.values()) != Decimal(str(total))):
        return None
    return {"referral_fee": amounts["ReferralFee"], "fba_fee": amounts["FBAFees"]}


def comparison_quote(project):
    from app.services.candidate_project_service import project_evidence_scope
    origin = project.get("opportunity_origin") or {}
    ref = origin.get("primary_reference_snapshot") or {}
    cost = project["sections"].get("cost") or {}
    scope = project_evidence_scope(project)
    base = (cost.get("scenarios") or {}).get("base") or {}
    price = base.get("selling_price")
    if (scope["marketplace"] != "US" or ref.get("marketplace") != "US" or ref.get("role") != "direct"
            or origin.get("candidate_scope") != scope or cost.get("scope") != scope
            or not re.fullmatch("[A-Z0-9]{10}", ref.get("asin") or "")
            or not _number(price) or not price or (cost.get("inputs_snapshot") or {}).get("currency") != "USD"):
        raise ValueError("请先关联美国站直接参考商品，并保存当前规格的美元试算")
    return dict(asin=ref["asin"], selling_price=price, shipping_price=0, currency="USD",
                fulfillment="FBA", quote_id=uuid.uuid4().hex)


def compare_fees(cost, quote, rows, now):
    estimate = matched_result(rows[0], quote) if isinstance(rows, list) and len(rows) == 1 else None
    stamp = (estimate or {}).get("TimeOfFeesEstimation")
    observed = _timestamp(stamp)
    if (not observed or not isinstance(stamp, str) or not re.search(r"(Z|[+-]\d\d:\d\d)$", stamp)
            or not -timedelta(minutes=5) <= now - observed < timedelta(hours=24)):
        raise ValueError("费用回包与请求不符、缺少时间或已过期，请重新查询")
    pair = fee_pair(estimate)
    result = dict(asin=quote["asin"], selling_price=quote["selling_price"], estimated_at=stamp,
                  total_usd=money(estimate["TotalFeesEstimate"]), components=pair, is_scoring_eligible=False,
                  request_id=getattr(rows, "response_metadata", {}).get("request_id"))
    old = cost.get("estimated_platform_breakdown") or {}
    if pair and all(_number(old.get(k)) for k in pair):
        previous = sum(Decimal(str(old[k])) for k in pair)
        delta = Decimal(str(result["total_usd"])) - previous
        profit = Decimal(str(cost["scenarios"]["base"]["net_profit_per_unit"]))
        result.update(original_pair_usd=float(previous), increase_usd=float(delta),
                      adjusted_profit_usd=float(profit - delta))
    return result
