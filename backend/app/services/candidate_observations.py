"""Compare frozen candidate reference prices with later comparable observations."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.services.market_opportunity_service import OPPORTUNITIES, find_concept_version, opportunity_research_scope
from app.services.opportunity_concept_analysis import comparable_concept_asins
from app.services.opportunity_decision import _number, _price_observations, _timestamp


MINIMUM_REFERENCE_PRICE_DROP = Decimal("0.10")


def reference_price_changes(project, opportunity, *, now):
    origin = project.get("opportunity_origin") or {}
    economics = project.get("concept_economics") or {}
    if not opportunity or economics.get("state") != "current" or opportunity.get("status") == "archived":
        return []
    scope = opportunity_research_scope(opportunity)
    version_id = origin.get("concept_version_id")
    version = find_concept_version(opportunity, version_id)
    if (scope != origin.get("opportunity_scope") or not version
            or not any(item.get("current_version_id") == version_id for item in opportunity["concepts"])):
        return []
    if opportunity.get("fulfillment") != economics.get("fulfillment"):
        return []
    comparable = comparable_concept_asins(opportunity, version, scope)
    current = _price_observations(opportunity["research_results"], scope, comparable, now)
    changes = []
    for previous in economics.get("prices") or []:
        asin = previous["asin"]
        recent = current.get(asin) or {}
        before, after = previous.get("price_min_usd"), recent.get("price_min_usd")
        old_at, new_at = _timestamp(previous.get("observed_at")), _timestamp(recent.get("observed_at"))
        if (recent.get("state") not in {"observed", "historical"} or recent.get("refresh_failed")
                or not old_at or not new_at or new_at <= old_at
                or not previous.get("snapshot_id") or not recent.get("snapshot_id")
                or not _number(before) or before <= 0 or not _number(after)):
            continue
        ratio = (Decimal(str(before)) - Decimal(str(after))) / Decimal(str(before))
        if ratio >= MINIMUM_REFERENCE_PRICE_DROP:
            changes.append({
                "asin": asin, "opportunity_id": origin["opportunity_id"],
                "before": before, "after": after, "drop_pct": round(float(ratio) * 100, 1),
                "after_status": recent["state"],
                "before_at": previous["observed_at"], "after_at": recent["observed_at"],
                "before_snapshot_id": previous["snapshot_id"], "after_snapshot_id": recent["snapshot_id"],
            })
    return changes


def collect_price_changes(store, projects, *, now):
    targets = [project for project in projects if (project.get("opportunity_origin") or {}).get("opportunity_id")
               and (project.get("concept_economics") or {}).get("state") == "current"]
    if not targets:
        return {}
    with store.db.read() as tx:
        origins = {identity: tx.get(OPPORTUNITIES, identity)
                   for identity in {project["opportunity_origin"]["opportunity_id"] for project in targets}}
    result = {}
    for project in targets:
        row = origins[project["opportunity_origin"]["opportunity_id"]]
        changes = reference_price_changes(project, row.payload if row else None, now=now)
        if changes:
            result[project["project_id"]] = changes
    return result


def supplier_quote_expiry(project, *, now=None):
    assessment = project.get("system_assessment") or {}
    freshness = (((assessment.get("evidence_gate") or {}).get("checks") or {}).get("supplier_freshness") or {})
    captured_at = _timestamp(freshness.get("captured_at"))
    if not captured_at:
        return None
    due = captured_at + timedelta(days=30)
    if due >= (now or datetime.now(timezone.utc)):
        return None
    return {"quoted_at": captured_at.isoformat(), "due_at": due.isoformat(),
            "basis": "供应商确认报价有效期 30 天"}
