"""Local policy and durable accounting for explicitly enabled integrations."""
from __future__ import annotations

import asyncio
import os
import uuid
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import httpx

from app.core.selection_db import DocumentTransaction, RevisionConflict, SelectionDB


AMAZON_SP = "amazon_sp"
SCRAPER_1688 = "scraper_1688"
CANDIDATE_SUMMARY_AI = "candidate_summary_ai"
CANDIDATE_SUMMARY_AI_SCOPE = "candidate_summary_http.v1"
PROVIDERS = (AMAZON_SP, SCRAPER_1688, CANDIDATE_SUMMARY_AI)
BUDGETED_PROVIDERS = {AMAZON_SP, CANDIDATE_SUMMARY_AI}
POLICIES = "integration_policies"
ATTEMPTS = "integration_attempts"
CATALOG_TRACKS = "amazon_catalog_tracks"
LEASE_SECONDS = 90
REQUEST_TIMEOUT_SECONDS = 40
_TRIGGER = ContextVar("integration_trigger", default=("manual", None))
_OPERATION_BUDGET = ContextVar("integration_operation_budget", default=None)
_CATALOG_TRACK = ContextVar("amazon_catalog_track", default=None)


def external_calls_disabled() -> bool:
    """Process-only recovery guard; never edits restored policy or quota facts."""
    return os.getenv("PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS", "").strip().lower() in {"1", "true", "yes"}


@dataclass
class OperationBudget:
    provider: str
    limit: int
    job_id: Optional[str] = None
    used: int = 0


@contextmanager
def operation_budget_scope(provider: str, max_attempts: int, *, job_id: Optional[str] = None):
    """A job's ceiling supplements, and never replaces, the durable daily cap."""
    if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or max_attempts < 1:
        raise ValueError("Invalid operation attempt limit")
    budget = OperationBudget(provider, max_attempts, job_id)
    token = _OPERATION_BUDGET.set(budget)
    try:
        yield budget
    finally:
        _OPERATION_BUDGET.reset(token)


