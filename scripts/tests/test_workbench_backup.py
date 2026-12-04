import importlib.util
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("workbench_backup", Path(__file__).parents[1] / "workbench_backup.py")
backup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(backup)


class WorkbenchBackupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source = self.root / "selection.sqlite3"
        self.connection = sqlite3.connect(self.source)
        self.addCleanup(self.connection.close)
        self.connection.executescript('''
            PRAGMA journal_mode=WAL;
            PRAGMA user_version=1;
            CREATE TABLE documents(namespace TEXT, id TEXT, revision INTEGER, payload TEXT,
                                   created_at TEXT, updated_at TEXT, PRIMARY KEY(namespace,id));
        ''')
        self.payload = {
            "name": "backup fixture", "sections": {},
            "decision_snapshots": [{"snapshot_id": "snapshot-1", "system_assessment": {"assessment_id": "assessment-1", "evaluation_context": {"candidate_scope": {}, "return_risk_tasks": [], "official_snapshots": []}}, "sections": {}, "versions": {}}],
            "user_decision": {"decision": "WATCH", "assessment_id": "assessment-1", "assessment_snapshot_id": "snapshot-1"},
            "overrides": [{"decision": "WATCH", "assessment_id": "assessment-1", "assessment_snapshot_id": "snapshot-1"}],
        }
        self.connection.execute("INSERT INTO documents VALUES(?,?,?,?,?,?)", ("candidates", "p1", 2, json.dumps(self.payload), "time", "time"))
        self.connection.commit()

    def test_wal_snapshot_restore_is_consistent_and_independent_of_later_writes(self):
        target = self.root / "backup.sqlite3"
        manifest = backup.create_backup(self.source, target)
        self.assertEqual(manifest["namespace_counts"], {"candidates": 1})
        self.assertEqual(manifest["verified_decision_references"], 2)
        self.connection.execute("INSERT INTO documents VALUES(?,?,?,?,?,?)", ("fee_versions", "later", 1, "{}", "time", "time"))
        self.connection.commit()
        restored = self.root / "restored.sqlite3"
        result = backup.restore_backup(target, restored)
        self.assertEqual(result["sha256"], manifest["sha256"])
        with sqlite3.connect(restored) as connection:
            row = connection.execute("SELECT revision,payload FROM documents WHERE id='p1'").fetchone()
            self.assertEqual(row[0], 2)
            self.assertEqual(json.loads(row[1]), self.payload)
            self.assertEqual(connection.execute("SELECT count(*) FROM documents").fetchone()[0], 1)

    def test_missing_source_does_not_create_an_empty_database(self):
        missing = self.root / "absent.sqlite3"
        with self.assertRaises(backup.BackupError):
            backup.create_backup(missing, self.root / "backup.sqlite3")
        self.assertFalse(missing.exists())
        self.assertFalse((self.root / "backup.sqlite3").exists())

    def test_tampered_snapshot_is_rejected(self):
        target = self.root / "backup.sqlite3"
        backup.create_backup(self.source, target)
        with target.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaises(backup.BackupError):
            backup.restore_backup(target, self.root / "restored.sqlite3")
        self.assertFalse((self.root / "restored.sqlite3").exists())

    def test_existing_restore_target_is_preserved(self):
        target = self.root / "backup.sqlite3"
        backup.create_backup(self.source, target)
        restored = self.root / "existing.sqlite3"
        restored.write_bytes(b"existing data")
        with self.assertRaises(backup.BackupError):
            backup.restore_backup(target, restored)
        self.assertEqual(restored.read_bytes(), b"existing data")

    def test_broken_decision_reference_fails_validation(self):
        self.payload["user_decision"]["assessment_snapshot_id"] = "missing"
        self.connection.execute("UPDATE documents SET payload=?", (json.dumps(self.payload),))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.create_backup(self.source, self.root / "backup.sqlite3")

    def test_unknown_schema_is_not_silently_accepted(self):
        self.connection.execute("PRAGMA user_version=9")
        with self.assertRaises(backup.BackupError):
            backup.create_backup(self.source, self.root / "backup.sqlite3")

    def test_v1_with_missing_columns_or_wrong_primary_key_is_rejected(self):
        for columns in (
            "namespace TEXT,id TEXT,revision INTEGER,payload TEXT,PRIMARY KEY(namespace,id)",
            "namespace TEXT,id TEXT,revision INTEGER,payload TEXT,created_at TEXT,updated_at TEXT",
        ):
            self.connection.execute("DROP TABLE documents")
            self.connection.execute("CREATE TABLE documents(" + columns + ")")
            self.connection.commit()
            with self.assertRaises(backup.BackupError):
                backup.create_backup(self.source, self.root / "backup.sqlite3")

    def test_candidate_structure_that_application_cannot_read_is_rejected(self):
        self.connection.execute("UPDATE documents SET payload='{}'")
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.create_backup(self.source, self.root / "backup.sqlite3")

    def test_snapshot_without_actual_evaluation_context_is_not_called_complete(self):
        self.payload["decision_snapshots"][0]["system_assessment"].pop("evaluation_context")
        self.connection.execute("UPDATE documents SET payload=?", (json.dumps(self.payload),))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.create_backup(self.source, self.root / "backup.sqlite3")

    def test_official_snapshot_reference_detects_changed_archived_content(self):
        original = {"snapshot_id": "official-1", "return_topics": ["original concern"]}
        content_hash = "sha256:" + hashlib.sha256(json.dumps(original, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.payload["amazon_official"] = {"api_snapshots": [original]}
        self.payload["decision_snapshots"][0]["system_assessment"]["evaluation_context"]["official_snapshots"] = [
            {"collection": "api_snapshots", "snapshot_id": "official-1", "content_hash": content_hash},
        ]
        self.connection.execute("UPDATE documents SET payload=?", (json.dumps(self.payload),))
        self.connection.commit()
        backup.create_backup(self.source, self.root / "valid.sqlite3")
        original["return_topics"] = ["changed after decision"]
        self.connection.execute("UPDATE documents SET payload=?", (json.dumps(self.payload),))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.create_backup(self.source, self.root / "invalid.sqlite3")

    def test_external_originals_are_declared_but_not_misrepresented_as_backed_up(self):
        original = self.root / "original.csv"
        original.write_text("keyword,volume\nbag,120\n")
        self.payload["report"] = {"raw_archive_path": str(original), "evidence_id": "ledger-record-1"}
        self.payload["sections"]["market"] = {"demand_bundles": [{"bundle_id": "local-demand"}]}
        self.payload["sections"]["cost"] = {"evidence_ids": ["local-demand"]}
        self.connection.execute("UPDATE documents SET payload=?", (json.dumps(self.payload),))
        self.connection.commit()
        target = self.root / "backup.sqlite3"
        manifest = backup.create_backup(self.source, target)
        self.assertEqual(manifest["scope"], "selection_database_only")
        self.assertIn("EvidenceHub ledger", manifest["not_included"])
        self.assertFalse(any(item["value"] == "local-demand" for item in manifest["external_references"]))
        original.unlink()
        verified = backup.verify_backup(target)
        self.assertTrue(any(item["status"] == "missing" for item in verified["external_artifact_status_now"]))
        restored = backup.restore_backup(target, self.root / "restored.sqlite3")
        self.assertEqual(restored["sha256"], manifest["sha256"])




    def _add_market_binding(self):
        original = self.root / "report.csv"
        original.write_text("keyword,search_volume\nbag,30\n")
        raw_hash = "sha256:" + hashlib.sha256(original.read_bytes()).hexdigest()
        content = {"hash": raw_hash.removeprefix("sha256:"), "marketplace": "US", "keyword": "bag",
                   "import_type": "traffic_keywords", "sheet_name": None, "mapping": {"keyword": "keyword"}}
        report = {"import_id": "mi_1", "content_id": "mc_1", "column_mapping": content["mapping"],
                  "raw_file_hash": raw_hash, "raw_archive_path": str(original), "captured_at": "2026-11-01T00:00:00+00:00",
                  "report_date": "2026-11-01T00:00:00+00:00", "marketplace": "US", "keyword": "bag",
                  "import_type": "traffic_keywords", "sheet_name": None, "data_mode": "unknown", "source_reference": ""}
        anchor = {"content_identity": content, "report_date": report["report_date"]}
        for namespace, identity, payload in (("market_imports", "mi_1", report), ("market_import_contents", "mc_1", anchor),
                                              ("candidate_source_index", "source1", {"project_id": "p1"})):
            self.connection.execute("INSERT INTO documents VALUES(?,?,?,?,?,?)",
                                    (namespace, identity, 1, json.dumps(payload), "time", "time"))
        binding = {key: value for key, value in report.items() if key != "raw_archive_path"}
        binding["binding_id"] = "binding_1"
        self.payload["sections"]["market"] = {"market_import_bindings": [binding]}
        self.payload["sections"]["cost"] = {"evidence_ids": ["binding_1", "mi_1"]}
        self.connection.execute("UPDATE documents SET payload=? WHERE namespace='candidates'", (json.dumps(self.payload),))
        self.connection.commit()
        return report, anchor

    def test_market_catalog_and_bindings_are_internal_but_raw_original_is_external(self):
        self._add_market_binding()
        manifest = backup.create_backup(self.source, self.root / "backup.sqlite3")
        self.assertFalse(any(item["kind"] == "evidence_reference" for item in manifest["external_references"]))
        self.assertEqual(len(manifest["external_references"]), 1)
        self.assertEqual(manifest["external_artifact_status_at_backup"][0]["status"], "present_but_not_included")
        result = backup.restore_backup(self.root / "backup.sqlite3", self.root / "restored.sqlite3")
        self.assertEqual(result["namespace_counts"]["market_import_contents"], 1)

    def test_dangling_market_binding_or_changed_source_fails_validation(self):
        self._add_market_binding()
        self.connection.execute("DELETE FROM documents WHERE namespace='market_imports'")
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_content_date_cannot_be_refreshed_in_a_restorable_backup(self):
        report, _ = self._add_market_binding()
        report["report_date"] = report["captured_at"] = "2026-11-02T00:00:00+00:00"
        self.connection.execute("UPDATE documents SET payload=? WHERE namespace='market_imports'", (json.dumps(report),))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_source_index_owner_must_resolve_but_released_owner_is_valid(self):
        self._add_market_binding()
        self.connection.execute("UPDATE documents SET payload=? WHERE namespace='candidate_source_index'", ('{"project_id":null}',))
        self.connection.commit()
        backup.inspect_database(self.source)
        self.connection.execute("UPDATE documents SET payload=? WHERE namespace='candidate_source_index'", ('{"project_id":"missing"}',))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)



    def test_research_identity_index_restores_and_mismatched_identity_is_rejected(self):
        identity = {"marketplace": "US", "entrypoint": "competition", "direction_id": "direction-1",
                    "keyword": "bag", "category": "general", "title": "a direction", "offer_id": ""}
        key = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.payload["research_identity"] = identity
        self.payload["sections"]["evidence"] = {"research_notes": [{"research_note_id": "note1"}]}
        self.payload["sections"]["cost"] = {"evidence_ids": ["note1"]}
        self.connection.execute("UPDATE documents SET payload=? WHERE namespace='candidates'", (json.dumps(self.payload),))
        self.connection.execute("INSERT INTO documents VALUES(?,?,?,?,?,?)",
                                ("candidate_research_index", key, 1, '{"project_id":"p1"}', "time", "time"))
        self.connection.commit()
        manifest = backup.create_backup(self.source, self.root / "backup.sqlite3")
        self.assertFalse(any(item["value"] == "note1" for item in manifest["external_references"]))
        self.assertEqual(manifest["namespace_counts"]["candidate_research_index"], 1)
        identity["keyword"] = "another keyword"
        self.connection.execute("UPDATE documents SET payload=? WHERE namespace='candidates'", (json.dumps(self.payload),))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)



    def _add_launch_and_review(self):
        scope = {"marketplace":"US", "keyword":"fixture"}
        baseline_time = "2026-01-01T00:00:00+00:00"
        predicted = {"selling_price":12, "monthly_units":100, "formal_profit_eligible":True,
                     "prediction_recorded_at":baseline_time}
        snap = {"snapshot_id":"launch-snapshot","snapshot_kind":"launch_baseline","created_at":baseline_time,
                "system_assessment":{"assessment_id":"launch-assessment","evaluation_context":{
                    "candidate_scope":scope,"return_risk_tasks":[],"official_snapshots":[]}},
                "sections":{},"versions":{}}
        launch = {"record_id":"launch1","launch_id":"launch1","type":"LAUNCH","request_id":"event1",
                  "occurred_at":baseline_time,"created_at":baseline_time,"baseline_recorded_at":baseline_time,
                  "timezone":"America/Los_Angeles","scope":scope,"sales_unit":{"label":"pack","units_per_sale":2},
                  "assessment_snapshot_id":"launch-snapshot","assessment_id":"launch-assessment",
                  "retrospective":False,"predicted":dict(predicted)}
        review = {"review_id":"review1","request_id":"review-request1","launch_id":"launch1","horizon_days":30,
                  "supersedes_review_id":None,"assessment_snapshot_id":"launch-snapshot","assessment_id":"launch-assessment",
                  "predicted":dict(predicted),"reviewed_at":"2026-02-02T00:00:00+00:00",
                  "actual":{"period_start":baseline_time,"period_end":"2026-02-01T00:00:00+00:00","currency":"USD",
                            "sales_unit":{"label":"pack","units_per_sale":2},"data_mode":"observed","sold_units":0},
                  "actual_metrics":{"monthly_units":0},"eligibility":{"has_observed_values":True,"prospective":True,"mature":True},
                  "horizon_mature":True,"completed":True,
                  "variance":{"monthly_units":{"predicted":100,"actual":0,"delta":-100,"comparable":True,"eligible_for_learning":True}}}
        self.payload["decision_snapshots"].append(snap)
        self.payload["execution_records"] = [launch]
        self.payload["reviews"] = [review]
        self._save_candidate()
        return launch, review

    def _save_candidate(self):
        self.connection.execute("UPDATE documents SET payload=? WHERE namespace='candidates'", (json.dumps(self.payload),))
        self.connection.commit()

    def test_launch_baseline_and_latest_review_chain_survive_restore(self):
        launch, review = self._add_launch_and_review()
        correction = json.loads(json.dumps(review))
        correction.update(review_id="review2",request_id="review-request2",supersedes_review_id="review1",completed=False)
        correction["actual"]["data_mode"] = "unknown"
        correction["eligibility"]["has_observed_values"] = False
        correction["variance"]["monthly_units"].update(delta=None,comparable=False,eligible_for_learning=False)
        self.payload["reviews"].append(correction)
        self._save_candidate()
        target = self.root / "backup.sqlite3"
        backup.create_backup(self.source, target)
        restored = self.root / "restored.sqlite3"
        backup.restore_backup(target, restored)
        with sqlite3.connect(restored) as connection:
            result = json.loads(connection.execute("SELECT payload FROM documents WHERE namespace='candidates'").fetchone()[0])
        self.assertEqual(result["execution_records"][0]["predicted"], launch["predicted"])
        self.assertTrue(result["reviews"][0]["completed"])
        self.assertFalse(result["reviews"][1]["completed"])
        self.assertEqual(result["reviews"][1]["supersedes_review_id"], "review1")

    def test_launch_missing_snapshot_or_changed_scope_is_rejected(self):
        launch, _ = self._add_launch_and_review()
        launch["assessment_snapshot_id"] = "missing"
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_review_cannot_change_frozen_prediction_or_fork_revision_history(self):
        _, review = self._add_launch_and_review()
        review["predicted"]["selling_price"] = 99
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        review["predicted"]["selling_price"] = 12
        fork = json.loads(json.dumps(review))
        fork.update(review_id="review2",request_id="review-request2")  # No supersedes pointer.
        self.payload["reviews"].append(fork)
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_research_or_early_review_cannot_claim_completion_in_backup(self):
        _, review = self._add_launch_and_review()
        review["actual"]["data_mode"] = "estimated"
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        review["actual"]["data_mode"] = "observed"
        review["actual"]["period_end"] = "2026-01-10T00:00:00+00:00"
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_retrospective_flag_cannot_be_changed_to_claim_predictive_learning(self):
        launch, review = self._add_launch_and_review()
        launch["occurred_at"] = "2025-12-31T00:00:00+00:00"
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        launch["retrospective"] = True
        review["eligibility"]["prospective"] = False
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        review["variance"]["monthly_units"]["eligible_for_learning"] = False
        self._save_candidate()
        backup.inspect_database(self.source)



    def _summary_fixture(self, status="succeeded", suffix="1", mode="evidence"):
        captured = "2026-11-08T00:00:00+00:00"
        scope = {"marketplace": "US", "keyword": "fixture"}
        self.payload["sections"].setdefault("supply_chain", {}).setdefault("supplier_confirmations", [])
        quotes = self.payload["sections"]["supply_chain"]["supplier_confirmations"]
        if not quotes:
            quotes.append({"quote_id": "quote-frozen", "scope": scope, "quoted_price": 12})
        fact = {"domain": "supply", "field": "quote.quoted_price", "label": "报价", "value": 12,
                "unit": "USD/sales_unit", "source_type": "OBSERVED", "is_scoring_eligible": True,
                "captured_at": captured, "period": None, "basis_key": "basis_saved",
                "evidence_refs": [{"kind": "supplier_quote", "id": "quote-frozen", "label": "原报价"}]}
        fact["fact_id"] = "fact_" + hashlib.sha256(json.dumps(fact, ensure_ascii=False, sort_keys=True,
                                                     separators=(",", ":")).encode()).hexdigest()[:24]
        frozen = {"schema": "candidate_evidence.v1", "project_id": "p1", "revision": 1,
                  "assessment_id": "assessment-1", "scope": scope, "facts": [fact],
                  "readiness_gaps": [], "limitations": ["归档资料，不重算当前算法"]}
        request = {"project_id": "p1", "request_id": "request-" + suffix, "summary_id": "summary-" + suffix,
                   "based_on_revision": 1, "assessment_id": "assessment-1", "scope": scope,
                   "mode": mode, "model": "gpt-6-luna" if mode == "ai" else None, "digest": frozen,
                   "versions": {"digest": "candidate_evidence.v1", "prompt": "candidate_hypotheses.v1" if mode == "ai" else None},
                   "status": status, "pending_until": "2026-11-08T00:02:00+00:00"}
        request["request_hash"] = hashlib.sha256(json.dumps({"mode": mode, "model": request["model"]},
                                             ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        key = "request:" + hashlib.sha256(json.dumps({"project_id": "p1", "request_id": request["request_id"]},
                                         ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        summary = {field: json.loads(json.dumps(request[field])) for field in (
            "summary_id", "request_id", "based_on_revision", "assessment_id", "scope", "mode", "model", "digest", "versions")}
        summary.update(created_at=captured, hypotheses=[{"text": "需要核对报价变化", "cited_fact_ids": [fact["fact_id"]]}] if mode == "ai" else [], questions=[])
        if status == "succeeded":
            self.payload.setdefault("evidence_summaries", []).append(summary)
        elif status == "conflict":
            request.update(result_id=summary["summary_id"], current_revision=2)
            self._save_summary_row("result:" + summary["summary_id"], {
                "project_id": "p1", "summary": summary, "attachment_status": "conflict"})
        elif status == "failed":
            request["error"] = {"status_code": 409, "code": "SUMMARY_REQUEST_INTERRUPTED", "message": "请求中断，不自动重发"}
        self._save_summary_row(key, request)
        self._save_candidate()
        return key, request, summary

    def _save_summary_row(self, key, payload):
        self.connection.execute("INSERT OR REPLACE INTO documents VALUES(?,?,?,?,?,?)",
                                ("candidate_summary_requests", key, 1, json.dumps(payload),
                                 "2026-11-08T00:00:00+00:00", "2026-11-08T00:00:00+00:00"))
        self.connection.commit()

    def test_summary_frozen_inputs_and_conflict_results_survive_restore(self):
        _, _, original = self._summary_fixture()
        _, _, conflict = self._summary_fixture("conflict", "2", "ai")
        # Later facts can differ: restoration validates archived references, not today's projection.
        self.payload["sections"]["supply_chain"]["supplier_confirmations"].append({"quote_id": "quote-later", "quoted_price": 99})
        self._save_candidate()
        target = self.root / "summary-backup.sqlite3"
        backup.create_backup(self.source, target)
        restored = self.root / "summary-restored.sqlite3"
        backup.restore_backup(target, restored)
        with sqlite3.connect(restored) as connection:
            candidate = json.loads(connection.execute("SELECT payload FROM documents WHERE namespace='candidates'").fetchone()[0])
            detached = json.loads(connection.execute("SELECT payload FROM documents WHERE id='result:summary-2'").fetchone()[0])
        self.assertEqual(candidate["evidence_summaries"][0], original)
        self.assertEqual(detached["summary"], conflict)
        self.assertEqual(candidate["evidence_summaries"][0]["digest"]["facts"][0]["value"], 12)

    def test_pending_and_failed_summary_requests_remain_non_successful_on_restore(self):
        self._summary_fixture("pending", "1", "ai")
        self._summary_fixture("failed", "2", "ai")
        target = self.root / "pending.sqlite3"
        backup.create_backup(self.source, target)
        restored = self.root / "pending-copy.sqlite3"
        backup.restore_backup(target, restored)
        with sqlite3.connect(restored) as connection:
            statuses = sorted(json.loads(row[0])["status"] for row in connection.execute(
                "SELECT payload FROM documents WHERE namespace='candidate_summary_requests'"))
        self.assertEqual(statuses, ["failed", "pending"])

    def test_summary_success_requires_attachment_while_pending_has_none(self):
        key, request, _ = self._summary_fixture()
        self.payload["evidence_summaries"] = []
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        request["status"] = "pending"
        self._save_summary_row(key, request)
        backup.inspect_database(self.source)

    def test_summary_result_without_request_and_conflict_cross_reference_are_rejected(self):
        key, request, _ = self._summary_fixture("conflict", mode="ai")
        request["result_id"] = "another-summary"
        self._save_summary_row(key, request)
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        self.connection.execute("DELETE FROM documents WHERE id=?", (key,))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_summary_cannot_rewrite_frozen_facts_or_cite_unknown_fact(self):
        _, _, summary = self._summary_fixture(mode="ai")
        summary["hypotheses"][0]["cited_fact_ids"] = ["fact_not_sent"]
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        summary["hypotheses"][0]["cited_fact_ids"] = [summary["digest"]["facts"][0]["fact_id"]]
        summary["digest"]["facts"][0]["value"] = 0
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_summary_source_and_request_signatures_are_checked(self):
        key, request, _ = self._summary_fixture()
        self.payload["sections"]["supply_chain"]["supplier_confirmations"] = []
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        self.payload["sections"]["supply_chain"]["supplier_confirmations"] = [{"quote_id": "quote-frozen"}]
        self._save_candidate()
        request["request_hash"] = "changed"
        self._save_summary_row(key, request)
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_inferred_summary_fact_cannot_claim_scoring_eligibility(self):
        _, _, summary = self._summary_fixture()
        summary["digest"]["facts"][0]["source_type"] = "INFERRED"
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def test_summary_cannot_reference_a_different_product_scope(self):
        self._summary_fixture()
        self.payload["sections"]["supply_chain"]["supplier_confirmations"][0]["scope"] = {"marketplace": "US", "keyword": "other product"}
        self._save_candidate()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)

    def _add_runtime_ledger(self):
        stamp = "2026-11-08T00:00:00+00:00"
        rows = [
            ("integration_policies","amazon_sp",{"enabled":False,"daily_limit":3,"scheduled_enabled":False,"scheduled_project_ids":[]}),
            ("integration_policies","scraper_1688",{"enabled":True,"daily_limit":None,"scheduled_enabled":False,"scheduled_project_ids":[]}),
            ("integration_attempts","attempt:http1",{"attempt_id":"http1","provider":"amazon_sp","operation":"catalog",
                "status":"failed","started_at":stamp,"finished_at":stamp,"error_code":"TIMEOUT"}),
            ("integration_attempts","budget:amazon_sp:2026-11-08",{"used":1}),
            ("integration_attempts","state:amazon_sp",{"last_attempt_id":"http1","last_business_attempt_id":"http1"}),
            ("integration_attempts","result:detached",{"result_id":"detached","provider":"amazon_sp","project_id":"p1",
                "expected_revision":2,"reason":"REVISION_CONFLICT","snapshot":{"snapshot_id":"unbound"}}),
        ]
        for namespace,identity,payload in rows:
            self.connection.execute("INSERT INTO documents VALUES(?,?,?,?,?,?)",
                                    (namespace,identity,1,json.dumps(payload),stamp,stamp))
        self.connection.commit()

    def test_runtime_budget_and_unbound_result_survive_backup_restore(self):
        self._add_runtime_ledger()
        target = self.root / "backup.sqlite3"
        manifest = backup.create_backup(self.source,target)
        restored = self.root / "restored.sqlite3"
        backup.restore_backup(target,restored)
        self.assertEqual(manifest["namespace_counts"]["integration_attempts"],4)
        with sqlite3.connect(restored) as connection:
            budget = json.loads(connection.execute("SELECT payload FROM documents WHERE id='budget:amazon_sp:2026-11-08'").fetchone()[0])
            detached = json.loads(connection.execute("SELECT payload FROM documents WHERE id='result:detached'").fetchone()[0])
        self.assertEqual(budget["used"],1)
        self.assertEqual(detached["snapshot"]["snapshot_id"],"unbound")

    def test_missing_budget_or_dangling_runtime_state_is_rejected(self):
        self._add_runtime_ledger()
        self.connection.execute("UPDATE documents SET payload=? WHERE id='budget:amazon_sp:2026-11-08'", ('{"used":0}',))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)
        self.connection.execute("UPDATE documents SET payload=? WHERE id='budget:amazon_sp:2026-11-08'", ('{"used":1}',))
        self.connection.execute("UPDATE documents SET payload=? WHERE id='state:amazon_sp'", ('{"last_attempt_id":"missing"}',))
        self.connection.commit()
        with self.assertRaises(backup.BackupError):
            backup.inspect_database(self.source)


if __name__ == "__main__":
    unittest.main()
