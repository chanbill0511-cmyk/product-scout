"""Owner-scoped cloud review research with durable checkpoints and reports."""

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import fcntl
from hashlib import sha256
import json
import logging
from uuid import uuid4

from app.core.selection_db import SelectionDB
from app.integrations.ai_provider import deepseek_config
from app.services.integration_runtime_service import external_calls_disabled
from app.services.review_report_analysis import aggregate, batches, classify_batch, sample_statistics, synthesize

PREVIEWS = "cloud_review_previews"
JOBS = "cloud_review_jobs"
RESULTS = "cloud_review_reports"
ACTIVE = {"queued", "running"}
RETRYABLE = {"failed", "partial", "interrupted", "cancelled"}
logger = logging.getLogger(__name__)


class ReviewReportError(RuntimeError):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code, self.status = code, status


def now():
    return datetime.now(timezone.utc).isoformat()


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _credential(config):
    return _digest([config.model, config.api_base, config.api_key])


def _owned(tx, table, ident, owner):
    row = tx.get(table, ident)
    if row is None or row.payload["owner"] != owner:
        raise ReviewReportError("REVIEW_REPORT_NOT_FOUND", 404)
    return row


def _public(job):
    keys = ("job_id", "subject", "model", "status", "phase", "created_at", "error", "report_id", "analyzed", "total")
    return {**{key: job[key] for key in keys}, "versions": job.get("versions", [])}


