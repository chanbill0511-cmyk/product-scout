"""Read-only daily actions projected from saved candidate evidence and work."""
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from app.services.candidate_project_service import DEFAULT_REVIEW_TIMEZONE, candidate_project_store, candidate_review_schedule
from app.services.candidate_change_service import build_evidence_digest
from app.services.candidate_decision_brief import decision_review_reasons
from app.services.candidate_observations import collect_price_changes, supplier_quote_expiry


ACTIVE_TASK_STATUSES = {"PENDING", "IN_PROGRESS"}
DEFAULT_TODAY_TIMEZONE = DEFAULT_REVIEW_TIMEZONE
PRIORITY_ORDER = {"blocked": 0, "overdue": 1, "due": 2, "normal": 3}
GAP_GROUPS = {
    "amazon_demand": "market",
    "amazon_gap_or_competition": "market",
    "supplier_match": "supply",
    "supplier_freshness": "supply",
    "formal_cost": "economics",
    "pessimistic_profit": "economics",
    "cost_freshness": "economics",
    "cash_pressure": "economics",
    "return_risk_review": "qc",
    "risk_review": "risk",
}
GAP_DESTINATIONS = {
    "cockpit": ("cockpit", None, "核对候选评估"),
    "market": ("amazon", "market-binding", "补充市场证据"),
    "supply": ("supply", "supplier-confirmations", "核对规格与供应商报价"),
    "economics": ("profit-risk", "profit-scenarios", "核对利润与首单预算"),
    "risk": ("profit-risk", "risk-review", "补充风险核验"),
    "qc": ("execution", None, "完成验货核验"),
}


def _timestamp(value) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.utcoffset() is not None else None


def _deadline(due_at: Optional[datetime], now: datetime) -> tuple[Optional[str], bool, str]:
    if due_at is None:
        return None, False, "normal"
    overdue = due_at < now.astimezone(timezone.utc)
    priority = "overdue" if overdue else "due" if due_at.astimezone(now.tzinfo).date() == now.date() else "normal"
    return due_at.isoformat(), overdue, priority


def _base_item(project: dict, suffix: str, kind: str, title: str) -> dict:
    return {
        "id": f"{project['project_id']}:{suffix}",
        "kind": kind,
        "project_id": project["project_id"],
        "project_name": project["name"],
        "revision": project["revision"],
        "title": title,
        "reasons": [],
        "due_at": None,
        "overdue": False,
        "priority": "normal",
    }


def _sort_key(item: dict) -> tuple:
    return (PRIORITY_ORDER[item["priority"]], item["due_at"] or "9999", item["id"])


def _active_tasks(project: dict) -> list[dict]:
    official = project.get("amazon_official") or {}
    gate = (project.get("system_assessment") or {}).get("evidence_gate") or {}
    snapshot_keys = ("active_opportunity_snapshot_id", "active_api_snapshot_id")
    active_sources = {gate[key] for key in snapshot_keys if gate.get(key) and gate[key] == official.get(key)}
    return [
        task for task in project.get("tasks") or []
        if task.get("task_id") and task.get("status") in ACTIVE_TASK_STATUSES
        and (not task.get("generated") or (task.get("details") or {}).get("source_snapshot_id") in active_sources)
    ]


def _task_item(project: dict, task: dict, now: datetime) -> dict:
    task_id = task["task_id"]
    raw_due_at = task.get("due_at")
    due_at, overdue, priority = _deadline(_timestamp(raw_due_at), now)
    item = _base_item(project, f"task:{task_id}", "task", task.get("title") or "候选执行任务")
    item.update({
        "reasons": [{"key": "task", "status": task["status"], "label": task.get("title") or "候选执行任务"}],
        "due_at": due_at,
        "overdue": overdue,
        "priority": priority,
        "destination": {"workspace": "execution", "task_id": task_id},
    })
    if raw_due_at is not None and due_at is None:
        item["deadline_warning"] = f"旧截止时间缺少有效时区，请确认并重新设置（{raw_due_at}）"
    return item


def _reason(gap: dict) -> dict:
    return {field: gap[field] for field in ("key", "status", "label")}


def _review_items(project: dict, now: datetime) -> list[dict]:
    items = []
    for review in candidate_review_schedule(project, now=now, display_zone=now.tzinfo):
        status = review["status"]
        if status not in {"due", "overdue"}:
            continue
        launch_id = review["launch_id"]
        horizon = review["horizon_days"]
        title = f"完成上架后 {horizon} 天复盘"
        item = _base_item(project, f"review:{launch_id}:{horizon}", "review", title)
        item.update({
            "reasons": [{"key": f"review_{horizon}", "status": status, "label": title}],
            "due_at": review["due_at"],
            "overdue": status == "overdue",
            "priority": status,
            "destination": {"workspace": "review", "launch_id": launch_id, "horizon": horizon},
        })
        items.append(item)
    return items


