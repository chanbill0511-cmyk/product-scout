"""Opt-in, project-scoped Amazon feedback refresh."""
import asyncio
import logging
from contextlib import suppress
from datetime import datetime, timedelta, timezone

from app.services.integration_runtime_service import AMAZON_SP, integration_runtime, scheduled_runtime_scope

logger = logging.getLogger("productscout.scheduler")
_amazon_feedback_task = None


def _feedback_is_due(snapshot: dict, now: datetime) -> bool:
    feedback = snapshot.get("customer_feedback")
    if not feedback:
        return False
    raw = feedback.get("next_refresh_at") or snapshot.get("captured_at")
    try:
        due_at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if due_at.utcoffset() is None:
            return False
    except (TypeError, ValueError):
        return False
    if not feedback.get("next_refresh_at"):
        due_at += timedelta(days=7)
    return due_at <= now


async def refresh_due_amazon_feedback() -> dict:
    from app.integrations.sp_api import sp_api_error_code
    from app.services.amazon_refresh_jobs import amazon_refresh_jobs
    from app.services.candidate_project_service import candidate_project_store, project_evidence_scope

    result = {"due": [], "queued": [], "refreshed": [], "conflicts": [], "errors": []}
    policy = integration_runtime.policy(AMAZON_SP)
    if not (policy["enabled"] and policy["scheduled_enabled"] and policy["daily_limit"]):
        return result
    now = datetime.now(timezone.utc)
    for project_id in policy["scheduled_project_ids"]:
        project = candidate_project_store.get(project_id)
        if not project:
            continue
        official = project.get("amazon_official") or {}
        active_id = official.get("active_api_snapshot_id")
        scope = project_evidence_scope(project)
        alias = project.get("seller_account_alias") or "default"
        latest = next((
            item for item in official.get("api_snapshots") or []
            if item.get("snapshot_id") == active_id and item.get("candidate_scope") == scope
            and item.get("marketplace") == scope["marketplace"] and (item.get("seller_account_alias") or "default") == alias
        ), None)
        if not latest or not _feedback_is_due(latest, now):
            continue
        result["due"].append(project_id)
        try:
            with scheduled_runtime_scope(project_id):
                integration_runtime.check_enabled(AMAZON_SP)
                queued = amazon_refresh_jobs.submit(project_id, project["revision"], {
                    "asin": latest.get("asin") or project.get("asin") or "",
                    "marketplace": scope["marketplace"], "seller_account_alias": alias,
                    "browse_node_id": latest.get("browse_node_id") or "",
                    "product_type": latest.get("product_type") or "", "force_refresh": False,
                }, request_id=f"scheduled:{project_id}:{int(now.timestamp()) // (6 * 3600)}:{project['revision']}", trigger="scheduled")
            result["queued"].append({"project_id": project_id, "job_id": queued["job"]["job_id"], "reused": queued["reused"]})
        except Exception as exc:
            result["errors"].append({"project_id": project_id, "code": sp_api_error_code(exc)})
    return result


async def run_amazon_feedback_monitor(interval_hours: int = 6):
    await asyncio.sleep(300)
    while True:
        try:
            result = await refresh_due_amazon_feedback()
            if result["due"]:
                logger.info(
                    "Amazon feedback scheduled due=%d queued=%d conflicts=%d errors=%d",
                    len(result["due"]), len(result["queued"]), len(result["conflicts"]), len(result["errors"]),
                )
        except Exception:
            logger.exception("Amazon feedback schedule failed")
        await asyncio.sleep(max(1, interval_hours) * 3600)


def start_amazon_feedback_monitor(interval_hours: int = 6):
    global _amazon_feedback_task
    if _amazon_feedback_task is None or _amazon_feedback_task.done():
        _amazon_feedback_task = asyncio.create_task(run_amazon_feedback_monitor(interval_hours))
        return True
    return False


async def stop_monitor():
    if _amazon_feedback_task is not None and not _amazon_feedback_task.done():
        _amazon_feedback_task.cancel()
        with suppress(asyncio.CancelledError):
            await _amazon_feedback_task
