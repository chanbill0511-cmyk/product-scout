#!/usr/bin/env python3
"""Create, verify and restore a self-contained selection SQLite snapshot.

Restore writes a new database path. It never overwrites a running database.
The database snapshot does not include raw reports, the external evidence
ledger, account database or external API cache databases. Opportunity research
cache documents inside selection.sqlite3 are included and validated.
Example: python3 scripts/workbench_backup.py create --source backend/data/selection.sqlite3 --output /tmp/selection-backup.sqlite3
"""
from __future__ import annotations

import argparse
import importlib.util
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unicodedata
from zoneinfo import ZoneInfo


_VALIDATION_SPEC = importlib.util.spec_from_file_location("opportunity_backup_validation", Path(__file__).with_name("opportunity_backup_validation.py"))
_OPPORTUNITY_VALIDATION = importlib.util.module_from_spec(_VALIDATION_SPEC)
_VALIDATION_SPEC.loader.exec_module(_OPPORTUNITY_VALIDATION)


class BackupError(RuntimeError):
    pass


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def readonly(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise BackupError("数据库源不存在；备份不会创建空库: " + str(path))
    connection = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=5)
    connection.execute("PRAGMA query_only = ON")
    return connection


def standalone_snapshot(path: Path) -> None:
    """Reopen after backup so SQLite observes the copied journal-mode header."""
    connection = sqlite3.connect(path)
    try:
        if connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
            raise BackupError("无法生成不依赖 WAL 的独立数据库副本")
        connection.commit()
    finally:
        connection.close()
    # Some SQLite builds leave an orphan SHM after switching a newly backed-up
    # WAL database to DELETE. This destination is private and has no other users.
    wal = Path(str(path) + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise BackupError("独立数据库副本仍包含未结清的 WAL")
    wal.unlink(missing_ok=True)
    Path(str(path) + "-shm").unlink(missing_ok=True)
    os.chmod(path, 0o600)


def inspect_database(path: Path) -> dict:
    try:
        connection = readonly(path)
        try:
            checks = connection.execute("PRAGMA integrity_check").fetchall()
            if checks != [("ok",)]:
                raise BackupError("数据库完整性检查失败")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version != 1:
                raise BackupError(f"不支持的选品数据库版本: {version}")
            schema = connection.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
            ).fetchall()
            names = {row[1] for row in schema if row[0] == "table"}
            if "documents" not in names:
                raise BackupError("不是选品工作台数据库：缺少documents表")
            columns = connection.execute("PRAGMA table_info(documents)").fetchall()
            expected = ("namespace", "id", "revision", "payload", "created_at", "updated_at")
            if tuple(column[1] for column in columns) != expected or tuple(column[5] for column in columns[:2]) != (1, 2):
                raise BackupError("documents表结构与应用不兼容")
            counts = {}
            for name in names:
                identifier = '"' + name.replace('"', '""') + '"'
                counts[name] = connection.execute("SELECT COUNT(*) FROM " + identifier).fetchone()[0]
            namespace_counts = {}
            reference_count = 0
            external_references = set()
            documents = list(connection.execute("SELECT namespace, id, revision, payload FROM documents"))
            payloads = {}
            for namespace, identity, revision, encoded in documents:
                if not isinstance(revision, int) or revision < 1:
                    raise BackupError("存在非法修订号")
                payload = json.loads(encoded, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
                if not isinstance(payload, dict):
                    raise BackupError("文档内容不是JSON对象")
                payloads[(namespace, identity)] = payload
            validate_integration_ledger(payloads)
            validate_summary_ledger(payloads, {(ns, key): rev for ns, key, rev, _ in documents})
            _OPPORTUNITY_VALIDATION.validate_opportunity_ledger(payloads, {(ns,key):rev for ns,key,rev,_ in documents})
            validate_amazon_job_ledger(payloads)
            for namespace, identity, revision, encoded in documents:
                payload = payloads[(namespace, identity)]
                namespace_counts[namespace] = namespace_counts.get(namespace, 0) + 1
                references = set(external_refs(payload))
                if namespace in {"candidate_source_index", "candidate_research_index"}:
                    owner = payload.get("project_id")
                    if "project_id" not in payload or (owner is not None and (not isinstance(owner, str) or ("candidates", owner) not in payloads)):
                        raise BackupError("来源或研究方向索引引用不存在的候选")
                    if namespace == "candidate_research_index" and owner is not None:
                        research_identity = payloads[("candidates", owner)].get("research_identity")
                        key = hashlib.sha256(json.dumps(research_identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
                        if not isinstance(research_identity, dict) or key != identity:
                            raise BackupError("研究方向索引与候选身份不一致")
                if namespace == "market_imports":
                    if payload.get("import_id") != identity or not isinstance(payload.get("column_mapping"), dict):
                        raise BackupError("市场报告目录标识或字段映射损坏")
                    anchor = payloads.get(("market_import_contents", payload.get("content_id")))
                    expected_content = {"hash": str(payload.get("raw_file_hash") or "").removeprefix("sha256:"),
                                        "marketplace": payload.get("marketplace"), "keyword": payload.get("keyword"),
                                        "import_type": payload.get("import_type"), "sheet_name": payload.get("sheet_name"),
                                        "mapping": payload.get("column_mapping")}
                    if (anchor is None or anchor.get("content_identity") != expected_content
                            or anchor.get("report_date") != payload.get("report_date")
                            or payload.get("captured_at") != payload.get("report_date")):
                        raise BackupError("市场报告原内容日期引用缺失或已改变")
                if namespace == "market_opportunities":
                    # The opportunity validator already checked scope, request and contents.
                    # These are IDs assigned to local demand records, not external links.
                    for record in payload.get("demand_evidence", []):
                        references.discard(("evidence_reference", record["evidence_id"]))
                if namespace != "candidates":
                    external_references.update(references)
                    continue
                sections = payload.get("sections")
                collections = ("tasks", "execution_records", "reviews", "overrides", "decision_snapshots", "evidence_summaries")
                if (not isinstance(payload.get("name"), str) or not isinstance(sections, dict)
                        or any(key in sections and not isinstance(sections[key], dict) for key in ("market", "supply_chain", "cost", "risk", "evidence"))
                        or any(key in payload and (not isinstance(payload[key], list) or any(not isinstance(item, dict) for item in payload[key])) for key in collections)):
                    raise BackupError(f"候选{identity}的文档结构与应用不兼容")
                local_ids = candidate_evidence_ids(payload)
                for origin in [payload.get("opportunity_origin"), *payload.get("opportunity_origin_history", [])]:
                    if origin:
                        original = payloads.get(("market_opportunities", origin.get("opportunity_id")), {})
                        local_ids.update(row["evidence_id"] for row in original.get("demand_evidence", []))
                bindings = (sections.get("market") or {}).get("market_import_bindings", [])
                if not isinstance(bindings, list):
                    raise BackupError("候选市场报告引用集合损坏")
                for binding in bindings:
                    if not isinstance(binding, dict) or not binding.get("binding_id"):
                        raise BackupError("候选市场报告绑定结构损坏")
                    original = payloads.get(("market_imports", binding.get("import_id")))
                    if original is None or any(binding.get(key) != original.get(key) for key in (
                        "raw_file_hash", "captured_at", "keyword", "marketplace", "import_type", "data_mode", "source_reference",
                    )):
                        raise BackupError("候选市场报告引用缺失或来源内容已改变")
                external_references.update((kind, value) for kind, value in references
                                           if kind != "evidence_reference" or value not in local_ids)
                snapshots = {}
                snapshot_records = payload.get("decision_snapshots", [])
                if not isinstance(snapshot_records, list):
                    raise BackupError(f"候选{identity}的快照集合损坏")
                for snapshot in snapshot_records:
                    if (not isinstance(snapshot, dict) or not isinstance(snapshot.get("system_assessment"), dict)
                            or not isinstance(snapshot.get("sections"), dict) or not isinstance(snapshot.get("versions"), dict)):
                        raise BackupError(f"候选{identity}的评估快照结构损坏")
                    context = snapshot["system_assessment"].get("evaluation_context")
                    if (not isinstance(context, dict) or not isinstance(context.get("candidate_scope"), dict)
                            or not isinstance(context.get("return_risk_tasks"), list)
                            or not isinstance(context.get("official_snapshots"), list)):
                        raise BackupError(f"候选{identity}的评估快照缺少实际核验上下文")
                    for reference in context["official_snapshots"]:
                        if not isinstance(reference, dict):
                            raise BackupError("官方证据快照引用结构无效")
                        collection = (payload.get("amazon_official") or {}).get(reference.get("collection"), [])
                        original = next((item for item in collection if isinstance(item, dict) and item.get("snapshot_id") == reference.get("snapshot_id")), None)
                        if original is None:
                            raise BackupError(f"候选{identity}的官方证据快照引用不可解析")
                        content = {key: value for key, value in original.items() if key != "raw_archive_path"}
                        content_hash = "sha256:" + hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
                        if reference.get("content_hash") != content_hash:
                            raise BackupError(f"候选{identity}的官方证据快照内容已改变")
                    assessment_id = (snapshot.get("system_assessment") or {}).get("assessment_id")
                    snapshot_id = snapshot.get("snapshot_id")
                    if not assessment_id or not snapshot_id:
                        raise BackupError(f"候选{identity}的评估快照缺少标识")
                    snapshots[snapshot_id] = assessment_id
                validate_launch_review_links(payload, {item["snapshot_id"]: item for item in snapshot_records})
                decisions = list(payload.get("overrides") or [])
                if payload.get("user_decision"):
                    decisions.append(payload["user_decision"])
                for decision in decisions:
                    if not isinstance(decision, dict):
                        raise BackupError(f"候选{identity}的人工决定结构损坏")
                    snapshot_id = decision.get("assessment_snapshot_id")
                    assessment_id = decision.get("assessment_id")
                    if not snapshot_id or not assessment_id or snapshots.get(snapshot_id) != assessment_id:
                        raise BackupError(f"候选{identity}的人工决定没有对应的完整评估快照")
                    reference_count += 1
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise BackupError("数据库外键检查失败")
            return {
                "user_version": version,
                "schema_sha256": hashlib.sha256(json.dumps(schema, ensure_ascii=False).encode()).hexdigest(),
                "table_counts": counts, "namespace_counts": namespace_counts,
                "verified_decision_references": reference_count,
                "external_references": [{"kind": kind, "value": value} for kind, value in sorted(external_references)],
            }
        finally:
            connection.close()
    except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        raise BackupError("无法验证选品数据库: " + str(exc)) from exc




def validate_amazon_job_ledger(payloads):
    """Check frozen jobs and request aliases without executing or re-scoring."""
    jobs = {key: value for (namespace, key), value in payloads.items() if namespace == "amazon_refresh_jobs"}
    requests = {key: value for (namespace, key), value in payloads.items() if namespace == "amazon_refresh_job_requests"}
    statuses = {"queued", "running", "succeeded", "partial", "failed", "cancelled", "interrupted", "conflict"}
    referenced = set()
    def frozen_hash(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    for identity, job in jobs.items():
        if (job.get("job_id") != identity or job.get("status") not in statuses
                or not isinstance(job.get("request"), dict) or not isinstance(job.get("scope"), dict)
                or not isinstance(job.get("expected_revision"), int) or isinstance(job.get("expected_revision"), bool)
                or job["expected_revision"] < 1 or job.get("trigger") not in {"manual", "import", "scheduled"}):
            raise BackupError("官方任务结构或冻结输入损坏")
        project = payloads.get(("candidates", job.get("project_id")))
        if project is None:
            raise BackupError("官方任务引用不存在的候选")
        if job.get("input_hash") != frozen_hash([job["project_id"], job["expected_revision"], job["scope"],
                                                job.get("credential_scope"), job["request"], job["trigger"]]):
            raise BackupError("官方任务冻结输入摘要不匹配")
        result = job.get("result")
        if job.get("result_available") is not (result is not None):
            raise BackupError("官方任务结果可用标记不一致")
        if result is not None and (not isinstance(result, dict) or not result.get("snapshot_id") or result.get("job_id") != identity):
            raise BackupError("官方任务结果标识损坏")
        if job.get("binding_status") == "bound":
            if result is None:
                raise BackupError("已绑定官方任务缺少结果")
            match = next((item for item in (project.get("amazon_official") or {}).get("api_snapshots") or []
                          if item.get("snapshot_id") == result["snapshot_id"]), None)
            if match is None or {key: value for key, value in match.items() if key != "candidate_scope"} != result:
                raise BackupError("官方任务与候选绑定原件不一致")
    for identity, record in requests.items():
        job = jobs.get(record.get("job_id"))
        if job is None:
            raise BackupError("官方任务请求索引引用不存在的任务")
        required = ("project_id", "request_id", "expected_revision", "submission", "trigger", "signature")
        if any(key not in record for key in required):
            raise BackupError("官方任务请求索引缺少可核验的冻结输入")
        if (record["project_id"] != job["project_id"] or record["expected_revision"] != job["expected_revision"]
                or record["trigger"] != job["trigger"] or not isinstance(record["submission"], dict)
                or not isinstance(record["request_id"], str) or not record["request_id"]):
            raise BackupError("官方任务请求索引范围不一致")
        if identity != frozen_hash([record["project_id"], record["request_id"]]):
            raise BackupError("官方任务幂等键不匹配")
        if record["signature"] != frozen_hash({"project_id": record["project_id"], "revision": record["expected_revision"],
                                                "request": record["submission"], "trigger": record["trigger"]}):
            raise BackupError("官方任务幂等请求签名不匹配")
        referenced.add(record["job_id"])
    if set(jobs) != referenced:
        raise BackupError("官方任务缺少请求索引")
    for (namespace, _), attempt in payloads.items():
        if namespace == "integration_attempts" and attempt.get("job_id") and attempt["job_id"] not in jobs and not any(
            (queue, attempt["job_id"]) in payloads for queue in ("opportunity_research_jobs", "opportunity_discovery_jobs")
        ):
            raise BackupError("官方HTTP账本引用不存在的任务")


def _summary_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _summary_text(value):
    return isinstance(value, str) and bool(value.strip())


def _validate_summary_digest(record):
    frozen = record.get("digest")
    version = record.get("versions")
    revision = record.get("based_on_revision")
    if (isinstance(revision, bool) or not isinstance(revision, int) or revision < 1
            or not _summary_text(record.get("assessment_id")) or not isinstance(record.get("scope"), dict)
            or not isinstance(frozen, dict) or not isinstance(version, dict)
            or not _summary_text(frozen.get("schema")) or version.get("digest") != frozen["schema"]
            or frozen.get("revision") != revision or frozen.get("assessment_id") != record["assessment_id"]
            or frozen.get("scope") != record["scope"]
            or not isinstance(frozen.get("facts"), list)
            or not isinstance(frozen.get("readiness_gaps"), list)
            or not isinstance(frozen.get("limitations"), list)):
        raise BackupError("摘要缺少冻结的资料版本、范围或完整证据结构")
    mode, model = record.get("mode"), record.get("model")
    if (mode not in {"evidence", "ai"} or (mode == "evidence" and (model is not None or version.get("prompt") is not None))
            or (mode == "ai" and (not _summary_text(model) or not _summary_text(version.get("prompt"))))):
        raise BackupError("摘要模式、模型与生成版本不一致")
    fact_ids = set()
    for fact in frozen["facts"]:
        if (not isinstance(fact, dict) or not _summary_text(fact.get("fact_id"))
                or fact["fact_id"] in fact_ids
                or fact.get("source_type") not in {"OBSERVED", "DERIVED", "INFERRED", "SIMULATED", "UNKNOWN"}
                or not isinstance(fact.get("is_scoring_eligible"), bool)
                or (fact["is_scoring_eligible"] and (fact["source_type"] not in {"OBSERVED", "DERIVED"} or fact.get("value") is None))
                or not isinstance(fact.get("evidence_refs"), list)):
            raise BackupError("冻结摘要包含重复事实标识、无效来源或错误资格")
        fact_ids.add(fact["fact_id"])
        if frozen["schema"] == "candidate_evidence.v1":
            encoded = json.dumps({key: value for key, value in fact.items() if key != "fact_id"},
                                 ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            if fact["fact_id"] != "fact_" + hashlib.sha256(encoded).hexdigest()[:24]:
                raise BackupError("冻结事实内容与其标识不一致")
        if any(not isinstance(ref, dict) or not _summary_text(ref.get("kind")) or not _summary_text(ref.get("id"))
               for ref in fact["evidence_refs"]):
            raise BackupError("摘要事实的来源引用结构损坏")
    return fact_ids


def _validate_summary_sources(record, project_id, payloads):
    project = payloads[("candidates", project_id)]
    snapshots = project.get("decision_snapshots") or []
    sources = {"assessment_snapshot": {item.get("snapshot_id") for item in snapshots if isinstance(item, dict)}}
    scopes = {("assessment_snapshot", item.get("snapshot_id")): [(item.get("system_assessment") or {}).get("evaluation_context", {}).get("candidate_scope")]
              for item in snapshots if isinstance(item, dict)}
    sources["amazon_official_snapshot"] = {
        item.get("snapshot_id") for item in (project.get("amazon_official") or {}).get("opportunity_explorer_snapshots") or []
        if isinstance(item, dict)
    }
    for item in (project.get("amazon_official") or {}).get("opportunity_explorer_snapshots") or []:
        if isinstance(item, dict):
            scopes.setdefault(("amazon_official_snapshot", item.get("snapshot_id")), []).append(item.get("candidate_scope"))
    for container in [project, *snapshots]:
        sections = container.get("sections") or {}
        for kind, domain, collection, key in (
            ("market_binding", "market", "market_import_bindings", "binding_id"),
            ("demand_bundle", "market", "demand_bundles", "bundle_id"),
            ("supplier_quote", "supply_chain", "supplier_confirmations", "quote_id"),
            ("risk_review", "risk", "manual_reviews", "review_id"),
        ):
            sources.setdefault(kind, set()).update(
                item.get(key) for item in (sections.get(domain) or {}).get(collection) or [] if isinstance(item, dict)
            )
            for item in (sections.get(domain) or {}).get(collection) or []:
                if isinstance(item, dict):
                    scopes.setdefault((kind, item.get(key)), []).append(item.get("scope"))
    for fact in record["digest"]["facts"]:
        for ref in fact["evidence_refs"]:
            kind, identity = ref["kind"], ref["id"]
            if kind == "market_import":
                resolved = ("market_imports", identity) in payloads
            else:
                resolved = (kind in sources and identity in sources[kind]
                            and record["scope"] in scopes.get((kind, identity), []))
            if not resolved:
                raise BackupError("摘要来源引用不存在或不属于该候选历史: " + kind)


def _validate_summary_output(summary):
    fact_ids = _validate_summary_digest(summary)
    if not _summary_text(summary.get("summary_id")) or not _summary_text(summary.get("request_id")):
        raise BackupError("摘要缺少记录或请求标识")
    _aware_time(summary.get("created_at"))
    hypotheses, questions = summary.get("hypotheses"), summary.get("questions")
    if (not isinstance(hypotheses, list) or len(hypotheses) > 8
            or not isinstance(questions, list) or len(questions) > 8
            or any(not _summary_text(item) or len(item) > 350 for item in questions)
            or (summary["mode"] == "evidence" and (hypotheses or questions))):
        raise BackupError("摘要附加假设或问题不符合已保存模式")
    for hypothesis in hypotheses:
        references = hypothesis.get("cited_fact_ids") if isinstance(hypothesis, dict) else None
        if (not isinstance(hypothesis, dict) or not _summary_text(hypothesis.get("text")) or len(hypothesis["text"]) > 450
                or not isinstance(references, list) or not 1 <= len(references) <= 6
                or any(not isinstance(item, str) or item not in fact_ids for item in references)):
            raise BackupError("摘要假设引用了不存在的冻结事实")


def validate_summary_ledger(payloads, revisions):
    """Check archived inputs and links, never rerun today's evidence projection."""
    attached, requests, results = {}, {}, {}
    frozen_fields = ("summary_id", "request_id", "based_on_revision", "assessment_id", "scope", "mode", "model", "digest", "versions")
    for (namespace, identity), payload in payloads.items():
        if namespace == "candidates":
            summaries = payload.get("evidence_summaries", [])
            if not isinstance(summaries, list):
                raise BackupError("候选摘要历史不是集合")
            for summary in summaries:
                if not isinstance(summary, dict):
                    raise BackupError("候选摘要历史结构损坏")
                _validate_summary_output(summary)
                _validate_summary_sources(summary, identity, payloads)
                key = identity, summary["summary_id"]
                if (key in attached or summary["digest"].get("project_id") != identity
                        or summary["based_on_revision"] >= revisions[(namespace, identity)]):
                    raise BackupError("已归档摘要的候选、修订号或标识不一致")
                attached[key] = summary
        elif namespace == "candidate_summary_requests":
            if identity.startswith("request:"):
                project_id, request_id = payload.get("project_id"), payload.get("request_id")
                expected = "request:" + _summary_hash({"project_id": project_id, "request_id": request_id})
                if (identity != expected or not _summary_text(project_id) or not _summary_text(request_id)
                        or ("candidates", project_id) not in payloads or not _summary_text(payload.get("summary_id"))):
                    raise BackupError("摘要幂等请求标识或候选引用不一致")
                _validate_summary_digest(payload)
                _validate_summary_sources(payload, project_id, payloads)
                if (payload["digest"].get("project_id") != project_id
                        or payload["based_on_revision"] > revisions[("candidates", project_id)]
                        or payload.get("request_hash") != _summary_hash({"mode": payload["mode"], "model": payload["model"]})):
                    raise BackupError("摘要请求更换了原始内容签名或资料版本")
                _aware_time(payload.get("pending_until"))
                pair = project_id, payload["summary_id"]
                if pair in requests or payload.get("status") not in {"pending", "succeeded", "failed", "conflict"}:
                    raise BackupError("摘要请求状态或唯一标识无效")
                requests[pair] = payload
            elif identity.startswith("result:"):
                summary = payload.get("summary")
                if (not isinstance(summary, dict) or identity != "result:" + str(summary.get("summary_id") or "")
                        or payload.get("attachment_status") != "conflict"):
                    raise BackupError("未绑定摘要的标识或状态无效")
                _validate_summary_output(summary)
                pair = payload.get("project_id"), summary["summary_id"]
                if (pair in results or summary["digest"].get("project_id") != pair[0]
                        or ("candidates", pair[0]) not in payloads):
                    raise BackupError("未绑定摘要指向不同候选")
                _validate_summary_sources(summary, pair[0], payloads)
                results[pair] = summary
            else:
                raise BackupError("未知摘要请求账本记录类型")
    for pair, request in requests.items():
        status = request["status"]
        output = attached.get(pair) if status == "succeeded" else results.get(pair) if status == "conflict" else None
        if status in {"succeeded", "conflict"}:
            if output is None or any(output.get(field) != request.get(field) for field in frozen_fields):
                raise BackupError("摘要结果与原请求的冻结资料不一致或引用缺失")
        if status == "conflict":
            current = request.get("current_revision")
            if (request.get("result_id") != pair[1] or (current is not None and
                    (isinstance(current, bool) or not isinstance(current, int) or current <= request["based_on_revision"]))):
                raise BackupError("摘要冲突的结果引用或冲突版本无效")
        if status == "failed":
            error = request.get("error")
            if (not isinstance(error, dict) or isinstance(error.get("status_code"), bool)
                    or not isinstance(error.get("status_code"), int) or not 400 <= error["status_code"] <= 599
                    or not _summary_text(error.get("code")) or not _summary_text(error.get("message"))):
                raise BackupError("摘要失败请求缺少可恢复的终态说明")
        if (pair in attached and status != "succeeded") or (pair in results and status != "conflict"):
            raise BackupError("摘要归档状态与请求账本不一致")
    if any(pair not in requests for pair in attached.keys() | results.keys()):
        raise BackupError("摘要结果没有对应的幂等请求记录")


def validate_integration_ledger(payloads):
    """A restored attempt ledger must not silently regain spent HTTP allowance."""
    providers = {}
    attempts, budgets, states = {}, {}, {}
    counts = {}
    for (namespace, identity), payload in payloads.items():
        if namespace == "integration_policies":
            limit = payload.get("daily_limit")
            if (not isinstance(payload.get("enabled"), bool) or not isinstance(payload.get("scheduled_enabled"), bool)
                    or not isinstance(payload.get("scheduled_project_ids"), list)
                    or (identity != "scraper_1688" and (isinstance(limit,bool) or not isinstance(limit,int) or limit < 0))
                    or (identity == "scraper_1688" and limit is not None)):
                raise BackupError("外部调用策略结构或额度单位无效")
            providers[identity] = payload
        elif namespace == "integration_attempts":
            if identity.startswith("attempt:"):
                if identity != "attempt:" + str(payload.get("attempt_id") or "") or not payload.get("provider"):
                    raise BackupError("外部调用尝试标识不一致")
                started = _aware_time(payload.get("started_at"))
                status = payload.get("status")
                if status == "running":
                    if _aware_time(payload.get("lease_until")) <= started:
                        raise BackupError("外部调用租约早于开始时间")
                elif status not in {"succeeded","failed","interrupted"} or _aware_time(payload.get("finished_at")) < started:
                    raise BackupError("外部调用结束状态或时间不一致")
                attempts[payload["attempt_id"]] = payload
                if payload["provider"] != "scraper_1688":
                    pair = payload["provider"], started.date().isoformat()
                    counts[pair] = counts.get(pair,0) + 1
            elif identity.startswith("budget:"):
                parts = identity.split(":")
                used = payload.get("used")
                if len(parts) != 3 or isinstance(used,bool) or not isinstance(used,int) or used < 0:
                    raise BackupError("外部调用日额度账本损坏")
                budgets[(parts[1],parts[2])] = used
            elif identity.startswith("state:"):
                states[identity[len("state:"):]] = payload
            elif identity.startswith("result:"):
                revision = payload.get("expected_revision")
                if (identity != "result:" + str(payload.get("result_id") or "")
                        or not isinstance(payload.get("snapshot"),dict) or not payload.get("project_id")
                        or isinstance(revision,bool) or not isinstance(revision,int) or revision < 1):
                    raise BackupError("未绑定外部结果的恢复记录无效")
            else:
                raise BackupError("未知外部调用账本记录类型")
    for pair in set(counts) | set(budgets):
        if counts.get(pair,0) != budgets.get(pair,0):
            raise BackupError("外部调用额度与实际预留尝试不一致，拒绝可能重置额度的恢复")
    for provider, state in states.items():
        if provider not in providers:
            raise BackupError("外部调用状态缺少对应策略")
        for field in ("last_attempt_id","last_business_attempt_id"):
            reference = state.get(field)
            if reference and (reference not in attempts or attempts[reference].get("provider") != provider):
                raise BackupError("外部调用状态指向不存在或不同来源的尝试")
    if any(attempt["provider"] not in providers for attempt in attempts.values()):
        raise BackupError("外部调用尝试缺少对应策略")


def _aware_time(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.utcoffset() is None:
            raise ValueError("missing timezone")
        return stamp.astimezone(timezone.utc)
    except (ValueError, TypeError):
        raise BackupError("执行或复盘记录含无效、缺时区的时间")


def _sales_unit(value):
    if not isinstance(value, dict):
        return None
    label = " ".join(unicodedata.normalize("NFKC", str(value.get("label") or "")).split()).casefold()
    count = value.get("units_per_sale")
    if not label or isinstance(count, bool) or not isinstance(count, int) or count < 1:
        return None
    return label, count


def validate_launch_review_links(payload, snapshots):
    """Validate frozen references without rerunning a newer prediction algorithm."""
    launches = {}
    tracked, consumed, refs, approvals = {}, {}, set(), set()
    for event in payload.get("execution_records") or []:
        facts = event.get("fulfillment")
        if facts is not None:
            kind, identity = event.get("type"), event.get("record_id")
            if not isinstance(facts, dict) or not identity or identity in tracked or kind not in {"SAMPLE", "ORDER", "PURCHASE", "LAUNCH"}:
                raise BackupError("执行单据标识无效")
            key = kind, str(facts.get("reference") or "").strip().casefold()
            if (not key[1] or key in refs or facts.get("step") != kind or not event.get("request_id")
                    or not isinstance(event.get("data"), dict)
                    or any(facts.get(k) != (v.strip() if isinstance(v, str) else v) for k, v in event["data"].items())
                    or _aware_time(event.get("occurred_at")) > _aware_time(event.get("created_at"))):
                raise BackupError("执行单据与原始记录不一致")
            refs.add(key)
            if kind != "SAMPLE":
                parent = tracked.get(facts.get("parent_id"))
                expected = {"ORDER": "SAMPLE", "PURCHASE": "ORDER", "LAUNCH": "PURCHASE"}[kind]
                qty = facts.get("quantity")
                if (not parent or parent["type"] != expected or parent["scope"] != event["scope"]
                        or _aware_time(parent["occurred_at"]) > _aware_time(event["occurred_at"])
                        or type(qty) is not int or qty <= 0):
                    raise BackupError("执行单据缺少同范围的上一步")
                previous = parent["fulfillment"]
                if kind == "ORDER":
                    from decimal import Decimal, ROUND_HALF_UP
                    approval = str(facts.get("approval_reference") or "").strip().casefold()
                    if not approval or approval in approvals:
                        raise BackupError("采购审批凭据缺失或重复")
                    approvals.add(approval)
                    if (previous["result"] != "passed" or not facts.get("approval_reference") or not facts.get("quote_id")
                            or Decimal(str(facts["goods_total"])) != (Decimal(str(facts["unit_price"])) * qty).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)):
                        raise BackupError("采购依据或货款异常")
                else:
                    pid = parent["record_id"]
                    consumed[pid] = consumed.get(pid, 0) + qty
                    if consumed[pid] > previous["quantity"] - previous.get("rejected", 0):
                        raise BackupError("收货或上架累计数量越界")
                    if kind == "PURCHASE" and (not 0 <= facts["rejected"] <= qty or facts["accepted"] != qty - facts["rejected"]):
                        raise BackupError("验收数量不一致")
                    if kind == "LAUNCH" and (facts.get("order_id") != previous["parent_id"] or not event.get("launch_id")):
                        raise BackupError("上架缺少对应采购单")
            tracked[identity] = event
        if event.get("type") != "LAUNCH" or not event.get("launch_id"):
            continue  # Earlier unlinked records remain history, never inferred cohorts.
        launch_id = event["launch_id"]
        if event.get("record_id") != launch_id or launch_id in launches:
            raise BackupError("上架批次标识重复或不一致")
        snapshot = snapshots.get(event.get("assessment_snapshot_id"))
        assessment = (snapshot or {}).get("system_assessment") or {}
        if (
            snapshot is None or snapshot.get("snapshot_kind") != "launch_baseline"
            or event.get("assessment_id") != assessment.get("assessment_id")
            or event.get("scope") != (assessment.get("evaluation_context") or {}).get("candidate_scope")
            or event.get("baseline_recorded_at") != snapshot.get("created_at")
            or event.get("baseline_recorded_at") != event.get("created_at")
            or not isinstance(event.get("predicted"), dict)
        ):
            raise BackupError("上架记录引用的固定预测快照缺失或不一致")
        launched = _aware_time(event.get("occurred_at"))
        recorded = _aware_time(event.get("baseline_recorded_at"))
        try:
            ZoneInfo(event["timezone"])
        except (KeyError, ValueError, TypeError):
            raise BackupError("上架批次缺少有效固定时区")
        if launched > recorded or event.get("retrospective") is not (launched < recorded):
            raise BackupError("上架记录的事后补录标识与时间不一致")
        if event["predicted"].get("prediction_recorded_at") != event.get("baseline_recorded_at"):
            raise BackupError("固定预测的登记时间与上架基线不一致")
        identity_unit = (event.get("scope", {}).get("source_identity") or {}).get("sales_unit")
        if identity_unit is not None and _sales_unit(identity_unit) != _sales_unit(event.get("sales_unit")):
            raise BackupError("上架销售单位与历史范围不一致")
        launches[launch_id] = event

    heads, review_ids, request_ids = {}, set(), set()
    for review in payload.get("reviews") or []:
        if not review.get("launch_id"):
            continue
        launch = launches.get(review["launch_id"])
        horizon = review.get("horizon_days")
        review_id, request_id = review.get("review_id"), review.get("request_id")
        if not launch or horizon not in {30, 60, 90} or not review_id or review_id in review_ids or not request_id or request_id in request_ids:
            raise BackupError("复盘引用不存在的上架批次，或标识/周期无效")
        pair = (review["launch_id"], horizon)
        if review.get("supersedes_review_id") != heads.get(pair):
            raise BackupError("复盘修订没有追加在同一批次及周期的最新版本之后")
        if any(review.get(key) != launch.get(key) for key in ("assessment_snapshot_id", "assessment_id", "predicted")):
            raise BackupError("复盘更换了上架时的固定预测")
        actual, eligibility = review.get("actual"), review.get("eligibility")
        if not isinstance(actual, dict) or not isinstance(eligibility, dict) or not isinstance(review.get("actual_metrics"), dict):
            raise BackupError("复盘实际记录或资格结构损坏")
        start, end = _aware_time(actual.get("period_start")), _aware_time(actual.get("period_end"))
        launched = _aware_time(launch["occurred_at"])
        recorded = _aware_time(review.get("reviewed_at"))
        if not launched <= start < end <= recorded:
            raise BackupError("复盘观察期不属于该上架后的时间范围")
        deadline = (launched.astimezone(ZoneInfo(launch["timezone"])) + timedelta(days=horizon)).astimezone(timezone.utc)
        mature = end >= deadline
        if review.get("window_policy") == "cumulative_v2":
            mature = start == launched and deadline <= end <= deadline + timedelta(days=1)
        if launch.get("fulfillment") and actual.get("sold_units") is not None:
            if actual["sold_units"] > launch["fulfillment"]["quantity"] or actual.get("sales_unit") != launch["sales_unit"]:
                raise BackupError("销量或销售单位与上架批次不符")
        if actual.get("settlement") is not None:
            from decimal import Decimal
            statement = actual["settlement"]
            summary = review.get("settlement_summary") or {}
            costs = sum(Decimal(str(statement[key])) for key in ("refunds", "goods_cost", "shipping", "platform_fees", "advertising", "other_costs"))
            gross = Decimal(str(statement["gross_sales"]))
            if (not all(key in summary for key in ("gross_sales", "deductions", "net_profit"))
                    or summary.get("sold_units") != actual.get("sold_units") or summary.get("returned_units") != statement.get("returned_units")
                    or Decimal(str(summary["gross_sales"])) != gross or Decimal(str(summary["deductions"])) != costs
                    or Decimal(str(summary["net_profit"])) != gross - costs):
                raise BackupError("结算汇总与原始收入费用不一致")
        if review.get("horizon_mature") is not mature or eligibility.get("mature") is not mature:
            raise BackupError("复盘成熟状态与固定日历期限不一致")
        if eligibility.get("prospective") is not (not launch["retrospective"]):
            raise BackupError("复盘不能把事后补录预测改成事前预测")
        has_observed = eligibility.get("has_observed_values") is True
        same_unit = _sales_unit(launch.get("sales_unit")) is not None and _sales_unit(actual.get("sales_unit")) == _sales_unit(launch.get("sales_unit"))
        if has_observed and (
            actual.get("data_mode") != "observed" or actual.get("currency") != "USD" or not same_unit
            or not any(value is not None for value in review["actual_metrics"].values())
        ):
            raise BackupError("复盘将未核验或不同单位数据标为有效观察")
        if review.get("completed") is not (mature and has_observed):
            raise BackupError("复盘完成状态与成熟观察不一致")
        for field, variance in (review.get("variance") or {}).items():
            if not isinstance(variance, dict):
                raise BackupError("复盘误差结构损坏")
            if variance.get("eligible_for_learning") and (
                not has_observed or not mature or launch["retrospective"]
                or not variance.get("comparable") or variance.get("delta") is None
                or (field in {"profit_margin_pct", "net_profit_per_unit"} and not launch["predicted"].get("formal_profit_eligible"))
            ):
                raise BackupError("复盘学习资格违背原预测与观察条件")
        heads[pair] = review_id
        review_ids.add(review_id)
        request_ids.add(request_id)


def external_refs(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"raw_archive_path", "raw_file_path", "archive_path"} and isinstance(item, str) and item:
                yield "raw_archive", item
            elif key == "evidence_id" and isinstance(item, str) and item:
                yield "evidence_reference", item
            elif key == "evidence_ids" and isinstance(item, list):
                for identity in item:
                    if isinstance(identity, str) and identity:
                        yield "evidence_reference", identity
            yield from external_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from external_refs(item)


def candidate_evidence_ids(payload):
    """References to embedded bundles/quotes are already in this database."""
    sections = payload.get("sections") or {}
    official = payload.get("amazon_official") or {}
    if not isinstance(official, dict):
        official = {}
    collections = [
        ((sections.get("market") or {}).get("demand_bundles"), ("bundle_id",)),
        ((sections.get("market") or {}).get("market_import_bindings"), ("binding_id", "import_id")),
        ((sections.get("risk") or {}).get("manual_reviews"), ("review_id",)),
        ((sections.get("supply_chain") or {}).get("supplier_confirmations"), ("quote_id", "confirmation_id")),
        ((sections.get("evidence") or {}).get("research_notes"), ("research_note_id",)),
        (official.get("opportunity_explorer_snapshots"), ("snapshot_id",)),
        (official.get("api_snapshots"), ("snapshot_id",)),
    ]
    identities = set()
    for records, keys in collections:
        if not isinstance(records, list):
            continue
        for item in records:
            if isinstance(item, dict):
                for key in keys:
                    if isinstance(item.get(key), str):
                        identities.add(item[key])
    return identities


def external_status(references):
    result = []
    for reference in references:
        value = reference["value"]
        if reference["kind"] == "raw_archive" and Path(value).is_absolute():
            status = "present_but_not_included" if Path(value).is_file() else "missing"
        else:
            status = "requires_original_evidence_store"
        result.append({**reference, "status": status})
    return result


def manifest_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".manifest.json")


def _new_temp(destination: Path) -> Path:
    if destination.exists() or destination.is_symlink():
        raise BackupError("目标已存在，不会覆盖: " + str(destination))
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".selection-backup-", dir=destination.parent)
    os.close(descriptor)
    return Path(name)


def create_backup(source: Path, output: Path) -> dict:
    source, output = source.absolute(), output.absolute()
    manifest = manifest_path(output)
    if manifest.exists():
        raise BackupError("备份清单已存在，不会覆盖: " + str(manifest))
    temporary = _new_temp(output)
    published = False
    try:
        # SQLite backup includes committed WAL data. Copying only the live .db
        # file could lose these transactions or produce an inconsistent copy.
        src = readonly(source)
        try:
            dest = sqlite3.connect(temporary)
            try:
                src.backup(dest, pages=128, sleep=0.01)
                dest.execute("PRAGMA journal_mode = DELETE")
                dest.commit()
            finally:
                dest.close()
        finally:
            src.close()
        standalone_snapshot(temporary)
        verified = inspect_database(temporary)
        result = {
            "format": "productscout-selection-backup-v1", "created_at": datetime.now(timezone.utc).isoformat(),
            "source": str(source), "database": output.name, "sha256": digest(temporary),
            "sqlite_version": sqlite3.sqlite_version, **verified,
            "scope": "selection_database_only",
            "not_included": ["raw report archives", "EvidenceHub ledger", "account database", "external API cache databases"],
            "external_artifact_status_at_backup": external_status(verified["external_references"]),
        }
        # link() publishes without overwriting a destination created concurrently.
        os.link(temporary, output)
        published = True
        descriptor = os.open(manifest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        return result
    except Exception:
        if published:
            output.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)


def verify_backup(backup: Path) -> dict:
    try:
        manifest = json.loads(manifest_path(backup).read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("format") != "productscout-selection-backup-v1":
            raise BackupError("备份清单格式不受支持")
        if digest(backup) != manifest.get("sha256"):
            raise BackupError("备份校验和不匹配")
        actual = inspect_database(backup)
        if any(actual[key] != manifest.get(key) for key in actual):
            raise BackupError("数据库内容与备份清单不一致")
        return {**manifest, "external_artifact_status_now": external_status(actual["external_references"])}
    except (OSError, ValueError, TypeError) as exc:
        raise BackupError("无法读取备份及清单: " + str(exc)) from exc


def restore_backup(backup: Path, destination: Path) -> dict:
    manifest = verify_backup(backup)
    temporary = _new_temp(destination)
    try:
        shutil.copyfile(backup, temporary)
        if digest(temporary) != manifest["sha256"]:
            raise BackupError("恢复副本校验和不匹配")
        restored = inspect_database(temporary)
        os.link(temporary, destination)
        return {"restored_to": str(destination.absolute()), "sha256": digest(destination), **restored,
                "scope": "selection_database_only", "not_included": manifest["not_included"],
                "environment": {"SELECTION_DB_PATH": str(destination.absolute()), "PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS": "1"},
                "external_artifact_status_now": external_status(restored["external_references"])}
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create")
    create.add_argument("--source", type=Path, required=True)
    create.add_argument("--output", type=Path, required=True)
    verify = subparsers.add_parser("verify")
    verify.add_argument("--backup", type=Path, required=True)
    restore = subparsers.add_parser("restore")
    restore.add_argument("--backup", type=Path, required=True)
    restore.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "create":
            result = create_backup(args.source, args.output)
        elif args.command == "verify":
            result = verify_backup(args.backup)
        else:
            result = restore_backup(args.backup, args.destination)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (BackupError, OSError, sqlite3.Error) as exc:
        print("备份/恢复失败: " + str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
