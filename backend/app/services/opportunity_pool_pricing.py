"""Freeze the selected rows of an official pricing batch in an opportunity."""
from copy import deepcopy
from datetime import datetime, timezone
import uuid

from app.services.amazon_market_research_service import digest
from app.services.opportunity_decision import pricing_response_rows, _timestamp


def attach_pool_pricing(value, queue, catalog, selection, selected_asins, scope, *, tx):
    ids = [*selection.get("pricing_jobs", [])]
    if selection.get("pricing_job_id"):
        ids.append(selection["pricing_job_id"])
    changed = False
    for job_id in dict.fromkeys(ids):
        changed = _attach_snapshot(value, queue, catalog, job_id, selected_asins, scope, tx=tx) or changed
    return changed


def _attach_snapshot(value, queue, catalog, pricing_job_id, selected_asins, scope, *, tx):
    job = queue.pricing_result(catalog, pricing_job_id, tx=tx)
    from app.services.opportunity_discovery_jobs import pricing_records
    changed = False
    for result in reversed(pricing_records(job)):
        changed = _attach_result(value, catalog, job, result, selected_asins, scope) or changed
    return changed


def _attach_result(value, catalog, job, result, selected_asins, scope):
    pricing_job_id = job["job_id"]
    component = (result.get("components") or {}).get("competitive_summary") or {}
    success = component.get("last_success") or {}
    observed = _timestamp(success.get("observed_at"))
    if (result.get("scope") != catalog["scope"] or component.get("marketplace") != "US"
            or component.get("status") not in {"available", "partial"} or not observed
            or observed > datetime.now(timezone.utc)):
        return False
    already_saved = {
        asin for snapshot in value["research_results"]
        if snapshot.get("scope") == scope
        and (snapshot.get("pool_pricing_origin") or {}).get("job_id") == pricing_job_id
        for asin in snapshot.get("reference_asins", [])
    }
    requested = (set(selected_asins) & set(job["parameters"]["asins"])) - already_saved
    selected = {asin: response for asin, response, prices in pricing_response_rows(component, requested) if prices}
    if not selected:
        return False

    # Keep the exact selected response rows. The derived envelope has its own
    # payload hash and retains the original batch hash as provenance.
    payload = {"responses": [deepcopy(selected[asin]) for asin in sorted(selected)]}
    payload_hash = digest(payload)
    indices = list(range(len(selected)))
    evidence = {**success, "payload": payload, "payload_hash": payload_hash,
                "evidence_version": payload_hash, "valid_result_indices": indices}
    scoped_component = {**component, "inputs": {"asins": sorted(selected)}, "status": "available",
                        "last_success": evidence, "last_response": evidence, "last_attempt": None,
                        "valid_result_indices": indices}
    snapshot = {
        **result, "snapshot_id": str(uuid.uuid4()), "scope": scope, "status": "complete", "observed_at": success["observed_at"],
        "components": {"competitive_summary": scoped_component}, "reference_asins": sorted(selected),
        "pool_pricing_origin": {"job_id": pricing_job_id, "snapshot_id": result["snapshot_id"],
                                "payload_hash": success["payload_hash"], "status": job["status"]},
    }
    value["research_results"].append(snapshot)
    return True
