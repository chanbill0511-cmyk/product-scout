"""关注列表监控快照服务。

本地桌面版先用 JSONL 做轻量持久化，记录价格、评分、评论数和 BSR 的变化。
后续接 SP-API/Keepa 后，可把采集到的真实指标写入同一快照结构。
"""
import json
import logging
import uuid
from pathlib import Path
from typing import Optional

from app.schemas.common import now_iso
from app.services.evidence_service import save_evidence_record

logger = logging.getLogger(__name__)

WATCHLIST_SNAPSHOT_SCHEMA = "watchlist_snapshot.v1"
DEFAULT_SNAPSHOT_PATH = Path(__file__).resolve().parents[3] / "data" / "watchlist_snapshots.jsonl"


class WatchlistSnapshotStore:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else DEFAULT_SNAPSHOT_PATH

    def append(self, record: dict) -> dict:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        return record

    def list_item(self, item_id: str, limit: int = 30) -> list[dict]:
        return [
            r for r in self._read_recent(limit=500)
            if r.get("item_id") == item_id
        ][:max(1, min(200, limit))]

    def list_latest_by_item(self, limit: int = 200) -> dict[str, dict]:
        latest: dict[str, dict] = {}
        for record in self._read_recent(limit=limit * 5):
            item_id = record.get("item_id")
            if item_id and item_id not in latest:
                latest[item_id] = record
            if len(latest) >= limit:
                break
        return latest

    def _read_recent(self, limit: int = 200) -> list[dict]:
        if not self.path.exists():
            return []
        records = []
        for line in reversed(self.path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                logger.warning("Skip malformed watchlist snapshot line")
                continue
            if len(records) >= limit:
                break
        return records


watchlist_snapshot_store = WatchlistSnapshotStore()


def build_snapshot_record(item, previous: Optional[dict] = None, source: str = "manual") -> dict:
    metrics = {
        "price": _safe_float(getattr(item, "price", 0)),
        "rating": _safe_float(getattr(item, "rating", 0)),
        "review_count": _safe_int(getattr(item, "review_count", 0)),
        "bsr_rank": _safe_int(getattr(item, "bsr_rank", 0)),
    }
    previous_metrics = (previous or {}).get("metrics") or {}
    changes = _metric_changes(metrics, previous_metrics)
    alert_level, alert_reasons = _alert_level(changes)
    return {
        "schema_version": WATCHLIST_SNAPSHOT_SCHEMA,
        "snapshot_id": str(uuid.uuid4()),
        "item_id": getattr(item, "id"),
        "asin": getattr(item, "asin", ""),
        "title": getattr(item, "title", ""),
        "created_at": now_iso(),
        "source": source,
        "metrics": metrics,
        "changes": changes,
        "alert_level": alert_level,
        "alert_reasons": alert_reasons,
    }


def record_watchlist_snapshot(item, store: WatchlistSnapshotStore = watchlist_snapshot_store, source: str = "manual") -> dict:
    previous = store.list_item(getattr(item, "id"), limit=1)
    record = build_snapshot_record(item, previous[0] if previous else None, source=source)
    return store.append(record)


async def record_watchlist_snapshot_with_evidence(
    item,
    store: WatchlistSnapshotStore = watchlist_snapshot_store,
    source: str = "manual",
) -> dict:
    """记录快照并同步写入 Evidence Hub。"""
    record = record_watchlist_snapshot(item, store=store, source=source)
    await write_watchlist_snapshot_evidence(record)
    return record


async def write_watchlist_snapshot_evidence(record: dict) -> None:
    try:
        summary = summarize_snapshot(record)
        entity_id = record.get("asin") or record.get("title") or record.get("item_id")
        await save_evidence_record(
            entity_type="asin",
            entity_id=entity_id,
            source="watchlist.monitor_snapshot",
            source_type="manual",
            confidence=_snapshot_confidence(record),
            tags=["watchlist_monitor", "competitor_tracking", "market_change"],
            raw_payload={
                "snapshot": record,
                "summary": summary,
            },
            normalized_payload={
                "evidence_type": "watchlist_monitor",
                "asin": record.get("asin"),
                "title": record.get("title"),
                "snapshot_id": record.get("snapshot_id"),
                "alert_level": record.get("alert_level"),
                "alert_reasons": record.get("alert_reasons") or [],
                "metrics": record.get("metrics") or {},
                "changes": record.get("changes") or {},
                "opportunity_signal": summary.get("opportunity_signal") or {},
                "summary": summary.get("summary"),
            },
        )
    except Exception:
        logger.exception("Failed to write watchlist snapshot evidence")


def summarize_monitor_run(records: list[dict]) -> dict:
    summaries = [summarize_snapshot(record) for record in records]
    return {
        "processed": len(records),
        "snapshotted": len(records),
        "alerts": sum(1 for s in summaries if s.get("alert_level") in {"MEDIUM", "HIGH"}),
        "high_alerts": sum(1 for s in summaries if s.get("alert_level") == "HIGH"),
        "improving": sum(1 for s in summaries if (s.get("opportunity_signal") or {}).get("direction") == "IMPROVING"),
        "worsening": sum(1 for s in summaries if (s.get("opportunity_signal") or {}).get("direction") == "WORSENING"),
        "records": records,
    }


def summarize_snapshot(record: Optional[dict]) -> dict:
    if not record:
        return {
            "status": "missing",
            "summary": "尚未记录监控快照",
            "alert_level": "NONE",
            "opportunity_signal": {
                "direction": "UNKNOWN",
                "summary": "需要至少两次快照才能判断机会变化",
                "reason_codes": ["NO_SNAPSHOT"],
                "next_actions": ["记录当前快照，后续对比价格、评论、评分和 BSR 变化"],
            },
        }
    changes = record.get("changes") or {}
    parts = []
    for key, label in {"price": "价格", "rating": "评分", "review_count": "评论", "bsr_rank": "BSR"}.items():
        change = changes.get(key) or {}
        if change.get("delta") not in (None, 0):
            parts.append(f"{label}{change.get('delta_label')}")
    opportunity_signal = _opportunity_signal(changes, record.get("alert_reasons", []))
    return {
        "status": "present",
        "snapshot_id": record.get("snapshot_id"),
        "created_at": record.get("created_at"),
        "alert_level": record.get("alert_level", "NONE"),
        "alert_reasons": record.get("alert_reasons", []),
        "metrics": record.get("metrics", {}),
        "changes": changes,
        "opportunity_signal": opportunity_signal,
        "summary": "；".join(parts) if parts else "较上次快照暂无明显变化",
    }


def _metric_changes(current: dict, previous: dict) -> dict:
    changes = {}
    for key, value in current.items():
        prev = previous.get(key)
        if prev is None:
            changes[key] = {"previous": None, "current": value, "delta": None, "delta_pct": None, "delta_label": "首次记录"}
            continue
        delta = value - prev
        delta_pct = (delta / prev * 100) if prev not in (0, None) else None
        changes[key] = {
            "previous": prev,
            "current": value,
            "delta": round(delta, 4),
            "delta_pct": round(delta_pct, 2) if delta_pct is not None else None,
            "delta_label": _delta_label(key, delta, delta_pct),
        }
    return changes


def _delta_label(key: str, delta: float, delta_pct: Optional[float]) -> str:
    if delta == 0:
        return "无变化"
    if key == "bsr_rank":
        return f"{'改善' if delta < 0 else '变差'} {abs(delta):.0f}"
    if key == "review_count":
        return f"+{delta:.0f}" if delta > 0 else f"{delta:.0f}"
    if delta_pct is not None:
        return f"{delta:+.2f} ({delta_pct:+.1f}%)"
    return f"{delta:+.2f}"


def _alert_level(changes: dict) -> tuple[str, list[str]]:
    reasons = []
    price = changes.get("price") or {}
    reviews = changes.get("review_count") or {}
    bsr = changes.get("bsr_rank") or {}
    rating = changes.get("rating") or {}

    if price.get("delta_pct") is not None and abs(price["delta_pct"]) >= 15:
        reasons.append("PRICE_MOVED_OVER_15PCT")
    if reviews.get("delta_pct") is not None and reviews["delta_pct"] >= 20:
        reasons.append("REVIEW_VELOCITY_SPIKE")
    if bsr.get("delta_pct") is not None and bsr["delta_pct"] <= -20:
        reasons.append("BSR_IMPROVED_FAST")
    if rating.get("delta") is not None and rating["delta"] <= -0.3:
        reasons.append("RATING_DROPPED")

    level = "HIGH" if any(r in reasons for r in {"PRICE_MOVED_OVER_15PCT", "RATING_DROPPED"}) else "MEDIUM" if reasons else "NONE"
    return level, reasons


def _opportunity_signal(changes: dict, alert_reasons: list[str]) -> dict:
    """把监控变化转成选品机会语义。

    这里不判断绝对销量，只根据用户已记录的竞品快照做相对提醒。
    """
    if not changes or all((c or {}).get("previous") is None for c in changes.values()):
        return {
            "direction": "BASELINE",
            "summary": "已建立监控基线，下一次快照后开始判断机会变化",
            "reason_codes": ["BASELINE_CREATED"],
            "next_actions": ["24-72 小时后再次记录快照，观察价格、评论和 BSR 变化"],
        }

    score_delta = 0
    reason_codes: list[str] = []
    next_actions: list[str] = []

    price = changes.get("price") or {}
    reviews = changes.get("review_count") or {}
    bsr = changes.get("bsr_rank") or {}
    rating = changes.get("rating") or {}

    if bsr.get("delta_pct") is not None and bsr["delta_pct"] <= -20:
        score_delta += 18
        reason_codes.append("DEMAND_RISING_FAST")
        next_actions.append("检查关键词趋势和竞品库存，确认需求上升是否可持续")
    if reviews.get("delta_pct") is not None and reviews["delta_pct"] >= 20:
        score_delta -= 12
        reason_codes.append("COMPETITION_HEATING_UP")
        next_actions.append("复核低评论窗口是否收窄，必要时降低机会评级")
    if rating.get("delta") is not None and rating["delta"] <= -0.3:
        score_delta += 10
        reason_codes.append("COMPETITOR_RATING_WEAKNESS")
        next_actions.append("进入评论分析，提取差评痛点作为差异化方向")
    if price.get("delta_pct") is not None and price["delta_pct"] <= -12:
        score_delta -= 8
        reason_codes.append("PRICE_PRESSURE_INCREASING")
        next_actions.append("重新计算利润安全垫，确认广告和降价空间")
    elif price.get("delta_pct") is not None and price["delta_pct"] >= 12:
        score_delta += 6
        reason_codes.append("PRICE_BAND_MOVING_UP")
        next_actions.append("复核目标售价和 WTP，确认是否有更高价格带空间")

    if "PRICE_MOVED_OVER_15PCT" in alert_reasons and "PRICE_PRESSURE_INCREASING" not in reason_codes and "PRICE_BAND_MOVING_UP" not in reason_codes:
        reason_codes.append("PRICE_VOLATILITY")
        next_actions.append("观察价格波动是否由促销导致，避免用异常价格做决策")

    if score_delta >= 12:
        direction = "IMPROVING"
        summary = "机会可能变好：需求或价格带出现积极变化，但仍需复核竞品和供应链。"
    elif score_delta <= -12:
        direction = "WORSENING"
        summary = "机会可能变差：竞争升温或价格压力增加，建议暂缓推进。"
    else:
        direction = "STABLE"
        summary = "机会变化不明显，继续观察并补充真实竞品/关键词证据。"

    return {
        "direction": direction,
        "score_delta": score_delta,
        "summary": summary,
        "reason_codes": reason_codes or ["NO_MATERIAL_OPPORTUNITY_CHANGE"],
        "next_actions": next_actions or ["继续记录快照，至少形成 3 次趋势后再调整判断"],
    }


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _snapshot_confidence(record: dict) -> float:
    changes = record.get("changes") or {}
    if not changes:
        return 0.4
    if all((c or {}).get("previous") is None for c in changes.values()):
        return 0.55
    return 0.75
