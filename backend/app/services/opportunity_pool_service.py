"""Read models for the keyword opportunity pool, derived from archived Amazon jobs."""
from calendar import monthrange
from datetime import datetime, timezone
import re

from app.services.amazon_market_research_service import digest
from app.services.market_import_service import MarketImportStore
from app.services.market_opportunity_service import _key
from app.services.opportunity_decision import DEMAND_MAX_AGE, US_MARKETPLACE_ID, _number, _price_observations, _timestamp
from app.services.opportunity_discovery_jobs import opportunity_discovery_jobs

DEMAND_METRICS = {"SEARCH_VOLUME", "UNITS_SOLD", "CONVERSION_RATE"}
CM_PER_UNIT = {"centimeters": 1, "centimeter": 1, "cm": 1, "millimeters": .1, "mm": .1,
               "inches": 2.54, "inch": 2.54, "in": 2.54}


def _demand_observations(queue, scope, opportunity, now):
    observations = {}
    for report in MarketImportStore(queue.db.path).list(scope["marketplace"], scope["keyword"]):
        for metric in report["available_metrics"]:
            if _key(metric.get("keyword")) != scope["keyword"] or report.get("data_mode") != "observed":
                continue
            identity = f'{report["import_id"]}:{metric["metric_id"]}'
            observations[identity] = {
                **metric, "evidence_id": identity, "import_id": report["import_id"],
                "source_declaration": report["source_declaration"], "source_reference": report["source_reference"],
                "captured_at": report["captured_at"],
            }
    if opportunity:
        current = opportunity["research_scope"]
        if all(current.get(key) == value for key, value in scope.items()):
            for item in opportunity["demand_evidence"]:
                if item.get("scope") != current or not item.get("is_demand_evidence"):
                    continue
                metric = item.get("metric_snapshot") or {}
                report = item.get("import_snapshot") or {}
                import_id, metric_id = item.get("import_id"), metric.get("metric_id")
                identity = f"{import_id}:{metric_id}" if import_id and metric_id else item["evidence_id"]
                observations.setdefault(identity, {
                    **{key: item.get(key) for key in ("metric", "value", "period", "captured_at", "source_reference", "source_type")},
                    "evidence_id": identity, "import_id": item.get("import_id"), "unit": metric.get("unit"),
                    "source_declaration": report.get("source_declaration") or "USER_DECLARED_MANUAL_OBSERVATION",
                })

    latest = {}
    for item in observations.values():
        period = item.get("period")
        captured = _timestamp(item.get("captured_at"))
        if (item.get("metric") not in DEMAND_METRICS or item.get("source_type") != "OBSERVED"
                or not _number(item.get("value")) or not period or not item.get("source_reference")
                or not captured or captured > now):
            continue
        # Monthly rows can be older than the report containing them. Use the
        # earlier of the declared data cutoff and the row's own period end.
        cutoff = captured
        monthly = re.fullmatch(r"([1-9][0-9]{3})-(0[1-9]|1[0-2])", period)
        if monthly:
            year, month = map(int, monthly.groups())
            if (year, month) > (captured.year, captured.month):
                continue
            cutoff = min(captured, datetime(year, month, monthrange(year, month)[1], 23, 59, 59, tzinfo=timezone.utc))
        else:
            dates = re.findall(r"[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}", period)
            if dates:
                start, end = _timestamp(dates[0]), _timestamp(dates[-1])
                if not start or not end or start > end or start.date() > captured.date():
                    continue
                cutoff = min(captured, end.replace(hour=23, minute=59, second=59))
        state = "historical" if now - cutoff > DEMAND_MAX_AGE else "positive" if item["value"] > 0 else "zero"
        order = (cutoff, captured)
        metric = item["metric"]
        if metric not in latest or order > latest[metric][0]:
            latest[metric] = (order, {**item, "state": state, "data_cutoff": cutoff.isoformat()})
    return [latest[key][1] for key in sorted(latest)]


def _pool_prices(queue, catalog_job, pricing_job_id, asins, now):
    if not pricing_job_id:
        return {asin: {"state": "unqueried"} for asin in asins}
    job = queue.pricing_result(catalog_job, pricing_job_id)
    result = job.get("result") or {}
    requested = set(job["parameters"]["asins"]).intersection(asins)
    prices = _price_observations([result], catalog_job["scope"], set(asins), now, include_offer_points=True)
    component = (result.get("components") or {}).get("competitive_summary") or {}
    response = component.get("last_response") or component.get("last_success") or {}
    rejected = {}
    for entry in (response.get("payload") or {}).get("responses") or []:
        request = entry.get("request") or {}
        body = entry.get("body") or {}
        asin = request.get("asin") or body.get("asin")
        market = request.get("marketplaceId") or body.get("marketplaceId")
        code = (entry.get("status") or {}).get("statusCode")
        if (asin in requested and market == US_MARKETPLACE_ID and body.get("asin", asin) == asin
                and body.get("marketplaceId", market) == market and type(code) is int and code != 200):
            rejected[asin] = f"HTTP_{code}"
    for asin in requested:
        price = prices[asin]
        if price["state"] in {"unavailable", "unqueried"}:
            error = rejected.get(asin) or job.get("error_code") or (component.get("last_attempt") or {}).get("error_code")
            price.update(state="unavailable", error_code=error)
    return prices


def _us_record(entries):
    return next((entry for entry in entries if isinstance(entry, dict)
                 and entry.get("marketplaceId") == US_MARKETPLACE_ID), {}) if isinstance(entries, list) else {}


def _record(value):
    return value if isinstance(value, dict) else {}


