"""统一选品决策单测试。"""

from app.services.decision_run_service import (
    DecisionRunStore,
    compact_decision_run,
    record_decision_run_from_radar,
    record_decision_run_from_risk,
    record_decision_run_from_supply_chain,
    summarize_decision_runs,
)


def test_record_decision_run_from_radar_preserves_evidence_ids(tmp_path):
    store = DecisionRunStore(tmp_path / "decision_runs.jsonl")

    record = record_decision_run_from_radar(
        {
            "keyword": "neck fan",
            "category": "electronics",
            "target_market": "US",
            "target_price": 29.99,
            "summary_decision": {
                "decision": "WATCH",
                "label": "观察/补数据",
                "headline": "供应链可行但缺风险证据",
            },
            "final_opportunity": {
                "opportunity_score": 64,
                "confidence": 0.58,
                "reason_codes": ["缺少正式风险复核"],
            },
            "risk": {"risk_gate": "NEEDS_REVIEW", "risk_level": "MEDIUM"},
            "evidence_used": {
                "hub_summary": {"record_count": 2, "real_record_count": 1, "average_confidence": 0.73},
                "records": [{"record_id": "ev-1"}, {"record_id": "ev-2"}],
            },
            "missing_data": ["正式专利/商标/合规复核"],
            "next_actions": ["执行风险扫描"],
            "keyword_signal": {"source": "real", "search_volume": 8200},
            "competition_evidence": {"status": "present", "source": "real_competitor_csv"},
            "supply_chain": {"status": "present", "source": "real", "quality_score": 82},
            "ai_recommendation": {"source": "mock", "data": {"headline": "规则建议"}},
        },
        request_params={"include_ai": True},
        store=store,
    )

    assert record is not None
    assert record["entrypoint"] == "opportunity_radar"
    assert record["decision"] == "WATCH"
    assert record["evidence_record_ids"] == ["ev-1", "ev-2"]
    assert record["module_summaries"]["competition"]["source"] == "real_competitor_csv"
    assert compact_decision_run(record)["next_actions"] == ["执行风险扫描"]


def test_record_decision_run_from_supply_chain_keeps_supplier_and_profit(tmp_path):
    store = DecisionRunStore(tmp_path / "decision_runs.jsonl")
    result = {
        "supplier_search": {
            "source": "1688",
            "total_results": 4,
            "quality_gate": {"passed": True, "score": 82},
        },
        "selected_supplier": {
            "name": "Factory A",
            "price_rmb": 12,
            "quality_score": 84,
            "effective_confidence": 0.86,
        },
        "cost_breakdown": {
            "selling_price": 29.99,
            "purchase_cost": 1.68,
            "net_profit": 8.2,
            "profit_margin_pct": 27.3,
        },
        "supplier_scoring": [{"name": "Factory A", "quality_score": 84, "price_confidence": 0.9}],
        "final_opportunity": {
            "decision": "WATCH",
            "opportunity_score": 48,
            "confidence": 0.52,
            "reason_codes": ["缺失需求强度"],
            "data_completeness": {"missing": ["需求强度", "竞争强度"]},
        },
    }

    record = record_decision_run_from_supply_chain(
        keyword="neck fan",
        category="electronics",
        selling_price=29.99,
        request_params={"weight_kg": 0.5},
        result=result,
        store=store,
    )

    assert record["entrypoint"] == "supply_chain_full_estimate"
    assert record["module_summaries"]["supply_chain"]["selected_supplier"] == "Factory A"
    assert record["module_summaries"]["profit"]["profit_margin_pct"] == 27.3
    assert "需求强度" in record["missing_data"]


def test_risk_decision_run_needs_review_without_real_patent_search(tmp_path):
    store = DecisionRunStore(tmp_path / "decision_runs.jsonl")

    record = record_decision_run_from_risk(
        product_payload={
            "title": "neck fan",
            "category": "electronics",
            "target_market": "US",
            "price": 29.99,
        },
        risk_payload={
            "risk_score": 42,
            "risk_level": "LOW",
            "risk_gate": "PASS",
            "is_blocked": False,
            "confidence": 0.45,
            "summary": "未执行正式检索",
            "patent_search_performed": False,
            "warning_flags": [],
            "action_items": ["执行 USPTO 检索"],
            "patent_matches": [],
        },
        store=store,
    )

    assert record["decision"] == "NEEDS_REVIEW"
    assert "正式专利检索" in record["missing_data"]
    assert record["risk_gate"] == "PASS"


def test_decision_run_store_lists_filters_and_summarizes(tmp_path):
    store = DecisionRunStore(tmp_path / "decision_runs.jsonl")
    store.append({
        "run_id": "run-1",
        "created_at": "2026-06-29T00:00:00+00:00",
        "entrypoint": "opportunity_radar",
        "keyword": "neck fan",
        "decision": "WATCH",
    })
    store.append({
        "run_id": "run-2",
        "created_at": "2026-06-29T01:00:00+00:00",
        "entrypoint": "risk_scan",
        "keyword": "dog bowl",
        "decision": "NEEDS_REVIEW",
    })

    records = store.list_recent(keyword="neck", limit=10)
    assert [r["run_id"] for r in records] == ["run-1"]

    risk_records = store.list_recent(entrypoint="risk_scan", limit=10)
    assert [r["run_id"] for r in risk_records] == ["run-2"]

    summary = summarize_decision_runs(store.list_recent(limit=10))
    assert summary["total"] == 2
    assert summary["decision_counts"]["WATCH"] == 1
    assert summary["decision_counts"]["NEEDS_REVIEW"] == 1
