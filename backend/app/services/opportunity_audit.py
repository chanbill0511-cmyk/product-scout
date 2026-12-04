"""机会评分审计日志。

用 JSONL 保存每次选品评分的输入证据、决策结果和降级原因，便于回放、
校准黄金样本和排查算法误判。这里刻意保持轻量，避免为了审计引入数据库
迁移风险。
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "opportunity_audit.v1"
RADAR_SCHEMA_VERSION = "opportunity_radar_decision.v1"
DEFAULT_LOG_PATH = (
    Path(__file__).resolve().parents[3] / "data" / "opportunity_decision_logs.jsonl"
)


class OpportunityAuditStore:
    def __init__(self, path: Optional[Union[Path, str]] = None):
        configured = path or os.getenv("OPPORTUNITY_AUDIT_LOG_PATH")
        self.path = Path(configured) if configured else DEFAULT_LOG_PATH

    def append(self, record: dict) -> Optional[dict]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            return record
        except Exception:
            logger.exception("Failed to write opportunity audit log")
            return None

    def list_recent(self, limit: int = 50) -> list[dict]:
        limit = max(1, min(200, int(limit or 50)))
        if not self.path.exists():
            return []

        lines = self.path.read_text(encoding="utf-8").splitlines()
        records: list[dict] = []
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                logger.warning("Skip malformed opportunity audit line")
                continue
            if len(records) >= limit:
                break
        return records

    def list_radar_recent(self, keyword: str = "", limit: int = 50) -> list[dict]:
        keyword_norm = " ".join(str(keyword or "").strip().lower().split())
        records = []
        for record in self.list_recent(limit=200):
            if record.get("schema_version") != RADAR_SCHEMA_VERSION:
                continue
            if keyword_norm and " ".join(str(record.get("keyword") or "").strip().lower().split()) != keyword_norm:
                continue
            records.append(record)
            if len(records) >= max(1, min(200, limit)):
                break
        return records


opportunity_audit_store = OpportunityAuditStore()


def build_opportunity_audit_record(
    *,
    keyword: str,
    category: str,
    selling_price: float,
    request_params: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    final = result.get("final_opportunity") or {}
    supplier_search = result.get("supplier_search") or {}
    selected_supplier = result.get("selected_supplier") or {}
    crawl_status = supplier_search.get("crawl_status") or {}
    data_quality = supplier_search.get("data_quality") or {}
    data_completeness = final.get("data_completeness") or {}
    explanation = final.get("explanation") or {}

    missing_dimensions = data_completeness.get("missing") or []
    blocking_risks = final.get("blocking_risks") or []
    reason_codes = final.get("reason_codes") or []
    decision_caps = final.get("decision_caps") or []

    return {
        "schema_version": SCHEMA_VERSION,
        "record_id": str(uuid.uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "keyword": keyword,
        "category": category,
        "request": {
            "selling_price": selling_price,
            **(request_params or {}),
        },
        "decision": final.get("decision"),
        "opportunity_score": final.get("opportunity_score"),
        "confidence": final.get("confidence"),
        "evidence_confidence": final.get("evidence_confidence"),
        "input_quality": final.get("input_quality"),
        "supply_chain_status": final.get("supply_chain_status"),
        "audit_summary": {
            "headline": explanation.get("headline") or final.get("summary"),
            "crawl_status": crawl_status.get("status"),
            "crawl_source": crawl_status.get("source"),
            "data_quality_score": data_quality.get("score"),
            "selected_supplier": selected_supplier.get("name"),
            "selected_price_rmb": selected_supplier.get("price_rmb"),
            "missing_dimensions": missing_dimensions,
            "blocking_risk_count": len(blocking_risks),
            "reason_count": len(reason_codes),
        },
        "input_evidence": final.get("input_evidence") or final.get("input_sources") or {},
        "data_completeness": data_completeness,
        "crawl_status": crawl_status,
        "selected_supplier": selected_supplier,
        "supplier_scoring": result.get("supplier_scoring") or [],
        "cost_breakdown": result.get("cost_breakdown") or {},
        "final_opportunity": final,
        "degradation_reasons": _degradation_reasons(
            final=final,
            quality_gate=supplier_search.get("quality_gate") or {},
            data_quality=data_quality,
        ),
        "blocking_risks": blocking_risks,
        "reason_codes": reason_codes,
        "decision_caps": decision_caps,
    }


def record_opportunity_decision(
    *,
    keyword: str,
    category: str,
    selling_price: float,
    request_params: dict[str, Any],
    result: dict[str, Any],
    store: OpportunityAuditStore = opportunity_audit_store,
) -> Optional[dict[str, Any]]:
    record = build_opportunity_audit_record(
        keyword=keyword,
        category=category,
        selling_price=selling_price,
        request_params=request_params,
        result=result,
    )
    return store.append(record)


def build_radar_decision_record(
    *,
    radar: dict[str, Any],
    request_params: dict[str, Any],
) -> dict[str, Any]:
    final = radar.get("final_opportunity") or {}
    summary = radar.get("summary_decision") or {}
    evidence_used = radar.get("evidence_used") or {}
    hub_summary = evidence_used.get("hub_summary") or {}
    competition = radar.get("competition_evidence") or {}
    supply = radar.get("supply_chain") or {}
    risk = radar.get("risk") or {}
    return {
        "schema_version": RADAR_SCHEMA_VERSION,
        "record_id": str(uuid.uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "keyword": radar.get("keyword"),
        "category": radar.get("category"),
        "target_market": radar.get("target_market"),
        "target_price": radar.get("target_price"),
        "request": request_params or {},
        "decision": summary.get("decision") or final.get("decision"),
        "decision_label": summary.get("label"),
        "headline": summary.get("headline"),
        "opportunity_score": final.get("opportunity_score"),
        "confidence": final.get("confidence"),
        "score_breakdown": radar.get("score_breakdown") or {},
        "missing_data": radar.get("missing_data") or [],
        "next_actions": radar.get("next_actions") or [],
        "evidence_summary": hub_summary,
        "evidence_records": [
            {
                "record_id": item.get("record_id"),
                "source": item.get("source"),
                "source_type": item.get("source_type"),
                "confidence": item.get("confidence"),
                "summary": item.get("summary"),
            }
            for item in (evidence_used.get("records") or [])[:20]
        ],
        "missing_evidence": evidence_used.get("missing_evidence") or [],
        "competition_summary": {
            "status": competition.get("status"),
            "source": competition.get("source"),
            "review_barrier": competition.get("review_barrier"),
            "competition_intensity": competition.get("competition_intensity"),
        },
        "supply_summary": {
            "status": supply.get("status"),
            "source": supply.get("source"),
            "quality_score": supply.get("quality_score"),
            "selected_supplier": (supply.get("selected_supplier") or {}).get("name"),
        },
        "risk_summary": {
            "risk_level": risk.get("risk_level"),
            "risk_gate": risk.get("risk_gate"),
        },
        "product_directions": [
            {
                "name": item.get("name"),
                "keyword": item.get("keyword"),
                "recommendation": item.get("recommendation"),
                "profit_margin_pct": item.get("profit_margin_pct"),
            }
            for item in (radar.get("product_directions") or [])[:10]
        ],
    }


def compare_radar_decisions(records: list[dict]) -> dict:
    """比较最近两次雷达决策。records 需按新到旧排序。"""
    if len(records) < 2:
        return {
            "status": "insufficient_history",
            "summary": "至少需要两次历史决策才能对比变化。",
        }
    latest = records[0]
    previous = records[1]
    latest_score = _safe_float(latest.get("opportunity_score"))
    previous_score = _safe_float(previous.get("opportunity_score"))
    score_delta = None if latest_score is None or previous_score is None else round(latest_score - previous_score, 2)
    latest_conf = _safe_float(latest.get("confidence"))
    previous_conf = _safe_float(previous.get("confidence"))
    confidence_delta = None if latest_conf is None or previous_conf is None else round(latest_conf - previous_conf, 3)

    latest_missing = set(latest.get("missing_evidence") or [])
    previous_missing = set(previous.get("missing_evidence") or [])
    resolved_missing = sorted(previous_missing - latest_missing)
    new_missing = sorted(latest_missing - previous_missing)

    direction = "STABLE"
    if score_delta is not None and score_delta >= 5:
        direction = "IMPROVED"
    elif score_delta is not None and score_delta <= -5:
        direction = "WORSENED"
    elif latest.get("decision") != previous.get("decision"):
        direction = "DECISION_CHANGED"

    return {
        "status": "present",
        "direction": direction,
        "latest_record_id": latest.get("record_id"),
        "previous_record_id": previous.get("record_id"),
        "decision_changed": latest.get("decision") != previous.get("decision"),
        "decision_from": previous.get("decision"),
        "decision_to": latest.get("decision"),
        "score_delta": score_delta,
        "confidence_delta": confidence_delta,
        "resolved_missing_evidence": resolved_missing,
        "new_missing_evidence": new_missing,
        "evidence_record_delta": _evidence_count(latest) - _evidence_count(previous),
        "summary": _comparison_summary(direction, score_delta, latest, previous, resolved_missing, new_missing),
    }


def record_radar_decision(
    *,
    radar: dict[str, Any],
    request_params: dict[str, Any],
    store: OpportunityAuditStore = opportunity_audit_store,
) -> Optional[dict[str, Any]]:
    try:
        return store.append(build_radar_decision_record(radar=radar, request_params=request_params))
    except Exception:
        logger.exception("Failed to write radar decision audit log")
        return None


def _safe_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _evidence_count(record: dict) -> int:
    summary = record.get("evidence_summary") or {}
    try:
        return int(summary.get("record_count") or len(record.get("evidence_records") or []))
    except (TypeError, ValueError):
        return 0


def _comparison_summary(direction: str, score_delta, latest: dict, previous: dict, resolved: list[str], new_missing: list[str]) -> str:
    if direction == "IMPROVED":
        return f"机会分较上次提升 {score_delta:+.0f}，继续核对新增证据是否可靠。"
    if direction == "WORSENED":
        return f"机会分较上次下降 {score_delta:+.0f}，优先复核风险、利润或竞争证据变化。"
    if direction == "DECISION_CHANGED":
        return f"决策从 {previous.get('decision')} 变为 {latest.get('decision')}，需要复盘触发原因。"
    if resolved:
        return f"评分变化不大，但已补齐 {len(resolved)} 项缺失证据。"
    if new_missing:
        return f"评分变化不大，但新增 {len(new_missing)} 项缺失证据。"
    return "较上次暂无明显变化，继续跟踪证据新鲜度。"


def _degradation_reasons(final: dict, quality_gate: dict, data_quality: dict) -> list[str]:
    reasons: list[str] = []
    if quality_gate and not quality_gate.get("passed", True):
        warnings = data_quality.get("warnings") or quality_gate.get("warnings") or ["DATA_QUALITY_LOW"]
        reasons.append(f"采集质量门禁未通过: {', '.join(str(w) for w in warnings)}")
    if final.get("evidence_confidence") is not None and final.get("evidence_confidence") < 0.5:
        reasons.append(f"证据可信度较低: {final.get('evidence_confidence'):.0%}")
    data_completeness = final.get("data_completeness") or {}
    if data_completeness.get("score") is not None and data_completeness.get("score") < 0.6:
        reasons.append(f"输入完整度较低: {data_completeness.get('score'):.0%}")
    reasons.extend(final.get("decision_caps") or [])
    return reasons