class RuntimeDenied(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@contextmanager
def scheduled_runtime_scope(project_id: str):
    token = _TRIGGER.set(("scheduled", project_id))
    try:
        yield
    finally:
        _TRIGGER.reset(token)


@contextmanager
def catalog_tracking_runtime_scope(track_id: str, run_id: str):
    trigger = _TRIGGER.set(("catalog_tracking", None))
    track = _CATALOG_TRACK.set((track_id, run_id))
    try:
        yield
    finally:
        _CATALOG_TRACK.reset(track)
        _TRIGGER.reset(trigger)


@contextmanager
def candidate_runtime_scope(project_id: str):
    token = _TRIGGER.set(("manual", project_id))
    try:
        yield
    finally:
        _TRIGGER.reset(token)


@dataclass
class Attempt:
    attempt_id: str
    http_status: Optional[int] = None
    verification_scope: Optional[str] = None
    verification_marketplace: Optional[str] = None
    verification_operation: Optional[str] = None
    verification_entity_type: Optional[str] = None
    verification_entity_id: Optional[str] = None
    error_code: Optional[str] = None

    async def send(self, request):
        response = await asyncio.wait_for(request, timeout=REQUEST_TIMEOUT_SECONDS)
        self.http_status = response.status_code
        response.raise_for_status()
        return response


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _row(tx: DocumentTransaction, namespace: str, key: str) -> dict:
    document = tx.get(namespace, key)
    return document.payload if document else {}


def _put(tx: DocumentTransaction, namespace: str, key: str, payload: dict, now: str):
    previous = tx.get(namespace, key)
    if previous:
        return tx.replace(namespace, key, payload, expected_revision=previous.revision, updated_at=now)
    return tx.insert(namespace, key, payload, created_at=now)


def _policy(tx: DocumentTransaction, provider: str) -> dict:
    document = tx.get(POLICIES, provider)
    return {
        "enabled": False, "daily_limit": 0 if provider in BUDGETED_PROVIDERS else None,
        "scheduled_enabled": False, "scheduled_project_ids": [],
        **(document.payload if document else {}), "revision": document.revision if document else 0,
    }


def _counter_id(provider: str, day: str) -> str:
    return f"budget:{provider}:{day}"


def _state_id(provider: str) -> str:
    return f"state:{provider}"


def _attempt_id(value: str) -> str:
    return f"attempt:{value}"


def _public_attempt(attempt: dict, now: str) -> Optional[dict]:
    if not attempt:
        return None
    value = {key: attempt.get(key) for key in (
        "attempt_id", "provider", "operation", "trigger", "status", "started_at", "finished_at", "http_status", "error_code",
        "project_id", "marketplace", "job_id", "verified_operation", "entity_type", "entity_id",
    )}
    if value["status"] == "running" and attempt["lease_until"] <= now:
        value.update(status="interrupted", finished_at=attempt["lease_until"], error_code="LEASE_EXPIRED")
    return value


class IntegrationRuntime:
    def __init__(self, path=None, *, clock: Callable[[], datetime] = _now):
        self.db = SelectionDB(path)
        self.clock = clock

    def policy(self, provider: str) -> dict:
        with self.db.read() as tx:
            return _policy(tx, provider)

    def update_policy(self, provider: str, changes: dict, *, expected_revision: int) -> dict:
        with self.db.write() as tx:
            policy = _policy(tx, provider)
            revision = policy.pop("revision")
            if revision != expected_revision:
                raise RevisionConflict(expected_revision, revision)
            if not changes or all(policy.get(key) == value for key, value in changes.items()):
                return {**policy, "revision": revision}
            policy.update(changes)
            if policy["scheduled_enabled"] and not policy["scheduled_project_ids"]:
                raise ValueError("定时刷新须指定候选项目")
            saved = _put(tx, POLICIES, provider, policy, self.clock().astimezone(timezone.utc).isoformat())
            return {**saved.payload, "revision": saved.revision}

    def _view(self, tx, provider: str, *, configured: bool, verification_scope: Optional[str], now: datetime) -> dict:
        policy = _policy(tx, provider)
        day = now.date().isoformat()
        state = _row(tx, ATTEMPTS, _state_id(provider))
        verification = state.get("verification") if configured and state.get("verification_scope") == verification_scope else None
        if provider in BUDGETED_PROVIDERS:
            used = _row(tx, ATTEMPTS, _counter_id(provider, day)).get("used", 0)
            budget = {"day_utc": day, "unit": "http_attempts", "used": used, "remaining": max(0, policy["daily_limit"] - used)}
        else:
            budget = None
        last = _public_attempt(
            _row(tx, ATTEMPTS, _attempt_id(state["last_attempt_id"])) if state.get("last_attempt_id") else {},
            now.isoformat(),
        )
        last_business_id = state.get("last_business_attempt_id")
        last_business = _public_attempt(_row(tx, ATTEMPTS, _attempt_id(last_business_id)), now.isoformat()) if last_business_id else None
        capability = "verified" if verification else "configured_unverified" if configured else "unconfigured"
        if verification and any(
            row and row["status"] in {"failed", "interrupted"} and row["started_at"] >= verification["at"]
            for row in (last, last_business)
        ):
            capability = "degraded"
        return {
            "provider": provider, "configured": configured,
            "capability": capability,
            "verification": verification, "policy": policy, "budget": budget,
            "last_attempt": last,
        }

    def status(self, configurations: dict) -> dict:
        now = self.clock().astimezone(timezone.utc)
        with self.db.read() as tx:
            return {
                "day_utc": now.date().isoformat(),
                "providers": [
                    self._view(tx, provider, configured=configurations[provider][0], verification_scope=configurations[provider][1], now=now)
                    for provider in PROVIDERS
                ],
            }

    def history(self, provider: Optional[str], limit: int) -> list[dict]:
        now = self.clock().astimezone(timezone.utc).isoformat()
        with self.db.read() as tx:
            attempts = [
                _public_attempt(item.payload, now)
                for item in tx.list(ATTEMPTS)
                if item.id.startswith("attempt:") and (provider is None or item.payload["provider"] == provider)
            ]
        return sorted(attempts, key=lambda attempt: (attempt["started_at"], attempt["attempt_id"]), reverse=True)[:limit]

    def save_detached_result(self, project_id: str, expected_revision: int, snapshot: dict) -> str:
        result_id = str(uuid.uuid4())
        now = self.clock().astimezone(timezone.utc).isoformat()
        with self.db.write() as tx:
            tx.insert(ATTEMPTS, f"result:{result_id}", {
                "result_id": result_id, "provider": AMAZON_SP, "project_id": project_id, "expected_revision": expected_revision,
                "reason": "REVISION_CONFLICT", "snapshot": snapshot,
            }, created_at=now)
        return result_id

    def detached_results(self, limit: int) -> list[dict]:
        with self.db.read() as tx:
            return [
                {**{key: value for key, value in item.payload.items() if key != "snapshot"}, "created_at": item.created_at}
                for item in tx.list(ATTEMPTS) if item.id.startswith("result:")
            ][:limit]

    def detached_result(self, result_id: str) -> Optional[dict]:
        with self.db.read() as tx:
            item = tx.get(ATTEMPTS, f"result:{result_id}")
            return {**item.payload, "created_at": item.created_at} if item else None

    @staticmethod
    def _allow(policy: dict, *, provider: str, tx: DocumentTransaction) -> None:
        if external_calls_disabled():
            raise RuntimeDenied("INTEGRATION_SESSION_DISABLED", "恢复会话已禁止外部调用，原许可和额度保持不变", 423)
        if not policy["enabled"]:
            raise RuntimeDenied("INTEGRATION_DISABLED", "外部调用已关闭；可继续使用本地历史数据", 423)
        trigger, project_id = _TRIGGER.get()
        if trigger == "scheduled" and (
            provider != AMAZON_SP or not policy["scheduled_enabled"] or project_id not in policy["scheduled_project_ids"]
        ):
            raise RuntimeDenied("INTEGRATION_SCHEDULE_SCOPE", "候选不在已启用的定时刷新范围", 423)
        if trigger == "catalog_tracking":
            track_id, run_id = _CATALOG_TRACK.get() or ("", "")
            track = _row(tx, CATALOG_TRACKS, track_id)
            if provider != AMAZON_SP or not track.get("enabled") or not run_id or track.get("run_id") != run_id:
                raise RuntimeDenied("CATALOG_TRACKING_PAUSED", "此 ASIN 的定时跟踪已暂停", 423)

    def check_enabled(self, provider: str) -> None:
        with self.db.read() as tx:
            self._allow(_policy(tx, provider), provider=provider, tx=tx)

    def _begin(self, provider: str, operation: str, marketplace: Optional[str]) -> Attempt:
        with self.db.write() as tx:
            now = self.clock().astimezone(timezone.utc)
            timestamp = now.isoformat()
            policy = _policy(tx, provider)
            self._allow(policy, provider=provider, tx=tx)
            day = now.date().isoformat()
            if provider in BUDGETED_PROVIDERS:
                counter = _counter_id(provider, day)
                used = _row(tx, ATTEMPTS, counter).get("used", 0)
                if used >= policy["daily_limit"]:
                    raise RuntimeDenied("INTEGRATION_BUDGET_EXHAUSTED", "UTC 当日 HTTP 尝试额度已用完", 429)

            state_key = _state_id(provider)
            state = _row(tx, ATTEMPTS, state_key)
            active = _row(tx, ATTEMPTS, _attempt_id(state["last_attempt_id"])) if state.get("last_attempt_id") else {}
            if active.get("status") == "running":
                if active["lease_until"] > timestamp:
                    raise RuntimeDenied("INTEGRATION_BUSY", "已有外部请求执行中，请稍后再试", 429)
                expired = _public_attempt(active, timestamp)
                _put(tx, ATTEMPTS, _attempt_id(active["attempt_id"]), expired, timestamp)

            attempt = Attempt(str(uuid.uuid4()))
            trigger, project_id = _TRIGGER.get()
            tx.insert(ATTEMPTS, _attempt_id(attempt.attempt_id), {
                "attempt_id": attempt.attempt_id, "provider": provider, "operation": operation, "trigger": trigger,
                "project_id": project_id, "marketplace": marketplace,
                "job_id": getattr(_OPERATION_BUDGET.get(), "job_id", None),
                "status": "running", "started_at": timestamp, "finished_at": None, "http_status": None,
                "error_code": None, "lease_until": (now + timedelta(seconds=LEASE_SECONDS)).isoformat(),
            }, created_at=timestamp)
            if provider in BUDGETED_PROVIDERS:
                _put(tx, ATTEMPTS, counter, {"used": used + 1}, timestamp)
            state["last_attempt_id"] = attempt.attempt_id
            if provider == AMAZON_SP and operation != "lwa_auth":
                state["last_business_attempt_id"] = attempt.attempt_id
            _put(tx, ATTEMPTS, state_key, state, timestamp)
            return attempt

    def _finish(self, provider: str, attempt: Attempt, status: str, error_code: Optional[str]) -> None:
        now = self.clock().astimezone(timezone.utc).isoformat()
        with self.db.write() as tx:
            key = _attempt_id(attempt.attempt_id)
            row = _row(tx, ATTEMPTS, key)
            if row.get("status") != "running":
                return
            row.pop("lease_until", None)
            _put(tx, ATTEMPTS, key, {
                **row, "status": status, "finished_at": now,
                "http_status": attempt.http_status, "error_code": error_code,
                "verified_operation": attempt.verification_operation,
                "entity_type": attempt.verification_entity_type, "entity_id": attempt.verification_entity_id,
            }, now)
            if status == "succeeded" and attempt.verification_scope:
                state_key = _state_id(provider)
                state = _row(tx, ATTEMPTS, state_key)
                _put(tx, ATTEMPTS, state_key, {
                    **state, "verification": {
                        "at": now, "operation": attempt.verification_operation or row["operation"],
                        "marketplace": attempt.verification_marketplace,
                        "entity_type": attempt.verification_entity_type, "entity_id": attempt.verification_entity_id,
                    },
                    "verification_scope": attempt.verification_scope,
                }, now)

    @asynccontextmanager
    async def attempt(self, provider: str, operation: str, *, marketplace: Optional[str] = None):
        budget = _OPERATION_BUDGET.get()
        if budget is not None and budget.provider == provider and budget.used >= budget.limit:
            raise RuntimeDenied("INTEGRATION_JOB_BUDGET_EXHAUSTED", "本次任务 HTTP 尝试上限已用完，已取得结果保留", 429)
        attempt = self._begin(provider, operation, marketplace)
        if budget is not None and budget.provider == provider:
            budget.used += 1
        try:
            yield attempt
        except asyncio.CancelledError:
            self._finish(provider, attempt, "interrupted", "CANCELLED")
            raise
        except (asyncio.TimeoutError, httpx.TimeoutException):
            self._finish(provider, attempt, "failed", "TIMEOUT")
            raise
        except httpx.HTTPStatusError as exc:
            self._finish(provider, attempt, "failed", f"HTTP_{exc.response.status_code}")
            raise
        except Exception:
            self._finish(provider, attempt, "failed", attempt.error_code or "REQUEST_FAILED")
            raise
        else:
            self._finish(provider, attempt, "failed" if attempt.error_code else "succeeded", attempt.error_code)


integration_runtime = IntegrationRuntime()
