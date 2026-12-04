"""风险资料包服务。

把风险扫描和上架清单转成可执行的资料包：需要收集什么、状态是什么、谁提供、
卡在哪个阶段。资料包不是法律意见，只是选品/上架前的证据管理清单。
"""
import json
import logging
import uuid
from pathlib import Path
from typing import Optional

from app.schemas.common import now_iso

logger = logging.getLogger(__name__)

RISK_PACKAGE_SCHEMA = "risk_evidence_package.v1"
DEFAULT_RISK_PACKAGE_PATH = Path(__file__).resolve().parents[3] / "data" / "risk_packages.jsonl"


class RiskPackageStore:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else DEFAULT_RISK_PACKAGE_PATH

    def append(self, record: dict) -> Optional[dict]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            return record
        except Exception:
            logger.exception("Failed to write risk package")
            return None

    def list_recent(self, limit: int = 50, keyword: str = "") -> list[dict]:
        limit = max(1, min(200, int(limit or 50)))
        keyword_norm = _normalize(keyword)
        if not self.path.exists():
            return []
        records = []
        for line in reversed(self.path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Skip malformed risk package line")
                continue
            if keyword_norm and keyword_norm not in _normalize(record.get("title")):
                continue
            records.append(record)
            if len(records) >= limit:
                break
        return records


risk_package_store = RiskPackageStore()


def build_risk_evidence_package(risk_payload: dict, product_payload: Optional[dict] = None) -> dict:
    product_payload = product_payload or {}
    checklist = risk_payload.get("prelaunch_checklist") or {}
    design = risk_payload.get("design_patent") or {}
    missing_certs = risk_payload.get("missing_certs") or []
    category_context = risk_payload.get("category_context") or {}
    documents = _build_documents(checklist, design, missing_certs, category_context)
    blockers = [doc for doc in documents if doc["status"] in {"BLOCKED", "MISSING", "NEEDS_REVIEW"} and doc["required"]]
    gate = "BLOCKED" if any(doc["status"] == "BLOCKED" for doc in documents) else "NEEDS_REVIEW" if blockers else "READY"
    return {
        "schema_version": RISK_PACKAGE_SCHEMA,
        "package_id": str(uuid.uuid4()),
        "created_at": now_iso(),
        "title": product_payload.get("title") or "",
        "category": product_payload.get("category") or category_context.get("risk_category") or "",
        "target_market": product_payload.get("target_market") or "US",
        "gate": gate,
        "label": {
            "READY": "资料基本齐备",
            "NEEDS_REVIEW": "资料待补齐",
            "BLOCKED": "存在阻断资料项",
        }.get(gate, gate),
        "risk_gate": risk_payload.get("risk_gate"),
        "risk_level": risk_payload.get("risk_level"),
        "documents": documents,
        "blockers": blockers[:8],
        "completion": _completion(documents),
        "next_actions": _next_actions(documents),
        "evidence_sources": _evidence_sources(risk_payload),
        "disclaimer": "资料包用于内部排雷和上架准备，不构成法律意见或不侵权保证。",
    }


def record_risk_package(package: dict, store: RiskPackageStore = risk_package_store) -> Optional[dict]:
    return store.append(package)


def _build_documents(checklist: dict, design: dict, missing_certs: list, category_context: dict) -> list[dict]:
    docs = [
        _doc("patent_search", "实用/发明专利检索记录", "legal", "before_sample", "patent"),
        _doc("trademark_check", "商标词/品牌词检查记录", "operator", "before_listing", "trademark"),
        _doc("supplier_quote", "供应商报价单和阶梯价", "supplier", "before_sample", "supply_chain"),
        _doc("sample_qc", "样品测试记录和质检标准", "operator", "before_bulk_order", "supply_chain"),
        _doc("product_image_versions", "产品图片版本记录", "operator", "before_listing", "documents"),
    ]
    if design:
        docs.append(_doc("design_patent_search", "外观专利/设计权检索记录", "legal", "before_sample", "design_patent"))
    else:
        docs.append(_doc("design_patent_search", "外观专利/设计权检索记录", "legal", "before_sample", "design_patent", status="MISSING"))

    for cert in missing_certs:
        if not isinstance(cert, dict):
            continue
        cert_id = cert.get("id") or cert.get("name") or "cert"
        docs.append(_doc(
            f"cert_{cert_id}",
            f"{cert.get('name') or cert_id} 证书/测试报告",
            "supplier",
            "before_listing",
            "compliance",
            status="MISSING",
        ))

    risk_category = category_context.get("risk_category") or ""
    if risk_category in {"electronics", "toys", "baby", "health", "pet_supplies", "automotive", "tools"}:
        docs.append(_doc("liability_insurance", "产品责任险/保险确认", "operator", "before_listing", "compliance", status="NEEDS_REVIEW"))

    checklist_items = {item.get("key"): item for item in checklist.get("items") or []}
    for doc in docs:
        item = checklist_items.get(doc["checklist_key"])
        if item:
            if doc["status"] == "MISSING" and item.get("status") != "BLOCKED":
                doc["status"] = "MISSING"
            else:
                doc["status"] = _status_from_checklist(item.get("status"), doc["status"])
            doc["source_detail"] = item.get("detail")
            doc["actions"] = item.get("actions") or doc["actions"]
        doc["required"] = doc["status"] != "PASS"
    return docs


def _doc(key: str, title: str, owner: str, stage: str, checklist_key: str, status: str = "PENDING") -> dict:
    return {
        "key": key,
        "title": title,
        "owner": owner,
        "stage": stage,
        "checklist_key": checklist_key,
        "status": status,
        "required": True,
        "source_detail": "",
        "actions": [f"收集或确认：{title}"],
    }


def _status_from_checklist(status: str, fallback: str) -> str:
    if status == "PASS":
        return "PASS"
    if status == "BLOCKED":
        return "BLOCKED"
    if status in {"PENDING", "NEEDS_REVIEW"}:
        return "NEEDS_REVIEW"
    return fallback


def _completion(documents: list[dict]) -> dict:
    total = len(documents)
    passed = sum(1 for doc in documents if doc["status"] == "PASS")
    return {
        "total": total,
        "passed": passed,
        "missing": sum(1 for doc in documents if doc["status"] == "MISSING"),
        "needs_review": sum(1 for doc in documents if doc["status"] == "NEEDS_REVIEW"),
        "blocked": sum(1 for doc in documents if doc["status"] == "BLOCKED"),
        "pct": round(passed / total * 100, 1) if total else 0,
    }


def _next_actions(documents: list[dict]) -> list[str]:
    actions = []
    for doc in documents:
        if doc["status"] in {"BLOCKED", "MISSING", "NEEDS_REVIEW"}:
            actions.extend(doc.get("actions") or [f"补齐 {doc['title']}"])
    return _dedupe(actions)[:8]


def _evidence_sources(payload: dict) -> dict:
    return {
        "patent_search_performed": bool(payload.get("patent_search_performed")),
        "design_search_executed": bool((payload.get("design_patent") or {}).get("search_executed")),
        "compliance_status": payload.get("compliance_status"),
        "risk_gate": payload.get("risk_gate"),
        "ai_source": (payload.get("ai_meta") or {}).get("source"),
    }


def _dedupe(items: list) -> list:
    result = []
    seen = set()
    for item in items:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _normalize(value) -> str:
    return " ".join(str(value or "").strip().lower().split())
