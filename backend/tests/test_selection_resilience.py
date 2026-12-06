"""Filesystem and worker failures against disposable stores only."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from app.core.selection_db import SelectionDB, RevisionConflict


def test_interrupted_worker_keeps_commit_and_discards_partial_write(tmp_path):
    path = tmp_path / "interrupted.sqlite3"
    code = """
import os,sys
from app.core.selection_db import SelectionDB
db = SelectionDB(sys.argv[1])
with db.write() as tx:
    tx.insert("test", "saved", {"count": 1}, created_at="test")
with db.write() as tx:
    tx.insert("test", "partial", {"count": 2}, created_at="test")
    tx.replace("test", "saved", {"count": 3}, expected_revision=1, updated_at="test")
    os._exit(73)
"""
    worker = subprocess.run([sys.executable, "-c", code, str(path)], timeout=20,
                            cwd=Path(__file__).parents[1], env={**os.environ,"SELECTION_DB_PATH":str(path)})
    assert worker.returncode == 73
    with SelectionDB(path).write() as tx:
        assert tx.get("test", "partial") is None
        saved = tx.get("test", "saved")
        assert saved.revision == 1 and saved.payload == {"count": 1}
        tx.replace("test", "saved", {"count": 2}, expected_revision=1, updated_at="test")
    with sqlite3.connect(path) as conn:
        assert conn.execute("pragma integrity_check").fetchall() == [("ok",)]


def test_concurrent_same_revision_has_one_winner(tmp_path):
    db = SelectionDB(tmp_path / "race.sqlite3")
    with db.write() as tx:
        tx.insert("test","item",{},created_at="test")

    def race(i):
        try:
            with db.write() as tx:
                tx.replace("test","item",{"id":i},expected_revision=1,updated_at="test")
            return i
        except RevisionConflict:
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        winners = [v for v in pool.map(race,range(24)) if v is not None]
    with db.read() as tx:
        record = tx.get("test","item")
        assert record.revision == 2 and winners == [record.payload["id"]]
