"""Read a verified 1688 detail run as a draft observation."""
from app.services.opportunity_decision import _number, _timestamp


def detail_observation(history, task_id, list_id, offer_id):
    history = history or {}
    run, result = history.get("run") or {}, history.get("result") or {}
    if (
        run.get("task_id") != task_id or run.get("source_task_id") != list_id
        or str(run.get("selected_offer_id")) != offer_id or run.get("enrichment_section") != "detail"
        or run.get("task_type") != "enrich" or run.get("status") != "succeeded"
        or result.get("source") in {"mock", "simulated", "mock_fallback"}
        or "MOCK_DATA" in ((result.get("quality") or {}).get("warnings") or [])
    ):
        return None
    offer = next((item for item in result.get("products") or [] if str(item.get("offer_id")) == offer_id), None)
    observed_at = _timestamp(result.get("captured_at") or run.get("captured_at"))
    if not offer or not observed_at:
        return None
    evidence = offer.get("quote_evidence") or {}
    prices = offer.get("price_range") or {}
    low, high = prices.get("min"), prices.get("max")
    price = low if evidence.get("source") == "sku_dom" and prices.get("unit") in {"元", "CNY", "RMB"} and _number(low) and low > 0 and low == high else None
    moq = offer.get("moq")
    supplier = (offer.get("supplier") or {}).get("name")
    return {"task_id": task_id, "list_task_id": list_id, "offer_id": offer_id, "observed_at": observed_at.isoformat(),
            "supplier_name": supplier[:200] if isinstance(supplier, str) and supplier.strip() else None,
            "price": price, "currency": "CNY" if price is not None else None,
            "moq": moq if evidence.get("moq_explicit") is True and type(moq) is int and moq > 0 else None}
