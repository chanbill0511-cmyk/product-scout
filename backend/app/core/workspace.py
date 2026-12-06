"""Legacy and unclassified workspaces always remain test data, regardless of provider."""
import os
import secrets

from sqlalchemy import text
from app.core.selection_db import SelectionDB

_state = "test"


def workspace_scope():
    return _state


async def initialize_scope(conn):
    """Bind production only to a new pair of local databases, never by flipping a flag."""
    global _state
    _state = "test"
    if conn.dialect.name != "sqlite":
        return
    await conn.execute(text("CREATE TABLE IF NOT EXISTS workspace_scope (id INTEGER PRIMARY KEY CHECK(id=1), scope TEXT NOT NULL, binding TEXT NOT NULL)"))
    row = (await conn.execute(text("SELECT scope,binding FROM workspace_scope WHERE id=1"))).first()
    if row and row.scope == "test":
        return
    requested = os.getenv("PRODUCTSCOUT_NEW_WORKSPACE") == "production"
    if not row and not requested:
        await conn.execute(text("INSERT INTO workspace_scope VALUES(1,'test','')"))
        return
    db = SelectionDB()
    marker = db.path.parent / "workspace.binding"
    if row:
        if row.scope != "production" or not marker.is_file() or marker.read_text() != row.binding:
            raise RuntimeError("Workspace binding mismatch")
        with db.read() as tx:
            bound = tx.get("workspace_scope", "identity")
            if not bound or bound.payload.get("binding") != row.binding:
                raise RuntimeError("Selection database binding mismatch")
    else:
        # create_all runs first. A prior user, product or domain record rules out adoption.
        for table in ("users", "products"):
            if await conn.scalar(text(f"SELECT 1 FROM {table} LIMIT 1")):
                raise RuntimeError("Production requires a new empty workspace")
        if db.path.exists() or marker.exists() or (db.path.parent / "import_archives").exists():
            raise RuntimeError("Production requires a new empty selection directory")
        from datetime import datetime, timezone
        binding = secrets.token_hex(24)
        with db.write() as tx:
            tx.insert("workspace_scope", "identity", {"binding": binding}, created_at=datetime.now(timezone.utc).isoformat())
        with marker.open("x") as stream:
            stream.write(binding)
        await conn.execute(text("INSERT INTO workspace_scope VALUES(1,'production',:binding)"), {"binding": binding})
    _state = "production"
