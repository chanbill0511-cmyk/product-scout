"""Link a completed 1688 detail observation without turning a listing into a quote."""
from app.services.supplier_quote import listing_currency
from app.services.opportunity_decision import _number, _timestamp


def _tiers(offer, evidence, moq):
    # A result may merge several SKUs. Never infer a tier from card min/max.
    if evidence.get("status") != "reviewable" or not moq:
        return []
    items = offer.get("price_tiers")
    if not isinstance(items, list) or len(items) > 500:
        return []
    seen, units, tiers = set(), {}, []
    for item in items:
        if not isinstance(item, dict):
            return []
        sku, unit = item.get("sku_id"), item.get("unit")
        qty, price = item.get("quantity"), item.get("unit_price")
        if (not isinstance(sku, str) or not sku.strip() or not isinstance(unit, str) or not unit.strip()
                or item.get("currency") != "CNY" or type(qty) is not int or qty < moq
                or not _number(price) or not price or (sku, qty) in seen
                or units.setdefault(sku, unit) != unit):
            return []
        seen.add((sku, qty))
        tiers.append(dict(sku_id=sku, unit=unit, quantity=qty, unit_price=price, currency="CNY"))
    return sorted(tiers, key=lambda t: (t["sku_id"], t["quantity"]))


def detail_observation(history, task_id, list_id, offer_id):
    history = history or {}
    run, result = history.get("run") or {}, history.get("result") or {}
    quality = result.get("quality") or {}
    if (
        run.get("task_id") != task_id or run.get("source_task_id") != list_id
        or str(run.get("selected_offer_id")) != offer_id or run.get("enrichment_section") != "detail"
        or run.get("task_type") != "enrich" or run.get("status") != "succeeded"
        or result.get("source") not in {"real", "1688"} or quality.get("partial") is True
        or quality.get("source_task_id", list_id) != list_id
        or "MOCK_DATA" in (quality.get("warnings") or [])
    ):
        return None
    matches = [item for item in result.get("products") or [] if isinstance(item, dict) and str(item.get("offer_id")) == offer_id]
    if len(matches) != 1:
        return None
    offer = matches[0]
    detail = offer.get("detail_enrichment") or {}
    if (detail.get("source_task_id", list_id) != list_id or detail.get("section", "detail") != "detail"
            or detail.get("status", "detail_ok") != "detail_ok"):
        return None
    base = result.get("captured_at") or run.get("captured_at")
    observed_at = _timestamp(detail.get("observed_at") or quality.get("enrichment_observed_at") or base)
    if not observed_at:
        return None
    evidence = offer.get("quote_evidence") or {}
    prices = offer.get("price_range") or {}
    low, high = prices.get("min"), prices.get("max")
    display = low if (listing_currency(offer) == "CNY" and _number(low)
                      and _number(high) and low > 0 and low == high) else None
    moq = offer.get("moq")
    moq = moq if evidence.get("moq_explicit") is True and type(moq) is int and moq > 0 else None
    tiers = [] if listing_currency(offer) == "BRL" else _tiers(offer, evidence, moq)
    # Only a single SKU with a single evidenced threshold can prefill a price.
    price = tiers[0]["unit_price"] if len(tiers) == 1 else None
    supplier = (offer.get("supplier") or {}).get("name")
    return {"task_id": task_id, "list_task_id": list_id, "offer_id": offer_id, "observed_at": observed_at.isoformat(),
            "supplier_name": supplier[:200] if isinstance(supplier, str) and supplier.strip() else None,
            "display_currency": "CNY" if display is not None else None, "display_price_cny": display, "base_captured_at": base, "tiers": tiers,
            "price": price, "currency": "CNY" if price is not None else None, "moq": moq}
