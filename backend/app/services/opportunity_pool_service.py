"""Read models for the keyword opportunity pool, derived from archived Amazon jobs."""
from datetime import datetime, timezone

from app.services.amazon_research_jobs import ResearchJobError
from app.services.market_opportunity_service import CATALOG_DISCOVERIES
from app.services.opportunity_discovery_jobs import opportunity_discovery_jobs


def catalog_job(queue, owner, job_id, *, tx=None):
    if tx is None:
        with queue.db.read() as read:
            return catalog_job(queue, owner, job_id, tx=read)
    row = tx.get(queue.namespace, job_id)
    if row is None or not queue._owns(tx, row.payload, owner):
        raise ResearchJobError("RESEARCH_JOB_NOT_FOUND", 404)
    job = row.payload
    queue._guard(job)
    if job["operation"] != "catalog_search" or job["scope"]["marketplace"] != "US" or job["parameters"].get("asins"):
        raise ResearchJobError("POOL_KEYWORD_JOB_REQUIRED", 422)
    public = queue.public(job)
    if public.get("error_code") == "DISCOVERY_EXPIRED":
        raise ResearchJobError("DISCOVERY_EXPIRED")
    if public["status"] != "succeeded" or not public.get("catalog") or job["phase"] != "finished":
        raise ResearchJobError("RESEARCH_RESULT_NOT_READY")
    result_id = public["catalog"]["result_id"]
    if result_id is None:
        return job, job["result"]
    archive = tx.get(CATALOG_DISCOVERIES, result_id)
    if archive is None or archive.payload["expires_at"] <= datetime.now(timezone.utc).isoformat():
        raise ResearchJobError("DISCOVERY_EXPIRED")
    result = archive.payload["result"]
    if result["scope"] != job["scope"]:
        raise ResearchJobError("DISCOVERY_SCOPE_MISMATCH")
    return job, result


def group_references(references):
    by_asin = {item["asin"]: item for item in references}
    # A single recorded parent can group variants. Ambiguous links stay independent.
    parents = {asin: set(item.get("parent_asins") or []) for asin, item in by_asin.items()}
    for asin, item in by_asin.items():
        for child in item.get("child_asins") or []:
            if child in parents and child != asin:
                parents[child].add(asin)
    groups = {}
    for asin, item in by_asin.items():
        links = parents[asin] - {asin}
        parent = next(iter(links)) if len(links) == 1 else None
        family = parent or (asin if item.get("child_asins") and not links else None)
        key = ("family", family) if family else ("asin", asin)
        groups.setdefault(key, []).append(item)

    result = []
    for (kind, key), items in groups.items():
        lead = next((item for item in items if item["asin"] == key), items[0])
        product_types = sorted({item["product_type"] for item in items if item.get("product_type")})
        reason = "Amazon 美国站目录在本次关键词抽样中返回了这些参考。"
        if kind == "family" and len(items) > 1:
            reason += f"目录关系显示这些参考属于同一变体家族（父 ASIN {key}）。"
        if product_types:
            reason += f"目录商品类型为 {' / '.join(product_types)}。"
        result.append({
            "id": f"{kind}:{key}", "title": lead.get("title") or lead["asin"], "reason": reason,
            "references": [{field: item.get(field) for field in (
                "asin", "title", "main_image_url", "observed_at", "source_evidence_id",
            )} for item in items],
            "missing": ["官方报价", "方向需求", "复购", "风险与成本"],
        })
    return result


def read_pool(owner, job_id, *, queue=None):
    queue = queue or opportunity_discovery_jobs
    job, result = catalog_job(queue, owner, job_id)
    references = result["references"]
    component = result["components"]["catalog_search"]
    evidence = component["last_success"]
    groups = group_references(references)
    return {
        "job_id": job_id, "query": job["scope"],
        "search_state": "candidates" if groups else "catalog_empty",
        "catalog_snapshot": {
            "result_id": job["catalog"]["result_id"], "observed_at": evidence["observed_at"],
            "source_evidence_id": evidence["source_evidence_id"], "cache_hit": component["cache_hit"],
            "sample_count": len(references), "page_size": job["parameters"]["page_size"],
            "has_next_page": bool((result.get("pagination") or {}).get("nextToken")),
        },
        "groups": groups,
    }
