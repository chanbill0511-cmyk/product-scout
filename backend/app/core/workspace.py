"""Legacy workspaces remain test data. Never attach a production store to test."""
from datetime import datetime, timezone
import os
import secrets

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.core.candidate_timing import measure_candidate_stage
from app.core.selection_db import SelectionDB, SelectionDatabaseError

_state = "test"
_active = None


def workspace_scope():
    return _state


def _check_marker(marker, binding):
    if marker.is_symlink():
        raise SelectionDatabaseError("Workspace binding marker is a symlink")
    if binding:
        if not marker.is_file() or marker.read_text() != binding:
            raise SelectionDatabaseError("Workspace binding mismatch")
    elif marker.exists():
        raise SelectionDatabaseError("Unexpected production binding in test workspace")


def guard_selection(path):
    """Return the pinned binding, including the empty test binding, for the active store."""
    if _active is None:
        return None
    active_path, binding = _active
    if path.absolute() != active_path:
        if workspace_scope() == "production" or path.absolute() == SelectionDB().path.absolute():
            raise SelectionDatabaseError("Selection database path changed after workspace binding")
        return None
    _check_marker(path.parent / "workspace.binding", binding)
    if not path.is_file() or path.is_symlink():
        raise SelectionDatabaseError("Selection database missing or replaced after workspace binding")
    return binding


def check_selection_identity(tx, binding):
    doc = tx.get("workspace_scope", "identity", include_trashed=True)
    if (not binding and doc is not None) or (binding and (not doc or doc.payload != {"binding": binding})):
        raise SelectionDatabaseError("Selection database binding mismatch")


async def initialize_scope(conn):
    global _state, _active
    _state, _active = "test", None
    if conn.dialect.name != "sqlite":
        if os.getenv("PRODUCTSCOUT_NEW_WORKSPACE") == "production":
            raise RuntimeError("Production workspace binding requires SQLite")
        return
    await conn.execute(text("CREATE TABLE IF NOT EXISTS workspace_scope (id INTEGER PRIMARY KEY CHECK(id=1), scope TEXT NOT NULL, binding TEXT NOT NULL)"))
    row = (await conn.execute(text("SELECT scope,binding FROM workspace_scope WHERE id=1"))).first()
    db = SelectionDB()
    marker = db.path.parent / "workspace.binding"
    requested = os.getenv("PRODUCTSCOUT_NEW_WORKSPACE") == "production"
    if db.path.is_symlink() or marker.is_symlink():
        raise RuntimeError("Workspace binding cannot use symlink files")
    if not row and requested:
        tables = (await conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"))).scalars()
        for table in tables:
            quoted = conn.dialect.identifier_preparer.quote_identifier(table)
            if await conn.scalar(text(f"SELECT 1 FROM {quoted} LIMIT 1")):
                raise RuntimeError("Production requires a new empty workspace")
        if db.path.exists() or marker.exists() or (db.path.parent / "import_archives").exists():
            raise RuntimeError("Production requires a new empty selection directory")
        binding = secrets.token_hex(24)
        with db.write() as tx:
            tx.insert("workspace_scope", "identity", {"binding": binding}, created_at=datetime.now(timezone.utc).isoformat())
        with marker.open("x") as stream:
            stream.write(binding)
        await conn.execute(text("INSERT INTO workspace_scope VALUES(1,'production',:binding)"), {"binding": binding})
    else:
        binding = row.binding if row else ""
        if row and ((row.scope, binding) != ("test", "") and
                    (row.scope != "production" or not binding or conn.dialect.name != "sqlite")):
            raise RuntimeError("Workspace binding mismatch")
        _check_marker(marker, binding)
        if binding and not db.path.is_file():
            raise RuntimeError("Selection database binding missing")
        with db.read() as tx:
            check_selection_identity(tx, binding)
        if not row:
            await conn.execute(text("INSERT INTO workspace_scope VALUES(1,'test','')"))
    expected = os.getenv("PRODUCTSCOUT_EXPECTED_WORKSPACE")
    if expected and expected != ("production" if binding else "test"):
        raise RuntimeError("Unexpected workspace identity")
    _active = db.path.absolute(), binding
    _state = "production" if binding else "test"


def verify_active_selection(scope, binding):
    db = SelectionDB()
    if scope != _state or _active != (db.path.absolute(), binding):
        raise SelectionDatabaseError("Workspace binding changed")
    with db.read() as tx:
        check_selection_identity(tx, binding)


async def verify_account_scope(session):
    if _active is None:
        return
    try:
        with measure_candidate_stage("account_db"):
            row = (await session.execute(text("SELECT scope,binding FROM workspace_scope WHERE id=1"))).first()
    except SQLAlchemyError as exc:
        raise SelectionDatabaseError("Account database binding unavailable") from exc
    if not row or (row.scope, row.binding) != (_state, _active[1]):
        raise SelectionDatabaseError("Account database binding changed")
