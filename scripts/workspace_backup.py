#!/usr/bin/env python3
"""Private complete application-data backup and isolated, non-overwriting restore.

Does not import the application or read .env. SQLite backup captures committed
WAL content. If any source changes during collection, the operation fails.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3

_spec = importlib.util.spec_from_file_location("selection_backup", Path(__file__).with_name("workbench_backup.py"))
selection = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(selection)
BackupError = selection.BackupError
FORMAT = "productscout-workspace-backup-v1"
MANIFEST = "workspace-manifest.json"
RESTORE_RECEIPT = ".productscout-restore.json"
RESTORE_MANIFEST = ".productscout-backup-manifest.json"
PATH_KEYS = {"raw_archive_path", "raw_file_path", "archive_path", "stored_path", "attachment_path"}
DB_SUFFIXES = {".db", ".sqlite", ".sqlite3"}
ROLE_PATHS = {"selection": "backend/data/selection.sqlite3", "auth": "backend/product_scout.db",
              "official_cache": "data/amazon_official_cache.db", "credentials": "backend/data/private/api_keys.json",
              "jwt_secret": "backend/data/private/jwt_secret"}
OPTIONAL_ROLES = {"official_cache", "credentials", "jwt_secret"}


def digest(path):
    return selection.digest(Path(path))


def _json_write(path, value):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


def _mkdir(path, root):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    cursor = path
    while cursor == root or root in cursor.parents:
        os.chmod(cursor, 0o700)
        if cursor == root:
            break
        cursor = cursor.parent


def _safe_path(root, relative):
    rel = Path(relative)
    if rel.is_absolute() or not rel.parts or ".." in rel.parts:
        raise BackupError("Invalid archive path")
    cursor = root
    for part in rel.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise BackupError("Symlink entries are not permitted")
    if root.resolve() not in cursor.resolve().parents:
        raise BackupError("Archive entry escaped its root")
    return cursor


def _private_tree(root):
    if root.is_symlink() or (root.stat().st_mode & 0o077):
        raise BackupError("Backup/restore directory must be private (0700)")
    for path in root.rglob("*"):
        if path.is_symlink():
            raise BackupError("Symlink entries are not permitted")
        if path.stat().st_mode & 0o077:
            raise BackupError("Backup entry is not private: " + str(path.relative_to(root)) + " " + oct(path.stat().st_mode & 0o777))


def database_metadata(path, *, role=None):
    if role == "selection":
        return selection.inspect_database(path)
    connection = selection.readonly(path)
    try:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise BackupError("Database integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError("Database foreign-key check failed")
        schema = connection.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
        counts = {}
        for kind, name, _ in schema:
            if kind == "table":
                counts[name] = connection.execute('SELECT COUNT(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
        if role == "auth" and "users" not in counts:
            raise BackupError("Account database lacks users table")
        if role == "official_cache" and "amazon_official_cache" not in counts:
            raise BackupError("Official cache database has an unexpected schema")
        return {"user_version": connection.execute("PRAGMA user_version").fetchone()[0],
                "schema_sha256": hashlib.sha256(json.dumps(schema, ensure_ascii=False).encode()).hexdigest(),
                "table_counts": counts}
    finally:
        connection.close()


def _references(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in PATH_KEYS and isinstance(child, str) and child:
                expected = value.get("raw_file_hash") or value.get("file_hash")
                yield child, expected
            yield from _references(child)
    elif isinstance(value, list):
        for child in value:
            yield from _references(child)


def _documents(path):
    connection = selection.readonly(path)
    try:
        return [json.loads(encoded) for (encoded,) in connection.execute("SELECT payload FROM documents")]
    finally:
        connection.close()


def _artifact_json(path):
    if path.suffix not in {".json", ".jsonl"}:
        return []
    try:
        if path.suffix == ".jsonl":
            return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        return [json.loads(path.read_text())]
    except (UnicodeError, ValueError):
        # An uploaded original is opaque bytes; its own parser owns validity.
        return []


def validate_references(root, manifest):
    entries = {entry["original_path"]: entry for entry in manifest["files"]}
    originals, ledger_ids, raw_refs = [], set(), []
    for entry in manifest["files"]:
        path = _safe_path(root, entry["path"])
        if entry.get("role") == "selection":
            originals.extend(_documents(path))
        elif entry["kind"] == "artifact":
            records = _artifact_json(path)
            originals.extend(records)
            if path.suffix == ".jsonl":
                for record in records:
                    if isinstance(record, dict):
                        ledger_ids.update(str(record[key]) for key in ("evidence_id", "id") if record.get(key))
                        if path.name == "evidence_records.jsonl" and record.get("record_id"):
                            ledger_ids.add(str(record["record_id"]))
    for document in originals:
        raw_refs.extend(_references(document))
    resolved = {}
    for original, expected in raw_refs:
        absolute = str(Path(original).absolute().resolve())
        entry = entries.get(absolute)
        if entry is None or entry["kind"] != "artifact":
            raise BackupError("Referenced original is missing from the backup; add its archive root explicitly")
        if isinstance(expected, str):
            expected = expected.removeprefix("sha256:")
            if len(expected) == 64 and all(c in "0123456789abcdefABCDEF" for c in expected) and expected.lower() != entry["sha256"]:
                raise BackupError("Referenced original hash does not match the archived file")
        resolved[absolute] = {"original_path": absolute, "path": entry["path"], "sha256": entry["sha256"]}
    for entry in manifest["files"]:
        if entry.get("role") != "selection":
            continue
        for reference in entry["database"].get("external_references", []):
            if reference["kind"] == "evidence_reference" and reference["value"] not in ledger_ids:
                raise BackupError("Referenced external evidence ID is absent from the archived ledger")
    return {"raw_artifacts": sorted(resolved.values(), key=lambda item: item["original_path"]),
            "external_evidence_ids_found": sorted(ledger_ids)}


def _inventory(repo, roles, asset_roots):
    entries = {}
    for role, source in roles.items():
        source = source.absolute()
        if source.is_symlink():
            raise BackupError("Required application path cannot be a symlink")
        source = source.resolve()
        if not source.exists() and role in OPTIONAL_ROLES:
            continue
        if not source.is_file():
            raise BackupError("Required running-application file is absent: " + role)
        if role in {"credentials", "jwt_secret"}:
            relative = "backend/data/private/" + ("api_keys.json" if role == "credentials" else "jwt_secret")
            kind = "private"
        else:
            relative = ROLE_PATHS[role]
            kind = "sqlite"
        if str(source) in entries:
            raise BackupError("Distinct database/secret roles cannot share a source file")
        entries[str(source)] = {"source": source, "path": relative, "kind": kind, "role": role}
    roots = [(repo / "data", "data"), (repo / "backend/data", "backend/data")]
    roots += [(Path(root).absolute().resolve(), f"external-assets/{index}") for index, root in enumerate(asset_roots)]
    for source_root, prefix in roots:
        if not source_root.exists():
            continue
        if source_root.is_symlink() or not source_root.is_dir():
            raise BackupError("Asset root must be a real directory")
        for source in sorted(source_root.rglob("*")):
            if source.is_symlink():
                raise BackupError("Asset roots must not contain symlinks")
            if not source.is_file() or str(source.absolute()) in entries:
                continue
            if source.name.endswith(("-wal", "-shm", "-journal", ".lock")):
                continue
            if "private" in source.relative_to(source_root).parts:
                raise BackupError("Unclassified private file; declare it before claiming a complete backup")
            kind = "sqlite" if source.suffix in DB_SUFFIXES else "artifact"
            entries[str(source.absolute())] = {"source": source.absolute(),
                "path": str(Path(prefix) / source.relative_to(source_root)), "kind": kind, "role": None}
    paths = [entry["path"] for entry in entries.values()]
    if len(paths) != len(set(paths)):
        raise BackupError("Backup destination mapping collides")
    return list(entries.values())


def create_workspace_backup(repo_root, output, *, selection_db=None, auth_db=None, official_cache=None,
                            credentials=None, jwt_secret=None, asset_roots=()):
    repo, output = Path(repo_root).absolute().resolve(), Path(output).absolute()
    roles = {"selection": Path(selection_db or repo / "backend/data/selection.sqlite3"),
             "auth": Path(auth_db or repo / "backend/product_scout.db"),
             "official_cache": Path(official_cache or repo / "data/amazon_official_cache.db"),
             "credentials": Path(credentials or repo / "backend/data/private/api_keys.json"),
             "jwt_secret": Path(jwt_secret or repo / "backend/data/private/jwt_secret")}
    entries = _inventory(repo, roles, asset_roots)
    if any(root.absolute() == output or root.absolute() in output.parents for root in [repo / "data", repo / "backend/data", *map(Path, asset_roots)]):
        raise BackupError("Backup output must be outside collected data roots")
    connections, fingerprints = {}, {}
    created = False
    try:
        for entry in entries:
            source = entry["source"]
            if entry["kind"] == "sqlite":
                connection = selection.readonly(source)
                connections[str(source)] = (connection, connection.execute("PRAGMA data_version").fetchone()[0])
            else:
                fingerprints[str(source)] = digest(source)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.mkdir(mode=0o700)  # Atomic reservation; never overwrite a prior backup.
        created = True
        manifest = {"format": FORMAT, "created_at": datetime.now(timezone.utc).isoformat(),
                    "scope": "application_data_with_credentials", "source_repository": str(repo),
                    "consistency": "each SQLite online snapshot plus unchanged-source validation across collection",
                    "not_included": ["application source and dependencies", "external services and unlisted external data roots", "1688 browser profile and scraper database unless supplied as an asset root"],
                    "absent_roles": [{"role": role, "path": ROLE_PATHS[role],
                                      "state": "not_initialized" if role == "official_cache" else "not_initialized_or_external_source",
                                      "restoration": "initialize_on_first_use" if role == "official_cache" else "requires_explicit_configuration_if_previously_external"}
                                     for role, source in roles.items() if role in OPTIONAL_ROLES and not source.exists()],
                    "files": []}
        for entry in entries:
            source, kind = entry["source"], entry["kind"]
            target = _safe_path(output, entry["path"])
            _mkdir(target.parent, output)
            if kind == "sqlite":
                destination = sqlite3.connect(target)
                try:
                    connections[str(source)][0].backup(destination, pages=128, sleep=0.01)
                    destination.execute("PRAGMA journal_mode=DELETE")
                    destination.commit()
                finally:
                    destination.close()
                selection.standalone_snapshot(target)
            else:
                shutil.copyfile(source, target)
            os.chmod(target, 0o600)
            record = {"path": entry["path"], "original_path": str(source), "kind": kind,
                      "role": entry["role"], "sha256": digest(target), "bytes": target.stat().st_size, "mode": "0600"}
            if kind != "sqlite" and record["sha256"] != fingerprints[str(source)]:
                raise BackupError("Source file changed while being copied")
            if kind == "sqlite":
                record["database"] = database_metadata(target, role=entry["role"])
            manifest["files"].append(record)
        if {str(x["source"]) for x in _inventory(repo, roles, asset_roots)} != {str(x["source"]) for x in entries}:
            raise BackupError("Source file inventory changed during backup; retry after writes stop")
        for source, expected in fingerprints.items():
            if digest(Path(source)) != expected:
                raise BackupError("Source file changed during backup; retry after writes stop")
        for connection, version in connections.values():
            if connection.execute("PRAGMA data_version").fetchone()[0] != version:
                raise BackupError("Source database changed during backup; retry after writes stop")
        manifest["references"] = validate_references(output, manifest)
        _json_write(output / MANIFEST, manifest)
        verify_workspace_backup(output)
        return {"backup": str(output), "files": len(entries), "scope": manifest["scope"],
                "raw_references": len(manifest["references"]["raw_artifacts"])}
    except Exception:
        if created:
            shutil.rmtree(output)
        raise
    finally:
        for connection, _ in connections.values():
            connection.close()


def verify_workspace_identity(root):
    """A valid hash for each file cannot prove they belong to one workspace."""
    auth = selection.readonly(root / ROLE_PATHS["auth"])
    try:
        has_scope = auth.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workspace_scope'").fetchone()
        identity = auth.execute("SELECT scope,binding FROM workspace_scope WHERE id=1").fetchone() if has_scope else None
    finally:
        auth.close()
    db = selection.readonly(root / ROLE_PATHS["selection"])
    try:
        doc = db.execute("SELECT payload FROM documents WHERE namespace='workspace_scope' AND id='identity'").fetchone()
    finally:
        db.close()
    marker = root / "backend/data/workspace.binding"
    scope, binding = identity if identity else ("test", "")
    if scope == "test" and binding == "" and not doc and not marker.exists():
        return
    if (scope != "production" or not binding or not doc or json.loads(doc[0]) != {"binding": binding}
            or not marker.is_file() or marker.is_symlink() or marker.read_text() != binding):
        raise BackupError("Workspace binding mismatch")


def verify_workspace_backup(backup):
    root = Path(backup).absolute()
    _private_tree(root)
    manifest = json.loads((root / MANIFEST).read_text())
    if manifest.get("format") != FORMAT or not isinstance(manifest.get("files"), list):
        raise BackupError("Unknown workspace backup format")
    seen, originals = set(), set()
    for entry in manifest["files"]:
        if entry["path"] in seen or entry["original_path"] in originals:
            raise BackupError("Duplicate archive entry")
        seen.add(entry["path"]); originals.add(entry["original_path"])
        path = _safe_path(root, entry["path"])
        if not path.is_file() or path.stat().st_size != entry["bytes"] or digest(path) != entry["sha256"]:
            raise BackupError("Backup file checksum/size mismatch")
        if entry["kind"] == "sqlite" and database_metadata(path, role=entry.get("role")) != entry["database"]:
            raise BackupError("Database metadata or references changed")
    present = {entry.get("role") for entry in manifest["files"]}
    absent = {entry.get("role") for entry in manifest.get("absent_roles", [])}
    if not {"selection", "auth"} <= present or not set(ROLE_PATHS) <= present | absent or present & absent or not absent <= OPTIONAL_ROLES:
        raise BackupError("Required application roles missing")
    for entry in manifest.get("absent_roles", []):
        if entry.get("path") != ROLE_PATHS[entry["role"]] or _safe_path(root, entry["path"]).exists():
            raise BackupError("An explicitly absent role unexpectedly has a file")
    actual_files = {str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()}
    if actual_files != seen | {MANIFEST}:
        raise BackupError("Unlisted or missing backup files")
    verify_workspace_identity(root)
    if validate_references(root, manifest) != manifest.get("references"):
        raise BackupError("Archived reference manifest mismatch")
    return manifest


def restore_workspace_backup(backup, destination):
    source, target = Path(backup).absolute(), Path(destination).absolute()
    manifest = verify_workspace_backup(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.mkdir(mode=0o700)
    try:
        for entry in manifest["files"]:
            path = _safe_path(target, entry["path"])
            _mkdir(path.parent, target)
            shutil.copyfile(_safe_path(source, entry["path"]), path)
            os.chmod(path, 0o600)
            if digest(path) != entry["sha256"]:
                raise BackupError("Restored file checksum mismatch")
            if entry["kind"] == "sqlite" and database_metadata(path, role=entry.get("role")) != entry["database"]:
                raise BackupError("Restored database metadata mismatch")
        verify_workspace_identity(target)
        if validate_references(target, manifest) != manifest["references"]:
            raise BackupError("Restored references differ")
        shutil.copyfile(source / MANIFEST, target / RESTORE_MANIFEST)
        os.chmod(target / RESTORE_MANIFEST, 0o600)
        _json_write(target / RESTORE_RECEIPT, {"format": "productscout-workspace-restore-v1",
            "restored_at": datetime.now(timezone.utc).isoformat(), "backup_manifest": RESTORE_MANIFEST,
            "backup_manifest_sha256": digest(target / RESTORE_MANIFEST),
            "original_bytes_preserved": True})
        _private_tree(target)
        return {"restored_to": str(target), "files": len(manifest["files"]),
                "absent_roles": manifest.get("absent_roles", []),
                "restore_manifest": str(target / RESTORE_RECEIPT),
                "environment": {"PRODUCTSCOUT_RESTORE_MANIFEST": str(target / RESTORE_RECEIPT),
                    "PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS": "1",
                    "ENABLE_EXTERNAL_MARKET_SIGNALS": "false", "GOOGLE_PATENTS_BIGQUERY_ENABLED": "false",
                    "SELECTION_DB_PATH": str(target / "backend/data/selection.sqlite3"),
                    "DATABASE_URL": "sqlite+aiosqlite:///" + str(target / "backend/product_scout.db"),
                    "CREDENTIAL_STORE_PATH": str(target / "backend/data/private/api_keys.json"),
                    "JWT_SECRET_PATH": str(target / "backend/data/private/jwt_secret")}}
    except Exception:
        shutil.rmtree(target)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--repo-root", type=Path, required=True)
    create.add_argument("--output", type=Path, required=True)
    for name in ("selection-db", "auth-db", "official-cache", "credentials", "jwt-secret"):
        create.add_argument("--" + name, type=Path)
    create.add_argument("--asset-root", type=Path, action="append", default=[])
    verify = sub.add_parser("verify"); verify.add_argument("--backup", type=Path, required=True)
    restore = sub.add_parser("restore"); restore.add_argument("--backup", type=Path, required=True)
    restore.add_argument("--destination", type=Path, required=True)
    args = vars(parser.parse_args()); command = args.pop("command")
    try:
        if command == "create":
            args["asset_roots"] = args.pop("asset_root")
            result = create_workspace_backup(**args)
        elif command == "verify":
            value = verify_workspace_backup(args["backup"])
            result = {"verified": True, "files": len(value["files"]), "scope": value["scope"]}
        else:
            result = restore_workspace_backup(**args)
        print(json.dumps(result, ensure_ascii=False, indent=2)); return 0
    except (BackupError, OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        # Never echo serialized data or exception bodies from private files.
        print("备份/恢复未完成；请核对私有权限、完整源文件、引用和全新目标目录。"); return 1


if __name__ == "__main__":
    raise SystemExit(main())
