"""Candidate diagnostics follow the real authenticated SQLite detail read."""
import asyncio
import logging
import sqlite3
import threading
import time
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.api.v1 import candidates
from app.core import database, security, selection_db, workspace
from app.services.candidate_project_service import CANDIDATE_NAMESPACE, CandidateProjectStore


pytestmark = pytest.mark.owner_auth_boundary


@pytest.fixture
async def candidate_http(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setenv("SELECTION_DB_PATH", str(store.path))
    monkeypatch.delenv("PRODUCTSCOUT_NEW_WORKSPACE", raising=False)
    monkeypatch.setattr(workspace, "_active", None)
    monkeypatch.setattr(workspace, "_state", "test")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(security.settings, "JWT_SECRET", None)
    monkeypatch.setattr(security.settings, "JWT_SECRET_PATH", str(tmp_path / "private" / "jwt_secret"))
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'account.sqlite3'}")
    monkeypatch.setattr(database, "AsyncSessionLocal", async_sessionmaker(engine, expire_on_commit=False))
    try:
        async with engine.begin() as connection:
            await connection.run_sync(database.Base.metadata.create_all)
            await workspace.initialize_scope(connection)
        project = store.create({"name": "Synthetic private candidate", "asin": "B000000099"})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            login = await client.post("/api/v1/auth/register", json={
                "email": "timing@example.com", "password": "Timing-Synthetic-Password123",
            })
            assert login.status_code == 200
            headers = {"Authorization": "Bearer " + login.json()["data"]["access_token"]}
            yield client, headers, project
    finally:
        await engine.dispose()


def _timing(response):
    return {part.split(";dur=")[0]: float(part.split(";dur=")[1])
            for part in response.headers["Server-Timing"].split(", ")}


async def test_slow_connection_execute_and_fetch_are_timed_on_the_real_detail_read(candidate_http, monkeypatch, caplog):
    client, auth, project = candidate_http

    class SlowCursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def fetchone(self):
            time.sleep(0.025)
            return self.cursor.fetchone()

    class SlowConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if parameters and parameters[0] == CANDIDATE_NAMESPACE:
                time.sleep(0.040)
                return SlowCursor(super().execute(sql, parameters))
            return super().execute(sql, parameters)

    def connect(*args, **kwargs):
        time.sleep(0.020)
        return sqlite3.connect(*args, **kwargs, factory=SlowConnection)

    monkeypatch.setattr(selection_db, "sqlite3", SimpleNamespace(
        connect=connect, Row=sqlite3.Row, Error=sqlite3.Error, OperationalError=sqlite3.OperationalError,
    ))
    monkeypatch.setattr(main, "SLOW_CANDIDATE_RESPONSE_SECONDS", 0.070)
    with caplog.at_level(logging.INFO, logger="productscout.api"):
        response = await client.get(f"/api/v1/candidates/{project['project_id']}?note=synthetic-private-query", headers={
            **auth, "X-Request-ID": "synthetic-private-client-header",
        })

    assert response.status_code == 200
    saved = response.json()["data"]
    assert all(saved[key] == project[key] for key in ("project_id", "revision", "name", "asin", "sections"))
    trace = response.headers["X-Performance-ID"]
    assert UUID(trace).version == 4
    timing = _timing(response)
    assert all(milliseconds >= 0 for milliseconds in timing.values())
    assert timing["selection_connect"] >= 19
    assert timing["selection_setup"] >= timing["selection_connect"]
    assert timing["selection_execute"] >= 39
    assert timing["selection_fetch"] >= 24
    assert timing["selection_decode"] > 0
    assert timing["selection_db"] >= 82
    assert timing["worker_wall"] >= timing["selection_db"]
    assert timing["worker_wall"] - timing["worker_cpu"] >= 82
    assert timing["before_read"] >= timing["account_db"] > 0
    assert timing["token_verify"] > 0 and timing["owner_policy"] >= 0
    assert timing["app"] >= 82
    assert {"worker_queue", "worker_resume", "response_build", "response_handoff"} <= timing.keys()
    records = [record for record in caplog.records if trace in record.getMessage()]
    assert len(records) == 1 and records[0].levelno == logging.WARNING
    assert "path=/api/v1/candidates/{project_id}" in records[0].getMessage()
    assert "selection_reads=2" in records[0].getMessage()
    for value in (project["project_id"], project["name"], project["asin"], auth["Authorization"],
                  "synthetic-private-query", "synthetic-private-client-header", "selection.sqlite3", "SELECT *"):
        assert value not in records[0].getMessage()


async def test_parallel_requests_keep_their_own_metrics_and_preserve_auth_and_not_found(candidate_http):
    client, auth, project = candidate_http
    path = f"/api/v1/candidates/{project['project_id']}"
    found, missing, denied, health = await asyncio.gather(
        client.get(path, headers=auth),
        client.get("/api/v1/candidates/synthetic-missing", headers=auth),
        client.get(path),
        client.get("/health"),
    )
    assert found.status_code == 200 and found.json()["data"]["project_id"] == project["project_id"]
    assert missing.status_code == 404 and missing.json() == {"detail": "Candidate project not found"}
    assert denied.status_code == 401 and denied.json() == {"detail": {"code": "AUTHENTICATION_REQUIRED"}}
    assert health.status_code == 200
    assert found.headers["X-Performance-ID"] != missing.headers["X-Performance-ID"]
    assert "selection_db" in _timing(found) and "selection_db" in _timing(missing)
    assert all("Server-Timing" not in response.headers and "X-Performance-ID" not in response.headers
               for response in (denied, health))


async def test_selection_open_failure_preserves_503_and_safe_diagnostics(candidate_http, monkeypatch, caplog):
    client, auth, project = candidate_http

    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError("Synthetic private SQLite failure")

    monkeypatch.setattr(selection_db, "sqlite3", SimpleNamespace(connect=unavailable, Error=sqlite3.Error))
    response = await client.get(f"/api/v1/candidates/{project['project_id']}", headers=auth)
    assert response.status_code == 503 and response.json() == {"detail": {"code": "SELECTION_DATABASE_UNAVAILABLE"}}
    assert "selection_connect" in _timing(response) and "selection_execute" not in _timing(response)
    assert response.headers["X-Performance-ID"] in caplog.text
    assert "Synthetic private SQLite failure" not in caplog.text and project["project_id"] not in caplog.text


async def test_other_requests_can_finish_while_candidate_sqlite_is_waiting(candidate_http, monkeypatch):
    client, auth, project = candidate_http
    opening = threading.Event()
    release = threading.Event()
    open_finished = threading.Event()

    def connect(*args, **kwargs):
        opening.set()
        try:
            if not release.wait(3):
                raise sqlite3.OperationalError("Timed out waiting for the test to release the open")
            return sqlite3.connect(*args, **kwargs)
        finally:
            open_finished.set()

    monkeypatch.setattr(selection_db, "sqlite3", SimpleNamespace(
        connect=connect, Row=sqlite3.Row, Error=sqlite3.Error, OperationalError=sqlite3.OperationalError,
    ))
    pending = asyncio.create_task(client.get(f"/api/v1/candidates/{project['project_id']}", headers=auth))
    try:
        assert await asyncio.to_thread(opening.wait, 3)
        assert (await client.get("/health")).status_code == 200
        assert not open_finished.is_set()
    finally:
        release.set()
        response = await pending
    assert response.status_code == 200
