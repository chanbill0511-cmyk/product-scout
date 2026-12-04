"""关注列表监控快照测试。"""
from types import SimpleNamespace

import pytest

from app.services.watchlist_monitor_service import (
    WatchlistSnapshotStore,
    record_watchlist_snapshot,
    record_watchlist_snapshot_with_evidence,
    summarize_snapshot,
    summarize_monitor_run,
)


def _item(**overrides):
    data = {
        "id": "watch-1",
        "asin": "B0WATCH001",
        "title": "Tracked Product",
        "price": 10.0,
        "rating": 4.5,
        "review_count": 100,
        "bsr_rank": 10000,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def test_watchlist_snapshot_first_record_is_non_alerting(tmp_path):
    store = WatchlistSnapshotStore(tmp_path / "snapshots.jsonl")

    record = record_watchlist_snapshot(_item(), store=store)
    summary = summarize_snapshot(record)

    assert record["metrics"]["price"] == 10.0
    assert record["alert_level"] == "NONE"
    assert summary["status"] == "present"
    assert summary["opportunity_signal"]["direction"] == "BASELINE"


def test_watchlist_snapshot_detects_price_review_and_bsr_changes(tmp_path):
    store = WatchlistSnapshotStore(tmp_path / "snapshots.jsonl")
    record_watchlist_snapshot(_item(), store=store)

    changed = record_watchlist_snapshot(
        _item(price=12.5, review_count=140, bsr_rank=7000),
        store=store,
    )

    assert changed["changes"]["price"]["delta_pct"] == 25
    assert changed["changes"]["review_count"]["delta"] == 40
    assert changed["changes"]["bsr_rank"]["delta_pct"] == -30
    assert changed["alert_level"] == "HIGH"
    assert "PRICE_MOVED_OVER_15PCT" in changed["alert_reasons"]
    assert "REVIEW_VELOCITY_SPIKE" in changed["alert_reasons"]
    assert "BSR_IMPROVED_FAST" in changed["alert_reasons"]
    signal = summarize_snapshot(changed)["opportunity_signal"]
    assert signal["direction"] in {"IMPROVING", "STABLE", "WORSENING"}
    assert signal["reason_codes"]


def test_watchlist_snapshot_detects_competitor_rating_weakness(tmp_path):
    store = WatchlistSnapshotStore(tmp_path / "snapshots.jsonl")
    record_watchlist_snapshot(_item(), store=store)

    changed = record_watchlist_snapshot(_item(rating=4.1, bsr_rank=7600), store=store)
    signal = summarize_snapshot(changed)["opportunity_signal"]

    assert signal["direction"] == "IMPROVING"
    assert "COMPETITOR_RATING_WEAKNESS" in signal["reason_codes"]
    assert "DEMAND_RISING_FAST" in signal["reason_codes"]


def test_watchlist_store_returns_latest_by_item(tmp_path):
    store = WatchlistSnapshotStore(tmp_path / "snapshots.jsonl")
    first = record_watchlist_snapshot(_item(id="watch-a", price=10), store=store)
    latest = record_watchlist_snapshot(_item(id="watch-a", price=13), store=store)
    record_watchlist_snapshot(_item(id="watch-b", price=8), store=store)

    by_item = store.list_latest_by_item()

    assert by_item["watch-a"]["snapshot_id"] != first["snapshot_id"]
    assert by_item["watch-a"]["snapshot_id"] == latest["snapshot_id"]
    assert by_item["watch-b"]["metrics"]["price"] == 8


def test_summarize_monitor_run_counts_alerts(tmp_path):
    store = WatchlistSnapshotStore(tmp_path / "snapshots.jsonl")
    record_watchlist_snapshot(_item(id="watch-a", price=10), store=store)
    high = record_watchlist_snapshot(_item(id="watch-a", price=13), store=store)
    baseline = record_watchlist_snapshot(_item(id="watch-b", price=8), store=store)

    summary = summarize_monitor_run([high, baseline])

    assert summary["processed"] == 2
    assert summary["alerts"] == 1
    assert summary["high_alerts"] == 1
    assert "records" in summary


@pytest.mark.asyncio
async def test_record_watchlist_snapshot_with_evidence_writes_evidence(monkeypatch, tmp_path):
    saved = []

    async def fake_save_evidence_record(**kwargs):
        saved.append(kwargs)
        return {"record_id": "watch-evidence", **kwargs}

    monkeypatch.setattr("app.services.watchlist_monitor_service.save_evidence_record", fake_save_evidence_record)
    store = WatchlistSnapshotStore(tmp_path / "snapshots.jsonl")

    record = await record_watchlist_snapshot_with_evidence(_item(), store=store)

    assert record["asin"] == "B0WATCH001"
    assert len(saved) == 1
    assert saved[0]["entity_type"] == "asin"
    assert saved[0]["entity_id"] == "B0WATCH001"
    assert saved[0]["normalized_payload"]["evidence_type"] == "watchlist_monitor"
    assert "watchlist_monitor" in saved[0]["tags"]
