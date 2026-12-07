"""候选产品项目与可信决策状态机。

市场、供应链、成本、风险、证据和执行记录存为一条 SQLite 候选文档。
一次写入更新同一文档及其修订号。
"""
from __future__ import annotations
import hashlib
import json
import math
import unicodedata
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal, DecimalException
from pathlib import Path
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.selection_db import Document, DocumentTransaction, RevisionConflict, SelectionDB, SelectionDatabaseError
from app.schemas.evidence import SourceType, normalize_source_type, scoring_eligibility
from app.services.cash_plan import money
from app.services.competitor_evidence_store import normalize_keyword
from app.services.review_metrics import METRICS, PROFIT_METRICS, compute_review_metrics, extract_prediction


CANDIDATE_SCHEMA_VERSION = "candidate_project.v3"
SCORING_VERSION = "self_use_v1.3"
from app.services.selection_trash import trash_status
from app.services.product_presentation import reference_images, image_url

CANDIDATE_NAMESPACE = "candidates"
CANDIDATE_SOURCE_INDEX = "candidate_source_index"
CANDIDATE_RESEARCH_INDEX = "candidate_research_index"
DEFAULT_REVIEW_TIMEZONE = "Asia/Shanghai"
REVIEW_HORIZONS = (30, 60, 90)
_NO_CHANGE = object()

USER_DECISIONS = {"CONTINUE", "WATCH", "REJECT", "SAMPLE"}
WORKFLOW_STAGES = ("COLLECTED", "RESEARCH", "INQUIRY", "SAMPLE", "PURCHASE", "LAUNCHED", "REVIEWED")
EXECUTION_STAGES = {
    "RESEARCH": "RESEARCH", "INQUIRY": "INQUIRY", "SAMPLE": "SAMPLE",
    "ORDER": "PURCHASE", "PURCHASE": "PURCHASE", "LAUNCH": "LAUNCHED",
}
EXECUTION_RECORD_TYPES = {*EXECUTION_STAGES, "ACTUALS", "NOTE"}
SECTION_NAMES = {"market", "supply_chain", "cost", "risk", "evidence"}

DEMAND_METRIC_UNITS = {
    "SEARCH_VOLUME": "searches",
    "SEARCH_FREQUENCY_RANK": "rank",
    "UNITS_SOLD": "units",
    "CONVERSION_RATE": "ratio",
}

CORE_FIELDS = {
    "market": (
        ("target_market", "目标市场"),
        ("keyword", "主关键词"),
        ("competitor_count", "竞品数量"),
        ("competitor_price", "竞品价格"),
        ("competitor_rating", "竞品评分"),
        ("competitor_review_count", "竞品评论数"),
        ("demand_evidence", "需求或趋势证据"),
        ("captured_at", "市场数据时间"),
    ),
    "supply_chain": (
        ("purchase_cost", "采购价"),
        ("moq", "MOQ"),
        ("weight_or_volume", "重量或体积"),
        ("supplier_count", "供应商数量"),
        ("contactable_supplier", "可联系供应商"),
        ("packaging_customization", "包装和定制信息"),
    ),
    "cost": (
        ("selling_price", "售价"),
        ("purchase_cost", "采购成本"),
        ("shipping_cost", "头程"),
        ("amazon_fees", "Amazon 费用"),
        ("ad_ratio", "广告假设"),
        ("return_rate", "退货假设"),
        ("tax_tariff", "关税或税费假设"),
    ),
    "risk": (
        ("category", "品类"),
        ("target_market", "目标市场"),
        ("compliance_status", "合规要求"),
        ("patent_status", "专利检索状态"),
        ("trademark_status", "商标检索状态"),
        ("platform_restriction_status", "平台限制状态"),
    ),
}


class CandidateSourceConflict(RuntimeError):
    def __init__(self, project_id: str):
        self.project_id = project_id
        super().__init__(f"Source identity belongs to candidate {project_id}")


class CandidateTaskRequestConflict(RuntimeError):
    def __init__(self, task_id: str):
        self.task_id = task_id
        super().__init__(f"Task request already belongs to task {task_id}")


class CandidateLifecycleConflict(RuntimeError):
    def __init__(self, code: str, **context):
        self.detail = {"code": code, **context}
        super().__init__(code)


def _canonical_hash(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _task_inputs(payload: dict):
    action_key = payload.get("action_key")
    task_inputs = {
        "type": str(payload.get("type") or "DATA").upper(),
        "title": str(payload.get("title") or "待办任务").strip(),
        "due_at": payload.get("due_at"),
        "details": payload.get("details") or {},
        "action_key": action_key,
    }
    return task_inputs


def _event_inputs(payload: dict):
    record_type = str(payload.get("type") or "NOTE").strip().upper()
    if record_type not in EXECUTION_RECORD_TYPES:
        raise ValueError("执行记录类型无效")
    request_id = payload.get("request_id")
    occurred_at = payload.get("occurred_at")
    if occurred_at is not None:
        parsed = _aware_timestamp(occurred_at)
        if parsed is None:
            raise ValueError("执行时间须为带时区的 ISO 时间")
        occurred_at = parsed.isoformat()
    launch_timezone = None
    if record_type == "LAUNCH":
        if not request_id:
            raise ValueError("上架记录须提供 request_id")
        launch_timezone = payload.get("timezone") or DEFAULT_REVIEW_TIMEZONE
        try:
            ZoneInfo(launch_timezone)
        except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("上架时区须为有效 IANA 时区") from exc

    fields = {
        "type": record_type, "occurred_at": occurred_at, "data": payload.get("data") or {},
        "notes": str(payload.get("notes") or ""),
    }
    return fields, launch_timezone


def _review_inputs(payload: dict):
    launch_id, horizon = payload.get("launch_id"), payload.get("horizon_days")
    inputs = {
        "launch_id": launch_id, "horizon_days": horizon,
        "actual": deepcopy(payload["actual"]), "supersedes_review_id": payload.get("supersedes_review_id"),
        "failure_reasons": payload.get("failure_reasons") or [], "lessons": payload.get("lessons") or "",
        "rule_feedback": payload.get("rule_feedback") or "",
    }
    return inputs


def reconcile_write(project, kind, payload, original_revision):
    """Read-only receipt lookup. Revision checks still apply on the actual retry."""
    if kind == "tasks":
        collection, identity, inputs = "tasks", "task_id", _task_inputs(payload)
    elif kind == "execution-records":
        fields, zone = _event_inputs(payload)
        collection, identity, inputs = "execution_records", "record_id", {**fields, "timezone": zone}
    elif kind == "reviews":
        collection, identity, inputs = "reviews", "review_id", _review_inputs(payload)
    else:
        raise ValueError("不支持的操作")
    key = payload.get("request_id")
    if not key:
        raise ValueError("缺少请求编号")
    matches = [r for r in project[collection] if r.get("request_id") == key]
    receipt = {"revision": project["revision"], "request_id": key, "kind": kind}
    if matches:
        if len(matches) == 1 and matches[0].get("request_hash") == _canonical_hash(inputs):
            return dict(receipt, status="committed", record_id=matches[0][identity])
        return dict(receipt, status="conflict")
    if kind == "tasks" and inputs["action_key"]:
        active = next((task for task in project["tasks"]
                       if task.get("action_key") == inputs["action_key"]
                       and task.get("status") in {"PENDING", "IN_PROGRESS"}), None)
        if active:
            return dict(receipt, status="existing", record_id=active["task_id"])
    return dict(receipt, status="absent" if project["revision"] == original_revision else "changed")


def normalize_source_label(value: Any) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).split()).casefold()


def _source_identity(project: dict) -> Optional[dict]:
    source = project.get("source")
    if not source:
        return None
    variant = project["variant"]
    sales_unit = project["sales_unit"]
    return {
        "offer_id": source["offer_id"],
        "variant": {
            "name": normalize_source_label(variant["name"]),
            "attributes": {
                normalize_source_label(key): normalize_source_label(value)
                for key, value in variant["attributes"].items()
            },
        },
        "sales_unit": _sales_unit_identity(sales_unit),
    }


def _sales_unit_identity(sales_unit: dict) -> dict:
    return {
        "label": normalize_source_label(sales_unit.get("label")),
        "units_per_sale": sales_unit.get("units_per_sale"),
    }


def _source_index_key(project: dict) -> Optional[str]:
    identity = _source_identity(project)
    if identity is None:
        return None
    return _canonical_hash({"marketplace": project["target_market"], **identity})


def _set_candidate_index_owner(
    tx: DocumentTransaction, namespace: str, key: str, project_id: Optional[str],
    *, previous_owner: Optional[str], now: str,
) -> None:
    current = tx.get(namespace, key)
    if current is None:
        if previous_owner is not None:
            raise SelectionDatabaseError("Candidate index entry is missing")
        tx.insert(namespace, key, {"project_id": project_id}, created_at=now)
        return
    owner = current.payload.get("project_id")
    if owner != previous_owner:
        if namespace == CANDIDATE_SOURCE_INDEX and previous_owner is None and owner:
            raise CandidateSourceConflict(owner)
        raise SelectionDatabaseError("Candidate index owner does not match the project")
    tx.replace(
        namespace, key, {"project_id": project_id},
        expected_revision=current.revision, updated_at=now,
    )


def _attach_source(project: dict, source: dict, variant: dict, sales_unit: dict) -> None:
    project.update({
        "source": deepcopy(source),
        "source_1688_url": source["offer_url"],
        "variant": deepcopy(variant),
        "sales_unit": deepcopy(sales_unit),
    })


def _research_matches_project(identity: dict, project: dict) -> bool:
    current_offer_id = (project.get("source") or {}).get("offer_id")
    return (
        identity["marketplace"] == project.get("target_market")
        and identity["keyword"] == normalize_source_label(project.get("keyword"))
        and identity["category"] == normalize_source_label(project.get("category"))
        and (not identity["offer_id"] or not current_offer_id or identity["offer_id"] == current_offer_id)
    )


def _append_research_note(project: dict, note: dict):
    notes = project["sections"]["evidence"].setdefault("research_notes", [])
    content_hash = _canonical_hash(note)
    if any(item.get("content_hash") == content_hash for item in notes):
        return _NO_CHANGE
    notes.append({
        **deepcopy(note), "research_note_id": str(uuid.uuid4()), "content_hash": content_hash,
        "source_type": SourceType.INFERRED.value, "is_scoring_eligible": False,
        "recorded_at": _now_iso(), "recorded_revision": project.get("revision", 0) + 1,
    })
    return None