class CloudReviewReports:
    def __init__(self, db=None):
        self.db = db or SelectionDB()
        self.worker = None
        self.lock = None
        self.wake = None

    def preview(self, owner, subject, imported, question):
        if not imported["samples"]:
            return imported
        stamp = now()
        expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        # Keep only the normalized snapshot. Source files and upstream reviewer IDs are not retained.
        frozen = {key: imported[key] for key in ("received", "duplicates", "rejected", "samples")}
        record = {"owner": owner, "subject": subject, "data": frozen, "question": question, "expires": expires}
        preview_id = _digest([owner, subject, frozen, question])
        with self.db.write() as tx:
            for row in tx.list(PREVIEWS):
                if row.payload["expires"] <= stamp:
                    tx.delete(PREVIEWS, row.id)
            if not tx.get(PREVIEWS, preview_id):
                tx.insert(PREVIEWS, preview_id, record, created_at=stamp)
        return {**imported, "preview_id": preview_id, "question": question,
                "statistics": sample_statistics(frozen["samples"])}

    def submit(self, owner, preview_id, config, validate_subject):
        stamp = now()
        with self.db.write() as tx:
            preview = _owned(tx, PREVIEWS, preview_id, owner).payload
            # Subject resolution is done before the write (it opens a separate read connection).
            if preview["subject"] != validate_subject:
                raise ReviewReportError("REVIEW_SUBJECT_CHANGED")
            job_id = _digest([preview_id, _credential(config)])[:32]
            existing = tx.get(JOBS, job_id)
            if existing:
                return _public(existing.payload)
            if preview["expires"] <= stamp:
                raise ReviewReportError("REVIEW_PREVIEW_EXPIRED")
            if sum(row.payload["status"] in ACTIVE for row in tx.list(JOBS)) >= 10:
                raise ReviewReportError("REVIEW_QUEUE_FULL", 429)
            data = preview["data"]
            job = {"owner": owner, "subject": preview["subject"], "data": data, "question": preview["question"],
                   "preview_id": preview_id, "model": config.model, "credential": _credential(config), "created_at": stamp,
                   "job_id": job_id, "status": "queued", "phase": "waiting", "error": None, "report_id": None,
                   "completed": {}, "analyzed": 0, "total": len(data["samples"])}
            tx.insert(JOBS, job_id, job, created_at=stamp)
        if self.wake:
            self.wake.set()
        return _public(job)

    def preview_subject(self, owner, preview_id):
        with self.db.read() as tx:
            return _owned(tx, PREVIEWS, preview_id, owner).payload["subject"]

    def list(self, owner, subject):
        with self.db.read() as tx:
            return [_public(row.payload) for row in tx.list(JOBS)
                    if row.payload["owner"] == owner and row.payload["subject"] == subject][:30]

    def get(self, owner, job_id):
        with self.db.read() as tx:
            return _public(_owned(tx, JOBS, job_id, owner).payload)

    def report(self, owner, report_id):
        with self.db.read() as tx:
            data = _owned(tx, RESULTS, report_id, owner).payload
            return {key: value for key, value in data.items() if key != "owner"}

    def retry(self, owner, job_id, config, subject):
        with self.db.write() as tx:
            row = _owned(tx, JOBS, job_id, owner)
            job = row.payload
            if job["subject"] != subject:
                raise ReviewReportError("REVIEW_SUBJECT_CHANGED")
            if _credential(config) != job["credential"]:
                raise ReviewReportError("REVIEW_CREDENTIAL_CHANGED")
            if job["status"] not in RETRYABLE:
                return _public(job)
            job.update(status="queued", phase="waiting", error=None)
            tx.replace(JOBS, job_id, job, expected_revision=row.revision, updated_at=now())
        if self.wake:
            self.wake.set()
        return _public(job)

    def cancel(self, owner, job_id):
        with self.db.write() as tx:
            row = _owned(tx, JOBS, job_id, owner)
            job = row.payload
            if job["status"] in ACTIVE:
                job.update(status="cancelled", phase="complete")
                tx.replace(JOBS, job_id, job, expected_revision=row.revision, updated_at=now())
            return _public(job)

    def _patch_running(self, job_id, **changes):
        with self.db.write() as tx:
            row = tx.get(JOBS, job_id)
            if row.payload["status"] != "running":
                return False
            tx.replace(JOBS, job_id, {**row.payload, **changes}, expected_revision=row.revision, updated_at=now())
            return True

    def _claim(self):
        with self.db.write() as tx:
            row = next((row for row in reversed(tx.list(JOBS)) if row.payload["status"] == "queued"), None)
            if not row:
                return None
            return tx.replace(JOBS, row.id, {**row.payload, "status": "running", "phase": "classify"},
                              expected_revision=row.revision, updated_at=now()).payload

    def _config(self, job):
        config = deepseek_config()
        if external_calls_disabled() or not config.api_key or _credential(config) != job["credential"]:
            raise ReviewReportError("REVIEW_CREDENTIAL_CHANGED")
        return config

    async def process_one(self):
        job = self._claim()
        if not job:
            return False
        job_id = job["job_id"]
        data = job["data"]
        completed = job["completed"]
        failures = 0
        try:
            for sequence, batch in enumerate(batches(data["samples"])):
                key = str(sequence)
                if key in completed:
                    continue
                if not self._patch_running(job_id, phase="classify"):
                    return True
                config = self._config(job)
                try:
                    completed[key] = await classify_batch(batch, config)
                except Exception as exc:
                    logger.warning("review_classification_failed job=%s batch=%s kind=%s", job_id, key, type(exc).__name__)
                    failures += 1
                    continue
                if not self._patch_running(job_id, completed=completed, analyzed=sum(map(len, completed.values()))):
                    return True
            labels = [entry for index in sorted(completed, key=int) for entry in completed[index]]
            if not labels:
                self._patch_running(job_id, status="failed", phase="complete", error="REVIEW_BATCH_FAILED")
                return True
            if not self._patch_running(job_id, phase="synthesize"):
                return True
            stats = aggregate(data["samples"], labels)
            findings, error = [], "REVIEW_BATCH_PARTIAL" if failures else None
            config = self._config(job)
            try:
                findings = await synthesize(labels, stats, job["question"], config)
            except Exception as exc:
                logger.warning("review_synthesis_failed job=%s kind=%s", job_id, type(exc).__name__)
                error = "REVIEW_SYNTHESIS_FAILED"
            self._publish(job, stats, findings, len(labels), error)
        except asyncio.CancelledError:
            self._patch_running(job_id, status="interrupted", phase="complete", error="REVIEW_INTERRUPTED")
            raise
        except ReviewReportError as exc:
            self._patch_running(job_id, status="interrupted", phase="complete", error=exc.code)
        return True

    def _publish(self, job, stats, findings, count, error):
        stamp, ident = now(), uuid4().hex
        source = job["data"]
        report = {"owner": job["owner"], "id": ident, "job_id": job["job_id"], "subject": job["subject"],
                  "schema": 1, "created_at": stamp, "model": job["model"], "input_id": job["preview_id"],
                  "question": job["question"], "received": source["received"], "duplicates": source["duplicates"],
                  "rejected_count": len(source["rejected"]), "total": job["total"], "analyzed": count,
                  "sample_statistics": sample_statistics(source["samples"]), "analysis": stats, "findings": findings,
                  "samples": source["samples"], "status": "partial" if error else "succeeded", "error": error}
        with self.db.write() as tx:
            row = tx.get(JOBS, job["job_id"])
            if row.payload["status"] != "running":
                return
            tx.insert(RESULTS, ident, report, created_at=stamp)
            tx.replace(JOBS, row.id, {**row.payload, "status": report["status"], "phase": "complete",
                       "error": error, "report_id": ident,
                       "versions": [*row.payload.get("versions", []), {"id": ident, "date": stamp, "status": report["status"]}]}, expected_revision=row.revision, updated_at=stamp)

    async def _run(self):
        while True:
            try:
                self.wake.clear()
                if await self.process_one():
                    continue
            except Exception as exc:
                logger.error("review_report_worker_error kind=%s", type(exc).__name__)
                with suppress(Exception):
                    self._interrupt_running()
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.wake.wait(), timeout=2)

    def _interrupt_running(self):
        with self.db.write() as tx:
            for row in tx.list(JOBS):
                if row.payload["status"] == "running":
                    tx.replace(JOBS, row.id, {**row.payload, "status": "interrupted", "phase": "complete",
                               "error": "REVIEW_INTERRUPTED"}, expected_revision=row.revision, updated_at=now())

    async def start(self):
        if self.worker and not self.worker.done():
            return
        self.db.path.parent.mkdir(parents=True, exist_ok=True)
        lock = open(str(self.db.path) + ".cloud-review.lock", "a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            return
        try:
            self._interrupt_running()
            self.lock = lock
            self.wake = asyncio.Event()
            self.worker = asyncio.create_task(self._run())
        except BaseException:
            lock.close()
            raise

    async def stop(self):
        if self.worker:
            self.worker.cancel()
            with suppress(asyncio.CancelledError):
                await self.worker
        if self.lock:
            self.lock.close()
        self.worker = self.wake = self.lock = None


cloud_review_reports = CloudReviewReports()
