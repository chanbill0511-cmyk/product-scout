"""Timing for the authenticated candidate detail read."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import perf_counter, thread_time
from typing import Optional
from uuid import uuid4

from fastapi.concurrency import run_in_threadpool


SLOW_CANDIDATE_RESPONSE_SECONDS = 0.5
CANDIDATE_DETAIL_PATH = "/api/v1/candidates/{project_id}"
SELECTION_DATABASE_STAGES = ("selection_setup", "selection_execute", "selection_fetch", "selection_finish")


@dataclass
class CandidateTiming:
    trace_id: str = field(default_factory=lambda: uuid4().hex)
    stages: dict[str, float] = field(default_factory=dict)
    entered: Optional[float] = None
    worker_started: Optional[float] = None
    worker_finished: Optional[float] = None
    worker_resumed: Optional[float] = None
    route_finished: Optional[float] = None
    selection_reads: int = 0

    async def read(self, get_project, project_id):
        self.entered = perf_counter()

        def in_worker():
            self.worker_started = perf_counter()
            cpu_started = thread_time()
            try:
                return get_project(project_id)
            finally:
                self.stages["worker_cpu"] = thread_time() - cpu_started
                self.worker_finished = perf_counter()

        try:
            return await run_in_threadpool(in_worker)
        finally:
            self.worker_resumed = perf_counter()

    def measurements(self, started: float, finished: float) -> dict[str, float]:
        spans = {"app": finished - started}
        spans.update(self.stages)
        if "selection_setup" in spans:
            # Setup includes connecting and checking the SQLite schema. JSON decoding runs in Python.
            spans["selection_db"] = sum(spans.get(name, 0.0) for name in SELECTION_DATABASE_STAGES)
        if self.entered is not None:
            spans["before_read"] = self.entered - started
        if self.entered is not None and self.worker_started is not None:
            spans["worker_queue"] = self.worker_started - self.entered
        if self.worker_started is not None and self.worker_finished is not None:
            spans["worker_wall"] = self.worker_finished - self.worker_started
            spans["candidate_logic"] = max(
                0.0, spans["worker_wall"] - spans.get("selection_db", 0.0) - spans.get("selection_decode", 0.0),
            )
        if self.worker_finished is not None and self.worker_resumed is not None:
            spans["worker_resume"] = self.worker_resumed - self.worker_finished
        if self.route_finished is not None and self.worker_resumed is not None:
            spans["response_build"] = self.route_finished - self.worker_resumed
        if self.route_finished is not None:
            spans["response_handoff"] = finished - self.route_finished
        return spans


_candidate_timing: ContextVar[Optional[CandidateTiming]] = ContextVar("candidate_detail_timing", default=None)


@contextmanager
def candidate_detail_timing(request):
    timing = CandidateTiming()
    request.state.candidate_detail_timing = timing
    token = _candidate_timing.set(timing)
    try:
        yield
    finally:
        timing.route_finished = perf_counter()
        _candidate_timing.reset(token)


def current_candidate_timing() -> Optional[CandidateTiming]:
    return _candidate_timing.get()


@contextmanager
def measure_candidate_stage(name):
    timing = current_candidate_timing()
    if timing is None:
        yield
        return
    started = perf_counter()
    try:
        yield
    finally:
        timing.stages[name] = timing.stages.get(name, 0.0) + (perf_counter() - started)
