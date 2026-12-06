import asyncio

import pytest

from app.services.amazon_refresh_jobs import AmazonRefreshJobs


class FakeQueue:
    def __init__(self, path, namespace, jobs, *, execution=None):
        from app.core.selection_db import SelectionDB

        self.db = SelectionDB(path)
        self.namespace = namespace
        self.jobs = list(jobs)
        self._wake = None
        self._active = self._active_id = None
        self.recovered = 0
        self.started = []
        self.active = 0
        self.max_active = 0
        self.execution = execution

    def peek_queued(self):
        return self.jobs[0] if self.jobs else None

    def recover_interrupted(self):
        self.recovered += 1

    async def run_one(self, job_id):
        self.jobs.pop(0)
        self.started.append(job_id)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        if self.execution is not None:
            self.execution["order"].append(job_id)
            self.execution["active"] += 1
            self.execution["max_active"] = max(self.execution["max_active"], self.execution["active"])
        try:
            await asyncio.sleep(0)
        finally:
            self.active -= 1
            if self.execution is not None:
                self.execution["active"] -= 1
                self.execution["completed"] += 1
                if self.execution["completed"] == 4:
                    self.execution["done"].set()


@pytest.fixture(autouse=True)
def allow_local_dispatcher_only(monkeypatch):
    # Every queued operation here is a local fake. Do not let an inherited
    # recovery-session flag turn lifecycle assertions into idle waits.
    import app.services.amazon_refresh_jobs as module
    monkeypatch.setattr(module, "external_calls_disabled", lambda: False)


@pytest.mark.asyncio
async def test_dispatches_both_queues_fifo_with_only_one_active(tmp_path):
    path = tmp_path / "selection.db"
    dispatcher = AmazonRefreshJobs(path)
    execution = {"order": [], "active": 0, "max_active": 0, "completed": 0, "done": asyncio.Event()}
    refresh = FakeQueue(path, "refresh", [{"job_id": "r1", "created_at": "1"}, {"job_id": "r2", "created_at": "3"}], execution=execution)
    research = FakeQueue(path, "research", [{"job_id": "s1", "created_at": "2"}], execution=execution)
    dispatcher.register_queue(refresh)
    dispatcher.register_queue(research)
    main_pending = [True]
    def peek_main():
        if main_pending[0]:
            return {"job_id": "m1", "created_at": "0"}
        return None
    dispatcher.peek_queued = peek_main

    async def run_main(job_id):
        main_pending[0] = False
        execution["order"].append(job_id)
        execution["active"] += 1
        execution["max_active"] = max(execution["max_active"], execution["active"])
        try:
            await asyncio.sleep(0)
        finally:
            execution["active"] -= 1
            execution["completed"] += 1
    dispatcher.run_one = run_main
    assert await dispatcher.start()
    try:
        await asyncio.wait_for(execution["done"].wait(), timeout=2)
    finally:
        await asyncio.wait_for(dispatcher.stop(), timeout=2)
    assert execution["order"] == ["m1", "r1", "s1", "r2"]
    assert execution["max_active"] == 1 and execution["active"] == 0
    assert refresh.started == ["r1", "r2"]
    assert research.started == ["s1"]
    assert refresh.max_active <= 1 and research.max_active <= 1
    assert refresh.recovered == research.recovered == 1


def test_register_queue_requires_same_database_and_unique_namespace(tmp_path):
    dispatcher = AmazonRefreshJobs(tmp_path / "one.db")
    dispatcher.register_queue(FakeQueue(tmp_path / "one.db", "research", []))
    with pytest.raises(ValueError):
        dispatcher.register_queue(FakeQueue(tmp_path / "two.db", "other", []))
    with pytest.raises(ValueError):
        dispatcher.register_queue(FakeQueue(tmp_path / "one.db", "research", []))


@pytest.mark.asyncio
async def test_start_does_not_recover_queues_when_external_calls_disabled(tmp_path, monkeypatch):
    import app.services.amazon_refresh_jobs as module

    dispatcher = AmazonRefreshJobs(tmp_path / "selection.db")
    queue = FakeQueue(tmp_path / "selection.db", "research", [])
    dispatcher.register_queue(queue)
    monkeypatch.setattr(module, "external_calls_disabled", lambda: True)
    assert await dispatcher.start() is False
    assert queue.recovered == 0
    assert dispatcher._runner is None


@pytest.mark.asyncio
async def test_stop_cancels_active_queue_task(tmp_path):
    path = tmp_path / "selection.db"
    dispatcher = AmazonRefreshJobs(path)
    queue = FakeQueue(path, "research", [{"job_id": "s1", "created_at": "1"}])
    cancelled = asyncio.Event()
    entered = asyncio.Event()

    async def blocking(job_id):
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
    queue.run_one = blocking
    dispatcher.register_queue(queue)
    assert await dispatcher.start()
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
    finally:
        await asyncio.wait_for(dispatcher.stop(), timeout=2)
    assert cancelled.is_set()
    assert dispatcher._runner.done() and dispatcher._lock_file is None


def test_idle_dispatch_does_not_materialize_history(tmp_path, monkeypatch):
    from app.core import selection_db
    from app.services.opportunity_discovery_jobs import OpportunityDiscoveryJobs
    from app.services.amazon_research_jobs import AmazonResearchJobs
    path = tmp_path / "dispatch.db"
    queues = (AmazonRefreshJobs(path), AmazonResearchJobs(path), OpportunityDiscoveryJobs(path))
    db = queues[0].db
    db.prepare_job_index()
    with db.write() as tx:
        for q in queues:
            tx.insert(q.namespace, "old", {"status":"succeeded", "result":"x"*100000}, created_at="0")
            tx.insert(q.namespace, "hidden", {"status":"queued", "_trashed_at":"1"}, created_at="1")
    calls = []
    original = selection_db._document
    def counted(row):
        calls.append(row["id"])
        return original(row)
    monkeypatch.setattr(selection_db, "_document", counted)
    assert all(q.peek_queued() is None for q in queues)
    assert not calls
    with db.write() as tx:
        tx.insert(queues[2].namespace, "pending", {"status":"queued", "job_id":"pending", "operation":"pricing",
            "created_at":"2","account_scope":"seller","credential_generation":"v1"},created_at="2")
        tx.insert(queues[2].namespace, "hold", {"status":"succeeded", "pricing_next_at":"2999-01-01T00:00:00+00:00",
            "account_scope":"seller","credential_generation":"v1"},created_at="1")
    calls.clear()
    assert queues[2].peek_queued() is None and set(calls) == {"pending","hold"}
    with db.write() as tx:
        tx.delete(queues[2].namespace,"hold")
    assert queues[2].peek_queued()["job_id"] == "pending"
