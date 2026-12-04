from contextlib import closing
import sqlite3

import pytest

from app.core.selection_db import RevisionConflict, SelectionDatabaseError, SelectionDB


@pytest.mark.parametrize("first_open", ["read", "write"])
def test_restored_database_enables_wal_and_preserves_document_revision(tmp_path, first_open):
    original = SelectionDB(tmp_path / "original.sqlite3")
    with original.write() as tx:
        tx.insert("fixtures", "item", {"name": "before"}, created_at="2026-01-01")
        saved = tx.replace("fixtures", "item", {"name": "saved"}, expected_revision=1, updated_at="2026-01-02")

    restored_path = tmp_path / "restored.sqlite3"
    with closing(sqlite3.connect(original.path)) as source, closing(sqlite3.connect(restored_path)) as target:
        source.backup(target)
        assert target.execute("PRAGMA journal_mode = DELETE").fetchone()[0] == "delete"

    restored = SelectionDB(restored_path)
    with getattr(restored, first_open)() as tx:
        assert tx.get("fixtures", "item") == saved
    with closing(sqlite3.connect(restored_path)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

    with pytest.raises(RevisionConflict) as conflict:
        with restored.write() as tx:
            tx.replace("fixtures", "item", {}, expected_revision=1, updated_at="2026-01-03")
    assert conflict.value.current_revision == 2
    with restored.write() as tx:
        updated = tx.replace("fixtures", "item", {"name": "after"}, expected_revision=2, updated_at="2026-01-03")
    assert updated.revision == 3
    with original.read() as tx:
        assert tx.get("fixtures", "item") == saved


@pytest.mark.parametrize("schema_version", [0, 1, 99])
def test_unrecognized_database_keeps_its_original_journal_mode(tmp_path, schema_version):
    path = tmp_path / "unrecognized.sqlite3"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
        connection.execute(f"PRAGMA user_version = {schema_version}")
        connection.commit()
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "delete"

    with pytest.raises(SelectionDatabaseError):
        with SelectionDB(path).read():
            pytest.fail("unrecognized schema should fail before opening a transaction")

    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert connection.execute("PRAGMA user_version").fetchone()[0] == schema_version