def _catalog_specs(item):
    summary = _us_record(item.get("summaries"))
    classification = _record(summary.get("browseClassification"))
    if not classification.get("classificationId"):
        classifications = _us_record(item.get("classifications")).get("classifications") or []
        classification = _record(classifications[0]) if isinstance(classifications, list) and len(classifications) == 1 else {}

    item_dimensions = _record(_us_record(item.get("dimensions")).get("item"))
    dimensions = {}
    for axis in ("length", "width", "height"):
        entry = _record(item_dimensions.get(axis))
        factor = CM_PER_UNIT.get(_key(entry.get("unit")))
        size = entry.get("value")
        if factor and _number(size) and 0 < size < 1e6:
            dimensions[axis] = round(size * factor, 2)

    count = summary.get("packageQuantity")
    def label(value):
        return value.strip() if isinstance(value, str) and value.strip() else None

    return {"classification_id": label(classification.get("classificationId")),
            "classification": label(classification.get("displayName")), "style": label(summary.get("style")),
            "package_quantity": count if type(count) is int and count > 0 else None,
            "item_dimensions_cm": dimensions}


def group_references(references, catalog_items):
    by_asin = {item["asin"]: item for item in references}
    specs = {item["asin"]: _catalog_specs(item) for item in catalog_items if item["asin"] in by_asin}
    # Collapse only confirmed catalog variations before testing shared form.
    parents = {asin: set(item.get("parent_asins") or []) for asin, item in by_asin.items()}
    for asin, item in by_asin.items():
        for child in item.get("child_asins") or []:
            if child in parents and child != asin:
                parents[child].add(asin)
    families = {}
    for asin, item in by_asin.items():
        links = parents[asin] - {asin}
        parent = next(iter(links)) if len(links) == 1 else None
        family = parent or (asin if item.get("child_asins") and not links else None)
        key = ("family", family) if family else ("asin", asin)
        families.setdefault(key, []).append(item)

    directions = {}
    for (kind, key), items in families.items():
        # Use agreement across observed saleable variants. A parent-only listing or
        # a missing/conflicting style should not group unrelated listings.
        variants = [item for item in items if item.get("variation_role") != "parent"]
        keys = {(item.get("product_type"), specs[item["asin"]]["classification_id"],
                 _key(specs[item["asin"]]["style"])) for item in variants}
        signature = next(iter(keys)) if len(keys) == 1 else ()
        direction = ("form", digest(signature)[:24]) if signature and all(signature) else (kind, key)
        directions.setdefault(direction, []).append((kind, key, items))

    result = []
    for (kind, key), members in directions.items():
        items = [item for _, _, family_items in members for item in family_items]
        lead = next((item for item in items if item.get("variation_role") != "parent"), items[0])
        profile = specs[lead["asin"]]
        product_types = sorted({item["product_type"] for item in items if item.get("product_type")})
        title = lead.get("title") or lead["asin"]
        reason = "Amazon 美国站目录在本次关键词抽样中返回了这些参考。"
        if kind == "form":
            title = " · ".join(filter(None, (profile["classification"], profile["style"])))
            reason = "目录商品类型、分类及款式字段一致，可作为同形态的研究样本。"
        elif kind == "family" and len(items) > 1:
            reason += f"目录关系显示这些参考属于同一变体家族（父 ASIN {key}）。"
        if product_types:
            reason += f"目录商品类型为 {' / '.join(product_types)}。"
        result.append({
            "id": f"{kind}:{key}", "kind": kind, "title": title, "lead_asin": lead["asin"], "reason": reason,
            "independent_samples": len(members),
            "references": [
                {**{field: item.get(field) for field in (
                    "asin", "title", "main_image_url", "observed_at", "source_evidence_id",
                )}, "family_key": f"{sample_kind}:{sample_id}",
                 "is_parent": item.get("variation_role") == "parent", "spec": specs[item["asin"]]}
                for sample_kind, sample_id, family_items in members for item in family_items
            ],
            "missing": ["方向需求", "复购", "风险与成本"],
        })
    return result


def read_pool(owner, job_id, *, pricing_job_id=None, opportunity_id=None, queue=None, now=None):
    queue = queue or opportunity_discovery_jobs
    job, result = queue.keyword_catalog(owner, job_id)
    references = result["references"]
    component = result["components"]["catalog_search"]
    evidence = component["last_success"]
    groups = group_references(references, evidence["payload"]["items"])
    now = now or datetime.now(timezone.utc)
    prices = _pool_prices(queue, job, pricing_job_id, [item["asin"] for item in references], now)
    for group in groups:
        for item in group["references"]:
            item["price"] = prices[item["asin"]]
    opportunity = queue.store.get(opportunity_id) if opportunity_id else None
    context = None
    if opportunity:
        current = opportunity["research_scope"]
        context = {
            "opportunity_id": opportunity["opportunity_id"], "keyword": opportunity["keyword"],
            "revision": opportunity["revision"], "status": opportunity["status"],
            "matches_query": all(current.get(key) == value for key, value in job["scope"].items()),
        }
    return {
        "job_id": job_id, "pricing_job_id": pricing_job_id, "query": job["scope"],
        "search_state": "candidates" if groups else "catalog_empty",
        "catalog_snapshot": {
            "result_id": job["catalog"]["result_id"], "observed_at": evidence["observed_at"],
            "source_evidence_id": evidence["source_evidence_id"], "cache_hit": component["cache_hit"],
            "sample_count": len(references), "page_size": job["parameters"]["page_size"],
            "has_next_page": bool((result.get("pagination") or {}).get("nextToken")),
        },
        "groups": groups,
        "demand": _demand_observations(queue, job["scope"], opportunity, now),
        "opportunity": context,
    }
