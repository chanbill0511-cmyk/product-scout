"""统一证据账本测试。"""
import pytest

from app.services.competition_service import CompetitionReport, CompetitorInput
from app.services.competitor_evidence_store import save_competitor_evidence
from app.services import ai_product_advisor
from app.services.evidence_service import (
    EvidenceStore,
    compact_evidence_record,
    evidence_summary,
    load_evidence_records,
    save_evidence_record,
)
from app.services.supply_chain_v2 import SupplyChainServiceV2


@pytest.mark.asyncio
async def test_evidence_store_appends_and_loads_keyword_records(tmp_path):
    store = EvidenceStore(tmp_path / "evidence.jsonl")

    record = await save_evidence_record(
        entity_type="keyword",
        entity_id=" Neck  Fan ",
        source="competition.csv_import",
        source_type="real_csv",
        confidence=0.86,
        tags=["competition_structure"],
        normalized_payload={
            "evidence_type": "competition_structure",
            "competitor_count": 8,
            "summary": "竞品结构 8 个 ASIN",
        },
        store=store,
    )

    records = await load_evidence_records("keyword", "neck fan", store=store)
    summary = await evidence_summary("keyword", "neck fan", store=store)

    assert records[0]["record_id"] == record["record_id"]
    assert records[0]["entity_id"] == "neck fan"
    assert records[0]["freshness"] == "current"
    assert summary["status"] == "present"
    assert summary["has_real_evidence"] is True
    assert compact_evidence_record(records[0])["summary"] == "竞品结构 8 个 ASIN"


@pytest.mark.asyncio
async def test_save_competitor_evidence_writes_evidence_hub_records(monkeypatch):
    saved_records = []

    async def fake_save_evidence_record(**kwargs):
        saved_records.append(kwargs)
        return {"record_id": f"record-{len(saved_records)}", **kwargs}

    monkeypatch.setattr(
        "app.services.competitor_evidence_store.save_evidence_record",
        fake_save_evidence_record,
    )

    report = CompetitionReport(
        total_competitors=2,
        avg_price=18.49,
        price_range=(16.99, 19.99),
        price_distribution={},
        avg_rating=4.2,
        rating_distribution={},
        review_distribution={},
        brand_hhi=850,
        low_review_ratio=0.5,
        top3_review_share=0.2,
        opportunity_score=76,
        confidence=0.85,
        data_source="real",
    )
    competitors = [
        CompetitorInput(asin="B0A1", title="Neck Fan", brand="A", price=16.99, rating=4.1, review_count=120),
        CompetitorInput(asin="B0A2", title="Portable Neck Fan", brand="B", price=19.99, rating=4.3, review_count=240),
    ]

    await save_competitor_evidence(
        keyword="neck fan",
        report=report,
        competitors=competitors,
        traffic_keywords=[{"keyword": "neck fan", "search_volume": 8200, "click_share": 0.18}],
        source="competition.csv_import",
    )

    assert len(saved_records) == 2
    assert saved_records[0]["normalized_payload"]["evidence_type"] == "competition_structure"
    assert saved_records[0]["normalized_payload"]["competitor_count"] == 2
    assert saved_records[1]["normalized_payload"]["evidence_type"] == "traffic_keywords"
    assert saved_records[1]["normalized_payload"]["keyword_count"] == 1


@pytest.mark.asyncio
async def test_supply_chain_full_estimate_writes_evidence_hub_record(monkeypatch):
    saved_records = []

    async def fake_save_evidence_record(**kwargs):
        saved_records.append(kwargs)
        return {"record_id": "supply-record", **kwargs}

    async def fake_search_1688(self, keyword, filters=None, force_refresh=False):
        suppliers = [
            {
                "name": "Factory A",
                "price_rmb": 10,
                "field_evidence": {"price_rmb": {"value": 10, "is_scoring_eligible": True}},
                "price_range_rmb": [10, 12],
                "moq": 100,
                "rating": 4.7,
                "monthly_sales": 2000,
                "years": 5,
                "supports_oem": True,
                "supports_sample": True,
            },
            {
                "name": "Factory B",
                "price_rmb": 12,
                "field_evidence": {"price_rmb": {"value": 12, "is_scoring_eligible": True}},
                "price_range_rmb": [12, 14],
                "moq": 200,
                "rating": 4.6,
                "monthly_sales": 1200,
                "years": 3,
                "supports_oem": True,
                "supports_sample": False,
            },
        ]
        return {
            "keyword": keyword,
            "source": "1688",
            "total_results": 2,
            "avg_price_rmb": 11,
            "data_quality": {"score": 82, "usable_for_recommendation": True, "warnings": []},
            "quality_gate": {"passed": True, "score": 82, "warnings": []},
            "crawl_status": {"status": "success"},
            "results": suppliers,
            "suppliers": suppliers,
        }

    monkeypatch.setattr("app.services.supply_chain_v2.save_evidence_record", fake_save_evidence_record)
    monkeypatch.setattr(SupplyChainServiceV2, "search_1688", fake_search_1688)

    service = SupplyChainServiceV2()
    result = await service.full_estimate("neck fan", "electronics", 29.99)

    assert result["selected_supplier"]["name"] == "Factory A"
    assert len(saved_records) == 1
    payload = saved_records[0]["normalized_payload"]
    assert payload["evidence_type"] == "supply_chain"
    assert "profit_margin_pct" not in payload
    assert "cost_breakdown" not in saved_records[0]["raw_payload"]
    assert payload["selected_supplier"] == "Factory A"
    assert saved_records[0]["source_type"] == "OBSERVED"
    assert result["supplier_plan"]["primary_supplier"]["name"] == "Factory A"
    assert result["supplier_plan"]["alternative_suppliers"][0]["name"] == "Factory B"
    assert result["supplier_plan"]["inquiry_questions"]


@pytest.mark.asyncio
async def test_ai_advisor_history_writes_evidence_hub_record(monkeypatch):
    saved_records = []
    appended = []

    async def fake_save_evidence_record(**kwargs):
        saved_records.append(kwargs)
        return {"record_id": "ai-record", **kwargs}

    monkeypatch.setattr("app.services.ai_product_advisor.save_evidence_record", fake_save_evidence_record)
    monkeypatch.setattr(
        ai_product_advisor.ai_advisor_history_store,
        "has_cache_key",
        lambda _cache_key: False,
    )
    monkeypatch.setattr(
        ai_product_advisor.ai_advisor_history_store,
        "append",
        lambda record: appended.append(record) or record,
    )

    await ai_product_advisor._record_product_brief_history(
        {
            "mode": "full_chain",
            "keyword": "neck fan",
            "category": "electronics",
            "supplier_search": {"total_results": 2, "data_quality": {"score": 82}},
            "selected_supplier": {"name": "Factory A"},
            "cost_breakdown": {"profit_margin_pct": 28},
            "final_opportunity": {"decision": "WATCH", "opportunity_score": 66},
        },
        {
            "mode": "full_chain",
            "source": "deepseek",
            "model": "test-model",
            "confidence": 0.7,
            "data": {
                "headline": "建议小批量验证",
                "verdict": "TEST_SAMPLE",
                "data_confidence": "中",
            },
        },
        "ai_product_brief:test",
    )

    assert appended
    assert len(saved_records) == 1
    assert saved_records[0]["source_type"] == "ai"
    assert saved_records[0]["normalized_payload"]["evidence_type"] == "ai_advisor"
    assert saved_records[0]["normalized_payload"]["verdict"] == "TEST_SAMPLE"
