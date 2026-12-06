"""SQLite storage for local selection documents and their revisions."""
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Iterator, Optional

from app.core.candidate_timing import current_candidate_timing, measure_candidate_stage


SCHEMA_VERSION = 1
# Keep this literal predicate identical in the query and partial index.
JOB_SCOPE = "namespace IN ('amazon_refresh_jobs','opportunity_research_jobs','opportunity_discovery_jobs')"
JOB_INDEX = f"""CREATE INDEX IF NOT EXISTS selection_queue_status_v1
ON documents(namespace, json_extract(payload,'$.status')) WHERE {JOB_SCOPE}"""

BUSY_TIMEOUT_SECONDS = 5
DEFAULT_SELECTION_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "selection.sqlite3"
TRASHED_AT = "_trashed_at"
PURGED_SELECTION = "purged_selection"
CREATE_DOCUMENTS = """
CREATE TABLE documents (
    namespace TEXT NOT NULL,
    id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 1),
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (namespace, id)
)
"""


class SelectionDatabaseError(RuntimeError):
    """The database or a stored document could not be read or written."""


class RevisionConflict(RuntimeError):
    def __init__(self, expected_revision: int, current_revision: Optional[int]):
        self.expected_revision = expected_revision
        self.current_revision = current_revision
        super().__init__(f"Expected revision {expected_revision}, current revision is {current_revision}")


class DocumentExists(RuntimeError):
    pass


@dataclass(frozen=True)
class Document:
    namespace: str
    id: str
    revision: int
    payload: dict
    created_at: str
    updated_at: str


class DocumentTransaction:
    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection

    def get(self, namespace: str, document_id: str, *, include_trashed: bool = False) -> Optional[Document]:
        timing = current_candidate_timing()
        if timing is not None:
            timing.selection_reads += 1
        with measure_candidate_stage("selection_execute"):
            cursor = self._connection.execute(
                "SELECT * FROM documents WHERE namespace = ? AND id = ?", (namespace, document_id),
            )
        with measure_candidate_stage("selection_fetch"):
            row = cursor.fetchone()
        with measure_candidate_stage("selection_decode"):
            document = _document(row) if row is not None else None
        return document if document and (include_trashed or TRASHED_AT not in document.payload) else None

    def list(self, namespace: str, *, include_trashed: bool = False) -> list[Document]:
        rows = self._connection.execute(
            "SELECT * FROM documents WHERE namespace = ? ORDER BY updated_at DESC, id", (namespace,),
        )
        documents = [_document(row) for row in rows]
        return documents if include_trashed else [row for row in documents if TRASHED_AT not in row.payload]

    def jobs_in_state(self, namespace: str, status: str) -> list[Document]:
        rows = self._connection.execute(
            f"SELECT * FROM documents WHERE {JOB_SCOPE} AND namespace=? "
            "AND json_extract(payload,'$.status')=? AND json_type(payload,'$._trashed_at') IS NULL "
            "ORDER BY created_at, id", (namespace, status))
        return [_document(row) for row in rows]

    def prepare_job_index(self):
        self._connection.execute(JOB_INDEX)
        self._connection.execute("""CREATE INDEX IF NOT EXISTS selection_pricing_deadline_v1
            ON documents(json_extract(payload,'$.pricing_next_at'))
            WHERE namespace='opportunity_discovery_jobs'""")

    def live_pricing_holds(self, stamp: str):
        rows = self._connection.execute("""
            SELECT * FROM documents WHERE namespace='opportunity_discovery_jobs'
            AND json_extract(payload,'$.pricing_next_at')>?
            AND json_type(payload,'$._trashed_at') IS NULL""", (stamp,))
        return [_document(row).payload for row in rows]

    def list_fields(self, namespace: str, fields: tuple[str, ...], *, where: dict, limit: int) -> list[tuple]:
        """Read a bounded JSON projection without materializing whole document payloads."""
        columns = ", ".join("json_extract(payload, ?)" for _ in fields)
        conditions = "".join(" AND json_extract(payload, ?) = ?" for _ in where)
        values = [value for entry in where.items() for value in entry]
        rows = self._connection.execute(
            f"SELECT id, {columns} FROM documents WHERE namespace = ?{conditions} "
            "AND json_type(payload, ?) IS NULL ORDER BY updated_at DESC, id LIMIT ?",
            (*fields, namespace, *values, f"$.{TRASHED_AT}", limit),
        )
        return [tuple(row) for row in rows]

    def insert(
        self, namespace: str, document_id: str, payload: dict, *, created_at: str, updated_at: Optional[str] = None,
    ) -> Document:
        encoded = _encode(payload)
        updated_at = updated_at or created_at
        try:
            self._connection.execute(
                "INSERT INTO documents (namespace, id, revision, payload, created_at, updated_at) VALUES (?, ?, 1, ?, ?, ?)",
                (namespace, document_id, encoded, created_at, updated_at),
            )
        except sqlite3.IntegrityError as exc:
            existing = self._connection.execute(
                "SELECT 1 FROM documents WHERE namespace = ? AND id = ?", (namespace, document_id),
            ).fetchone()
            if existing:
                raise DocumentExists(f"{namespace}/{document_id} already exists") from exc
            raise
        return self.get(namespace, document_id)

    def replace(
        self, namespace: str, document_id: str, payload: dict, *, expected_revision: int, updated_at: str,
    ) -> Document:
        encoded = _encode(payload)
        cursor = self._connection.execute(
            """UPDATE documents SET payload = ?, revision = revision + 1, updated_at = ?
               WHERE namespace = ? AND id = ? AND revision = ?""",
            (encoded, updated_at, namespace, document_id, expected_revision),
        )
        if cursor.rowcount != 1:
            current = self.get(namespace, document_id)
            raise RevisionConflict(expected_revision, current.revision if current else None)
        return self.get(namespace, document_id, include_trashed=True)

    def delete(self, namespace: str, document_id: str) -> None:
        self._connection.execute(
            "DELETE FROM documents WHERE namespace = ? AND id = ?", (namespace, document_id),
        )


