"""Research context that can be frozen with a product concept and its conversion."""

from datetime import datetime, timedelta, timezone
import unicodedata
from decimal import Decimal

from app.services.opportunity_decision import US_MARKETPLACE_ID, _number, _price_observations, _timestamp


def _verified_family(reference):
    if not reference.get("relationship_verified"):
        return None
    parents = reference.get("parent_asins") or []
    if len(parents) == 1:
        return parents[0]
    if not parents and reference.get("variation_role") == "parent":
        return reference["asin"]
    return None


def build_feedback_hypotheses(opportunity, *, now):
    scope = opportunity["research_scope"]
    family_by_asin = {item["asin"]: _verified_family(item) for item in opportunity["references"]
                      if item.get("role") == "direct" and item.get("scope") == scope}
    latest = {}
    for research in opportunity["research_results"]:
        if research.get("scope") != scope or research.get("operation") != "reference_enrichment":
            continue
        for key, component in (research.get("components") or {}).items():
            asin = key.removeprefix("reference_")
            if not key.startswith("reference_") or not family_by_asin.get(asin):
                continue
            bundle = ((component.get("last_success") or {}).get("payload") or {})
            if bundle.get("asin") != asin or bundle.get("marketplace") != "US":
                continue
            original = (bundle.get("components") or {}).get("item_review_topics") or {}
            evidence = original.get("last_success") or {}
            observed = _timestamp(evidence.get("observed_at"))
            if (original.get("status") != "available" or not evidence.get("source_evidence_id")
                    or not observed or not timedelta(0) <= now - observed <= timedelta(days=7)):
                continue
            if asin not in latest or observed > latest[asin][0]:
                latest[asin] = (observed, research["snapshot_id"], key, bundle, evidence["source_evidence_id"])

    groups = {}
    for asin, (_, snapshot_id, key, bundle, source_id) in latest.items():
        for index, topic in enumerate(bundle.get("review_topics") or []):
            if (topic.get("entity_type") != "asin" or topic.get("entity_id") != asin
                    or topic.get("endpoint") != "item_review_topics" or topic.get("sentiment") != "negative"
                    or topic.get("source_evidence_id") != source_id or topic.get("marketplace") != "US"):
                continue
            label = topic.get("topic") or ""
            normalized = " ".join(unicodedata.normalize("NFKC", label).casefold().split())
            if not normalized:
                continue
            group = groups.setdefault(normalized, {"topic": label, "samples": {}})
            group["samples"].setdefault(family_by_asin[asin], {"asin": asin, "selection": {
                "snapshot_id": snapshot_id, "component_key": key, "collection": "review_topics",
                "index": index, "topic_id": topic.get("topic_id"),
            }})
    ranked = sorted(groups.values(), key=lambda group: (-len(group["samples"]), group["topic"]))
    return [{"topic": group["topic"], "family_count": len(group["samples"]),
             "asins": [item["asin"] for item in group["samples"].values()],
             "selections": [item["selection"] for item in group["samples"].values()]}
            for group in ranked if len(group["samples"]) >= 2][:6]


