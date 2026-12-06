import csv
import io
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from app.api.v1 import export
from app.core import workspace
from app.core.database import Base
from app.models.product import Product


@pytest.fixture
async def database(tmp_path):
    engine = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "products.db"))
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine) as db:
        yield db
    await engine.dispose()


async def test_scope_preserves_source_nulls_and_exact_selection(database, monkeypatch):
    monkeypatch.setattr(workspace, "_state", "test")
    assert not (await export.preview(database, "all", "test"))["products"]
    for i, provider in enumerate(["1688"] * 14 + ["mock", "amazon", "unknown"]):
        database.add(Product(id=str(i), title='A "pair"\nB', brand="Acme, Inc", source=provider,
                             data_fetched_at=datetime.now(timezone.utc), category="kitchen"))
    await database.commit()
    assert not (await export.preview(database, "all", "production"))["products"]
    data = await export.preview(database, "all", "test")
    assert data["total"] == 17
    body = export.Selection(scope="test", snapshot=data["snapshot"], ids=["1"], format="csv")
    response = await export.export_selected(body, database)
    rows = list(csv.reader(io.StringIO(response.body.decode("utf-8-sig"))))
    assert len(rows) == 2 and len(rows[0]) == len(rows[1])
    assert rows[1][:2] == ["测试数据", "1688"] and rows[1][3:7] == ["1", "", 'A "pair"\nB', "Acme, Inc"]
    assert rows[1][8] == ""
    body.format = "json"
    body.ids = [str(i) for i in range(14)]
    result = json.loads((await export.export_selected(body, database)).body)
    assert {r["id"] for r in result["products"]} == set(body.ids)
    assert all(r["scope"] == "test" and r["price"] is None for r in result["products"])
    for ids in (["1", "1"], ["missing"]):
        with pytest.raises(HTTPException) as exc:
            await export.export_selected(body.model_copy(update={"ids": ids}), database)
        assert exc.value.status_code == 409
    (await database.get(Product, "1")).title = "Edited"
    await database.commit()
    with pytest.raises(HTTPException):
        await export.export_selected(body, database)
    monkeypatch.setattr(workspace, "_state", "production")
    assert not (await export.preview(database, "all", "test"))["products"]
    assert (await export.preview(database, "all", "production"))["total"] == 15


async def test_read_failure_is_not_demo():
    async def fail(*args):
        raise SQLAlchemyError("private")
    with pytest.raises(HTTPException) as exc:
        await export.preview(SimpleNamespace(execute=fail), "all", workspace.workspace_scope())
    assert exc.value.status_code == 503 and "private" not in exc.value.detail


@pytest.mark.parametrize("formula", ["=1+1", " +1", "\t@A", "-A", "\n=cmd", "＝1"])
def test_safe_spreadsheet(formula):
    assert export.safe_cell(formula).startswith("'")
    assert export.safe_cell(-2.5) == -2.5


async def test_workspace_cannot_promote_legacy_or_mix_databases(tmp_path, database, monkeypatch):
    monkeypatch.setattr(workspace, "_active", None)
    monkeypatch.setattr(workspace, "_state", "test")
    monkeypatch.setenv("SELECTION_DB_PATH", str(tmp_path / "new/db"))
    monkeypatch.delenv("PRODUCTSCOUT_NEW_WORKSPACE", raising=False)
    async with database.bind.begin() as conn:
        await workspace.initialize_scope(conn)
        monkeypatch.setenv("PRODUCTSCOUT_NEW_WORKSPACE", "production")
        await workspace.initialize_scope(conn)
        assert workspace.workspace_scope() == "test"
    # Startup now opens the test selection DB. Reuse of this pair must fail.
    engine = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "new.db"))
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        with pytest.raises(RuntimeError, match="empty selection"):
            await workspace.initialize_scope(conn)
        monkeypatch.setenv("SELECTION_DB_PATH", str(tmp_path / "fresh/db"))
        await workspace.initialize_scope(conn)
        assert workspace.workspace_scope() == "production"
        await workspace.initialize_scope(conn)
        monkeypatch.setenv("SELECTION_DB_PATH", str(tmp_path / "wrong/db"))
        with pytest.raises(RuntimeError, match="binding"):
            await workspace.initialize_scope(conn)
    await engine.dispose()


async def test_test_auth_cannot_attach_bound_selection_even_without_marker(tmp_path, database, monkeypatch):
    from app.core.selection_db import SelectionDB, SelectionDatabaseError
    monkeypatch.setattr(workspace, "_active", None)
    monkeypatch.setattr(workspace, "_state", "test")
    monkeypatch.delenv("PRODUCTSCOUT_NEW_WORKSPACE", raising=False)
    path = tmp_path / "selection.sqlite3"
    monkeypatch.setenv("SELECTION_DB_PATH", str(path))
    async with database.bind.begin() as conn:
        await workspace.initialize_scope(conn)
        db = SelectionDB()
        workspace.verify_active_selection("test", "")
        with pytest.raises(SelectionDatabaseError):
            with db.write() as tx:
                tx.insert("workspace_scope", "identity", {"binding":"foreign"}, created_at="fixture")
        with db.read() as tx:
            assert not tx.get("workspace_scope", "identity")
        path.rename(tmp_path / "detached")
        with pytest.raises(SelectionDatabaseError):
            workspace.verify_active_selection("test", "")
        assert not path.exists()
        workspace._active = None
        with db.write() as tx:
            tx.insert("workspace_scope", "identity", {"binding":"foreign"}, created_at="fixture")
        with pytest.raises(SelectionDatabaseError, match="binding"):
            await workspace.initialize_scope(conn)


async def test_legacy_non_product_data_blocks_production(tmp_path, database, monkeypatch):
    from sqlalchemy import text
    monkeypatch.setattr(workspace, "_active", None)
    monkeypatch.setattr(workspace, "_state", "test")
    monkeypatch.setenv("PRODUCTSCOUT_NEW_WORKSPACE","production")
    monkeypatch.setenv("SELECTION_DB_PATH",str(tmp_path/"clean"/"selection.sqlite3"))
    async with database.bind.begin() as conn:
        await conn.execute(text("CREATE TABLE legacy_notes (note TEXT)"))
        await conn.execute(text("INSERT INTO legacy_notes VALUES ('test')"))
        with pytest.raises(RuntimeError, match="empty"):
            await workspace.initialize_scope(conn)


async def test_account_scope_swap_is_rejected_during_session(tmp_path, database, monkeypatch):
    from sqlalchemy import text
    from app.core.selection_db import SelectionDatabaseError
    monkeypatch.setattr(workspace, "_active", None)
    monkeypatch.setattr(workspace, "_state", "test")
    monkeypatch.delenv("PRODUCTSCOUT_NEW_WORKSPACE", raising=False)
    monkeypatch.setenv("SELECTION_DB_PATH",str(tmp_path/"test.sqlite3"))
    async with database.bind.begin() as conn:
        await workspace.initialize_scope(conn)
        await workspace.verify_account_scope(conn)
        await conn.execute(text("UPDATE workspace_scope SET scope='production',binding='foreign'"))
        with pytest.raises(SelectionDatabaseError):
            await workspace.verify_account_scope(conn)