class CandidateProjectStore:
    def __init__(self, path: Optional[str | Path] = None):
        self.db = SelectionDB(path)
        self.path = self.db.path

    @staticmethod
    def _present(tx, document):
        project = _project_from_document(document)
        origin = project.get("opportunity_origin") or {}
        if origin.get("opportunity_id"):
            opportunity = tx.get("market_opportunities", origin["opportunity_id"])
            project["origin_available"] = opportunity is not None
            if opportunity and (project.get("concept_economics") or {}).get("state") == "current":
                version_id = origin.get("concept_version_id")
                if version_id and version_id in (opportunity.payload.get("profit_thresholds") or {}):
                    from app.services.opportunity_profit_screen import profit_threshold_views
                    view = profit_threshold_views(opportunity.payload)[version_id]
                    if view["selling_price"] == project.get("target_price"):
                        project["opportunity_cost_threshold"] = view
            primary = origin.get("primary_reference_snapshot") or {}
            asin = project.get("asin")
            if (opportunity and asin and asin == primary.get("asin") and project["target_market"] == "US"
                    and not image_url(primary.get("main_image_url"), "amazon")):
                images = reference_images(opportunity.payload.get("research_results", []), origin.get("opportunity_scope"))
                if asin in images:
                    project["presentation_image"] = images[asin]
        return project

    def list_projects(self) -> list[dict]:
        with self.db.read() as tx:
            return [self._present(tx, document) for document in tx.list(CANDIDATE_NAMESPACE)]

    def get(self, project_id: str) -> Optional[dict]:
        with self.db.read() as tx:
            document = tx.get(CANDIDATE_NAMESPACE, project_id)
            return self._present(tx, document) if document else None

    @staticmethod
    def append_evidence_summary(tx: DocumentTransaction, document: Document, summary: dict) -> dict:
        payload = deepcopy(document.payload)
        payload.setdefault("evidence_summaries", []).append(deepcopy(summary))
        saved = tx.replace(
            CANDIDATE_NAMESPACE, document.id, payload, expected_revision=document.revision, updated_at=summary["created_at"],
        )
        return _project_from_document(saved)

    def create(self, payload: dict) -> dict:
        project = self._new_project(payload)
        with self.db.write() as tx:
            return self._insert_project(tx, project)

    def create_from_source(
        self, payload: dict, source: dict, variant: dict, sales_unit: dict,
    ) -> tuple[dict, bool]:
        project = self._new_project({**payload, "name": payload.get("name") or source.get("title")})
        _attach_source(project, source, variant, sales_unit)
        project["source_generation"] = 1
        key = _source_index_key(project)
        with self.db.write() as tx:
            index = tx.get(CANDIDATE_SOURCE_INDEX, key)
            owner = index.payload.get("project_id") if index else None
            if owner:
                document = tx.get(CANDIDATE_NAMESPACE, owner)
                if document is None:
                    if trash_status(tx, CANDIDATE_NAMESPACE, owner) == "trashed":
                        raise CandidateLifecycleConflict("CANDIDATE_TRASHED", message="同一货源的候选在回收站，请先恢复或清空")
                    raise SelectionDatabaseError("Candidate source index references a missing project")
                existing = _project_from_document(document)
                if _source_index_key(existing) != key:
                    raise SelectionDatabaseError("Candidate source index references a different source identity")
                return existing, True
            _set_candidate_index_owner(tx, CANDIDATE_SOURCE_INDEX, key, project["project_id"], previous_owner=None, now=project["created_at"])
            return self._insert_project(tx, project), False

    def create_from_research(self, payload: dict, note: dict) -> tuple[dict, bool]:
        identity = {
            "marketplace": payload["target_market"], "entrypoint": note["entrypoint"],
            "direction_id": normalize_source_label(note["direction_id"]),
            "keyword": normalize_source_label(note["keyword"]),
            "category": normalize_source_label(payload["category"]),
            "title": normalize_source_label(note["title"]),
            "offer_id": note.get("offer_id"),
        }
        key = _canonical_hash(identity)
        with self.db.write() as tx:
            index = tx.get(CANDIDATE_RESEARCH_INDEX, key)
            owner = index.payload.get("project_id") if index else None
            if owner:
                document = tx.get(CANDIDATE_NAMESPACE, owner)
                if document is None:
                    if trash_status(tx, CANDIDATE_NAMESPACE, owner) == "trashed":
                        raise CandidateLifecycleConflict("CANDIDATE_TRASHED", message="同一研究方向的候选在回收站，请先恢复或清空")
                    raise SelectionDatabaseError("Candidate research index references a missing project")
                existing = _project_from_document(document)
                if existing.get("research_identity") != identity or not _research_matches_project(identity, existing):
                    raise SelectionDatabaseError("Candidate research index references a different research direction")
                return existing, True
            project = self._new_project(payload)
            project["research_identity"] = identity
            _append_research_note(project, note)
            _set_candidate_index_owner(
                tx, CANDIDATE_RESEARCH_INDEX, key, project["project_id"], previous_owner=None, now=project["created_at"],
            )
            return self._insert_project(tx, project), False

    def add_research_note(self, project_id: str, note: dict, *, expected_revision: int) -> Optional[dict]:
        return self._mutate(project_id, expected_revision, lambda project: _append_research_note(project, note))

    def replace_source(
        self, project_id: str, source: dict, variant: dict, sales_unit: dict, *, expected_revision: int,
    ) -> Optional[dict]:
        def change(project: dict) -> None:
            if project.get("target_market") != "US":
                raise ValueError("当前仅支持为美国站候选绑定 1688 来源")
            previous_identity = _source_index_key(project)
            previous_source = {
                "source": project.get("source"),
                "source_1688_url": project.get("source_1688_url"),
                "variant": project.get("variant"),
                "sales_unit": project.get("sales_unit"),
            }
            _attach_source(project, source, variant, sales_unit)
            if _source_index_key(project) != previous_identity:
                project["source_generation"] = int(project.get("source_generation") or 0) + 1
                if previous_source["source_1688_url"]:
                    project.setdefault("source_history", []).append({**previous_source, "replaced_at": _now_iso()})
                sections = project["sections"]
                sections["cost"] = {}
                sections["supply_chain"] = {
                    key: value for key, value in sections["supply_chain"].items()
                    if key in {"supplier_confirmations", "search_records"}
                }
                sections["market"] = {
                    key: value for key, value in sections["market"].items()
                    if key in {"target_market", "keyword", "demand_bundles", "market_import_bindings"}
                }
                sections["risk"] = {
                    key: value for key, value in sections["risk"].items()
                    if key in {"target_market", "category", "manual_reviews"}
                }

        return self._mutate(project_id, expected_revision, change)

    @staticmethod
    def _new_project(payload: dict) -> dict:
        now = _now_iso()
        project = {
            "schema_version": CANDIDATE_SCHEMA_VERSION,
            "project_id": str(uuid.uuid4()),
            "name": str(payload.get("name") or payload.get("keyword") or "未命名候选产品").strip(),
            "keyword": str(payload.get("keyword") or "").strip(),
            "asin": str(payload.get("asin") or "").strip().upper(),
            "source_1688_url": str(payload.get("source_1688_url") or "").strip(),
            "category": str(payload.get("category") or "general").strip(),
            "target_market": str(payload.get("target_market") or "US").strip().upper(),
            "seller_account_alias": str(payload.get("seller_account_alias") or "default").strip() or "default",
            "target_price": _number_or_none(payload.get("target_price")),
            "workflow_stage": "COLLECTED",
            "user_decision": None,
            "sections": {name: {} for name in SECTION_NAMES},
            "tasks": [],
            "execution_records": [],
            "quote_selection_generation": 0,
            "reviews": [],
            "overrides": [],
            "decision_snapshots": [],
            "amazon_official": {
                "opportunity_explorer_snapshots": [],
                "active_opportunity_snapshot_id": None,
                "api_snapshots": [],
                "active_api_snapshot_id": None,
            },
            "created_at": now,
            "updated_at": now,
        }
        project["sections"]["market"].update({
            "keyword": project["keyword"],
            "target_market": project["target_market"],
        })
        if project["target_price"] is not None:
            project["sections"]["cost"]["selling_price"] = _assumption_point(project["target_price"], "candidate_target_price")
        project["sections"]["risk"].update({
            "category": project["category"],
            "target_market": project["target_market"],
        })
        return project

    @staticmethod
    def _insert_project(tx: DocumentTransaction, project: dict) -> dict:
        _refresh_assessment(project)
        document = tx.insert(
            CANDIDATE_NAMESPACE, project["project_id"], _storage_payload(project), created_at=project["created_at"],
        )
        project["revision"] = document.revision
        return project

    def update(
        self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None,
        decision_source: str = "patch", save_assessment: bool = False,
    ) -> Optional[dict]:
        def change(project: dict) -> None:
            for key in (
                "name", "keyword", "asin", "source_1688_url", "category",
                "target_market", "seller_account_alias", "target_price",
            ):
                if key in payload:
                    value = payload[key]
                    if key == "target_market" and value is not None:
                        value = str(value).strip().upper()
                    if project.get("source") and key in {"target_market", "source_1688_url"} and value != project.get(key):
                        raise ValueError("已绑定的 1688 来源须通过来源更新入口修改，站点须为 US")
                    project[key] = value
            for section, values in (payload.get("sections") or {}).items():
                if section in SECTION_NAMES and isinstance(values, dict):
                    project["sections"][section].update(values)
            if isinstance(payload.get("tasks"), list):
                project["tasks"] = payload["tasks"]

        def finalize(project: dict) -> None:
            if "user_decision" in payload:
                _record_user_decision(project, payload["user_decision"], decision_source)
            if save_assessment:
                _append_assessment_snapshot(project)

        return self._mutate(project_id, expected_revision, change, after_assessment=finalize)

    def evaluate(self, project_id: str, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        return self._mutate(project_id, expected_revision, lambda _: None, after_assessment=_append_assessment_snapshot)

    def add_task(self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        request_id = payload.get("request_id")
        action_key = payload.get("action_key")
        task_inputs = _task_inputs(payload)
        request_hash = _canonical_hash(task_inputs) if request_id else None

        def change(project: dict):
            tasks = project["tasks"]
            if request_id:
                previous = next((task for task in tasks if task.get("request_id") == request_id), None)
                if previous:
                    if previous.get("request_hash") != request_hash:
                        raise CandidateTaskRequestConflict(previous["task_id"])
                    return _NO_CHANGE
            if action_key and any(
                task.get("action_key") == action_key and task.get("status") in {"PENDING", "IN_PROGRESS"}
                for task in tasks
            ):
                return _NO_CHANGE
            now = _now_iso()
            tasks.append({
                **task_inputs, "task_id": str(uuid.uuid4()), "status": "PENDING",
                "request_id": request_id, "request_hash": request_hash,
                "attempts": 0, "last_error": None, "created_at": now, "updated_at": now,
            })
            return None

        return self._mutate(project_id, expected_revision, change)

    def update_task(self, project_id: str, task_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        allowed_statuses = {"PENDING", "IN_PROGRESS", "DONE", "FAILED", "CANCELLED"}

        def change(project: dict) -> bool:
            for task in project.setdefault("tasks", []):
                if task.get("task_id") != task_id:
                    continue
                if payload.get("retry"):
                    task["status"] = "PENDING"
                    task["attempts"] = int(task.get("attempts") or 0) + 1
                    task["last_error"] = None
                if payload.get("status"):
                    status = str(payload["status"]).upper()
                    if status in allowed_statuses:
                        task["status"] = status
                if "last_error" in payload:
                    task["last_error"] = str(payload.get("last_error") or "") or None
                if "due_at" in payload:
                    task["due_at"] = payload["due_at"]
                if "details" in payload and isinstance(payload["details"], dict):
                    details = dict(payload["details"])
                    if task.get("generated"):
                        for protected in (
                            "source_snapshot_id", "source_snapshot_ids", "source_evidence_id",
                            "evidence_version", "topic_id", "kind", "sentiment", "deliverable",
                            "candidate_scope", "evidence_references", "topic", "endpoint",
                            "entity_type", "entity_id", "required_fields", "schema_resolution",
                            "schema_status", "limitations", "seller_account_alias",
                        ):
                            details.pop(protected, None)
                    task["details"] = {**(task.get("details") or {}), **details}
                task["updated_at"] = _now_iso()
                return True
            return False

        return self._mutate(project_id, expected_revision, change)

    def add_execution_record(self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        record_type = str(payload.get("type") or "NOTE").strip().upper()

        def change(project: dict):
            fields, launch_timezone = _event_inputs(payload)
            request_id = payload.get("request_id")
            occurred_at = fields["occurred_at"]
            request_hash = _canonical_hash({**fields, "timezone": launch_timezone}) if request_id else None
            records = project["execution_records"]
            if request_id:
                previous = next((item for item in records if item.get("request_id") == request_id), None)
                if previous:
                    if previous.get("request_hash") != request_hash:
                        raise CandidateLifecycleConflict("EXECUTION_REQUEST_CONFLICT", record_id=previous["record_id"])
                    return _NO_CHANGE

            recorded_at = _now_iso()
            record = {
                **fields, "record_id": str(uuid.uuid4()), "occurred_at": occurred_at or recorded_at,
                "request_id": request_id, "request_hash": request_hash, "created_at": recorded_at,
                "scope": project_evidence_scope(project),
            }
            from app.services.candidate_fulfillment import validate_step
            if _aware_timestamp(record["occurred_at"]) > _aware_timestamp(recorded_at):
                raise ValueError("执行时间不能晚于记录时间")
            tracked = validate_step(project, record)
            if tracked:
                record["fulfillment"] = tracked
            if record_type == "LAUNCH":
                launch_time = _aware_timestamp(record["occurred_at"])
                baseline_time = _aware_timestamp(recorded_at)
                if launch_time > baseline_time:
                    raise ValueError("上架时间不能晚于记录时间")
                snapshot = _append_assessment_snapshot(project, kind="launch_baseline", created_at=recorded_at)
                record.update({
                    "launch_id": record["record_id"], "timezone": launch_timezone,
                    "sales_unit": deepcopy(project.get("sales_unit")),
                    "assessment_snapshot_id": snapshot["snapshot_id"],
                    "assessment_id": snapshot["system_assessment"]["assessment_id"],
                    "baseline_recorded_at": recorded_at, "retrospective": launch_time < baseline_time,
                    "predicted": extract_prediction(snapshot),
                    "official_signals": _launch_official_signals(project, snapshot),
                })
            records.append(record)
            return None

        return self._mutate(project_id, expected_revision, change)

    def add_review(self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        def change(project: dict):
            launch_id = payload.get("launch_id")
            horizon = payload.get("horizon_days")
            request_id = payload.get("request_id")
            if not launch_id or horizon not in REVIEW_HORIZONS or not request_id:
                raise ValueError("复盘须指定上架批次、30 / 60 / 90 天周期与 request_id")
            inputs = _review_inputs(payload)
            request_hash = _canonical_hash(inputs)
            reviews = project["reviews"]
            previous = next((item for item in reviews if item.get("request_id") == request_id), None)
            if previous:
                if previous.get("request_hash") != request_hash:
                    raise CandidateLifecycleConflict("REVIEW_REQUEST_CONFLICT", review_id=previous["review_id"])
                return _NO_CHANGE

            launch = next((item for item in _launch_records(project) if item["launch_id"] == launch_id), None)
            if launch is None:
                raise ValueError("上架批次不属于本候选，或缺少固定上架基线")
            if launch["scope"].get("marketplace") != "US":
                raise ValueError("本批复盘仅支持 Amazon 美国站与 USD")
            head = _review_heads(project).get((launch_id, horizon))
            if inputs["supersedes_review_id"] != (head or {}).get("review_id"):
                raise CandidateLifecycleConflict(
                    "REVIEW_HEAD_CONFLICT", launch_id=launch_id, horizon_days=horizon,
                    current_review_id=(head or {}).get("review_id"),
                )

            actual = inputs["actual"]
            if launch.get("fulfillment") and actual.get("sold_units") is not None:
                if actual["sold_units"] > launch["fulfillment"]["quantity"]:
                    raise ValueError("本批累计销量不能超过上架数量，补货请另建批次")
                if actual.get("sales_unit") != launch["sales_unit"]:
                    raise ValueError("本批销量须使用上架时的销售单位")
            reviewed_at = _now_iso()
            period_start = _aware_timestamp(actual.get("period_start"))
            period_end = _aware_timestamp(actual.get("period_end"))
            launched_at = _aware_timestamp(launch["occurred_at"])
            launch_zone = ZoneInfo(launch["timezone"])
            deadline = _review_deadline(launched_at, launch_zone, horizon)
            if period_start is None or period_end is None or not (
                launched_at <= period_start < period_end <= _aware_timestamp(reviewed_at)
            ):
                raise ValueError("实际观察期须在上架后开始、结束晚于开始且不晚于当前时间")
            # Never let a single late day stand in for an entire cumulative horizon.
            # Allow the closing calendar day of a merchant's full-day export.
            mature = (period_start == launched_at and deadline <= period_end <= deadline + timedelta(days=1))

            snapshot = next((item for item in project["decision_snapshots"]
                             if item["snapshot_id"] == launch["assessment_snapshot_id"]), None)
            assessment = (snapshot or {}).get("system_assessment") or {}
            if (
                assessment.get("assessment_id") != launch["assessment_id"]
                or (assessment.get("evaluation_context") or {}).get("candidate_scope") != launch["scope"]
                or not isinstance(launch.get("predicted"), dict)
            ):
                raise SelectionDatabaseError("Launch evaluation snapshot does not match its baseline")
            predicted = deepcopy(launch["predicted"])
            metrics = compute_review_metrics(
                predicted, actual, expected_sales_unit=launch.get("sales_unit"), prospective=not launch["retrospective"],
                mature=mature,
            )
            reviews.append({
                **inputs, **metrics, "review_id": str(uuid.uuid4()), "request_id": request_id, "request_hash": request_hash,
                "reviewed_at": reviewed_at, "predicted": predicted, "assessment_snapshot_id": launch["assessment_snapshot_id"],
                "assessment_id": launch["assessment_id"], "horizon_mature": mature,
                "window_policy": "cumulative_v2",
                "completed": mature and metrics["eligibility"]["has_observed_values"],
            })
            return None

        return self._mutate(project_id, expected_revision, change)

    def review_lessons(self, project_id):
        target = self.get(project_id)
        if not target:
            return None
        scope = project_evidence_scope(target)
        lessons = []
        with self.db.read() as tx:
            sources = [_project_from_document(doc) for doc in tx.list(CANDIDATE_NAMESPACE)
                       if doc.payload.get("reviews")]
        for source in sources:
            launches = {r["launch_id"]: r for r in _launch_records(source)}
            for (lid, days), review in _review_heads(source).items():
                launch = launches.get(lid)
                text = (review.get("rule_feedback") or review.get("lessons") or "").strip()
                if not launch or not text or not review.get("completed"):
                    continue
                basis = launch["scope"]
                if not scope["keyword"] or any(basis.get(k) != scope.get(k) for k in ("keyword", "category", "marketplace")):
                    continue
                lessons.append(dict(source_id=source["project_id"], name=source["name"], review_id=review["review_id"],
                                    horizon_days=days, reviewed_at=review["reviewed_at"], text=text,
                                    retrospective=launch["retrospective"], launch_id=lid))
        return sorted(lessons, key=lambda item: item["reviewed_at"], reverse=True)[:50]

    def adopt_lesson(self, project_id, source_id, review_id, *, expected_revision):
        def change(target, tx):
            existing = next((t for t in target["tasks"] if t.get("review_origin", {}).get("review_id") == review_id
                             and t["review_origin"]["source_id"] == source_id), None)
            if existing:
                return _NO_CHANGE
            document = tx.get(CANDIDATE_NAMESPACE, source_id)
            if not document:
                raise ValueError("复盘来源不存在")
            source = _project_from_document(document)
            review = next((r for r in _review_heads(source).values() if r["review_id"] == review_id), None)
            if not review or not review["completed"]:
                raise ValueError("只能采用同一周期最新且完整的实测复盘")
            launch = next(r for r in _launch_records(source) if r["launch_id"] == review["launch_id"])
            current = project_evidence_scope(target)
            text = (review.get("rule_feedback") or review.get("lessons") or "").strip()
            if not text or not current["keyword"] or any(launch["scope"].get(k) != current.get(k)
                                                      for k in ("marketplace", "keyword", "category")):
                raise ValueError("复盘缺少结论或研究范围不一致")
            now = _now_iso()
            origin = dict(source_id=source_id, review_id=review_id, launch_id=launch["launch_id"],
                          horizon_days=review["horizon_days"], text=text, target_scope=current)
            target["tasks"].append(dict(task_id=str(uuid.uuid4()), type="DATA", status="PENDING",
                title=("复盘复核 · " + text)[:200], review_origin=origin, details={}, attempts=0, due_at=None,
                created_at=now, updated_at=now, last_error=None))
        return self._mutate(project_id, expected_revision, change, with_transaction=True)

    def add_override(self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        try:
            return self.update(
                project_id, {"user_decision": payload}, expected_revision=expected_revision, decision_source="override",
            )
        except ValueError:
            return None

    def add_supplier_confirmation(self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        return self._mutate(project_id, expected_revision, lambda project: self._append_supplier_confirmation(project, payload))

    @staticmethod
    def _append_supplier_confirmation(project: dict, payload: dict) -> Optional[bool]:
        section = project.setdefault("sections", {}).setdefault("supply_chain", {})
        confirmation = {
            "confirmation_id": str(uuid.uuid4()),
            "supplier_name": str(payload.get("supplier_name") or "").strip(),
            "role": str(payload.get("role") or "ALTERNATIVE").upper(),
            "match_confirmed": bool(payload.get("match_confirmed")),
            "quoted_price": _number_or_none(payload.get("quoted_price")),
            "moq": _number_or_none(payload.get("moq")),
            "lead_time_days": _number_or_none(payload.get("lead_time_days")),
            "reason": str(payload.get("reason") or "").strip(),
            "quote_currency": payload.get("quote_currency"),
            "quote_reference": str(payload.get("quote_reference") or "").strip(),
            "quoted_at": payload.get("quoted_at"),
            "offer_id": str(payload.get("offer_id") or (project.get("source") or {}).get("offer_id") or "").strip(),
            "variant": str(payload.get("variant") or "").strip(),
            "quote_sales_unit": deepcopy(payload.get("quote_sales_unit")),
            "candidate_variant": deepcopy(project.get("variant")),
            "candidate_sales_unit": deepcopy(project.get("sales_unit")),
            "scope": project_evidence_scope(project),
            "quote_selection_generation": int(project.get("quote_selection_generation") or 0),
            "confirmed_at": _now_iso(),
            **{key: deepcopy(payload[key]) for key in ("quantity_min", "quantity_max", "original_supplier_moq", "opportunity_origin", "sku_id", "freight_terms", "quote_source") if key in payload},
        }
        confirmation["quote_id"] = confirmation["confirmation_id"] if _is_identified_quote(confirmation) else None
        section.setdefault("supplier_confirmations", []).append(confirmation)
        if confirmation["match_confirmed"]:
            section["contactable_supplier"] = _evidence_point(
                confirmation["supplier_name"], "manual_supplier_confirmation", 0.95
            )
            if confirmation["quote_id"]:
                for field, value in (("purchase_cost", confirmation["quoted_price"]), ("moq", confirmation["moq"])):
                    section[field] = {
                        **_evidence_point(value, "manual_supplier_quote", 0.95),
                        "fact_kind": "SUPPLIER_QUOTE",
                        "evidence_id": confirmation["quote_id"],
                        "captured_at": confirmation["quoted_at"],
                        "currency": confirmation["quote_currency"] if field == "purchase_cost" else None,
                    }
            if confirmation["role"] == "PRIMARY":
                section["confirmed_primary_supplier"] = confirmation

    def add_demand_evidence(self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        return self._mutate(project_id, expected_revision, lambda project: self._append_demand_evidence(project, payload))

    @staticmethod
    def _append_demand_evidence(project: dict, payload: dict) -> Optional[bool]:
        scope = project_evidence_scope(project)
        if payload["marketplace"] != scope["marketplace"] or payload["keyword"] != scope["keyword"]:
            return False
        data_mode = payload.get("data_mode", "unknown") if payload["source"] == "MANUAL" else "unknown"
        source_type = {"observed": SourceType.OBSERVED, "estimated": SourceType.INFERRED}.get(
            data_mode, SourceType.UNKNOWN,
        )
        from app.services.evidence_quality import demand_problem
        if demand_problem(payload):
            source_type = SourceType.UNKNOWN
        bundle = {
            **deepcopy(payload),
            "bundle_id": str(uuid.uuid4()), "scope": scope,
            "data_mode": data_mode, "source_type": source_type.value,
            "is_scoring_eligible": source_type == SourceType.OBSERVED,
            "reviewed_at": _now_iso(), "recorded_revision": project.get("revision", 0) + 1,
        }
        market = project["sections"]["market"]
        market.setdefault("demand_bundles", []).append(bundle)
        observations = bundle["observations"]
        value = observations.get("value")
        market["demand_evidence"] = (
            {
                **_reviewed_market_point(value, bundle, bundle, confidence=0.8, source="candidate_reviewed_demand"),
                "unit": observations.get("metric"),
                "period": observations.get("period"),
            }
            if value is not None else None
        )
        market["demand_score"] = None
        market["captured_at"] = _reviewed_market_point(
            bundle["captured_at"], bundle, bundle, confidence=0.8, source="candidate_reviewed_demand",
        )

    def bind_market_import(
        self, project_id: str, binding: dict, *, expected_revision: int,
    ) -> Optional[dict]:
        return self._mutate(project_id, expected_revision, lambda project: self._append_market_import_binding(project, binding))

    @staticmethod
    def _append_market_import_binding(project: dict, binding: dict) -> Optional[bool]:
        scope = project_evidence_scope(project)
        if binding["marketplace"] != scope["marketplace"] or binding["keyword"] != scope["keyword"]:
            return False
        record = {
            **deepcopy(binding), "binding_id": str(uuid.uuid4()), "scope": scope, "reviewed_at": _now_iso(),
            "recorded_revision": project.get("revision", 0) + 1,
        }
        market = project["sections"]["market"]
        market.setdefault("market_import_bindings", []).append(record)
        if record["import_type"] == "traffic_keywords":
            metric = record["metric"]
            market["demand_evidence"] = {
                **_reviewed_market_point(metric["value"], metric, record, confidence=0.85),
                "unit": metric["unit"],
                "period": record["period"],
            }
            market["demand_score"] = None
            market["captured_at"] = _reviewed_market_point(record["captured_at"], metric, record, confidence=0.85)
        else:
            summary = record["competition_summary"]
            market["competition_intensity"] = None
            for field, metric in (
                ("competitor_count", "sample_size"),
                ("competitor_price", "avg_price"),
                ("competitor_rating", "avg_rating"),
                ("competitor_review_count", "avg_review_count"),
            ):
                value = summary.get(metric)
                market[field] = (
                    _reviewed_market_point(value, summary, record, confidence=0.8) if value is not None else None
                )

    def add_risk_review(self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        def change(project: dict) -> Optional[bool]:
            review = {
                "review_id": str(uuid.uuid4()), "scope": project_evidence_scope(project),
                "checks": deepcopy(payload["checks"]),
                "source_type": SourceType.OBSERVED.value, "reviewed_at": _now_iso(),
            }
            project["sections"]["risk"].setdefault("manual_reviews", []).append(review)

        return self._mutate(project_id, expected_revision, change)

    def add_risk_relevance_review(self, project_id: str, payload: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        def change(project: dict) -> Optional[bool]:
            section = project.setdefault("sections", {}).setdefault("risk", {})
            subject_type = str(payload.get("subject_type") or "").upper()
            relevance = str(payload.get("relevance") or "").upper()
            review = {
                "review_id": str(uuid.uuid4()),
                "subject_type": subject_type,
                "subject_id": str(payload.get("subject_id") or "").strip(),
                "title": str(payload.get("title") or "").strip(),
                "relevance": relevance,
                "reason": str(payload.get("reason") or "").strip(),
                "reviewed_at": _now_iso(),
            }
            section.setdefault("relevance_reviews", []).append(review)
            status_field = "patent_status" if subject_type == "PATENT" else "trademark_status"
            section[status_field] = _evidence_point(
                relevance.lower(), "manual_risk_relevance_review", 0.95
            )
            relevant = _relevant_risk_findings(section)
            section["is_blocked"] = bool(relevant)
            section["risk_gate"] = "BLOCKED" if relevant else "REVIEWED"
            section["block_reason"] = (
                f"{relevant[-1].get('subject_type')} {relevant[-1].get('subject_id') or relevant[-1].get('title')} 经人工复核与候选产品相关"
                if relevant else ""
            )

        return self._mutate(project_id, expected_revision, change)

    def add_supply_search_record(self, project_id: str, record: dict, *, expected_revision: Optional[int] = None) -> Optional[dict]:
        """把 1688 成功采集记录绑定到候选项目，保留可追溯 task_id。"""
        def change(project: dict) -> Optional[bool]:
            section = project.setdefault("sections", {}).setdefault("supply_chain", {})
            records = section.setdefault("search_records", [])
            task_id = str(record.get("task_id") or "").strip()
            if task_id and not any(item.get("task_id") == task_id for item in records):
                records.append({
                    "task_id": task_id,
                    "keyword": str(record.get("keyword") or "").strip(),
                    "status": str(record.get("status") or "succeeded"),
                    "finished_at": record.get("finished_at") or record.get("updated_at"),
                    "result_count": int(record.get("result_count") or 0),
                    "reused": bool(record.get("reused")),
                    "request": deepcopy(record.get("request") or {}),
                    "bound_at": _now_iso(),
                })

        return self._mutate(project_id, expected_revision, change)

    def add_opportunity_explorer_snapshot(
        self, project_id: str, snapshot: dict, *, expected_revision: Optional[int] = None,
        inferred_asin: Optional[str] = None, api_snapshot: Optional[dict] = None,
        generated_tasks: Optional[list[dict]] = None,
    ) -> Optional[dict]:
        """Atomically bind an official import and any accompanying API result."""
        def change(project: dict) -> Optional[bool]:
            if inferred_asin:
                project["asin"] = inferred_asin
            official = project.setdefault("amazon_official", {})
            snapshots = official.setdefault("opportunity_explorer_snapshots", [])
            file_hash = snapshot.get("raw_file_hash")
            if file_hash and any(item.get("raw_file_hash") == file_hash for item in snapshots):
                if api_snapshot is not None:
                    self._attach_amazon_api_snapshot(project, api_snapshot, generated_tasks)
                return
            snapshots.append({**deepcopy(snapshot), "candidate_scope": project_evidence_scope(project)})
            official["active_opportunity_snapshot_id"] = snapshot.get("snapshot_id")

            market = project.setdefault("sections", {}).setdefault("market", {})
            score = snapshot.get("score") or {}
            metrics = snapshot.get("metrics") or {}
            market["amazon_opportunity_score"] = _evidence_point(
                score.get("total"),
                "amazon_opportunity_explorer_export",
                min(0.95, 0.65 + float(score.get("coverage") or 0) * 0.3),
            )
            demand_value = (
                metrics.get("search_volume")
                if metrics.get("search_volume") is not None
                else metrics.get("units_sold")
            )
            if demand_value is not None:
                market["demand_evidence"] = _evidence_point(
                    demand_value,
                    "amazon_opportunity_explorer_export",
                    0.95,
                )
            demand_component = (score.get("components") or {}).get("demand_strength") or {}
            if demand_component.get("score") is not None:
                market["demand_score"] = demand_component["score"]
            if metrics.get("saturation") is not None:
                market["competition_intensity"] = metrics["saturation"] * (
                    100 if abs(float(metrics["saturation"])) <= 1 else 1
                )
            market["captured_at"] = _evidence_point(
                snapshot.get("report_date") or snapshot.get("imported_at"),
                "amazon_opportunity_explorer_export",
                0.95,
            )
            market["amazon_snapshot_id"] = snapshot.get("snapshot_id")
            evidence = project.setdefault("sections", {}).setdefault("evidence", {})
            evidence.setdefault("amazon_official_snapshots", []).append({
                "snapshot_id": snapshot.get("snapshot_id"),
                "source_type": snapshot.get("source_type"),
                "raw_file_hash": snapshot.get("raw_file_hash"),
                "captured_at": snapshot.get("report_date"),
            })
            self._append_generated_tasks(
                project,
                [
                    {
                        "type": "PRODUCT_SPEC",
                        "title": f"验证 Amazon 未满足需求：{label}",
                        "details": {
                            "source_snapshot_id": snapshot.get("snapshot_id"),
                            "source": "opportunity_explorer",
                        },
                    }
                    for label in (snapshot.get("unmet_demand") or [])[:3]
                ] + [
                    {
                        "type": "SUPPLIER_INQUIRY",
                        "title": f"向供应商询问未满足需求方案：{label}",
                        "details": {
                            "source_snapshot_id": snapshot.get("snapshot_id"),
                            "source": "opportunity_explorer",
                            "deliverable": "supplier_question",
                        },
                    }
                    for label in (snapshot.get("unmet_demand") or [])[:3]
                ] + [
                    {
                        "type": "QC",
                        "title": f"把未满足需求写入样品验收项：{label}",
                        "details": {
                            "source_snapshot_id": snapshot.get("snapshot_id"),
                            "source": "opportunity_explorer",
                            "deliverable": "inspection_check",
                        },
                    }
                    for label in (snapshot.get("unmet_demand") or [])[:3]
                ] + [
                    {
                        "type": "QC",
                        "title": f"针对 OE 退货主题制定验货项：{label}",
                        "details": {
                            "source_snapshot_id": snapshot.get("snapshot_id"),
                            "source": "opportunity_explorer_return_risk",
                        },
                    }
                    for label in (snapshot.get("return_topics") or [])[:3]
                ],
            )
            project["schema_version"] = CANDIDATE_SCHEMA_VERSION
            if api_snapshot is not None:
                self._attach_amazon_api_snapshot(project, api_snapshot, generated_tasks)

        return self._mutate(project_id, expected_revision, change)

    def add_amazon_api_snapshot(
        self, project_id: str, snapshot: dict, generated_tasks: Optional[list[dict]] = None, *,
        expected_revision: Optional[int] = None, asin: Optional[str] = None,
    ) -> Optional[dict]:
        # A worker may crash after a successful bind but before publishing its
        # terminal state. Replaying that exact immutable result is read-only,
        # even when its original If-Match revision is now stale.
        existing = self.get(project_id)
        if existing is None:
            return None
        if _already_attached_api_snapshot(existing, snapshot):
            return existing

        def change(project: dict) -> None:
            if _already_attached_api_snapshot(project, snapshot):
                return _NO_CHANGE
            if asin is not None:
                project["asin"] = asin
            self._attach_amazon_api_snapshot(project, snapshot, generated_tasks)

        return self._mutate(project_id, expected_revision, change)

    def _attach_amazon_api_snapshot(
        self, project: dict, snapshot: dict, generated_tasks: Optional[list[dict]],
    ) -> None:
        if _already_attached_api_snapshot(project, snapshot):
            return
        official = project.setdefault("amazon_official", {})
        official.setdefault("api_snapshots", []).append({**deepcopy(snapshot), "candidate_scope": project_evidence_scope(project)})
        official["active_api_snapshot_id"] = snapshot.get("snapshot_id")
        evidence = project.setdefault("sections", {}).setdefault("evidence", {})
        evidence.setdefault("amazon_official_snapshots", []).append({
            "snapshot_id": snapshot.get("snapshot_id"),
            "source_type": snapshot.get("source_type"),
            "captured_at": snapshot.get("captured_at"),
            "status": snapshot.get("status"),
        })
        if snapshot.get("review_topics"):
            project["sections"]["market"]["amazon_review_topics"] = snapshot["review_topics"]
        if snapshot.get("return_topics"):
            project["sections"]["risk"]["amazon_return_topics"] = snapshot["return_topics"]
        if snapshot.get("listing_requirements"):
            project["sections"]["risk"]["amazon_listing_requirements"] = snapshot["listing_requirements"]
        self._append_generated_tasks(project, generated_tasks or [])

    def generate_amazon_followup_tasks(self, project_id: str, snapshot_id: str, *, expected_revision: int):
        """Turn inspected archived insights into tasks only on an explicit action."""
        from app.services.amazon_official_evidence_service import build_official_followup_tasks
        def change(project: dict):
            snapshot = next((item for item in current_amazon_api_snapshots(project)
                             if item.get("snapshot_id") == snapshot_id), None)
            if snapshot is None:
                raise CandidateLifecycleConflict("OFFICIAL_SCOPE_MISMATCH", message="仅可使用当前商品、站点和账户范围内的官方原件生成任务")
            before = deepcopy(project.get("tasks") or [])
            self._append_generated_tasks(project, build_official_followup_tasks(snapshot))
            return _NO_CHANGE if project.get("tasks", []) == before else None
        return self._mutate(project_id, expected_revision, change)

    def _append_generated_tasks(self, project: dict, tasks: list[dict]) -> None:
        scope = project_evidence_scope(project)
        alias = project.get("seller_account_alias") or "default"
        identities = {
            item.get("generated_identity"): item for item in project.setdefault("tasks", [])
            if item.get("generated_identity")
        }
        existing_keys = {
            (
                str(item.get("title") or ""),
                str((item.get("details") or {}).get("source_snapshot_id") or ""),
            )
            for item in project.setdefault("tasks", [])
        }
        for payload in tasks:
            details = deepcopy(payload.get("details") or {})
            identity = _generated_evidence_task_identity({**scope, "seller_account_alias": alias}, payload)
            if identity and identity in identities:
                existing = identities[identity]
                _merge_task_evidence_references(existing.setdefault("details", {}), details)
                continue
            key = (
                str(payload.get("title") or ""),
                str(details.get("source_snapshot_id") or ""),
            )
            if not key[0] or key in existing_keys:
                continue
            details["candidate_scope"] = deepcopy(scope)
            details["seller_account_alias"] = alias
            _merge_task_evidence_references(details, details)
            task = {
                "task_id": str(uuid.uuid4()),
                "type": str(payload.get("type") or "DATA").upper(),
                "title": key[0],
                "status": "PENDING",
                "due_at": payload.get("due_at"),
                "details": details,
                "attempts": 0,
                "last_error": None,
                "created_at": _now_iso(),
                "updated_at": _now_iso(),
                "generated": True,
            }
            if identity:
                task["generated_identity"] = identity
                identities[identity] = task
            project["tasks"].append(task)
            existing_keys.add(key)

    def _mutate(
        self, project_id: str, expected_revision: Optional[int], change: Callable[[dict], object],
        *, after_assessment: Optional[Callable[[dict], None]] = None, with_transaction: bool = False,
    ) -> Optional[dict]:
        with self.db.write() as tx:
            document = tx.get(CANDIDATE_NAMESPACE, project_id)
            if not document:
                return None
            if expected_revision is not None and expected_revision != document.revision:
                raise RevisionConflict(expected_revision, document.revision)
            project = _project_from_document(document)
            previous_assessment_id = project["system_assessment"]["assessment_id"]
            previous_source_key = _source_index_key(project)
            result = change(project, tx) if with_transaction else change(project)
            if result is False:
                return None
            if result is _NO_CHANGE:
                return project
            project["updated_at"] = _now_iso()
            research_identity = project.get("research_identity")
            if research_identity and not _research_matches_project(research_identity, project):
                _set_candidate_index_owner(
                    tx, CANDIDATE_RESEARCH_INDEX, _canonical_hash(research_identity), None,
                    previous_owner=project_id, now=project["updated_at"],
                )
                project.pop("research_identity")
            source_key = _source_index_key(project)
            if source_key != previous_source_key:
                if source_key is not None:
                    _set_candidate_index_owner(
                        tx, CANDIDATE_SOURCE_INDEX, source_key, project_id, previous_owner=None, now=project["updated_at"],
                    )
                if previous_source_key is not None:
                    _set_candidate_index_owner(
                        tx, CANDIDATE_SOURCE_INDEX, previous_source_key, None, previous_owner=project_id, now=project["updated_at"],
                    )
            _refresh_assessment(project)
            if after_assessment is not None:
                after_assessment(project)
            if project["system_assessment"]["assessment_id"] != previous_assessment_id:
                _ensure_assessment_snapshot(project, kind="assessment_change")
            saved = tx.replace(
                CANDIDATE_NAMESPACE, project_id, _storage_payload(project),
                expected_revision=document.revision, updated_at=project["updated_at"],
            )
            project["revision"] = saved.revision
            return project


def _already_attached_api_snapshot(project: dict, snapshot: dict) -> bool:
    snapshot_id = snapshot.get("snapshot_id")
    if not isinstance(snapshot_id, str) or not snapshot_id.strip():
        raise ValueError("官方证据必须有稳定的 snapshot_id")
    existing = next((item for item in (project.get("amazon_official") or {}).get("api_snapshots") or []
                     if item.get("snapshot_id") == snapshot_id), None)
    if existing is None:
        return False
    original = {key: value for key, value in existing.items() if key != "candidate_scope"}
    incoming = {key: value for key, value in snapshot.items() if key != "candidate_scope"}
    if _canonical_hash(original) != _canonical_hash(incoming):
        raise ValueError("相同官方快照 ID 不能绑定不同内容")
    return True


def _generated_evidence_task_identity(scope: dict, payload: dict) -> Optional[str]:
    details = payload.get("details") or {}
    subject = details.get("topic_id")
    if details.get("kind") == "listing" and details.get("deliverable") == "listing_requirements":
        subject = "listing_requirements"
    if not (details.get("evidence_version") and subject and details.get("deliverable")):
        return None
    return "official_task_" + _canonical_hash({
        "scope": scope, "evidence_version": details["evidence_version"],
        "subject": subject, "deliverable": details["deliverable"],
        "type": str(payload.get("type") or "DATA").upper(),
    })


def _merge_task_evidence_references(target: dict, incoming: dict) -> None:
    snapshot_ids = set(target.get("source_snapshot_ids") or [])
    snapshot_ids.update(incoming.get("source_snapshot_ids") or [])
    for value in (target.get("source_snapshot_id"), incoming.get("source_snapshot_id")):
        if value:
            snapshot_ids.add(str(value))
    target["source_snapshot_ids"] = sorted(snapshot_ids)
    references = list(target.get("evidence_references") or [])
    if incoming.get("source_snapshot_id"):
        reference = {key: incoming.get(key) for key in (
            "source_snapshot_id", "source_evidence_id", "evidence_version", "topic_id",
        )}
        if reference not in references:
            references.append(reference)
    target["evidence_references"] = references


def current_amazon_api_snapshots(project: dict) -> list[dict]:
    """Only current candidate/account scope is eligible; historical facts stay archived."""
    scope = project_evidence_scope(project)
    alias = project.get("seller_account_alias") or "default"
    return [item for item in (project.get("amazon_official") or {}).get("api_snapshots") or []
            if item.get("candidate_scope") == scope
            and str(item.get("marketplace") or "").upper() == scope["marketplace"]
            and (item.get("seller_account_alias") or "default") == alias]


def _known_return_review(project: dict, snapshots: list[dict]) -> dict:
    """A missing/failed/empty refresh cannot erase an already observed obligation."""
    scope = project_evidence_scope(project)
    obligations: dict[str, dict] = {}
    for snapshot in snapshots:
        snapshot_id = str(snapshot.get("snapshot_id") or "")
        for topic in snapshot.get("return_topics") or []:
            if isinstance(topic, dict) and topic.get("topic_id") and topic.get("evidence_version"):
                key = _canonical_hash({"topic_id": topic["topic_id"], "evidence_version": topic["evidence_version"]})
                obligation = obligations.setdefault(key, {
                    "topic_id": topic["topic_id"], "evidence_version": topic["evidence_version"],
                    "topic": topic.get("topic"), "source_snapshot_ids": [], "legacy": False,
                })
            else:
                key = "legacy:" + snapshot_id
                obligation = obligations.setdefault(key, {
                    "topic_id": None, "evidence_version": None, "source_snapshot_ids": [], "legacy": True,
                })
            if snapshot_id and snapshot_id not in obligation["source_snapshot_ids"]:
                obligation["source_snapshot_ids"].append(snapshot_id)
    relevant_tasks: dict[str, dict] = {}
    for obligation in obligations.values():
        matches = []
        for task in project.get("tasks") or []:
            if task.get("type") != "QC" or not task.get("generated"):
                continue
            details = task.get("details") or {}
            if details.get("candidate_scope") is not None and details["candidate_scope"] != scope:
                continue
            if details.get("seller_account_alias") is not None and details["seller_account_alias"] != (project.get("seller_account_alias") or "default"):
                continue
            source_ids = set(details.get("source_snapshot_ids") or [])
            if details.get("source_snapshot_id"):
                source_ids.add(str(details["source_snapshot_id"]))
            source_matches = bool(source_ids.intersection(obligation["source_snapshot_ids"]))
            if obligation["legacy"]:
                matches_obligation = source_matches
            else:
                matches_obligation = (
                    source_matches and details.get("kind") == "return"
                    and details.get("topic_id") == obligation["topic_id"]
                    and details.get("evidence_version") == obligation["evidence_version"]
                )
            if matches_obligation:
                matches.append(task)
                relevant_tasks[str(task.get("task_id"))] = task
        obligation["task_ids"] = sorted(str(task.get("task_id")) for task in matches)
        obligation["status"] = "passed" if matches and all(task.get("status") == "DONE" for task in matches) else "failed"
    return {
        "obligations": list(obligations.values()),
        "source_snapshot_ids": sorted({sid for item in obligations.values() for sid in item["source_snapshot_ids"]}),
        "tasks": sorted(relevant_tasks.values(), key=lambda task: str(task.get("task_id"))),
        "status": "failed" if any(item["status"] != "passed" for item in obligations.values()) else "passed",
    }


def _feedback_coverage_check(snapshot: Optional[dict]) -> dict:
    if not snapshot:
        return {"status": "missing", "coverage": "not_requested", "components": {}}
    components = snapshot.get("components") or {}
    feedback = {name: item.get("status", "not_requested") for name, item in components.items()
                if "review" in name or "return" in name}
    requested = {name: status for name, status in feedback.items() if status != "not_requested"}
    if requested:
        complete = all(status in {"available", "empty"} for status in requested.values())
        return {"status": "passed" if complete else "failed",
                "coverage": ("empty" if all(status == "empty" for status in requested.values()) else "available") if complete else "partial",
                "components": feedback}
    # Legacy wrappers have no endpoint-level proof of complete coverage.
    legacy = snapshot.get("customer_feedback") or {}
    if legacy:
        return {"status": "passed" if legacy.get("complete") is True else "missing",
                "coverage": "legacy_unverified" if legacy.get("complete") is not True else "legacy_reported_complete",
                "components": {}}
    return {"status": "missing", "coverage": "not_requested", "components": feedback}


def _storage_payload(project: dict) -> dict:
    storage = deepcopy(project)
    for alias in ("project_id", "revision", "created_at", "updated_at", "assessment", "status",
                  "manual_decision", "manual_decision_reason", "reference_options", "concept_economics",
                  "origin_available", "presentation_image", "opportunity_cost_threshold"):
        storage.pop(alias, None)
    for snapshot in storage.get("decision_snapshots") or []:
        if "system_assessment" in snapshot:
            snapshot.pop("assessment", None)
    return storage


def _project_from_document(document: Document) -> dict:
    payload = document.payload
    sections = payload.get("sections")
    invalid_collections = any(
        field in payload and (
            not isinstance(payload[field], list) or any(not isinstance(item, dict) for item in payload[field])
        )
        for field in ("tasks", "execution_records", "reviews", "overrides", "decision_snapshots", "evidence_summaries")
    )
    if (
        not isinstance(payload.get("name"), str)
        or not isinstance(sections, dict)
        or any(key in sections and not isinstance(sections[key], dict) for key in SECTION_NAMES)
        or invalid_collections
    ):
        raise SelectionDatabaseError(f"Invalid candidate document: {document.id}")
    try:
        return _ensure_project_shape({
            **payload, "project_id": document.id, "revision": document.revision,
            "created_at": document.created_at, "updated_at": document.updated_at,
        })
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise SelectionDatabaseError(f"Invalid candidate document: {document.id}") from exc


def _append_assessment_snapshot(project: dict, *, kind: str = "evaluation", created_at: Optional[str] = None) -> dict:
    assessment = project["system_assessment"]
    snapshot = {
        "snapshot_id": str(uuid.uuid4()),
        "created_at": created_at or _now_iso(),
        "snapshot_kind": kind,
        "scoring_version": SCORING_VERSION,
        "system_assessment": deepcopy(assessment),
        "assessment": deepcopy(project["assessment"]),
        "sections": deepcopy(project["sections"]),
        "versions": _snapshot_versions(project),
        "workflow_stage": project["workflow_stage"],
        "user_decision": deepcopy(project["user_decision"]),
    }
    project["decision_snapshots"].append(snapshot)
    return snapshot


def _ensure_assessment_snapshot(project: dict, *, kind: str) -> dict:
    assessment_id = project["system_assessment"]["assessment_id"]
    snapshot = next((
        item for item in reversed(project["decision_snapshots"])
        if (item.get("system_assessment") or {}).get("assessment_id") == assessment_id
    ), None)
    return snapshot if snapshot is not None else _append_assessment_snapshot(project, kind=kind)


def assess_candidate(project: dict) -> dict:
    sections = dict(project.get("sections") or {})
    cost = sections.get("cost") or {}
    purchase = cost.get("purchase_cost") or {}
    if (
        (cost.get("scope") and cost["scope"] != project_evidence_scope(project))
        or (not cost.get("scenarios") and isinstance(purchase, dict) and purchase.get("source_name") == "supply_chain_cost")
    ):
        sections["cost"] = {}
    market = dict(sections.get("market") or {})
    scope = project_evidence_scope(project)
    target_market = scope["marketplace"]
    for key, point in tuple(market.items()):
        if not isinstance(point, dict):
            continue
        marketplace = str(point.get("marketplace") or "").strip().upper()
        if (marketplace and marketplace != target_market) or (point.get("scope") and point["scope"] != scope):
            market.pop(key)
            if key == "demand_evidence":
                market.pop("demand_score", None)
            if key in {"competitor_count", "competitor_price", "competitor_rating", "competitor_review_count"}:
                market.pop("competition_intensity", None)
    sections["market"] = market
    dimensions: dict[str, dict] = {}
    all_missing: list[str] = []
    eligible_present = 0
    eligible_total = 0
    simulated_fields: list[str] = []

    for dimension, fields in CORE_FIELDS.items():
        section = sections.get(dimension) or {}
        present = []
        missing = []
        for field, label in fields:
            eligible_total += 1
            raw = section.get(field)
            value, source_type, eligible = _field_value(raw)
            if value is None or value == "":
                missing.append(label)
                all_missing.append(f"{dimension}.{label}")
            elif source_type == SourceType.SIMULATED:
                simulated_fields.append(f"{dimension}.{label}")
                missing.append(label)
                all_missing.append(f"{dimension}.{label}")
            elif eligible:
                present.append(label)
                eligible_present += 1
            else:
                missing.append(label)
                all_missing.append(f"{dimension}.{label}")
        dimensions[dimension] = {
            "score": round(len(present) / len(fields), 2),
            "present": present,
            "missing": missing,
            "total": len(fields),
        }

    completeness = round(eligible_present / eligible_total, 2) if eligible_total else 0
    risk = sections.get("risk") or {}
    risk_review = _active_risk_review(project)
    cost = sections.get("cost") or {}
    linked_quote = find_project_quote(project, cost["quote_id"]) if cost.get("quote_id") else None
    formal_cost, quote_issues = _candidate_cost_eligibility(project, cost, linked_quote)
    hard_blockers = _hard_blockers(risk, cost, risk_review, formal_cost=formal_cost)
    evidence_gate, evaluation_context = _evidence_gate(
        project, sections, hard_blockers, risk_review, linked_quote, formal_cost, quote_issues,
    )

    if hard_blockers:
        decision = "BLOCKED"
    elif evidence_gate["passed"]:
        decision = "SAMPLE"
    elif evidence_gate["checks"]["pessimistic_profit"]["status"] == "failed":
        decision = "WATCH"
    elif all(evidence_gate["checks"][key]["status"] == "passed" for key in ("amazon_demand", "amazon_gap_or_competition")):
        decision = "VALIDATE"
    else:
        decision = "INSUFFICIENT_DATA"

    confidence = _assessment_confidence(sections, completeness)
    opportunity_index = _opportunity_index(sections, dimensions)
    execution_feasibility = _execution_feasibility(sections, dimensions)
    profit_range = _profit_range(sections.get("cost") or {})
    next_actions = (
        [_next_execution_action(_workflow_stage(project))] if evidence_gate["passed"] else evidence_gate["next_actions"]
    )
    return {
        "scoring_version": SCORING_VERSION,
        "decision": decision,
        "evidence_completeness": completeness,
        "confidence": confidence,
        "opportunity_index": opportunity_index,
        "execution_feasibility": execution_feasibility,
        "profit_margin_range": profit_range,
        "max_risk": hard_blockers[0] if hard_blockers else _max_risk(sections.get("risk") or {}),
        "dimensions": dimensions,
        "missing_fields": all_missing,
        "readiness_gaps": evidence_gate["readiness_gaps"],
        "simulated_fields_excluded": simulated_fields,
        "hard_blockers": hard_blockers,
        "next_actions": next_actions,
        "evaluated_at": _now_iso(),
        "evidence_gate": evidence_gate,
        "evaluation_context": evaluation_context,
        "workflow": _workflow_summary(project),
    }


def _evidence_gate(
    project: dict, sections: dict, hard_blockers: list[str], risk_review: Optional[dict],
    linked_quote: Optional[dict], formal_cost: bool, quote_issues: list[str],
) -> tuple[dict, dict]:
    scope = project_evidence_scope(project)
    official = project.get("amazon_official") or {}
    opportunity_snapshots = [
        item for item in (official.get("opportunity_explorer_snapshots") or [])
        if item.get("candidate_scope") == scope
        and (item.get("seller_account_alias") or "default") == (project.get("seller_account_alias") or "default")
    ]
    active_id = official.get("active_opportunity_snapshot_id")
    active = next(
        (item for item in reversed(opportunity_snapshots) if item.get("snapshot_id") == active_id),
        opportunity_snapshots[-1] if opportunity_snapshots else None,
    )
    metrics = (active or {}).get("metrics") or {}
    target_market = scope["marketplace"]
    active_marketplace = str((active or {}).get("marketplace") or "").strip().upper()
    same_marketplace = bool(active_marketplace and active_marketplace == target_market)
    amazon_demand = bool(
        active
        and same_marketplace
        and _timestamp_is_fresh(active.get("report_date") or active.get("captured_at") or active.get("imported_at"), max_age_days=180)
        and any((_number_or_none(metrics.get(key)) or 0) > 0 for key in ("search_volume", "units_sold", "conversion_rate"))
    )
    # An exploratory score exists as soon as the source field exists, even at zero.
    amazon_gap = bool(amazon_demand and active.get("unmet_demand"))
    active_demand = _active_demand_bundle(project)
    demand_observations = (active_demand or {}).get("observations") or {}
    traffic_binding, competition_binding = _active_market_bindings(project, scope)
    from app.services.evidence_quality import demand_problem
    reviewed_demand = bool(
        not demand_problem(active_demand or {}) and
        active_demand and active_demand.get("source") == "MANUAL"
        and active_demand.get("data_mode") == "observed"
        and active_demand.get("source_type") == SourceType.OBSERVED.value
        and active_demand.get("is_scoring_eligible") is True
        and str(active_demand.get("reference") or "").strip()
        and _timestamp_is_fresh(active_demand.get("captured_at"), max_age_days=30)
        and demand_observations.get("metric") in {"SEARCH_VOLUME", "UNITS_SOLD", "CONVERSION_RATE"}
        and (_number_or_none(demand_observations.get("value")) or 0) > 0
        and demand_observations.get("period")
    )
    reviewed_competition = bool(
        reviewed_demand and demand_observations.get("competition_sample_size")
        and len(demand_observations.get("competition_observation") or "") >= 4
    )
    imported_demand = bool(traffic_binding and _qualifying_imported_traffic(traffic_binding))
    manual_revision = (active_demand or {}).get("recorded_revision") or 0
    traffic_revision = (traffic_binding or {}).get("recorded_revision") or 0
    # Legacy evidence without a revision has no reliable cross-route order.
    # When those records disagree, a positive result cannot override the gap.
    use_traffic_binding = bool(traffic_binding and (
        not active_demand or traffic_revision > manual_revision
        or (traffic_revision == manual_revision and not imported_demand)
    ))
    if use_traffic_binding:
        demand_passed = imported_demand
    else:
        demand_passed = reviewed_demand if active_demand else amazon_demand
    if competition_binding:
        competition_passed = _qualifying_imported_competition(competition_binding)
    else:
        competition_passed = not use_traffic_binding and (reviewed_competition if active_demand else amazon_gap)
    uses_official_demand = not use_traffic_binding and active_demand is None
    cost = sections.get("cost") or {}
    supplier_match_record = linked_quote or find_project_quote(project)
    supplier_match = bool(supplier_match_record)
    supplier_fresh = bool(
        supplier_match_record
        and _timestamp_is_fresh(supplier_match_record.get("quoted_at"), max_age_days=30)
    )
    risk_review_passed = bool(
        risk_review and _timestamp_is_fresh(risk_review.get("reviewed_at"), max_age_days=30)
        and all((risk_review["checks"].get(check) or {}).get("result") == "CLEARED"
                for check in ("patent", "trademark", "compliance", "platform"))
    )
    policy = cost.get("data_policy") or {}
    pessimistic_raw = _number_or_none(((cost.get("scenarios") or {}).get("pessimistic") or {}).get("profit_margin_pct"))
    pessimistic_status = "missing" if pessimistic_raw is None or not formal_cost else "passed" if pessimistic_raw > 0 else "failed"
    cost_fresh = bool(pessimistic_raw is not None and _timestamp_is_fresh(cost.get("calculated_at"), max_age_days=30))
    first_order = cost.get("first_order") or {}
    budget_shortfall = _number_or_none(first_order.get("budget_shortfall"))
    cash_result = first_order.get("budget_status")
    budget = _number_or_none(first_order.get("budget"))
    capital = _number_or_none(first_order.get("capital_required"))
    minimum = _number_or_none(first_order.get("minimum_capital_required"))
    ordered = _number_or_none(first_order.get("requested_order_units"))
    moq = _number_or_none(first_order.get("moq"))
    cash_passed = bool(
        cash_result == "within_budget" and first_order.get("order_quantity_confirmed") is True
        and budget is not None and budget > 0 and capital is not None and minimum is not None
        and 0 <= minimum <= capital <= budget and budget_shortfall == 0
        and ordered is not None and moq is not None and ordered >= moq
    )
    if cash_passed:
        cash_status = "passed"
    elif cash_result in {"below_moq", "insufficient"} or (
        cash_result == "within_budget" and first_order.get("order_quantity_confirmed") is True
    ):
        cash_status = "failed"
    else:
        cash_status = "missing"

    api_snapshots = current_amazon_api_snapshots(project)
    latest_api = api_snapshots[-1] if api_snapshots else None
    # Known return observations do not expire merely because a newer attempt
    # fails or contains only catalog/review data. Source changes isolate scope.
    return_history = [
        item for item in opportunity_snapshots
        if str(item.get("marketplace") or "").upper() == target_market
    ] + api_snapshots
    return_review = _known_return_review(project, return_history)
    return_source_ids = set(return_review["source_snapshot_ids"])
    return_risk_tasks = return_review["tasks"]
    return_risk_status = return_review["status"]
    conflicts = _official_gate_conflicts(
        project=project,
        active_opportunity=active if uses_official_demand else None,
        latest_api=latest_api,
        quote_issues=quote_issues if cost.get("quote_id") else [],
    )
    checks = {
        "amazon_demand": {
            "status": "passed" if demand_passed else ("failed" if uses_official_demand and active and not same_marketplace else "missing"),
            "label": "当前站点的可核验需求证据",
            "snapshot_id": (active or {}).get("snapshot_id") if uses_official_demand and amazon_demand else None,
            "bundle_id": (active_demand or {}).get("bundle_id") if not use_traffic_binding else None,
            "binding_id": traffic_binding["binding_id"] if use_traffic_binding else None,
        },
        "amazon_gap_or_competition": {
            "status": "passed" if competition_passed else "missing",
            "label": "需求缺口或可进入竞争结构",
            "snapshot_id": active.get("snapshot_id") if competition_passed and amazon_gap and uses_official_demand and not competition_binding else None,
            "bundle_id": (active_demand or {}).get("bundle_id") if not competition_binding and not use_traffic_binding else None,
            "binding_id": (competition_binding or {}).get("binding_id"),
        },
        "supplier_match": {
            "status": "passed" if supplier_match else "missing",
            "label": "已确认规格匹配的 1688 供应商",
        },
        "supplier_freshness": {
            "status": "passed" if supplier_fresh else ("failed" if supplier_match else "missing"),
            "label": "供应商规格与报价在 30 天有效期内",
            "captured_at": (supplier_match_record or {}).get("quoted_at"),
        },
        "formal_cost": {
            "status": "passed" if formal_cost else "failed" if policy else "missing",
            "label": "费用与采购报价已核验的 US/USD 利润测算",
            "quote_id": cost.get("quote_id"),
        },
        "pessimistic_profit": {
            "status": pessimistic_status,
            "label": "悲观情景利润为正",
            "value": pessimistic_raw,
        },
        "cost_freshness": {
            "status": "passed" if cost_fresh else ("failed" if pessimistic_raw is not None else "missing"),
            "label": "利润与费用测算在 30 天有效期内",
            "captured_at": cost.get("calculated_at"),
        },
        "cash_pressure": {
            "status": cash_status,
            "label": "首单预算可覆盖 MOQ 与样品现金需求",
            "value": budget_shortfall,
        },
        "return_risk_review": {
            "status": return_risk_status,
            "label": "已知退货主题的验货核验" if return_source_ids else "尚无已归档退货核验义务",
            "coverage_note": "没有已知义务不代表没有退货风险；未查询或失败不能解释为无风险。",
            "obligations": return_review["obligations"],
            "value": len(return_review["obligations"]),
            "source_snapshot_ids": sorted(return_source_ids),
            "task_ids": [task.get("task_id") for task in return_risk_tasks],
        },
        "risk_review": {
            "status": "passed" if risk_review_passed else "failed" if risk_review else "missing",
            "label": "已人工复核专利、商标、合规与平台要求",
            "review_id": (risk_review or {}).get("review_id"),
        },
        "evidence_conflicts": {
            "status": "failed" if any(item.get("severity") == "BLOCKING" for item in conflicts) else "passed",
            "label": "当前证据之间无未处理的阻断冲突",
        },
        "hard_blocker": {
            "status": "failed" if hard_blockers else "passed",
            "label": "无专利、合规、平台或负利润硬阻断",
        },
        "customer_feedback": {
            **_feedback_coverage_check(latest_api),
            "label": "Amazon 评价与退货官方证据（增强项）",
            "required": False,
        },
    }
    required_keys = (
        "hard_blocker",
        "amazon_demand",
        "amazon_gap_or_competition",
        "supplier_match",
        "supplier_freshness",
        "formal_cost",
        "pessimistic_profit",
        "cost_freshness",
        "cash_pressure",
        "return_risk_review",
        "risk_review",
        "evidence_conflicts",
    )
    passed = all(checks[key]["status"] == "passed" for key in required_keys)
    actions = {
        "amazon_demand": "归档当前站点已复核的手工/CSV 需求证据，或导入 Opportunity Explorer 报告",
        "amazon_gap_or_competition": "补充已复核的需求缺口与竞品样本观察",
        "supplier_match": "在本项目内搜索 1688 并确认至少一个规格匹配供应商",
        "supplier_freshness": ("重新向供应商确认规格、报价和 MOQ，旧确认超过 30 天"
            if supplier_match_record else "取得带日期、规格、价格和 MOQ 的供应商确认报价"),
        "formal_cost": "绑定当前项目的已确认报价，核验汇率、费用与情景假设后重新测算",
        "pessimistic_profit": (
            "调整售价或供应成本，使悲观情景利润转正"
            if pessimistic_status == "failed"
            else "在本项目内完成三情景利润测算"
        ),
        "cost_freshness": "使用当前费用与成本重新运行三情景利润测算",
        "cash_pressure": (
            "提高首单预算、降低 MOQ 或重新议价，确保预算可覆盖首单"
            if cash_status == "failed"
            else "填写真实首单预算并重新测算现金压力"
        ),
        "return_risk_review": "核对退货主题并完成相关验货任务",
        "risk_review": "逐项记录专利、商标、合规与平台风险的核验来源及理由",
        "evidence_conflicts": "核对当前证据的站点、报价金额、MOQ 与汇率",
        "hard_blocker": "处理阻断：" + "；".join(hard_blockers),
    }
    readiness_gaps = [
        {"key": key, "status": checks[key]["status"], "label": checks[key]["label"], "next_action": actions[key]}
        for key in required_keys if checks[key]["status"] in {"missing", "failed"}
    ]
    gate = {
        "passed": passed,
        "checks": checks,
        "readiness_gaps": readiness_gaps,
        "next_actions": list(dict.fromkeys(gap["next_action"] for gap in readiness_gaps)),
        "active_demand_bundle_id": (active_demand or {}).get("bundle_id") if not use_traffic_binding else None,
        "active_traffic_binding_id": traffic_binding["binding_id"] if use_traffic_binding else None,
        "active_competition_binding_id": (competition_binding or {}).get("binding_id"),
        "active_opportunity_snapshot_id": (active or {}).get("snapshot_id"),
        "active_api_snapshot_id": (latest_api or {}).get("snapshot_id"),
        "conflicts": conflicts,
        "note": "当前站点需求、采购报价、正式利润、首单预算和风险均通过核验时，系统才建议打样。",
    }

    evaluation_context = {
        "candidate_scope": scope,
        "return_risk_tasks": [
            {
                "task_id": task.get("task_id"),
                "type": task.get("type"),
                "title": task.get("title"),
                "status": task.get("status"),
                "generated": task.get("generated"),
                "details": deepcopy(task.get("details") or {}),
            }
            for task in return_risk_tasks
        ],
        "official_snapshots": [
            _official_snapshot_reference(collection, snapshot)
            for collection, snapshot in (
                [("opportunity_explorer_snapshots", item) for item in opportunity_snapshots
                 if item is active or str(item.get("snapshot_id")) in return_source_ids]
                + [("api_snapshots", item) for item in api_snapshots
                   if item is latest_api or str(item.get("snapshot_id")) in return_source_ids]
            )
            if snapshot is not None
        ],
    }
    return gate, evaluation_context


def _official_snapshot_reference(collection: str, snapshot: dict) -> dict:
    # A restore can relocate the raw file without changing the archived evidence.
    content = {key: value for key, value in snapshot.items() if key != "raw_archive_path"}
    encoded = json.dumps(content, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return {
        "collection": collection,
        "snapshot_id": snapshot.get("snapshot_id"),
        "content_hash": f"sha256:{hashlib.sha256(encoded).hexdigest()}",
    }


def _candidate_cost_eligibility(project: dict, cost: dict, quote: Optional[dict]) -> tuple[bool, list[str]]:
    policy = cost.get("data_policy") or {}
    inputs = cost.get("inputs_snapshot") or {}
    issues = quote_qualification_issues(quote, inputs.get("product_cost"), inputs.get("moq"), inputs.get("fx_context"), order_units=inputs.get("order_units"))
    scope = project_evidence_scope(project)
    if cost.get("scope") != scope or scope["marketplace"] != "US":
        return False, issues
    fees = cost.get("fee_version_meta") or {}
    return (
        policy.get("mode") == "confirmed_inputs" and policy.get("is_scoring_eligible") is True and not issues
        and fees.get("marketplace") == scope["marketplace"] and fees.get("currency") == "USD"
        and _timestamp_is_fresh(fees.get("last_verified_at"), max_age_days=30),
        issues,
    )


def _official_gate_conflicts(
    *,
    project: dict,
    active_opportunity: Optional[dict],
    latest_api: Optional[dict],
    quote_issues: list[str],
) -> list[dict]:
    """提示跨证据冲突，不把不同口径静默合并。"""
    conflicts = []
    target_market = str(project.get("target_market") or "").upper()
    for source, payload in (
        ("Opportunity Explorer", active_opportunity),
        ("SP-API", latest_api),
    ):
        marketplace = str((payload or {}).get("marketplace") or "").upper()
        if marketplace and target_market and marketplace != target_market:
            conflicts.append({
                "type": "MARKETPLACE_MISMATCH",
                "severity": "BLOCKING",
                "message": f"{source} 站点 {marketplace} 与项目站点 {target_market} 不一致",
            })

    if quote_issues:
        conflicts.append({
            "type": "SUPPLIER_QUOTE_MISMATCH", "severity": "BLOCKING",
            "message": "利润输入与当前项目报价或有效汇率不一致",
            "reason_codes": quote_issues,
        })
    return conflicts


def _timestamp_is_fresh(value: Any, *, max_age_days: int) -> bool:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return False
    age = datetime.now(timezone.utc) - parsed
    return timedelta(0) <= age <= timedelta(days=max_age_days)


def _field_value(raw: Any) -> tuple[Any, SourceType, bool]:
    if isinstance(raw, dict) and "value" in raw:
        source_type = normalize_source_type(raw.get("source_type"))
        if raw.get("source_name") == "candidate_profit_input" and not raw.get("fact_kind"):
            return raw.get("value"), SourceType.INFERRED, False
        eligible, _ = scoring_eligibility(source_type, raw.get("confidence", 1.0))
        return raw.get("value"), source_type, eligible and bool(raw.get("is_scoring_eligible", True))
    if raw is None or raw == "":
        return raw, SourceType.UNKNOWN, False
    # 候选项目表单属于用户人工录入，默认是观测数据。
    return raw, SourceType.OBSERVED, True


def project_evidence_scope(project: dict) -> dict:
    scope = {
        "marketplace": str(project.get("target_market") or "").strip().upper(),
        "keyword": normalize_keyword(project.get("keyword")),
        "asin": str(project.get("asin") or "").strip().upper(),
        "source_1688_url": str(project.get("source_1688_url") or "").strip(),
        "category": str(project.get("category") or "").strip(),
    }
    source_identity = _source_identity(project)
    if source_identity is not None:
        scope["source_identity"] = source_identity
        scope["source_generation"] = project.get("source_generation")
    return scope


def _is_identified_quote(quote: dict) -> bool:
    from app.services.supplier_quote import quote_admission_issues
    if quote_admission_issues(quote):
        return False
    price = _number_or_none(quote.get("quoted_price"))
    moq = _number_or_none(quote.get("moq"))
    identity = (quote.get("scope") or {}).get("source_identity")
    if not identity or (
        quote.get("offer_id") != identity["offer_id"]
        or normalize_source_label(quote.get("variant")) != identity["variant"]["name"]
        or _sales_unit_identity(quote.get("quote_sales_unit") or {}) != identity["sales_unit"]
    ):
        return False
    return bool(
        quote.get("match_confirmed") and quote.get("quote_currency") in {"CNY", "USD"}
        and len(str(quote.get("quote_reference") or "").strip()) >= 4
        and (quote.get("offer_id") or quote.get("variant"))
        and price is not None and price > 0 and moq is not None and moq > 0 and moq.is_integer()
        and quote.get("quoted_at")
    )


def _project_quotes(project: dict):
    scope = project_evidence_scope(project)
    supply = (project.get("sections") or {}).get("supply_chain") or {}
    return (
        item for item in reversed(supply.get("supplier_confirmations") or [])
        if item.get("quote_id") and item.get("scope") == scope
        and int(item.get("quote_selection_generation") or 0) == int(project.get("quote_selection_generation") or 0)
        and _is_identified_quote(item)
    )


def find_project_quote(project: dict, quote_id: Optional[str] = None) -> Optional[dict]:
    return next((item for item in _project_quotes(project) if quote_id is None or item["quote_id"] == quote_id), None)


def quote_qualification_issues(
    quote: Optional[dict], purchase_cost: Any, moq: Any, fx_context: Optional[dict], *, order_units: Any = None,
) -> list[str]:
    if not quote:
        return ["CANDIDATE_QUOTE_REQUIRED"]
    issues = []
    if not _timestamp_is_fresh(quote.get("quoted_at"), max_age_days=30):
        issues.append("CANDIDATE_QUOTE_STALE")
    if _number_or_none(moq) != _number_or_none(quote.get("moq")):
        issues.append("CANDIDATE_QUOTE_MOQ_MISMATCH")
    quantity = _number_or_none(order_units if order_units is not None else moq)
    lower = _number_or_none(quote.get("quantity_min"))
    upper = _number_or_none(quote.get("quantity_max"))
    if (lower is not None and (quantity is None or quantity < lower)) or (upper is not None and (quantity is None or quantity > upper)):
        issues.append("CANDIDATE_QUOTE_QUANTITY_OUTSIDE_TIER")
    from_currency = quote.get("quote_currency")
    rate = Decimal(1)
    if from_currency != "USD" or fx_context is not None:
        fx = fx_context or {}
        try:
            rate = Decimal(str(fx.get("rate")))
            if (
                fx.get("from_currency") != from_currency or fx.get("to_currency") != "USD"
                or not rate.is_finite() or rate <= 0 or (from_currency == "USD" and rate != 1)
                or not str(fx.get("source_reference") or "").strip()
                or not _timestamp_is_fresh(fx.get("captured_at"), max_age_days=30)
            ):
                raise ValueError("invalid fx")
        except (ValueError, DecimalException):
            return issues + ["CANDIDATE_QUOTE_FX_REQUIRED_OR_INVALID"]
    try:
        converted = money(Decimal(str(quote.get("quoted_price"))) * rate, "converted_quote_price")
        if converted != money(purchase_cost, "product_cost"):
            issues.append("CANDIDATE_QUOTE_COST_MISMATCH")
    except (ValueError, DecimalException):
        issues.append("CANDIDATE_QUOTE_COST_MISMATCH")
    return issues


def project_evidence_ids(project: dict) -> set[str]:
    scope = project_evidence_scope(project)
    sections = project.get("sections") or {}
    references = set()
    for item in (sections.get("market") or {}).get("demand_bundles") or []:
        if item.get("scope") == scope:
            references.update(value for value in (item.get("bundle_id"), item.get("evidence_id")) if value)
    for item in (sections.get("market") or {}).get("market_import_bindings") or []:
        if item.get("scope") == scope and item.get("binding_id"):
            references.add(item["binding_id"])
    for item in (sections.get("risk") or {}).get("manual_reviews") or []:
        if item.get("scope") == scope and item.get("review_id"):
            references.add(item["review_id"])
    official = project.get("amazon_official") or {}
    for collection in ("opportunity_explorer_snapshots", "api_snapshots"):
        for item in official.get(collection) or []:
            if (
                item.get("snapshot_id") and item.get("candidate_scope") == scope
                and str(item.get("marketplace") or "").upper() == scope["marketplace"]
            ):
                references.add(item["snapshot_id"])
    return references


def _active_demand_bundle(project: dict) -> Optional[dict]:
    scope = project_evidence_scope(project)
    if scope["marketplace"] != "US":
        return None
    market = (project.get("sections") or {}).get("market") or {}
    return next((
        item for item in reversed(market.get("demand_bundles") or [])
        if item.get("scope") == scope
        and (item.get("source") == "MANUAL" or (item.get("source") == "CSV" and item.get("evidence_id")))
    ), None)


def _active_market_bindings(project: dict, scope: dict) -> tuple[Optional[dict], Optional[dict]]:
    market = (project.get("sections") or {}).get("market") or {}
    active = {}
    for item in reversed(market.get("market_import_bindings") or []):
        if item.get("scope") == scope:
            active.setdefault(item["import_type"], item)
    return active.get("traffic_keywords"), active.get("competition")


def _reviewed_market_point(
    value: Any, evidence: dict, record: dict, *, confidence: float, source: str = "market_import",
) -> dict:
    source_type = normalize_source_type(evidence.get("source_type"))
    eligible = (
        value is not None and source_type in {SourceType.OBSERVED, SourceType.DERIVED}
        and evidence.get("is_scoring_eligible") is True
    )
    return {
        "value": value,
        "source": source,
        "source_type": source_type.value,
        "confidence": confidence if eligible else 0,
        "is_scoring_eligible": eligible,
        "captured_at": record["captured_at"],
        "marketplace": record["marketplace"],
        "evidence_id": record.get("binding_id") or record["bundle_id"],
        "scope": record["scope"],
        **{key: evidence[key] for key in ("input_source_type", "input_source_types") if key in evidence},
    }


def _qualifying_imported_traffic(binding: dict) -> bool:
    metric = binding.get("metric") or {}
    value = _number_or_none(metric.get("value"))
    unit = DEMAND_METRIC_UNITS.get(metric.get("metric"))
    return bool(
        _timestamp_is_fresh(binding.get("captured_at"), max_age_days=30)
        and binding.get("period") and metric.get("metric") in {"SEARCH_VOLUME", "UNITS_SOLD", "CONVERSION_RATE"}
        and unit and metric.get("unit") == unit
        and metric.get("source_type") == SourceType.OBSERVED.value
        and metric.get("is_scoring_eligible") is True
        and value is not None and value > 0
    )


def _qualifying_imported_competition(binding: dict) -> bool:
    summary = binding.get("competition_summary") or {}
    size = _number_or_none(summary.get("sample_size"))
    price = _number_or_none(summary.get("avg_price"))
    rating = _number_or_none(summary.get("avg_rating"))
    reviews = _number_or_none(summary.get("avg_review_count"))
    return bool(
        _timestamp_is_fresh(binding.get("captured_at"), max_age_days=30)
        and str(binding.get("competition_observation") or "").strip()
        and summary.get("source_type") == SourceType.DERIVED.value and summary.get("price_currency") == "USD"
        and summary.get("is_scoring_eligible") is True
        and size is not None and size > 0 and price is not None and price > 0
        and rating is not None and 1 <= rating <= 5 and reviews is not None and reviews >= 0
    )


def build_candidate_decision_sheet(project: dict) -> dict:
    scope = project_evidence_scope(project)
    assessment = project["system_assessment"]
    gate = assessment["evidence_gate"]
    snapshot = next((
        item for item in reversed(project.get("decision_snapshots") or [])
        if (item.get("system_assessment") or {}).get("assessment_id") == assessment["assessment_id"]
    ), None)
    sections = project["sections"]
    market = sections["market"]
    bindings = [item for item in market.get("market_import_bindings") or [] if item.get("scope") == scope]
    active_traffic_id = gate.get("active_traffic_binding_id")
    active_competition_id = gate.get("active_competition_binding_id")
    selected_traffic = next((item for item in bindings if item["binding_id"] == active_traffic_id), None)
    selected_competition = next((item for item in bindings if item["binding_id"] == active_competition_id), None)
    reviewed_demand_id = gate.get("active_demand_bundle_id")
    reviewed_demand = next((
        item for item in market.get("demand_bundles") or []
        if item.get("bundle_id") == reviewed_demand_id and item.get("scope") == scope
    ), None)
    demand_point = market.get("demand_evidence")
    if isinstance(demand_point, dict) and (
        demand_point.get("marketplace") not in (None, scope["marketplace"])
        or demand_point.get("scope") not in (None, scope)
    ):
        demand_point = None
    demand_report = (
        {
            **selected_traffic["metric"], "period": selected_traffic["period"], "period_source": selected_traffic["period_source"],
            "binding_id": selected_traffic["binding_id"], "captured_at": selected_traffic["captured_at"],
        } if selected_traffic else
        {**reviewed_demand["observations"], "bundle_id": reviewed_demand_id,
         "source": reviewed_demand["source"], "reference": reviewed_demand["reference"],
         "unit": DEMAND_METRIC_UNITS.get(reviewed_demand["observations"].get("metric")),
         "data_mode": reviewed_demand.get("data_mode") or "unknown",
         "source_type": reviewed_demand["source_type"],
         "is_scoring_eligible": reviewed_demand.get("is_scoring_eligible") is True,
         "captured_at": reviewed_demand["captured_at"]} if reviewed_demand else demand_point
    )
    competition_report = selected_competition["competition_summary"] if selected_competition else None
    if competition_report is None and reviewed_demand:
        observations = reviewed_demand["observations"]
        if observations.get("competition_observation"):
            competition_report = {
                "sample_size": observations.get("competition_sample_size"),
                "observation": observations["competition_observation"], "bundle_id": reviewed_demand_id,
            }
    cost = sections["cost"]
    if not cost.get("scenarios") or cost.get("scope") not in (None, scope):
        cost = {}
    quote = find_project_quote(project, cost["quote_id"]) if cost.get("quote_id") else find_project_quote(project)
    policy = cost.get("data_policy") or {}
    return {
        "project": {
            **{field: project.get(field) for field in (
                "project_id", "name", "keyword", "revision", "source", "variant", "sales_unit",
                "workflow_stage", "user_decision",
            )},
            "marketplace": scope["marketplace"],
        },
        "assessment": {
            **{field: assessment.get(field) for field in (
                "assessment_id", "decision", "hard_blockers", "evidence_gate", "readiness_gaps", "next_actions",
            )},
            "missing_fields": [gap["label"] for gap in assessment["readiness_gaps"]],
            "snapshot_id": (snapshot or {}).get("snapshot_id"),
        },
        "market": {
            "bindings": bindings,
            "demand_evidence": demand_report,
            "competition": competition_report,
        },
        "quote": quote,
        "profit": {
            "data_policy": policy, "scenarios": cost.get("scenarios"),
            "first_order": cost.get("first_order"), "assumptions": policy.get("assumptions") or [],
            "fee_version": cost.get("fee_version_meta"), "quote_id": cost.get("quote_id"),
        } if cost else None,
        "risk": {"review": _active_risk_review(project), "hard_blockers": assessment["hard_blockers"]},
        "generated_at": _now_iso(),
    }


def _active_risk_review(project: dict) -> Optional[dict]:
    scope = project_evidence_scope(project)
    risk = (project.get("sections") or {}).get("risk") or {}
    return next((
        item for item in reversed(risk.get("manual_reviews") or [])
        if item.get("scope") == scope and not item.get("superseded_at")
    ), None)


def _relevant_risk_findings(risk: dict) -> list[dict]:
    latest_by_subject = {}
    for item in risk.get("relevance_reviews") or []:
        key = (item.get("subject_type"), str(item.get("subject_id") or item.get("title") or "").strip().lower())
        latest_by_subject[key] = item
    return [item for item in latest_by_subject.values() if item.get("relevance") == "RELEVANT"]


def _hard_blockers(
    risk: dict, cost: dict, risk_review: Optional[dict] = None, *, formal_cost: bool = False,
) -> list[str]:
    blockers = []
    if risk.get("is_blocked") or str(risk.get("risk_gate") or "").upper() == "BLOCKED":
        blockers.append(str(risk.get("block_reason") or "风险扫描存在硬阻断"))
    blocked_values = {
        "blocked", "prohibited", "restricted", "relevant", "high_risk",
        "required_missing", "non_compliant", "failed", "hazmat_blocked",
    }
    for field, label in (
        ("patent_status", "专利风险硬阻断"),
        ("trademark_status", "商标风险硬阻断"),
        ("compliance_status", "认证或合规硬阻断"),
        ("certification_status", "认证要求未满足"),
        ("hazmat_status", "危险品硬阻断"),
        ("platform_restriction_status", "平台政策硬阻断"),
    ):
        value = str(_plain_value(risk.get(field)) or "").strip().lower()
        if value in blocked_values and label not in blockers:
            blockers.append(label)
    if _relevant_risk_findings(risk) and not blockers:
        blockers.append("人工复核发现相关专利或商标")
    if risk_review:
        scope = risk_review.get("scope")
        findings = {}
        for review in risk.get("manual_reviews") or []:
            if review.get("scope") != scope:
                continue
            for key, item in (review.get("checks") or {}).items():
                if item.get("result") in {"CLEARED", "BLOCKED"}:
                    findings[key] = item
        for key, item in sorted(findings.items()):
            if item["result"] == "BLOCKED":
                blockers.append(f"人工复核阻断（{key}）：{item.get('reason')}")
    base_margin = _scenario_margin(cost, "base")
    if base_margin < 0 and formal_cost:
        blockers.append("基准场景利润率为负")
    return blockers


def _scenario_margin(cost: dict, scenario: str) -> float:
    scenarios = cost.get("scenarios") or {}
    payload = scenarios.get(scenario) or {}
    value = payload.get("profit_margin_pct", cost.get("profit_margin_pct"))
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _profit_range(cost: dict) -> list[Optional[float]]:
    scenarios = cost.get("scenarios") or {}
    values = []
    for name in ("pessimistic", "base", "optimistic"):
        payload = scenarios.get(name) or {}
        value = payload.get("profit_margin_pct")
        try:
            values.append(float(value))
        except (TypeError, ValueError):
            continue
    if not values:
        try:
            value = float(cost.get("profit_margin_pct"))
            return [value, value]
        except (TypeError, ValueError):
            return [None, None]
    return [round(min(values), 2), round(max(values), 2)]


def _opportunity_index(sections: dict, dimensions: dict) -> int:
    market = sections.get("market") or {}
    score = dimensions["market"]["score"] * 45
    demand = market.get("demand_score") or market.get("trend_score")
    competition = market.get("competition_intensity")
    try:
        score += max(0, min(100, float(demand))) * 0.35
    except (TypeError, ValueError):
        score += dimensions["market"]["score"] * 35
    try:
        score += (100 - max(0, min(100, float(competition)))) * 0.20
    except (TypeError, ValueError):
        score += dimensions["market"]["score"] * 20
    return round(max(0, min(100, score)))


def _execution_feasibility(sections: dict, dimensions: dict) -> int:
    supply = sections.get("supply_chain") or {}
    cost = sections.get("cost") or {}
    score = dimensions["supply_chain"]["score"] * 45 + dimensions["cost"]["score"] * 30
    try:
        score += max(0, min(100, float(supply.get("quality_score")))) * 0.15
    except (TypeError, ValueError):
        score += dimensions["supply_chain"]["score"] * 15
    base_margin = _scenario_margin(cost, "base")
    score += max(0, min(10, base_margin / 3))
    return round(max(0, min(100, score)))


def _max_risk(risk: dict) -> str:
    for key, label in (
        ("patent_status", "专利待核验"),
        ("trademark_status", "商标待核验"),
        ("compliance_status", "合规待核验"),
        ("platform_restriction_status", "平台限制待核验"),
    ):
        if str(risk.get(key) or "").lower() in {"", "unknown", "pending", "needs_review"}:
            return label
    return "暂无硬阻断"


def _workflow_summary(project: dict) -> dict:
    tasks = project.get("tasks") or []
    scope = project_evidence_scope(project)
    schedule = candidate_review_schedule(project, now=datetime.now(timezone.utc))
    due_reviews = [item for item in schedule if item["status"] in {"due", "overdue"}]
    return {
        "task_counts": {
            status: sum(1 for task in tasks if task.get("status") == status)
            for status in ("PENDING", "IN_PROGRESS", "DONE", "FAILED", "CANCELLED")
        },
        "execution_record_count": sum(item.get("scope") == scope for item in project.get("execution_records") or []),
        "review_count": sum(item["current_scope"] and item["status"] == "reviewed" for item in schedule),
        "due_review_horizons": sorted({item["horizon_days"] for item in due_reviews}),
        "due_reviews": due_reviews,
        "review_schedule": schedule,
    }


def _aware_timestamp(value: Any) -> Optional[datetime]:
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return result.astimezone(timezone.utc) if result.utcoffset() is not None else None


def _launch_records(project: dict) -> list[dict]:
    return [
        item for item in project.get("execution_records") or []
        if item.get("type") == "LAUNCH" and item.get("launch_id") and item.get("assessment_snapshot_id")
    ]


def _review_heads(project: dict) -> dict[tuple[str, int], dict]:
    return {
        (item["launch_id"], item["horizon_days"]): item
        for item in project.get("reviews") or []
        if item.get("launch_id") and item.get("horizon_days") in REVIEW_HORIZONS
    }


def _review_deadline(launched_at: datetime, launch_zone: ZoneInfo, horizon: int) -> datetime:
    return (launched_at.astimezone(launch_zone) + timedelta(days=horizon)).astimezone(timezone.utc)


def candidate_review_schedule(project: dict, *, now: datetime, display_zone: Optional[ZoneInfo] = None) -> list[dict]:
    """Project each launch independently using its frozen local calendar."""
    scope = project_evidence_scope(project)
    heads = _review_heads(project)
    now_utc = now.astimezone(timezone.utc)
    schedule = []
    for launch in _launch_records(project):
        launched_at = _aware_timestamp(launch.get("occurred_at"))
        launch_zone = ZoneInfo(launch["timezone"])
        date_zone = display_zone or launch_zone
        for horizon in REVIEW_HORIZONS:
            due_at = _review_deadline(launched_at, launch_zone, horizon)
            review = heads.get((launch["launch_id"], horizon))
            if review and review.get("completed") is True:
                status = "reviewed"
            elif due_at < now_utc:
                status = "overdue"
            elif due_at.astimezone(date_zone).date() == now.astimezone(date_zone).date():
                status = "due"
            else:
                status = "upcoming"
            schedule.append({
                "launch_id": launch["launch_id"], "horizon_days": horizon, "due_at": due_at.isoformat(),
                "timezone": launch["timezone"], "scope": launch["scope"], "current_scope": launch["scope"] == scope,
                "status": status, "review_id": (review or {}).get("review_id"),
            })
    return sorted(schedule, key=lambda item: (item["due_at"], item["launch_id"], item["horizon_days"]))


def _launch_official_signals(project: dict, snapshot: dict) -> dict:
    gate = snapshot["system_assessment"]["evidence_gate"]
    demand = gate["checks"]["amazon_demand"]
    official_id = demand.get("snapshot_id")
    if not official_id:
        return {}
    source = next((
        item for item in (project.get("amazon_official") or {}).get("opportunity_explorer_snapshots") or []
        if item.get("snapshot_id") == official_id
    ), None)
    if source is None:
        return {}
    score = source.get("score") or {}
    components = score.get("components") or {}
    return {
        "amazon_opportunity_score": _number_or_none(score.get("total")),
        **{
            name: _number_or_none((components.get(name) or {}).get("score"))
            for name in ("demand_strength", "competition_accessibility", "trend_stability")
        },
    }


def _snapshot_versions(project: dict) -> dict:
    sections = project.get("sections") or {}
    cost = sections.get("cost") or {}
    risk = sections.get("risk") or {}
    evidence = sections.get("evidence") or {}
    return {
        "scoring_version": SCORING_VERSION,
        "fee_version": cost.get("fee_version") or ((cost.get("fee_version_meta") or {}).get("fee_version")),
        "profit_calculation_version": cost.get("calculation_version"),
        "compliance_knowledge_version": risk.get("knowledge_version") or risk.get("rule_version") or "unversioned",
        "ai_model": evidence.get("ai_model"),
        "prompt_version": evidence.get("prompt_version"),
    }


def _plain_value(value: Any) -> Any:
    return value.get("value") if isinstance(value, dict) and "value" in value else value


def _assessment_confidence(sections: dict, completeness: float) -> float:
    values = []
    for section in sections.values():
        if not isinstance(section, dict):
            continue
        for raw in section.values():
            if isinstance(raw, dict) and "confidence" in raw:
                _, source_type, eligible = _field_value(raw)
                if eligible:
                    _, confidence = scoring_eligibility(source_type, raw["confidence"])
                    values.append(confidence)
    evidence_confidence = sum(values) / len(values) if values else completeness
    return round(max(0.0, min(1.0, min(completeness, evidence_confidence))), 2)


def _workflow_stage(project: dict) -> str:
    scope = project_evidence_scope(project)
    stages = {
        EXECUTION_STAGES.get(item.get("type")) for item in project.get("execution_records") or []
        if item.get("scope") == scope
    }
    current_launch = max(
        (item for item in reversed(_launch_records(project)) if item.get("scope") == scope),
        key=lambda item: _aware_timestamp(item["occurred_at"]), default=None,
    )
    if current_launch and any(
        launch_id == current_launch["launch_id"] and review.get("completed") is True
        for (launch_id, _), review in _review_heads(project).items()
    ):
        stages.add("REVIEWED")
    return next((stage for stage in reversed(WORKFLOW_STAGES) if stage in stages), "COLLECTED")


def _next_execution_action(workflow_stage: str) -> str:
    return {
        "SAMPLE": "记录样品验收结果并核对采购条件",
        "PURCHASE": "记录首单到货和验货结果，核对上架准备",
        "LAUNCHED": "安排上架后 30 / 60 / 90 天复盘",
        "REVIEWED": "归档复盘结论并更新下一轮验证计划",
    }.get(workflow_stage, "安排打样并记录验收清单")


def _number_or_none(value: Any) -> Optional[float]:
    try:
        number = float(value) if value not in (None, "") else None
        return number if number is not None and math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _evidence_point(value: Any, source: str, confidence: float) -> dict:
    return {
        "value": value,
        "source_type": SourceType.OBSERVED.value,
        "source": source,
        "confidence": confidence,
        "is_scoring_eligible": True,
        "captured_at": _now_iso(),
    }


def _refresh_assessment(project: dict) -> None:
    assessment = assess_candidate(project)
    assessment_inputs = {
        "project_id": project.get("project_id"),
        "target_market": project.get("target_market"),
        "keyword": project.get("keyword"),
        "asin": project.get("asin"),
        "category": project.get("category"),
        "target_price": project.get("target_price"),
        "sections": project.get("sections"),
        "official_evidence": {
            key: value for key, value in (project.get("amazon_official") or {}).items()
            if key.startswith("active_")
        },
        "outcome": {
            key: value for key, value in assessment.items()
            if key not in {"evaluated_at", "workflow", "next_actions"}
        },
    }
    encoded = json.dumps(assessment_inputs, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    assessment["assessment_id"] = hashlib.sha256(encoded).hexdigest()
    project["system_assessment"] = assessment
    project["assessment"] = {**assessment, "amazon_official_gate": assessment["evidence_gate"]}
    project["status"] = assessment["decision"]
    project["reference_options"] = {
        "quote_ids": [item["quote_id"] for item in _project_quotes(project)],
        "evidence_ids": sorted(project_evidence_ids(project)),
    }
    project["workflow_stage"] = _workflow_stage(project)
    from app.services.candidate_concept_economics import build_candidate_concept_economics
    project["concept_economics"] = build_candidate_concept_economics(project)


def _record_user_decision(project: dict, payload: Optional[dict], source: str) -> None:
    payload = payload or {}
    decision = str(payload.get("decision") or "").strip().upper()
    reason = str(payload.get("reason") or "").strip()
    if decision not in USER_DECISIONS or len(reason) < 2:
        raise ValueError("请选择有效的人工决定并填写理由")
    assessment = project["system_assessment"]
    snapshot = _ensure_assessment_snapshot(project, kind="decision_context")
    user_decision = {
        "decision": decision, "reason": reason, "decided_at": _now_iso(),
        "assessment_id": assessment["assessment_id"],
        "assessment_snapshot_id": snapshot["snapshot_id"],
    }
    project["user_decision"] = user_decision
    project.setdefault("overrides", []).append({
        **user_decision,
        "override_id": str(uuid.uuid4()),
        "scope": "decision",
        "source": source,
        "system_decision": assessment["decision"],
        "created_at": user_decision["decided_at"],
    })


def _assumption_point(value: Any, source: str) -> dict:
    return {
        "value": value, "source_type": SourceType.INFERRED.value if value is not None else SourceType.UNKNOWN.value,
        "source_name": source, "fact_kind": "ASSUMPTION", "confidence": 0.0, "is_scoring_eligible": False,
    }


def _ensure_project_shape(project: dict) -> dict:
    """旧记录的执行、系统判断和人工决定按各自证据恢复。"""
    normalized = deepcopy(project)
    normalized["schema_version"] = CANDIDATE_SCHEMA_VERSION
    normalized.setdefault("seller_account_alias", "default")
    sections = normalized.setdefault("sections", {})
    for name in SECTION_NAMES:
        sections.setdefault(name, {})
    for key in ("tasks", "execution_records", "reviews", "overrides", "decision_snapshots", "evidence_summaries"):
        normalized.setdefault(key, [])
    official = normalized.setdefault("amazon_official", {})
    official.setdefault("opportunity_explorer_snapshots", [])
    official.setdefault("active_opportunity_snapshot_id", None)
    official.setdefault("api_snapshots", [])
    official.setdefault("active_api_snapshot_id", None)
    if "user_decision" not in normalized:
        decision = normalized.pop("manual_decision", None)
        reason = normalized.pop("manual_decision_reason", None)
        decision = "CONTINUE" if decision == "VALIDATE" else decision
        normalized["user_decision"] = (
            {"decision": decision, "reason": reason, "decided_at": normalized.get("updated_at"), "assessment_id": None}
            if decision in USER_DECISIONS and reason else None
        )
    for snapshot in normalized["decision_snapshots"]:
        if "system_assessment" in snapshot:
            assessment = snapshot["system_assessment"]
            snapshot["assessment"] = {**assessment, "amazon_official_gate": assessment.get("evidence_gate")}
    _refresh_assessment(normalized)
    return normalized


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


candidate_project_store = CandidateProjectStore()


def summarize_candidate_projects(projects: list[dict]) -> dict:
    status_counts: dict[str, int] = {}
    due_reviews = 0
    pending_tasks = 0
    profit_variances = []
    failure_reasons: dict[str, int] = {}
    for project in projects:
        status = str(project.get("status") or "INSUFFICIENT_DATA")
        status_counts[status] = status_counts.get(status, 0) + 1
        workflow = (project.get("assessment") or {}).get("workflow") or _workflow_summary(project)
        due_reviews += len(workflow.get("due_reviews") or [])
        task_counts = workflow.get("task_counts") or {}
        pending_tasks += int(task_counts.get("PENDING") or 0) + int(task_counts.get("IN_PROGRESS") or 0)
        for (_, horizon), review in _review_heads(project).items():
            margin = (review.get("variance") or {}).get("profit_margin_pct") or {}
            delta = _number_or_none(margin.get("delta"))
            if horizon == 30 and margin.get("eligible_for_learning") is True and delta is not None:
                profit_variances.append(delta)
            for reason in review.get("failure_reasons") or []:
                label = str(reason)
                failure_reasons[label] = failure_reasons.get(label, 0) + 1
    return {
        "total": len(projects),
        "status_counts": status_counts,
        "pending_tasks": pending_tasks,
        "due_reviews": due_reviews,
        "average_profit_margin_variance": round(sum(profit_variances) / len(profit_variances), 2) if profit_variances else None,
        "top_failure_reasons": [
            {"reason": reason, "count": count}
            for reason, count in sorted(failure_reasons.items(), key=lambda item: item[1], reverse=True)[:10]
        ],
    }


def _mae(errors: list[float]) -> Optional[float]:
    return round(sum(errors) / len(errors), 2) if errors else None


def _summarize_backtest_horizon(horizon: int, pairs: list[tuple]) -> dict:
    metric_errors = {metric: [] for metric in METRICS}
    metric_projects = {metric: set() for metric in METRICS}
    decision_outcomes = {}
    category_errors = {}
    experience_tags = {}
    official_signal_pairs = {}
    learning_projects = set()
    profit_learning_projects = set()
    blocker_overrides = 0
    for project_id, launch, snapshot, review in pairs:
        decision = snapshot["system_assessment"]["decision"]
        intent = (snapshot.get("user_decision") or {}).get("decision")
        if decision == "BLOCKED" and intent in {"CONTINUE", "SAMPLE"}:
            blocker_overrides += 1
        outcome = decision_outcomes.setdefault(decision, {"success": 0, "failure": 0, "unknown": 0})
        variance = review.get("variance") or {}
        eligible_actuals = {}
        for metric in METRICS:
            values = variance.get(metric) or {}
            delta = _number_or_none(values.get("delta"))
            if values.get("eligible_for_learning") is not True or delta is None:
                continue
            metric_errors[metric].append(abs(delta))
            metric_projects[metric].add(project_id)
            learning_projects.add(project_id)
            eligible_actuals[metric] = _number_or_none(values.get("actual"))
            if metric in PROFIT_METRICS:
                profit_learning_projects.add(project_id)
            if metric == "profit_margin_pct":
                category = launch["scope"].get("category") or "uncategorized"
                category_errors.setdefault(category, []).append(abs(delta))
        actual_margin = eligible_actuals.get("profit_margin_pct")
        outcome["unknown" if actual_margin is None else "success" if actual_margin > 0 else "failure"] += 1
        for reason in review.get("failure_reasons") or []:
            experience_tags[reason] = experience_tags.get(reason, 0) + 1
        for signal, value in (launch.get("official_signals") or {}).items():
            if value is None:
                continue
            for metric in ("monthly_units", "return_rate", "profit_margin_pct"):
                actual = eligible_actuals.get(metric)
                if actual is not None:
                    official_signal_pairs.setdefault((signal, metric), []).append((project_id, value, actual))

    signals = []
    for (signal, metric), observations in sorted(official_signal_pairs.items()):
        project_count = len({row[0] for row in observations})
        correlation = _pearson_correlation([(row[1], row[2]) for row in observations]) if project_count >= 10 else None
        signals.append({
            "signal": signal, "outcome": metric, "sample_count": len(observations), "project_count": project_count,
            "correlation": correlation,
            "interpretation": "样本不足或没有可估计变异" if correlation is None else "同周期描述性相关",
        })

    enough = any(len(metric_projects[metric]) >= 10 for metric in PROFIT_METRICS)
    note = (
        "该周期达到观察门槛，可人工复核；当前仅报告描述统计。"
        if enough else "该周期可学习的正式利润样本来自少于 10 个不同候选，继续积累。"
    )
    return {
        "horizon_days": horizon,
        "review_count": len(pairs),
        "reviewed_project_count": len({row[0] for row in pairs}),
        "learning_project_count": len(learning_projects),
        "profit_learning_project_count": len(profit_learning_projects),
        "metrics": {
            metric: {"sample_count": len(errors), "project_count": len(metric_projects[metric]), "mae": _mae(errors)}
            for metric, errors in sorted(metric_errors.items())
        },
        "decision_outcomes": decision_outcomes,
        "profit_margin_mae": _mae(metric_errors.get("profit_margin_pct", [])),
        "category_profit_margin_mae": {name: _mae(errors) for name, errors in sorted(category_errors.items())},
        "experience_tags": [
            {"tag": tag, "count": count}
            for tag, count in sorted(experience_tags.items(), key=lambda item: (-item[1], item[0]))[:10]
        ],
        "blocker_override_count": blocker_overrides,
        "minimum_sample_warning": None if enough else note,
        "official_signal_validation": signals,
        "weight_calibration": {"eligible": enough, "mode": "recommendation_only", "note": note},
    }


def build_candidate_backtest(projects: list[dict]) -> dict:
    cohorts = {horizon: [] for horizon in REVIEW_HORIZONS}
    reviewed_projects = []
    for project in projects:
        project_horizons = set()
        snapshots = {item["snapshot_id"]: item for item in project.get("decision_snapshots") or []}
        launches = {item["launch_id"]: item for item in _launch_records(project)}
        for (launch_id, horizon), review in _review_heads(project).items():
            launch = launches.get(launch_id)
            snapshot = snapshots.get((launch or {}).get("assessment_snapshot_id"))
            if not snapshot or review.get("assessment_snapshot_id") != snapshot["snapshot_id"]:
                continue
            cohorts[horizon].append((project["project_id"], launch, snapshot, review))
            project_horizons.add(horizon)
        if project_horizons:
            reviewed_projects.append({"project_id": project["project_id"], "horizons": sorted(project_horizons)})
    by_horizon = {
        str(horizon): _summarize_backtest_horizon(horizon, pairs)
        for horizon, pairs in cohorts.items()
    }
    return {
        **by_horizon["30"],
        "default_horizon_days": 30,
        "project_count": len(projects),
        "reviewed_project_count": len(reviewed_projects),
        "reviewed_projects": reviewed_projects,
        "scoring_version": SCORING_VERSION,
        "by_horizon": by_horizon,
    }


def _pearson_correlation(pairs: list[tuple[float, float]]) -> Optional[float]:
    if len(pairs) < 3:
        return None
    xs = [item[0] for item in pairs]
    ys = [item[1] for item in pairs]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in pairs)
    denominator = math.sqrt(
        sum((x - mean_x) ** 2 for x in xs)
        * sum((y - mean_y) ** 2 for y in ys)
    )
    if denominator == 0:
        return None
    return round(numerator / denominator, 3)
