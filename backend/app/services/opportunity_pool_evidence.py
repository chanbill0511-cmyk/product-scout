"""Read and scope official shortlist observations for pool filters."""

from app.services.market_opportunity_service import _key
from app.services.opportunity_concept_analysis import _fee_reference
from app.services.opportunity_decision import US_MARKETPLACE_ID, _timestamp


def _fresh_component(component, now):
    evidence = component.get("last_success") or {}
    observed, expires = _timestamp(evidence.get("observed_at")), _timestamp(evidence.get("expires_at"))
    if component.get("status") in {"available", "empty", "partial"} and observed and expires and observed <= now < expires:
        return evidence
    return None


def _feedback_for_group(group, records, scope, now):
    topics, returns, attempted, verified = {}, {}, set(), set()
    by_asin = {item["asin"]: item for item in group["references"]}
    for record in records:
        if record.get("operation") != "reference_enrichment" or record.get("scope") != scope:
            continue
        for key, component in (record.get("components") or {}).items():
            asin = key.removeprefix("reference_")
            if not key.startswith("reference_") or asin not in by_asin:
                continue
            attempted.add(asin)
            bundle = ((component.get("last_success") or {}).get("payload") or {})
            if bundle.get("marketplace") != "US" or bundle.get("asin") != asin:
                continue
            components = bundle.get("components") or {}
            review = _fresh_component(components.get("item_review_topics") or {}, now)
            return_observation = _fresh_component(components.get("browse_node_return_topics") or {}, now)
            if review:
                verified.add(asin)
                family = by_asin[asin]["family_key"]
                for item in bundle.get("review_topics") or []:
                    label, sentiment = item.get("topic"), item.get("sentiment")
                    if (label and item.get("entity_id") == asin and item.get("entity_type") == "asin"
                            and item.get("marketplace") in {"US", US_MARKETPLACE_ID} and item.get("endpoint") == "item_review_topics"
                            and sentiment in {"negative", "positive"}
                            and item.get("source_evidence_id") == review.get("source_evidence_id")):
                        topic = topics.setdefault((sentiment, _key(label)), {"topic": label, "sentiment": sentiment, "samples": {}})
                        topic["samples"].setdefault(family, {"asin": asin, "evidence_id": review["source_evidence_id"],
                            "observed_at": review["observed_at"], "confirmed_family": family.startswith("family:")})
            node = bundle.get("browse_node_id")
            if return_observation and node:
                for item in bundle.get("return_topics") or []:
                    label = item.get("topic")
                    if (label and item.get("entity_id") == node and item.get("entity_type") == "browse_node"
                            and item.get("marketplace") in {"US", US_MARKETPLACE_ID} and item.get("endpoint") == "browse_node_return_topics"
                            and item.get("source_evidence_id") == return_observation.get("source_evidence_id")):
                        returns[(node, _key(label))] = {"topic": label, "browse_node_id": node,
                            "evidence_id": return_observation["source_evidence_id"], "observed_at": return_observation["observed_at"]}
    samples = [{"topic": t["topic"], "sentiment": t["sentiment"],
                "family_count": sum(sample["confirmed_family"] for sample in t["samples"].values()),
                "samples": list(t["samples"].values())} for t in topics.values()]
    return {"review_topics": sorted(samples, key=lambda t: (-t["family_count"], t["topic"]))[:20],
            "return_topics": list(returns.values())[:20], "verified_asins": sorted(verified),
            "attempted_asins": sorted(attempted)}


def pool_screening_evidence(queue, catalog, job_ids, opportunity, groups, now):
    # A separate task is supplied per research operation. The server verifies
    # its owner, credential scope and catalog lineage before reading.
    results = {}
    jobs = {}
    for operation, job_id in job_ids.items():
        if job_id:
            jobs[operation] = queue.pool_research_result(catalog, job_id, operation)
            results[operation] = jobs[operation].get("result") or {}
    scope = catalog["scope"]
    records = [results["reference_enrichment"]] if "reference_enrichment" in results else []
    archived = []
    if opportunity and all(opportunity["research_scope"].get(k) == v for k, v in scope.items()):
        archived = opportunity["research_results"]
    for group in groups:
        current = _feedback_for_group(group, records, scope, now)
        if archived and "reference_enrichment" not in results:
            current = _feedback_for_group(group, archived, opportunity["research_scope"], now)
        group["feedback"] = current

    fees = {}
    if "fees" in jobs:
        record = results["fees"]
        for quote in jobs["fees"]["parameters"]["quotes"]:
            asin = quote["asin"]
            fee = _fee_reference([record], scope, asin, quote["selling_price"], quote["fulfillment"],
                                 now, shipping=quote["shipping_price"])
            if fee:
                expires = _timestamp(fee.get("expires_at"))
                fees[asin] = {**fee, "state": "observed" if expires and now < expires else "historical"}
            else:
                fees[asin] = {"state": "unavailable"}

    restrictions = {}
    if "restrictions" in jobs:
        record = results["restrictions"]
        for asin in jobs["restrictions"]["parameters"]["asins"]:
            component = (record.get("components") or {}).get("restrictions_" + asin) or {}
            evidence = _fresh_component(component, now)
            payload = (evidence or {}).get("payload") or {}
            rows = payload.get("restrictions")
            state = "unavailable"
            if evidence and isinstance(rows, list):
                state = "restricted" if rows else "no_reported_restriction"
            elif component.get("last_success"):
                state = "historical"
            restrictions[asin] = {"state": state, "observed_at": (evidence or {}).get("observed_at"),
                                  "evidence_id": (evidence or {}).get("source_evidence_id"),
                                  "expires_at": (evidence or {}).get("expires_at")}
    for group in groups:
        for item in group["references"]:
            item["fee"] = fees.get(item["asin"], {"state": "unqueried"})
            item["restriction"] = restrictions.get(item["asin"], {"state": "unqueried"})
    return {operation: {"job_id": job["job_id"], "status": job["status"]} for operation, job in jobs.items()}
