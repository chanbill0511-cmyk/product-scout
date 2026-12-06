"""Durable, single-worker official-data jobs; network results precede binding.

The task ledger shares the selection database, but snapshots survive candidate
revision conflicts. A restarted worker interrupts begun work instead of replaying
unknown HTTP attempts. Only never-started queued work is eligible to run.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import uuid
from contextlib import suppress
from copy import deepcopy
from datetime import datetime, timezone

from app.core.selection_db import SelectionDB, RevisionConflict
from app.services.integration_runtime_service import (
    AMAZON_SP, RuntimeDenied, candidate_runtime_scope, scheduled_runtime_scope,
    operation_budget_scope, external_calls_disabled,
)

JOBS = "amazon_refresh_jobs"
REQUESTS = "amazon_refresh_job_requests"
TERMINAL = {"succeeded", "partial", "failed", "cancelled", "interrupted", "conflict"}
MAX_PENDING = 20
logger = logging.getLogger(__name__)


class OfficialJobError(RuntimeError):
    def __init__(self, code: str, status_code: int = 409):
        super().__init__(code)
        self.code, self.status_code = code, status_code


def _now():
    return datetime.now(timezone.utc).isoformat()


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _usable(result):
    if not result:
        return False
    return any(result.get(key) for key in ("catalog", "customer_feedback", "product_type_definition")) or any(
        component.get("last_success") for component in (result.get("components") or {}).values()
    )


def _progress(snapshot, attempts=0):
    components = snapshot.get("components") or {}
    expected = snapshot.get("expected_components") or [key for key, value in components.items() if value.get("requested")]
    states = [components.get(key, {}).get("status", "not_requested") for key in expected]
    return {
        "completed": sum(state not in {"running", "not_requested", "not_attempted"} for state in states),
        "total": len(expected), "available": sum(state in {"available", "empty"} for state in states),
        "failed": sum(state in {"failed", "forbidden", "rate_limited", "unsupported"} for state in states),
        "unresolved": sum(state == "unresolved" for state in states),
        "not_attempted": sum(state in {"not_requested", "not_attempted"} for state in states),
        "attempts_used": attempts,
    }


def _stopped_result(snapshot, code):
    """End pending component states without discarding any observed success."""
    if snapshot is None:
        return None
    result = deepcopy(snapshot)
    for component in (result.get("components") or {}).values():
        if component.get("requested") and component.get("status") in {"running", "not_attempted"}:
            was_running = component["status"] == "running"
            component["status"] = "failed" if was_running else "not_attempted"
            component["last_attempt"] = {"status": component["status"], "attempted_at": _now(),
                                         "attempted": None if was_running else False, "error_code": code}
    result["status"] = "partial" if _usable(result) else "unavailable"
    result["interruption_code"] = code
    return result


class AmazonRefreshJobs:
    namespace = JOBS

    def __init__(self, path=None, *, project_store=None, evidence_service=None, sp_client=None,
                 deadline_seconds=300, max_attempts=12):
        self.db = SelectionDB(path)
        self._project_store, self._evidence_service, self._sp_client = project_store, evidence_service, sp_client
        self.deadline_seconds, self.max_attempts = deadline_seconds, max_attempts
        self._runner = self._active = self._wake = None
        self._active_id = None
        self._lock_file = None
        self._stopping = False
        self._queues = []
        self._active_owner = None

    def register_queue(self, queue):
        """One process/file lock dispatches every persisted Amazon job family."""
        if queue in self._queues:
            return
        if self._runner is not None and not self._runner.done():
            raise RuntimeError("Register Amazon queues before starting the dispatcher")
        if queue is self or queue.namespace == self.namespace or any(item.namespace == queue.namespace for item in self._queues):
            raise ValueError("Duplicate Amazon queue namespace")
        if queue.db.path.resolve() != self.db.path.resolve():
            raise ValueError("Amazon queues must share the same durable database")
        self._queues.append(queue)

    def peek_queued(self):
        with self.db.read() as tx:
            rows = [row.payload for row in tx.jobs_in_state(JOBS, "queued")]
        return deepcopy(min(rows, key=lambda row: (row["created_at"], row["job_id"]))) if rows else None

    @property
    def projects(self):
        if self._project_store is None:
            from app.services.candidate_project_service import candidate_project_store
            return candidate_project_store
        return self._project_store

    @property
    def evidence(self):
        if self._evidence_service is None:
            from app.services.amazon_official_evidence_service import amazon_official_evidence_service
            return amazon_official_evidence_service
        return self._evidence_service

    @property
    def client(self):
        if self._sp_client is None:
            from app.integrations.sp_api import sp_api
            return sp_api
        return self._sp_client

    def _read(self, job_id):
        with self.db.read() as tx:
            row = tx.get(JOBS, job_id)
            return row.payload if row else None

    def _patch(self, job_id, **changes):
        with self.db.write() as tx:
            row = tx.get(JOBS, job_id)
            if row is None:
                raise OfficialJobError("JOB_NOT_FOUND", 404)
            data = {**row.payload, **deepcopy(changes), "updated_at": _now()}
            tx.replace(JOBS, job_id, data, expected_revision=row.revision, updated_at=data["updated_at"])
            return data

    def _public(self, data):
        view = {key: deepcopy(data.get(key)) for key in (
            "job_id", "project_id", "request_id", "status", "phase", "request", "progress",
            "error_code", "created_at", "updated_at", "finished_at", "result_available",
            "binding_status", "expected_revision", "cancel_requested", "trigger", "scope",
            "deadline_seconds", "max_attempts", "current_revision",
        )}
        if data.get("result") is not None:
            view["progress"] = _progress(data["result"], (data.get("progress") or {}).get("attempts_used", 0))
        return view

    def get(self, project_id, job_id):
        data = self._read(job_id)
        if data is None or data["project_id"] != project_id:
            raise OfficialJobError("JOB_NOT_FOUND", 404)
        return {"job": self._public(data), "result": deepcopy(data.get("result")),
                "project": self.projects.get(project_id) if data.get("binding_status") == "bound" else None}

    def list(self, project_id, limit=20):
        with self.db.read() as tx:
            rows = [row.payload for row in tx.list(JOBS) if row.payload["project_id"] == project_id]
        rows.sort(key=lambda row: (row["created_at"], row["job_id"]), reverse=True)
        return [self._public(row) for row in rows[:min(50, max(1, limit))]]

    def submit(self, project_id: str, expected_revision: int, request: dict, *, request_id: str,
               trigger="manual"):
        from app.services.candidate_project_service import project_evidence_scope
        if not request_id or len(request_id) > 200 or trigger not in {"manual", "import", "scheduled"}:
            raise OfficialJobError("INVALID_JOB_REQUEST", 422)
        submission = {key: value for key, value in request.items() if key != "request_id"}
        signature = _hash({"project_id": project_id, "revision": expected_revision, "request": submission, "trigger": trigger})
        request_key = _hash([project_id, request_id])
        request_record = {"project_id": project_id, "request_id": request_id, "expected_revision": expected_revision,
                          "submission": submission, "trigger": trigger, "signature": signature}
        # Check idempotency before candidate revision: successful completion may
        # already have advanced that revision while the original caller timed out.
        shared_db = self.projects.db.path.resolve() == self.db.path.resolve()
        with self.db.read() as tx:
            if shared_db and not tx.get("candidates", project_id):
                raise OfficialJobError("CANDIDATE_NOT_FOUND", 404)
            previous = tx.get(REQUESTS, request_key)
            if previous:
                if previous.payload["signature"] != signature:
                    raise OfficialJobError("JOB_REQUEST_CONFLICT")
                row = tx.get(JOBS, previous.payload["job_id"])
                if row is None:
                    raise OfficialJobError("JOB_LEDGER_INCONSISTENT", 503)
                return {"job": self._public(row.payload), "reused": True}
        project = self.projects.get(project_id)
        if project is None:
            raise OfficialJobError("CANDIDATE_NOT_FOUND", 404)
        if project["revision"] != expected_revision:
            raise RevisionConflict(expected_revision, project["revision"])
        market = str(project.get("target_market") or "US").upper()
        alias = project.get("seller_account_alias") or "default"
        if str(submission.get("marketplace") or market).strip().upper() != market or str(submission.get("seller_account_alias") or alias).strip() != alias:
            raise OfficialJobError("OFFICIAL_SCOPE_MISMATCH", 422)
        resolved = {"asin": str(submission.get("asin") or project.get("asin") or "").strip().upper(),
                    "browse_node_id": str(submission.get("browse_node_id") or "").strip(),
                    "product_type": str(submission.get("product_type") or "").strip(),
                    "marketplace": market, "seller_account_alias": alias,
                    "force_refresh": bool(submission.get("force_refresh", False))}
        if not resolved["asin"] and not resolved["browse_node_id"]:
            raise OfficialJobError("OFFICIAL_OBJECT_REQUIRED", 422)
        scope = project_evidence_scope(project)
        credential_scope = self.client.credential_scope
        fingerprint = _hash([project_id, expected_revision, scope, credential_scope, resolved, trigger])
        now, job_id = _now(), str(uuid.uuid4())
        data = {
            "job_id": job_id, "project_id": project_id, "request_id": request_id,
            "request": resolved, "scope": scope, "credential_scope": credential_scope,
            "input_hash": fingerprint, "expected_revision": expected_revision, "trigger": trigger,
            "status": "queued", "phase": "queued", "created_at": now, "updated_at": now,
            "finished_at": None, "error_code": None, "result": None, "result_available": False,
            "binding_status": "pending", "cancel_requested": False, "progress": _progress({}),
            "deadline_seconds": self.deadline_seconds, "max_attempts": self.max_attempts,
        }
        with self.db.write() as tx:
            owner = tx.get("candidates", project_id) if shared_db else None
            if shared_db and not owner:
                raise OfficialJobError("CANDIDATE_NOT_FOUND", 404)
            previous = tx.get(REQUESTS, request_key)
            if previous:
                if previous.payload["signature"] != signature:
                    raise OfficialJobError("JOB_REQUEST_CONFLICT")
                return {"job": self._public(tx.get(JOBS, previous.payload["job_id"]).payload), "reused": True}
            if owner and owner.revision != expected_revision:
                raise RevisionConflict(expected_revision, owner.revision)
            pending = [row.payload for row in tx.list(JOBS) if row.payload["status"] not in TERMINAL]
            active = next((row for row in pending if row["input_hash"] == fingerprint), None)
            if active:
                tx.insert(REQUESTS, request_key, {**request_record, "job_id": active["job_id"]}, created_at=now)
                return {"job": self._public(active), "reused": True}
            if len(pending) >= MAX_PENDING:
                raise OfficialJobError("JOB_QUEUE_FULL", 429)
            tx.insert(JOBS, job_id, data, created_at=now)
            tx.insert(REQUESTS, request_key, {**request_record, "job_id": job_id}, created_at=now)
        if self._wake is not None:
            self._wake.set()
        return {"job": self._public(data), "reused": False}

    def _claim(self, job_id=None):
        with self.db.write() as tx:
            rows = [row for row in tx.jobs_in_state(JOBS, "queued") if job_id is None or row.id == job_id]
            rows.sort(key=lambda row: (row.created_at, row.id))
            if not rows:
                return None
            row = rows[0]
            data = {**row.payload, "status": "running", "phase": "fetching", "updated_at": _now()}
            tx.replace(JOBS, row.id, data, expected_revision=row.revision, updated_at=data["updated_at"])
            return data

    def _enter_binding(self, job_id):
        with self.db.write() as tx:
            row = tx.get(JOBS, job_id)
            if row.payload.get("cancel_requested"):
                return False
            data = {**row.payload, "phase": "binding", "updated_at": _now()}
            tx.replace(JOBS, job_id, data, expected_revision=row.revision, updated_at=data["updated_at"])
            return True

    async def run_one(self, job_id=None):
        job = self._claim(job_id)
        if job is None:
            return None
        from app.integrations.sp_api import sp_api_error_code
        budget = None
        try:
            from app.services.candidate_project_service import project_evidence_scope
            current_project = self.projects.get(job["project_id"])
            if current_project is None:
                raise OfficialJobError("CANDIDATE_NOT_FOUND", 404)
            if project_evidence_scope(current_project) != job["scope"] or (current_project.get("seller_account_alias") or "default") != job["request"]["seller_account_alias"]:
                raise OfficialJobError("JOB_SCOPE_CHANGED")
            if self.client.credential_scope != job["credential_scope"]:
                raise OfficialJobError("JOB_CREDENTIALS_CHANGED")
            async def checkpoint(snapshot):
                current = self._read(job["job_id"])
                if current.get("cancel_requested"):
                    raise asyncio.CancelledError()
                if self.client.credential_scope != job["credential_scope"]:
                    raise OfficialJobError("JOB_CREDENTIALS_CHANGED")
                snapshot = deepcopy(snapshot)
                snapshot["job_id"] = job["job_id"]
                self._patch(job["job_id"], result=snapshot, result_available=True,
                            progress=_progress(snapshot, budget.used if budget else 0))
            scope_context = scheduled_runtime_scope if job["trigger"] == "scheduled" else candidate_runtime_scope
            with scope_context(job["project_id"]), operation_budget_scope(AMAZON_SP, job["max_attempts"], job_id=job["job_id"]) as budget:
                result = await asyncio.wait_for(
                    self.evidence.refresh(**job["request"], on_component=checkpoint), timeout=job["deadline_seconds"],
                )
            await checkpoint(result)
            if not _usable(result):
                self._patch(job["job_id"], status="failed", phase="finished", finished_at=_now(), error_code="OFFICIAL_DATA_UNAVAILABLE", binding_status="rejected")
            elif self._enter_binding(job["job_id"]):
                self.bind(job["project_id"], job["job_id"], job["expected_revision"], automatic=True)
            else:
                self._patch(job["job_id"], status="cancelled", phase="finished", finished_at=_now(), error_code="CANCELLED")
        except asyncio.CancelledError:
            current = self._read(job["job_id"])
            cancelled = current.get("cancel_requested", False)
            code = "CANCELLED" if cancelled else "PROCESS_INTERRUPTED"
            result = current.get("result") if current.get("phase") == "binding" else _stopped_result(current.get("result"), code)
            self._patch(job["job_id"], status="cancelled" if cancelled else "interrupted", phase="finished", finished_at=_now(),
                        error_code=code, result=result, progress=_progress(result or {}, budget.used if budget else 0))
            raise
        except Exception as exc:
            current = self._read(job["job_id"])
            code = exc.code if isinstance(exc, OfficialJobError) else "JOB_DEADLINE_EXCEEDED" if isinstance(exc, asyncio.TimeoutError) else sp_api_error_code(exc)
            known = isinstance(exc, (asyncio.TimeoutError, RuntimeDenied))
            result = current.get("result") if current.get("phase") == "binding" else _stopped_result(current.get("result"), code)
            self._patch(job["job_id"], status="partial" if known and _usable(current.get("result")) else "failed",
                        phase="finished", finished_at=_now(), error_code=code, result=result,
                        progress=_progress(result or {}, budget.used if budget else 0))
        return self.get(job["project_id"], job["job_id"])

    def bind(self, project_id, job_id, expected_revision, *, automatic=False):
        from app.services.candidate_project_service import project_evidence_scope, _already_attached_api_snapshot
        job = self._read(job_id)
        if not job or job["project_id"] != project_id:
            raise OfficialJobError("JOB_NOT_FOUND", 404)
        if not automatic and job["status"] not in TERMINAL:
            raise OfficialJobError("JOB_STILL_RUNNING")
        if not _usable(job.get("result")):
            raise OfficialJobError("JOB_NO_USABLE_RESULT", 422)
        project = self.projects.get(project_id)
        if project is None:
            raise OfficialJobError("CANDIDATE_NOT_FOUND", 404)
        # Candidate persistence may have committed before the worker crashed.
        # Exact archive identity is proof of that bind even if it set a new ASIN
        # or the user subsequently changed their current candidate/credentials.
        if _already_attached_api_snapshot(project, job["result"]):
            self._patch(job_id, status=job["status"] if job["status"] in {"cancelled", "interrupted"} else
                        "succeeded" if job["result"].get("status") == "complete" else "partial",
                        phase="finished", binding_status="bound", error_code=None,
                        current_revision=project["revision"], finished_at=job.get("finished_at") or _now())
            return self.get(project_id, job_id)
        if project_evidence_scope(project) != job["scope"] or (project.get("seller_account_alias") or "default") != job["request"]["seller_account_alias"]:
            raise OfficialJobError("JOB_SCOPE_CHANGED")
        if self.client.credential_scope != job["credential_scope"]:
            raise OfficialJobError("JOB_CREDENTIALS_CHANGED")
        try:
            updated = self.projects.add_amazon_api_snapshot(
                project_id, job["result"], generated_tasks=[],
                expected_revision=expected_revision, asin=job["request"]["asin"],
            )
        except RevisionConflict as exc:
            self._patch(job_id, status="conflict", phase="finished", binding_status="conflict",
                        error_code="REVISION_CONFLICT", current_revision=exc.current_revision, finished_at=_now())
            return self.get(project_id, job_id)
        status = job["status"] if job["status"] in {"cancelled", "interrupted"} else (
            "succeeded" if job["result"].get("status") == "complete" else "partial")
        self._patch(job_id, status=status, phase="finished", binding_status="bound", error_code=None,
                    current_revision=updated["revision"], finished_at=job.get("finished_at") or _now())
        return self.get(project_id, job_id)

    async def cancel(self, project_id, job_id):
        with self.db.write() as tx:
            row = tx.get(JOBS, job_id)
            if row is None or row.payload["project_id"] != project_id:
                raise OfficialJobError("JOB_NOT_FOUND", 404)
            job = row.payload
            accepted = job["status"] not in TERMINAL and job["phase"] != "binding"
            if accepted:
                job = {**job, "cancel_requested": True, "updated_at": _now()}
                if job["status"] == "queued":
                    job.update(status="cancelled", phase="finished", finished_at=_now(), error_code="CANCELLED")
                tx.replace(JOBS, job_id, job, expected_revision=row.revision, updated_at=job["updated_at"])
        if accepted and self._active_id == job_id and self._active is not None:
            self._active.cancel()
            with suppress(asyncio.CancelledError):
                await self._active
        return {**self.get(project_id, job_id), "cancelled": accepted}

    def recover_interrupted(self):
        """Call only after exclusive worker ownership was established."""
        with self.db.write() as tx:
            for row in tx.list(JOBS):
                if row.payload["status"] == "running":
                    data = {**row.payload, "status": "interrupted", "phase": "finished", "error_code": "PROCESS_INTERRUPTED", "updated_at": _now(), "finished_at": _now()}
                    # A complete final checkpoint is immutable and can already
                    # be attached. Only fetching-phase partials need state repair.
                    if row.payload.get("phase") != "binding":
                        data["result"] = _stopped_result(data.get("result"), "PROCESS_INTERRUPTED")
                        data["progress"] = _progress(data.get("result") or {}, (data.get("progress") or {}).get("attempts_used", 0))
                    tx.replace(JOBS, row.id, data, expected_revision=row.revision, updated_at=data["updated_at"])

    async def start(self):
        if external_calls_disabled():
            return False
        if self._runner is not None and not self._runner.done():
            return True
        import fcntl
        self.db.path.parent.mkdir(parents=True, exist_ok=True)
        handle = os.fdopen(os.open(str(self.db.path) + ".amazon-jobs.lock", os.O_RDWR | os.O_CREAT, 0o600), "a+")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            return False
        self._lock_file = handle
        try:
            await asyncio.to_thread(self.db.prepare_job_index)
            self.recover_interrupted()
            for queue in self._queues:
                queue.recover_interrupted()
        except Exception:
            handle.close()
            self._lock_file = None
            raise
        self._stopping, self._wake = False, asyncio.Event()
        for queue in self._queues:
            queue._wake = self._wake
        self._runner = asyncio.create_task(self._loop())
        return True

    async def _loop(self):
        while not self._stopping:
            try:
                queued = []
                for owner in [self, *self._queues]:
                    pending = await asyncio.to_thread(owner.peek_queued)
                    if pending:
                        queued.append((owner, pending))
                queued.sort(key=lambda entry: (entry[1]["created_at"], entry[1]["job_id"], entry[0].namespace))
            except Exception as exc:
                logger.error("Official job queue temporarily unavailable: %s", type(exc).__name__)
                await asyncio.sleep(1)
                continue
            if not queued:
                self._wake.clear()
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), timeout=1)
                continue
            owner, pending = queued[0]
            self._active_owner = owner
            self._active_id = pending["job_id"]
            self._active = asyncio.create_task(owner.run_one(self._active_id))
            owner._active_id, owner._active = self._active_id, self._active
            try:
                await self._active
            except asyncio.CancelledError:
                if self._stopping:
                    break
            except Exception as exc:
                # Leave the durable state for restart recovery; never replay a
                # started job merely because publication/storage failed.
                logger.error("Official job interrupted before final publication: %s", type(exc).__name__)
            finally:
                owner._active_id, owner._active = None, None
                self._active_id, self._active = None, None
                self._active_owner = None

    async def stop(self):
        self._stopping = True
        if self._wake is not None:
            self._wake.set()
        if self._active is not None:
            self._active.cancel()
        if self._runner is not None:
            with suppress(asyncio.CancelledError):
                await self._runner
        if self._lock_file is not None:
            import fcntl
            fcntl.flock(self._lock_file, fcntl.LOCK_UN)
            self._lock_file.close()
            self._lock_file = None


amazon_refresh_jobs = AmazonRefreshJobs()
