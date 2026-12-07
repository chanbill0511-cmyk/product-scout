"""Independent manual follow-up and evidence-based recommendation history."""
from datetime import timedelta
from typing import Literal
from pydantic import Field

from app.schemas.opportunity import RequestIdentity
from app.services.opportunity_decision import DEMAND_MAX_AGE, _timestamp, build_opportunity_decision

FollowStatus = Literal["pending_inquiry", "pending_quote", "pending_sample", "pending_review", "watch", "closed"]


class FollowUpWrite(RequestIdentity):
    status: FollowStatus
    reason: str = Field(min_length=2, max_length=1000)


REASONS = {
    "SCENARIO_UNKNOWN": "尚未说明商品的使用场景",
    "DEMAND_UNVERIFIED": "缺少有效的近期需求依据",
    "DEMAND_NOT_SUPPORTED": "最近一条有效需求记录为零",
    "DEMAND_TREND_MISSING": "只有单品购买徽标，仍缺少连续需求数据",
    "REFERENCES_MISSING": "尚未选取当前范围的直接竞品",
    "COMPETITOR_PRICE_MISSING": "直接竞品缺少有效的近期报价",
    "CONCEPT_MISSING": "需要定义产品规格和销售单位",
    "SOURCE_MISSING": "当前方案尚未关联货源",
    "QUOTE_UNCONFIRMED": "尚未核对当前方案的供应商书面报价",
    "REVIEW_CANDIDATE": "当前研究步骤已完成，可进入候选复核，打样仍需单独审核",
}


def defaults(value, created_at):
    # An unassigned legacy record has no invented operator or judgment.
    value.setdefault("follow_up", {"status": "pending_review", "reason": "", "updated_at": created_at})
    value.setdefault("decision_history", [])


def record_system(value, decision, at, revision, trigger):
    history = value["decision_history"]
    previous = next((item for item in reversed(history) if item["kind"] == "automatic"), {})
    status, step = decision["status"], decision["next_step"]
    if (previous.get("status"), previous.get("next_step")) == (status, step):
        return
    reason = REASONS.get(step, "依据当前研究资料重新评估")
    if status == "archived":
        reason = "机会已归档，暂停推进。" + reason
    elif value.get("status") == "watch":
        reason = "机会已设为观察。" + reason
    elif decision["demand"]["state"] == "historical" and step == "DEMAND_UNVERIFIED":
        reason = "需求依据已超过 30 天，需要更新"
    history.append({"kind": "automatic", "status": status, "next_step": step,
        "previous_status": previous.get("status"), "previous_step": previous.get("next_step"),
        "reason": reason, "at": at, "revision": revision, "trigger": trigger})


def elapsed_changes(value, now):
    """Reconstruct expiry transitions without updating a document during a read.

    Derived events are carried into the next committed revision. Reopening the
    same version yields the same event times, even if no one was online then.
    """
    history = value["decision_history"]
    if not history:
        return
    # A cover refresh or a candidate conversion may update the document without
    # changing the recommendation. Use the last assessed instant, not the cover.
    since = _timestamp(value.get("decision_checked_at") or value["updated_at"])
    previous_expiry = next((_timestamp(event["at"]) for event in reversed(history) if event["trigger"] == "expiry"), None)
    if previous_expiry and since:
        since = max(since, previous_expiry)
    deadlines = set()
    for evidence in value.get("demand_evidence", []):
        if (evidence.get("scope") == value["research_scope"]
                and (evidence.get("is_demand_evidence") or evidence.get("source") == "amazon_badge")
                and (date := _timestamp(evidence.get("captured_at")))):
            deadlines.add(date + DEMAND_MAX_AGE + timedelta(microseconds=1))
    for research in value.get("research_results", []):
        if research.get("scope") != value["research_scope"] or research.get("operation") != "pricing":
            continue
        component = (research.get("components") or {}).get("competitive_summary") or {}
        if expiry := _timestamp((component.get("last_success") or {}).get("expires_at")):
            deadlines.add(expiry)
    for moment in sorted(t for t in deadlines if since and since < t <= now):
        record_system(value, build_opportunity_decision(value, now=moment), moment.isoformat(),
                      value["revision"], "expiry")


def record_written_state(payload, revision, created_at, now, trigger):
    from app.core.selection_db import Document
    from app.services.market_opportunity_service import OPPORTUNITIES, opportunity_from_document
    defaults(payload, created_at)
    doc = Document(OPPORTUNITIES, payload["opportunity_id"], revision, payload, created_at, now)
    view = opportunity_from_document(doc, include_decision=False)
    decision = build_opportunity_decision(view, now=_timestamp(now))
    record_system(payload, decision, now, revision, trigger)
    payload["decision_checked_at"] = now
