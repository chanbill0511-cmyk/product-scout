"""Read-only interpretation of the evidence already attached to a US opportunity."""

from datetime import datetime, timedelta, timezone
from math import isfinite

US_MARKETPLACE_ID = "ATVPDKIKX0DER"
DEMAND_MAX_AGE = timedelta(days=30)


def _timestamp(value):
    try:
        timestamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return timestamp.astimezone(timezone.utc) if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)


def _number(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def _lowest_offer_prices(body):
    prices = []
    groups = body.get("lowestPricedOffers")
    if not isinstance(groups, list):
        return prices
    for group in groups:
        if not isinstance(group, dict):
            continue
        criteria = group.get("lowestPricedOffersInput") or {}
        if not isinstance(criteria, dict) or criteria.get("itemCondition") != "New" or criteria.get("offerType") != "Consumer":
            continue
        offers = group.get("offers")
        if not isinstance(offers, list):
            continue
        for offer in offers:
            if not isinstance(offer, dict):
                continue
            price = offer.get("listingPrice") or {}
            if not isinstance(price, dict):
                continue
            amount = price.get("amount")
            if offer.get("condition", "New") == "New" and price.get("currencyCode") == "USD" and _number(amount) and amount > 0:
                prices.append(amount)
    return prices


def pricing_response_rows(component, asins):
    """Yield verified US response rows and the consumer listing price points."""
    success = component.get("last_success") or {}
    responses = (success.get("payload") or {}).get("responses") or []
    indices = success.get("valid_result_indices") or component.get("valid_result_indices") or []
    for index in indices:
        if type(index) is not int or not 0 <= index < len(responses):
            continue
        response = responses[index]
        body = response.get("body") or {}
        request = response.get("request") or {}
        asin = body.get("asin") or request.get("asin")
        market = body.get("marketplaceId") or request.get("marketplaceId")
        if (asin in asins and market == US_MARKETPLACE_ID and request.get("asin", asin) == asin
                and request.get("marketplaceId", market) == market
                and (response.get("status") or {}).get("statusCode") == 200):
            yield asin, response, _lowest_offer_prices(body)


def _price_observations(results, scope, direct_asins, now, history=None, *, include_offer_points=False):
    observations = {}
    attempts = {}
    for research in results:
        if research.get("scope") != scope or research.get("operation") != "pricing":
            continue
        component = (research.get("components") or {}).get("competitive_summary") or {}
        if component.get("marketplace") != "US":
            continue
        requested = direct_asins.intersection((component.get("inputs") or {}).get("asins") or [])
        attempt = component.get("last_attempt") or {}
        attempted_at = _timestamp(attempt.get("at"))
        successful_asins = set()
        success = component.get("last_success") or {}
        observed_at = _timestamp(success.get("observed_at"))
        if observed_at and observed_at <= now and component.get("status") in {"available", "partial"}:
            expires_at = _timestamp(success.get("expires_at"))
            for asin, _, prices in pricing_response_rows(component, requested):
                successful_asins.add(asin)
                state = "no_price" if not prices else "observed" if expires_at and now < expires_at else "historical"
                point = {
                    "state": state,
                    "price_min_usd": min(prices) if prices else None,
                    "price_max_usd": max(prices) if prices else None,
                    "offer_count": len(prices),
                    "observed_at": success["observed_at"],
                    "expires_at": success.get("expires_at"),
                    "snapshot_id": research.get("snapshot_id"),
                    "source_evidence_id": success.get("source_evidence_id"),
                }
                if include_offer_points:
                    point["offer_points_usd"] = sorted(set(prices))
                if history is not None:
                    history.setdefault(asin, {})[("observation", observed_at)] = point
                if asin not in observations or observed_at > observations[asin][0]:
                    observations[asin] = (observed_at, point)
        if attempted_at and attempted_at <= now:
            for asin in requested:
                if history is not None and asin not in successful_asins:
                    history.setdefault(asin, {})[("attempt", attempted_at)] = {
                        "state": "unavailable", "observed_at": attempted_at.isoformat(), "snapshot_id": research.get("snapshot_id"),
                    }
                if asin not in attempts or attempted_at > attempts[asin][0]:
                    attempts[asin] = (attempted_at, asin in successful_asins)
    result = {}
    for asin in direct_asins:
        observed_at, point = observations.get(asin, (None, {"state": "unqueried"}))
        price = dict(point)
        attempt = attempts.get(asin)
        if attempt and not attempt[1] and (observed_at is None or attempt[0] >= observed_at):
            price["refresh_failed"] = True
            price["last_attempt_at"] = attempt[0].isoformat()
            price["state"] = "historical" if price.get("offer_count") else "unavailable"
        result[asin] = price
    return result


def build_opportunity_decision(opportunity, *, now=None):
    now = now or datetime.now(timezone.utc)
    scope = opportunity["research_scope"]
    references = [item for item in opportunity["references"] if item.get("scope") == scope and item.get("role") != "excluded"]
    history = {}
    prices = _price_observations(opportunity["research_results"], scope, {item["asin"] for item in references}, now, history=history)
    rows = []
    reference_prices = []
    for item in references:
        asin = item["asin"]
        family = None
        if item.get("relationship_verified"):
            parents = item.get("parent_asins") or []
            if len(parents) == 1:
                family = parents[0]
            elif not parents and item.get("variation_role") == "parent":
                family = asin
        price = prices[asin]
        observation = {"asin": asin, "title": item.get("title"), "brand": item.get("brand"),
                       "family_asin": family, "price": price,
                       "price_history": [point for _, point in sorted(history.get(asin, {}).items(),
                                                                    key=lambda pair: pair[0][1], reverse=True)[:12]]}
        if item.get("role") == "direct":
            rows.append(observation)
        elif price["state"] != "unqueried":
            reference_prices.append(observation)

    demand = {"state": "unknown"}
    # List order is the confirmed import/entry order. A newer zero or stale record
    # is visible and never replaced by an older positive value.
    for item in reversed(opportunity["demand_evidence"]):
        if item.get("scope") != scope or not item.get("is_demand_evidence") or not _number(item.get("value")):
            continue
        captured_at = _timestamp(item.get("captured_at"))
        recent = captured_at is not None and timedelta(0) <= now - captured_at <= DEMAND_MAX_AGE
        demand = {key: item.get(key) for key in ("evidence_id", "metric", "value", "period", "captured_at", "source_reference")}
        demand["state"] = ("positive" if item["value"] > 0 else "zero") if recent else "historical"
        break
    if demand["state"] in {"unknown", "historical"}:
        reference_asins = {item["asin"] for item in references}
        badges = [(captured, badge["label"]) for item in opportunity["demand_evidence"]
                  if item.get("scope") == scope and item.get("source") == "amazon_badge"
                  and (badge := item.get("amazon_badge") or {}).get("label") and badge.get("asin") in reference_asins
                  and (captured := _timestamp(item.get("captured_at"))) is not None
                  and timedelta(0) <= now - captured <= timedelta(days=30)]
        if badges:
            demand["page_badge"] = max(badges)[1]

    fresh_prices = sum(row["price"]["state"] == "observed" for row in rows)
    if not opportunity.get("user_scenario"):
        next_step = "SCENARIO_UNKNOWN"
    elif demand["state"] in {"unknown", "historical"}:
        next_step = "DEMAND_TREND_MISSING" if demand.get("page_badge") else "DEMAND_UNVERIFIED"
    elif demand["state"] == "zero":
        next_step = "DEMAND_NOT_SUPPORTED"
    elif not rows:
        next_step = "REFERENCES_MISSING"
    elif not fresh_prices:
        next_step = "COMPETITOR_PRICE_MISSING"
    else:
        gaps = opportunity["readiness"]["gaps"]
        next_step = gaps[0]["code"] if gaps else "REVIEW_CANDIDATE"

    if opportunity.get("status") == "archived":
        status = "archived"
    elif opportunity.get("status") == "watch" or demand["state"] == "zero":
        status = "watch"
    elif next_step in {"SCENARIO_UNKNOWN", "DEMAND_UNVERIFIED", "DEMAND_TREND_MISSING", "REFERENCES_MISSING", "COMPETITOR_PRICE_MISSING"}:
        status = "needs_evidence"
    else:
        status = "continue"
    return {"status": status, "next_step": next_step, "demand": demand, "competitors": rows, "reference_prices": reference_prices,
            "fresh_price_count": fresh_prices,
            "known_family_count": len({row["family_asin"] for row in rows if row["family_asin"]})}