def _fee_reference(results, scope, asin, target_price, fulfillment, now, *, shipping=0):
    if not asin or not target_price or fulfillment not in {"FBA", "FBM"}:
        return None
    latest = None
    for record in results:
        if record.get("operation") != "fees" or record.get("scope") != scope:
            continue
        component = (record.get("components") or {}).get("product_fees") or {}
        if component.get("marketplace") != "US" or component.get("status") not in {"available", "partial"}:
            continue
        success = component.get("last_success") or {}
        observed = _timestamp(success.get("observed_at"))
        if not observed or observed > now or (latest and observed <= latest[0]):
            continue
        quotes = {item.get("quote_id"): item for item in (component.get("inputs") or {}).get("quotes") or []
                  if item.get("asin") == asin and item.get("currency") == "USD" and item.get("fulfillment") == fulfillment
                  and item.get("selling_price") == target_price and item.get("shipping_price") == shipping}
        responses = success.get("payload")
        if not quotes or not isinstance(responses, list):
            continue
        for i in success.get("valid_result_indices") or component.get("valid_result_indices") or []:
            if type(i) is not int or not 0 <= i < len(responses) or not isinstance(responses[i], dict):
                continue
            result = responses[i].get("FeesEstimateResult") or responses[i]
            identity = result.get("FeesEstimateIdentifier") or {}
            quote = quotes.get(identity.get("SellerInputIdentifier"))
            prices = identity.get("PriceToEstimateFees") or {}
            if (not quote or result.get("Status") != "Success" or identity.get("IdType") != "ASIN"
                    or identity.get("IdValue") != asin or identity.get("MarketplaceId") != US_MARKETPLACE_ID
                    or identity.get("IsAmazonFulfilled", fulfillment == "FBA") != (fulfillment == "FBA")
                    or any(key in prices and (prices[key].get("CurrencyCode") != "USD" or prices[key].get("Amount") != value)
                           for key, value in (("ListingPrice", target_price), ("Shipping", shipping)))):
                continue
            estimate = result.get("FeesEstimate") or {}
            total = estimate.get("TotalFeesEstimate") or {}
            amount = total.get("Amount")
            if total.get("CurrencyCode") != "USD" or not _number(amount):
                continue
            detail = estimate.get("FeeDetailList") or []
            # Substitute only the two fees this engine can match without counting
            # storage or unrelated fees twice. Totals without this split stay visible.
            components = {}
            for fee in detail if isinstance(detail, list) else []:
                if not isinstance(fee, dict):
                    break
                name = fee.get("FeeType")
                money = fee.get("FinalFee") or {}
                if name not in {"ReferralFee", "FBAFees"} or name in components or money.get("CurrencyCode") != "USD" or not _number(money.get("Amount")):
                    break
                components[name] = money["Amount"]
            replaceable = (isinstance(detail, list) and len(detail) == len(components) == 2
                           and sum(Decimal(str(value)) for value in components.values()) == Decimal(str(amount)))
            latest = (observed, {"amount_usd": amount, "asin": asin, "selling_price_usd": target_price,
                       "customer_shipping_usd": shipping, "fulfillment": fulfillment,
                       "replaceable_platform_pair": replaceable,
                       "snapshot_id": record["snapshot_id"], "source_evidence_id": success.get("source_evidence_id"),
                       "observed_at": success["observed_at"], "expires_at": success.get("expires_at")})
            break
    return latest[1] if latest else None


def comparable_concept_asins(opportunity, version, scope):
    confirmed = set(version.get("comparable_reference_ids") or [])
    frozen = {item["reference_id"]: item for item in version.get("reference_snapshots") or []}
    return {item["asin"] for item in opportunity["references"] if item["reference_id"] in confirmed
                  and item.get("role") == "direct" and item.get("scope") == scope
                  and frozen.get(item["reference_id"], {}).get("asin") == item["asin"]}


def build_concept_benchmark(opportunity, version, *, reference=None, now=None):
    now = now or datetime.now(timezone.utc)
    scope = opportunity["research_scope"]
    if version.get("scope") != scope:
        return None
    comparable = comparable_concept_asins(opportunity, version, scope)
    observations = _price_observations(opportunity["research_results"], scope, comparable, now)
    fee_asin = (reference or {}).get("asin")
    return {"version_id": version["version_id"], "target_price_usd": version.get("target_price_usd"),
            "sales_unit": version["sales_unit"], "fulfillment": opportunity.get("fulfillment"),
            "prices": [{"asin": asin, **observations[asin]} for asin in sorted(observations)],
            "fee_reference": _fee_reference(opportunity["research_results"], scope,
                                            fee_asin if fee_asin in comparable else None,
                                            version.get("target_price_usd"), opportunity.get("fulfillment"), now)}
