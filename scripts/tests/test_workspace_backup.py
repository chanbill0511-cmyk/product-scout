import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("workspace_backup", SCRIPTS / "workspace_backup.py")
backup = importlib.util.module_from_spec(spec); spec.loader.exec_module(backup)
spec = importlib.util.spec_from_file_location("archive_paths", SCRIPTS.parent / "backend/app/core/archive_paths.py")
paths = importlib.util.module_from_spec(spec); spec.loader.exec_module(paths)


class WorkspaceBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.repo = self.root / "source"
        (self.repo / "backend/data/private").mkdir(parents=True)
        (self.repo / "data/market_imports").mkdir(parents=True)
        self.original = self.repo / "data/market_imports/report.csv"
        self.original.write_bytes(b"keyword,count\nfixture,0\n")
        self.credentials = self.repo / "backend/data/private/api_keys.json"
        self.credentials.write_bytes(b'{"amazon_sp":{"refresh_token":"synthetic-only"}}')
        self.secret = self.repo / "backend/data/private/jwt_secret"
        self.secret.write_bytes(b"synthetic-jwt-secret-for-backup-only")
        self.db = sqlite3.connect(self.repo / "backend/data/selection.sqlite3")
        self.addCleanup(self.db.close)
        self.db.executescript('''PRAGMA journal_mode=WAL; PRAGMA user_version=1;
            CREATE TABLE documents(namespace TEXT,id TEXT,revision INTEGER,payload TEXT,
                                   created_at TEXT,updated_at TEXT,PRIMARY KEY(namespace,id));''')
        self.candidate = {"name": "Synthetic", "sections": {}, "decision_snapshots": [],
                          "archive": {"raw_archive_path": str(self.original), "raw_file_hash": "sha256:" + backup.digest(self.original)}}
        self.put("candidates", "p1", self.candidate)
        for filename, schema in (("backend/product_scout.db", "CREATE TABLE users(id INTEGER PRIMARY KEY, password_hash TEXT)"),
                                 ("data/amazon_official_cache.db", "CREATE TABLE amazon_official_cache(cache_key TEXT PRIMARY KEY,value_json TEXT)")):
            with sqlite3.connect(self.repo / filename) as db:
                db.execute(schema)
        (self.repo / "data/evidence_records.jsonl").write_text(json.dumps({"evidence_id": "e1", "stored_path": str(self.original)}) + "\n")
        self.output = self.root / "backup"

    def put(self, namespace, identity, payload):
        self.db.execute("INSERT OR REPLACE INTO documents VALUES(?,?,?,?,?,?)",
                        (namespace, identity, 1, json.dumps(payload), "2026-11-09T00:00:00+00:00", "2026-11-09T00:00:00+00:00"))
        self.db.commit()

    def test_test_accounts_cannot_restore_bound_selection(self):
        self.put("workspace_scope", "identity", {"binding": "foreign"})
        with self.assertRaisesRegex(backup.BackupError, "binding"):
            backup.create_workspace_backup(self.repo, self.output)
        self.assertFalse(self.output.exists())

    def add_job(self, bound=False):
        def digest(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        request = {"asin": "B012345678", "marketplace": "US", "seller_account_alias": "default"}
        job = {"job_id": "j1", "project_id": "p1", "request_id": "req1", "expected_revision": 1,
               "request": request, "scope": {"marketplace": "US"}, "credential_scope": "synthetic-scope",
               "trigger": "manual", "status": "succeeded" if bound else "queued", "result_available": bound,
               "result": {"snapshot_id": "s1", "job_id": "j1", "components": {}} if bound else None,
               "binding_status": "bound" if bound else "pending"}
        job["input_hash"] = digest(["p1", 1, job["scope"], job["credential_scope"], request, "manual"])
        if bound:
            self.candidate["amazon_official"] = {"api_snapshots": [{**job["result"], "candidate_scope": job["scope"]}]}
            self.put("candidates", "p1", self.candidate)
        index = {"job_id": "j1", "project_id": "p1", "request_id": "req1", "expected_revision": 1,
                 "submission": request, "trigger": "manual",
                 "signature": digest({"project_id": "p1", "revision": 1, "request": request, "trigger": "manual"})}
        self.put("amazon_refresh_jobs", "j1", job)
        self.put("amazon_refresh_job_requests", digest(["p1", "req1"]), index)

    def test_complete_private_backup_and_isolated_restore_preserve_bytes_and_jobs(self):
        self.add_job(bound=True)
        source_keys = self.credentials.read_bytes()
        result = backup.create_workspace_backup(self.repo, self.output)
        self.assertGreaterEqual(result["files"], 7)
        manifest = backup.verify_workspace_backup(self.output)
        self.assertEqual(len(manifest["references"]["raw_artifacts"]), 1)
        destination = self.root / "restored"
        restored = backup.restore_workspace_backup(self.output, destination)
        self.assertEqual((destination / "backend/data/private/api_keys.json").read_bytes(), source_keys)
        self.assertEqual((destination / "backend/data/private/jwt_secret").read_bytes(), self.secret.read_bytes())
        for item in destination.rglob("*"):
            self.assertEqual(item.stat().st_mode & 0o777, 0o700 if item.is_dir() else 0o600)
        with sqlite3.connect(destination / "backend/data/selection.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM documents WHERE namespace='amazon_refresh_jobs'").fetchone()[0], 1)
            payload = json.loads(db.execute("SELECT payload FROM documents WHERE id='p1'").fetchone()[0])
        self.assertEqual(payload["archive"]["raw_archive_path"], str(self.original))
        original_bytes = self.original.read_bytes()
        self.original.unlink()
        resolved = paths.resolve_archive_path(str(self.original), allowed_roots=[self.repo / "data/market_imports"],
                                               restore_manifest=Path(restored["restore_manifest"]))
        self.assertEqual(resolved.read_bytes(), original_bytes)
        self.assertEqual(self.credentials.read_bytes(), source_keys)

    def test_wal_snapshot_is_independent_and_auth_content_preserved(self):
        with sqlite3.connect(self.repo / "backend/product_scout.db") as db:
            db.execute("INSERT INTO users VALUES(1,'synthetic-password-hash')")
        backup.create_workspace_backup(self.repo, self.output)
        self.put("fee_versions", "later", {})
        destination = self.root / "restored"
        backup.restore_workspace_backup(self.output, destination)
        with sqlite3.connect(destination / "backend/data/selection.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM documents WHERE namespace='fee_versions'").fetchone()[0], 0)
        with sqlite3.connect(destination / "backend/product_scout.db") as db:
            self.assertEqual(db.execute("SELECT password_hash FROM users").fetchone()[0], "synthetic-password-hash")

    def test_uninitialized_secret_is_explicitly_absent_and_not_fabricated(self):
        self.secret.unlink()
        backup.create_workspace_backup(self.repo, self.output)
        manifest = backup.verify_workspace_backup(self.output)
        self.assertEqual([entry["role"] for entry in manifest["absent_roles"]], ["jwt_secret"])
        target = self.root / "restored"
        result = backup.restore_workspace_backup(self.output, target)
        self.assertEqual(result["absent_roles"], manifest["absent_roles"])
        self.assertFalse((target / "backend/data/private/jwt_secret").exists())

    def test_missing_original_reference_fails(self):
        self.original.unlink()
        with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)
        self.assertFalse(self.output.exists())

    def test_wrong_original_hash_fails(self):
        self.original.write_bytes(b"tampered")
        with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)

    def test_explicit_external_root_is_required_for_external_original(self):
        external = self.root / "external"; external.mkdir(); original = external / "extra.csv"; original.write_bytes(b"fixture")
        self.candidate["archive"] = {"raw_archive_path": str(original)}; self.put("candidates", "p1", self.candidate)
        with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)
        backup.create_workspace_backup(self.repo, self.output, asset_roots=[external])
        self.assertIn(str(original.resolve()), [x["original_path"] for x in backup.verify_workspace_backup(self.output)["files"]])

    def test_existing_destination_is_never_overwritten(self):
        backup.create_workspace_backup(self.repo, self.output)
        target = self.root / "existing"; target.mkdir(); sentinel = target / "keep"; sentinel.write_text("unchanged")
        with self.assertRaises(FileExistsError): backup.restore_workspace_backup(self.output, target)
        self.assertEqual(sentinel.read_text(), "unchanged")
        with self.assertRaises(FileExistsError): backup.create_workspace_backup(self.repo, self.output)
        self.assertTrue((self.output / backup.MANIFEST).is_file())

    def test_corrupted_file_and_world_readable_backup_are_rejected(self):
        backup.create_workspace_backup(self.repo, self.output)
        copied = self.output / "data/market_imports/report.csv"
        os.chmod(copied, 0o644)
        with self.assertRaises(backup.BackupError): backup.verify_workspace_backup(self.output)
        os.chmod(copied, 0o600); copied.write_bytes(b"changed")
        with self.assertRaises(backup.BackupError): backup.restore_workspace_backup(self.output, self.root / "no-restore")

    def test_symlink_asset_and_manifest_traversal_are_rejected(self):
        link = self.repo / "data/linked.csv"; link.symlink_to(self.original)
        with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)
        link.unlink(); backup.create_workspace_backup(self.repo, self.output)
        path = self.output / backup.MANIFEST; manifest = json.loads(path.read_text()); manifest["files"][0]["path"] = "../escape"
        path.write_text(json.dumps(manifest))
        with self.assertRaises(backup.BackupError): backup.verify_workspace_backup(self.output)

    def test_source_mutation_during_copy_fails_without_publishing_complete_backup(self):
        copy = shutil.copyfile
        def mutate(source, target, *args, **kwargs):
            result = copy(source, target, *args, **kwargs)
            if Path(source).resolve() == self.original.resolve(): self.original.write_bytes(b"concurrent change")
            return result
        with patch.object(backup.shutil, "copyfile", mutate):
            with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)
        self.assertFalse(self.output.exists())

    def test_database_change_during_collection_rejects_cross_file_snapshot(self):
        standalone = backup.selection.standalone_snapshot
        changed = False
        def mutate(path):
            nonlocal changed
            standalone(path)
            if not changed:
                changed = True
                self.put("fee_versions", "concurrent", {})
        with patch.object(backup.selection, "standalone_snapshot", mutate):
            with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)
        self.assertFalse(self.output.exists())

    def test_orphan_job_request_and_altered_frozen_input_fail(self):
        self.add_job()
        self.db.execute("DELETE FROM documents WHERE namespace='amazon_refresh_job_requests'"); self.db.commit()
        with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)
        self.add_job()
        job = json.loads(self.db.execute("SELECT payload FROM documents WHERE namespace='amazon_refresh_jobs'").fetchone()[0])
        job["request"]["asin"] = "B099999999"; self.put("amazon_refresh_jobs", "j1", job)
        with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)

    def test_bound_job_must_match_candidate_snapshot(self):
        self.add_job(bound=True)
        self.candidate["amazon_official"]["api_snapshots"][0]["components"] = {"changed": True}
        self.put("candidates", "p1", self.candidate)
        with self.assertRaises(backup.BackupError): backup.create_workspace_backup(self.repo, self.output)

    def test_restore_resolver_rejects_private_data_tampering_and_missing_mapping(self):
        backup.create_workspace_backup(self.repo, self.output); target = self.root / "restored"
        result = backup.restore_workspace_backup(self.output, target); receipt = Path(result["restore_manifest"])
        with self.assertRaises(paths.ArchivePathError):
            paths.resolve_archive_path(self.credentials, allowed_roots=[self.repo], restore_manifest=receipt)
        with self.assertRaises(paths.ArchivePathError):
            paths.resolve_archive_path(self.repo / "not-included.csv", allowed_roots=[self.repo], restore_manifest=receipt)
        (target / "data/market_imports/report.csv").write_bytes(b"tampered")
        with self.assertRaises(paths.ArchivePathError):
            paths.resolve_archive_path(self.original, allowed_roots=[self.repo], restore_manifest=receipt)


if __name__ == "__main__": unittest.main()
