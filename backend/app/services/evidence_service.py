"""统一证据账本服务。

本地桌面版先用 JSONL 做轻量持久化。它不是替代业务表，而是给选品决策提供
统一的证据索引：每条推荐都能追溯到数据来源、置信度、新鲜度和归一化摘要。
"""
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.schemas.common import now_iso
from app.schemas.evidence import SourceType, normalize_source_type, scoring_eligibility

logger = logging.getLogger(__name__)

EVIDENCE_SCHEMA_VERSION = "evidence_record.v2"
DEFAULT_EVIDENCE_PATH = Path(__file__).resolve().parents[3] / "data" / "evidence_records.jsonl"

SCORING_SOURCE_TYPES = {
    SourceType.OBSERVED.value,
    SourceType.DERIVED.value,
    SourceType.INFERRED.value,
}


class EvidenceStore:
    """Append-only evidence store backed by JSONL."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else DEFAULT_EVIDENCE_PATH
        self._memory: list[dict] = []

    def append(self, record: dict) -> dict:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        self._memory.insert(0, record)
        self._memory = self._memory[:1000]
        return record

    def list_records(
        self,
        *,
        entity_type: str = "",
        entity_id: str = "",
        source: str = "",
        platform: Optional[str] = None,
        marketplace: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict]:
        limit = max(1, min(500, int(limit or 50)))
        entity_type_norm = _normalize_token(entity_type)
        entity_id_norm = normalize_entity_id(entity_id)
        source_norm = _normalize_token(source)

        records: list[dict] = []
        seen = set()
        for record in self._iter_recent(limit=max(500, limit * 10)):
            if entity_type_norm and _normalize_token(record.get("entity_type")) != entity_type_norm:
                continue
            if entity_id_norm and normalize_entity_id(record.get("entity_id")) != entity_id_norm:
                continue
            if source_norm and _normalize_token(record.get("source")) != source_norm:
                continue
            market = record.get("normalized_payload") or {}
            if platform is not None and _normalize_token(market.get("platform")) != _normalize_token(platform):
                continue
            if marketplace is not None and _normalize_token(market.get("marketplace")) != _normalize_token(marketplace):
                continue
            record_id = record.get("record_id")
            if record_id in seen:
                continue
            seen.add(record_id)
            records.append(record)
            if len(records) >= limit:
                break
        return records

    def _iter_recent(self, limit: int = 500):
        yielded = 0
        for record in self._memory:
            yield record
            yielded += 1
            if yielded >= limit:
                return
        if not self.path.exists():
            return
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            logger.exception("Failed to read evidence records")
            return
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
                yielded += 1
            except json.JSONDecodeError:
                logger.warning("Skip malformed evidence record line")
            if yielded >= limit:
                return


evidence_store = EvidenceStore()


async def save_evidence_record(
    *,
    entity_type: str,
    entity_id: str,
    source: str,
    source_type: str,
    raw_payload: Optional[dict] = None,
    normalized_payload: Optional[dict] = None,
    confidence: float = 0.0,
    tags: Optional[list[str]] = None,
    store: EvidenceStore = evidence_store,
) -> dict:
    created_at = now_iso()
    normalized_source_type = normalize_source_type(source_type)
    is_scoring_eligible, normalized_confidence = scoring_eligibility(
        normalized_source_type,
        confidence,
    )
    record = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "record_id": str(uuid.uuid4()),
        "entity_type": _normalize_token(entity_type),
        "entity_id": normalize_entity_id(entity_id),
        "source": str(source or "unknown"),
        "source_type": normalized_source_type.value,
        "legacy_source_type": _normalize_token(source_type) or "unknown",
        "confidence": normalized_confidence,
        "is_scoring_eligible": is_scoring_eligible,
        "freshness": _freshness(created_at),
        "freshness_days": _freshness_days(created_at),
        "captured_at": created_at,
        "tags": [str(tag) for tag in (tags or []) if str(tag).strip()],
        "created_at": created_at,
        "raw_payload": raw_payload or {},
        "normalized_payload": normalized_payload or {},
    }
    return store.append(record)


async def load_evidence_records(
    entity_type: str,
    entity_id: str,
    *,
    source: str = "",
    platform: Optional[str] = None,
    marketplace: Optional[str] = None,
    limit: int = 50,
    store: EvidenceStore = evidence_store,
) -> list[dict]:
    records = store.list_records(
        entity_type=entity_type,
        entity_id=entity_id,
        source=source,
        platform=platform,
        marketplace=marketplace,
        limit=limit,
    )
    return [refresh_evidence_freshness(record) for record in records]


async def evidence_summary(
    entity_type: str,
    entity_id: str,
    *,
    limit: int = 50,
    store: EvidenceStore = evidence_store,
) -> dict:
    records = await load_evidence_records(entity_type, entity_id, limit=limit, store=store)
    return summarize_evidence_records(records)


def summarize_evidence_records(records: list[dict]) -> dict:
    source_counts: dict[str, int] = {}
    tags = set()
    confidence_values = []
    real_count = 0
    latest_at = None

    for record in records:
        source_type = normalize_source_type(record.get("source_type")).value
        source_counts[source_type] = source_counts.get(source_type, 0) + 1
        eligible = record.get("is_scoring_eligible")
        if eligible is None:
            eligible, _ = scoring_eligibility(source_type, record.get("confidence"))
        if source_type == SourceType.OBSERVED.value and eligible:
            real_count += 1
        for tag in record.get("tags") or []:
            tags.add(tag)
        confidence_values.append(_bounded_confidence(record.get("confidence")))
        created_at = record.get("created_at")
        if created_at and (latest_at is None or created_at > latest_at):
            latest_at = created_at

    avg_confidence = sum(confidence_values) / len(confidence_values) if confidence_values else 0
    return {
        "status": "present" if records else "missing",
        "record_count": len(records),
        "real_record_count": real_count,
        "source_counts": source_counts,
        "tags": sorted(tags),
        "latest_at": latest_at,
        "average_confidence": round(avg_confidence, 3),
        "has_real_evidence": real_count > 0,
        "scoring_eligible_count": sum(
            1
            for record in records
            if record.get("is_scoring_eligible")
            or (
                record.get("is_scoring_eligible") is None
                and scoring_eligibility(record.get("source_type"), record.get("confidence"))[0]
            )
        ),
        "simulated_count": source_counts.get(SourceType.SIMULATED.value, 0),
    }


def compact_evidence_record(record: dict) -> dict:
    payload = record.get("normalized_payload") or {}
    return {
        "record_id": record.get("record_id"),
        "entity_type": record.get("entity_type"),
        "entity_id": record.get("entity_id"),
        "source": record.get("source"),
        "source_type": record.get("source_type"),
        "is_scoring_eligible": record.get("is_scoring_eligible", False),
        "confidence": record.get("confidence"),
        "freshness": record.get("freshness"),
        "freshness_days": record.get("freshness_days"),
        "tags": record.get("tags", []),
        "created_at": record.get("created_at"),
        "summary": payload.get("summary") or _payload_summary(payload),
        "normalized_payload": payload,
    }


def refresh_evidence_freshness(record: dict) -> dict:
    copied = dict(record)
    copied["freshness"] = _freshness(copied.get("created_at"))
    copied["freshness_days"] = _freshness_days(copied.get("captured_at") or copied.get("created_at"))
    normalized = normalize_source_type(copied.get("source_type"))
    eligible, confidence = scoring_eligibility(normalized, copied.get("confidence"))
    copied["source_type"] = normalized.value
    copied["confidence"] = confidence
    copied["is_scoring_eligible"] = eligible
    return copied


def normalize_entity_id(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _normalize_token(value: Any) -> str:
    return str(value or "").strip().lower()


def _bounded_confidence(value: Any) -> float:
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return 0.0
    if confidence != confidence:
        return 0.0
    return round(max(0.0, min(1.0, confidence)), 3)


def _freshness(created_at: Any) -> str:
    age_days = _freshness_days(created_at)
    if age_days is None:
        return "unknown"
    if age_days <= 7:
        return "current"
    if age_days <= 30:
        return "aging"
    return "stale"


def _freshness_days(created_at: Any) -> Optional[int]:
    try:
        dt = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - dt).total_seconds() / 86400
    except Exception:
        return None
    return max(0, int(age_days))


def _payload_summary(payload: dict) -> str:
    if not payload:
        return ""
    evidence_type = payload.get("evidence_type") or payload.get("type")
    if evidence_type == "traffic_keywords":
        return f"真实流量词 {payload.get('keyword_count', 0)} 条"
    if evidence_type == "competition_structure":
        return f"竞品结构 {payload.get('competitor_count', 0)} 个 ASIN"
    if evidence_type == "supply_chain":
        return f"供应链供应商 {payload.get('supplier_count', 0)} 个"
    return str(evidence_type or "证据记录")