def _project_queue(project: dict, now: datetime, market_changes=()) -> list[dict]:
    assessment = project.get("system_assessment") or {}
    gaps = assessment.get("readiness_gaps") or []
    user_decision = (project.get("user_decision") or {}).get("decision")
    paused = user_decision in {"WATCH", "REJECT"}
    committed = project.get("workflow_stage") in {"PURCHASE", "LAUNCHED", "REVIEWED"}
    real_tasks = []
    for task in _active_tasks(project):
        item = _task_item(project, task, now)
        if not paused or item["priority"] in {"due", "overdue"}:
            real_tasks.append((item, task.get("action_key")))
    items = [item for item, _ in real_tasks]
    blockers = assessment.get("hard_blockers") or []
    if blockers and (not paused or committed):
        blocker = _base_item(project, "blocker", "blocker", "处理候选硬阻断")
        anchor = "profit-scenarios" if set(blockers) == {"基准场景利润率为负"} else "risk-review"
        blocker.update({
            "reasons": [{"key": "hard_blocker", "status": "failed", "label": label} for label in blockers],
            "priority": "blocked",
            "destination": {"workspace": "profit-risk", "anchor": anchor},
        })
        items.append(blocker)

    evidence_gate = assessment.get("evidence_gate") or {}
    conflicts = evidence_gate.get("conflicts") or []
    grouped = {}
    for gap in gaps:
        if gap["key"] == "hard_blocker":
            continue
        group = GAP_GROUPS.get(gap["key"], "cockpit")
        if gap["key"] == "evidence_conflicts":
            group = "economics" if any(item.get("type") == "SUPPLIER_QUOTE_MISMATCH" for item in conflicts) else "market"
        if paused and not (committed and group in {"risk", "qc"}):
            continue
        reason = _reason(gap)
        if gap["key"] == "supplier_freshness" and gap["status"] == "failed":
            expiry = supplier_quote_expiry(project, now=now)
            if expiry:
                label = expiry["due_at"][:10]
                reason["label"] = f"供应商报价超过 30 天有效期（UTC {label} 到期）"
        grouped.setdefault(group, []).append(reason)
    return_risk_check = (evidence_gate.get("checks") or {}).get("return_risk_review") or {}
    for group, reasons in grouped.items():
        action_key = f"gate:{group}"
        return_task_ids = set(return_risk_check.get("task_ids") or []) if group == "qc" else set()
        matched = [
            item for item, task_key in real_tasks
            if task_key == action_key or item["destination"]["task_id"] in return_task_ids
        ]
        if matched:
            min(matched, key=_sort_key)["reasons"].extend(reasons)
            continue
        workspace, anchor, title = GAP_DESTINATIONS[group]
        destination = {"workspace": workspace}
        if anchor:
            destination["anchor"] = anchor
        item = _base_item(project, action_key, "gate_gap", title)
        item.update(reasons=reasons, destination=destination, action_key=action_key)
        items.append(item)
    items.extend(_review_items(project, now))
    if not paused or committed:
        summaries = project.get("evidence_summaries") or []
        baseline = summaries[-1].get("digest") or {} if summaries else {}
        reasons = decision_review_reasons(baseline, build_evidence_digest(project)) if baseline.get("scope") else []
        reasons.extend({
            "key": f"market_price:{change['asin']}", "status": "changed",
            "label": f"Amazon {change['asin']} 报价下限由 USD {change['before']:.2f} 降至 {change['after']:.2f}（{change['after_at'][:10]}）",
        } for change in market_changes[:3])
        if reasons:
            review = _base_item(project, "evidence-review", "evidence_review", "复核选品依据变化")
            review.update(reasons=reasons, destination={"workspace": "cockpit", "anchor": "evidence-changes"})
            items.append(review)
    return items


def build_today_workbench(
    projects: list[dict], *, now: Optional[datetime] = None, local_zone: Optional[ZoneInfo] = None, price_changes=None,
) -> dict:
    local_zone = local_zone or ZoneInfo(DEFAULT_TODAY_TIMEZONE)
    as_of = (now or datetime.now(timezone.utc)).astimezone(local_zone)
    queue = sorted((item for project in projects
                    for item in _project_queue(project, as_of, (price_changes or {}).get(project["project_id"], ()))), key=_sort_key)
    recent = sorted(projects, key=lambda project: (project.get("updated_at") or "", project["project_id"]), reverse=True)
    return {
        "as_of": as_of.isoformat(),
        "timezone": local_zone.key,
        "summary": {
            "projects": len(projects),
            "queue_items": len(queue),
            "blocked_projects": sum(
                bool((project.get("system_assessment") or {}).get("hard_blockers")) for project in projects
            ),
            "active_tasks": sum(len(_active_tasks(project)) for project in projects),
            "due_reviews": sum(item["kind"] == "review" for item in queue),
            "overdue_items": sum(item["overdue"] for item in queue),
        },
        "queue": queue,
        "recent_projects": [
            {
                **{field: project.get(field) for field in (
                    "project_id", "name", "keyword", "revision", "updated_at", "workflow_stage",
                )},
                "decision": (project.get("system_assessment") or {}).get("decision"),
            }
            for project in recent[:8]
        ],
    }


def load_today_workbench(local_zone: ZoneInfo) -> dict:
    projects = candidate_project_store.list_projects()
    now = datetime.now(timezone.utc)
    return build_today_workbench(projects, now=now, local_zone=local_zone,
                                 price_changes=collect_price_changes(candidate_project_store, projects, now=now))
