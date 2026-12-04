"""Reversible deletion for opportunities and candidates, sharing the selection DB transaction."""
from datetime import datetime, timezone
import hashlib
import json

from app.core.selection_db import PURGED_SELECTION, TRASHED_AT, RevisionConflict, SelectionDB

NAMESPACES = {"opportunities": "market_opportunities", "candidates": "candidates"}
OPPORTUNITIES = NAMESPACES["opportunities"]
CANDIDATES = NAMESPACES["candidates"]
JOBS = {
    OPPORTUNITIES: ("opportunity_research_jobs", "opportunity_id"),
    CANDIDATES: ("amazon_refresh_jobs", "project_id"),
}
OWNED = {
    OPPORTUNITIES: {
        "market_opportunity_requests": "opportunity_id",
        "opportunity_research_jobs": "opportunity_id",
        "opportunity_research_requests": "opportunity_id",
        "opportunity_candidate_requests": "opportunity_id",
        "opportunity_candidate_reuse_requests": "opportunity_id",
    },
    CANDIDATES: {
        "candidate_source_index": "project_id",
        "candidate_research_index": "project_id",
        "amazon_refresh_jobs": "project_id",
        "amazon_refresh_job_requests": "project_id",
        "candidate_summary_requests": "project_id",
    },
}


class TrashError(ValueError):
    def __init__(self, code, message, status=409):
        self.code, self.status = code, status
        super().__init__(message)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _trashed(tx):
    return [(kind, row) for kind, namespace in NAMESPACES.items()
            for row in tx.list(namespace, include_trashed=True) if TRASHED_AT in row.payload]


def _token(rows):
    identities = sorted((kind, row.id, row.revision) for kind, row in rows)
    return hashlib.sha256(json.dumps(identities).encode()).hexdigest()


def trash_status(tx, namespace, identity):
    """Use only after the ordinary read has established the record is unavailable."""
    if tx.get(namespace, identity, include_trashed=True):
        return "trashed"
    if tx.get(PURGED_SELECTION, f"{namespace}:{identity}"):
        return "purged"
    return None


class SelectionTrash:
    def __init__(self, path=None):
        self.db = SelectionDB(path)

    def move(self, kind, identity, revision, *, restore=False):
        namespace = NAMESPACES[kind]
        with self.db.write() as tx:
            row = tx.get(namespace, identity, include_trashed=True)
            if row is None:
                raise TrashError("RECORD_NOT_FOUND", "记录不存在或已清空", 404)
            if row.revision != revision:
                raise RevisionConflict(revision, row.revision)
            in_trash = TRASHED_AT in row.payload
            if in_trash == (not restore):
                return
            payload = dict(row.payload)
            if restore:
                payload.pop(TRASHED_AT)
            else:
                jobs, owner_key = JOBS[namespace]
                if any(job.payload.get(owner_key) == identity and (job.payload.get("status") in {"queued", "running"} or job.payload.get("phase") == "binding")
                       for job in tx.list(jobs)):
                    raise TrashError("BACKGROUND_JOB_ACTIVE", "该记录有官方研究任务正在排队或执行，请取消或完成任务后删除")
                if namespace == CANDIDATES and any(
                    request.payload.get("project_id") == identity and request.payload.get("status") == "pending"
                    and (request.payload.get("pending_until") or "") > _now()
                    for request in tx.list("candidate_summary_requests")
                ):
                    raise TrashError("BACKGROUND_JOB_ACTIVE", "该候选正在生成证据摘要，请稍后删除")
                payload[TRASHED_AT] = _now()
            tx.replace(namespace, identity, payload, expected_revision=revision, updated_at=row.updated_at)

    def list(self):
        from app.services.market_opportunity_service import opportunity_from_document

        with self.db.read() as tx:
            rows = _trashed(tx)
        entries = []
        for kind, row in rows:
            name = row.payload.get("name")
            if kind == "opportunities":
                display = opportunity_from_document(row, include_decision=False)["presentation"]
                name = display["name_zh"] or row.payload["keyword"]
            entries.append({
                "kind": kind, "id": row.id, "revision": row.revision,
                "name": name, "deleted_at": row.payload[TRASHED_AT],
            })
        return {"records": sorted(entries, key=lambda item: item["deleted_at"], reverse=True), "token": _token(rows)}

    def empty(self, token):
        with self.db.write() as tx:
            rows = _trashed(tx)
            if token != _token(rows):
                raise TrashError("TRASH_CHANGED", "回收站内容已更新，请重新确认清空范围")
            now = _now()
            for kind, row in rows:
                namespace = NAMESPACES[kind]
                if namespace == OPPORTUNITIES:
                    links = [{"counterpart_id": item["project_id"], "conversion_id": item["conversion_id"]}
                             for item in row.payload.get("conversions", [])]
                else:
                    links = [{"counterpart_id": item["opportunity_id"], "conversion_id": item["conversion_id"]}
                             for item in [row.payload.get("opportunity_origin"), *row.payload.get("opportunity_origin_history", [])] if item]
                tx.insert(PURGED_SELECTION, f"{namespace}:{row.id}", {"links": links}, created_at=now)
                tx.delete(namespace, row.id)
            for kind, namespace in NAMESPACES.items():
                removed = {row.id for row_kind, row in rows if row_kind == kind}
                if not removed:
                    continue
                for owned, owner_key in OWNED[namespace].items():
                    for row in tx.list(owned):
                        if row.payload.get(owner_key) in removed:
                            if owned == "market_opportunity_requests" and row.payload.get("operation") == "create":
                                tx.insert(PURGED_SELECTION, f"create:{row.id}", {}, created_at=now)
                            tx.delete(owned, row.id)
            candidate_ids = {row.id for kind, row in rows if kind == "candidates"}
            if candidate_ids:
                for row in tx.list("integration_attempts"):
                    if row.id.startswith("result:") and row.payload.get("project_id") in candidate_ids:
                        tx.delete(row.namespace, row.id)
            return len(rows)