class SelectionDB:
    """An app read may initialize an absent DB. Existing invalid DBs fail explicitly."""

    def __init__(self, path: Optional[str | Path] = None):
        self.path = Path(path or os.getenv("SELECTION_DB_PATH") or DEFAULT_SELECTION_DB_PATH)

    def prepare_job_index(self):
        with self.write() as tx:
            tx.prepare_job_index()

    def read(self):
        return self._transaction(write=False)

    def write(self):
        return self._transaction(write=True)

    @contextmanager
    def _transaction(self, *, write: bool) -> Iterator[DocumentTransaction]:
        connection = None
        try:
            from app.core.workspace import guard_selection, check_selection_identity
            with measure_candidate_stage("selection_setup"):
                binding = guard_selection(self.path)
                if binding is None:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                source = self.path if binding is None else self.path.absolute().as_uri() + "?mode=rw"
                with measure_candidate_stage("selection_connect"):
                    connection = sqlite3.connect(
                        source, uri=binding is not None, isolation_level=None, timeout=BUSY_TIMEOUT_SECONDS,
                    )
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_SECONDS * 1000}")
                if binding is not None and connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                    raise SelectionDatabaseError("Active selection database schema changed")
                _initialize(connection)
                if not write:
                    connection.execute("PRAGMA query_only = ON")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            tx = DocumentTransaction(connection)
            if binding is not None:
                check_selection_identity(tx, binding)
            yield tx
            if write and binding is not None:
                check_selection_identity(tx, binding)
            with measure_candidate_stage("selection_finish"):
                connection.commit()
        except (sqlite3.Error, OSError) as exc:
            raise SelectionDatabaseError(f"Selection database operation failed: {exc}") from exc
        finally:
            if connection is not None:
                with measure_candidate_stage("selection_finish"):
                    try:
                        if connection.in_transaction:
                            connection.rollback()
                    finally:
                        connection.close()


def _initialize(connection: sqlite3.Connection) -> None:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            existing = connection.execute(
                "SELECT 1 FROM sqlite_schema WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' LIMIT 1"
            ).fetchone()
            if existing:
                raise SelectionDatabaseError("Unrecognized selection database schema")
            connection.execute(CREATE_DOCUMENTS)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            version = SCHEMA_VERSION
        connection.commit()

    if version != SCHEMA_VERSION:
        raise SelectionDatabaseError(f"Unsupported selection database schema version: {version}")
    _validate_schema(connection)
    _enable_wal(connection)


def _enable_wal(connection: sqlite3.Connection) -> None:
    # Standalone restores use DELETE mode. Concurrent first opens can briefly
    # contend for the exclusive lock needed to switch the journal mode.
    deadline = time.monotonic() + BUSY_TIMEOUT_SECONDS
    while True:
        try:
            if connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
                return
            if connection.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal":
                return
            raise SelectionDatabaseError("Selection database could not enable WAL mode")
        except sqlite3.OperationalError as exc:
            message = str(exc).lower()
            if time.monotonic() >= deadline or not ("locked" in message or "busy" in message):
                raise
            time.sleep(0.025)


def _validate_schema(connection: sqlite3.Connection) -> None:
    columns = connection.execute("PRAGMA table_info(documents)").fetchall()
    expected = ("namespace", "id", "revision", "payload", "created_at", "updated_at")
    if tuple(column["name"] for column in columns) != expected or tuple(column["pk"] for column in columns[:2]) != (1, 2):
        raise SelectionDatabaseError("Invalid selection database document schema")


def _encode(payload: dict) -> str:
    if not isinstance(payload, dict):
        raise SelectionDatabaseError("Selection document payload must be a JSON object")
    try:
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise SelectionDatabaseError("Invalid selection document payload") from exc


def _reject_constant(value: Any) -> None:
    raise ValueError(f"Non-finite JSON value: {value}")


def _document(row: sqlite3.Row) -> Document:
    try:
        payload = json.loads(row["payload"], parse_constant=_reject_constant)
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        if not isinstance(row["revision"], int) or row["revision"] < 1:
            raise ValueError("invalid document revision")
    except (ValueError, TypeError) as exc:
        raise SelectionDatabaseError(f"Invalid stored document: {row['namespace']}/{row['id']}") from exc
    return Document(row["namespace"], row["id"], row["revision"], payload, row["created_at"], row["updated_at"])
