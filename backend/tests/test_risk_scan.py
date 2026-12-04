"""风险扫描品类与 AI 分析回归测试。"""
import pytest

from app.api.v1 import risk
from app.schemas.risk import RiskScanRequest
from app.services.amazon_category_taxonomy import resolve_amazon_category
from app.services.design_patent_service import (
    _euipo_status,
    _google_patents_status,
    _wipo_status,
    merge_design_patent_into_risk_payload,
    scan_design_patent,
)
from app.services.risk_checklist_service import build_prelaunch_checklist
from app.services.risk_service import ProductData, RiskEngine


def test_amazon_category_resolves_multilevel_path():
    ctx = resolve_amazon_category("kitchen_dining", "portable blender")

    assert ctx["risk_category"] == "kitchen"
    assert ctx["amazon_category_path"] == ["Home & Kitchen", "Kitchen & Dining"]
    assert ctx["match_type"] == "exact"


def test_risk_engine_uses_resolved_category_for_compliance():
    report = RiskEngine().assess(
        ProductData(
            title="Portable Blender",
            category="kitchen_dining",
            target_market="US",
            supplier_count=3,
            supplier_rating=4.5,
        ),
        patent_search_performed=False,
    )

    assert report.category_context["risk_category"] == "kitchen"
    assert any(cert["id"] == "FDA_FOOD" for cert in report.missing_certs)


def test_prelaunch_checklist_keeps_unsearched_patent_pending():
    payload = {
        "risk_score": 20,
        "risk_level": "LOW",
        "risk_gate": "PASS",
        "patent_search_performed": False,
        "dimensions": {
            "patent": {"score": 0, "detail": "未执行正式检索"},
            "trademark": {"score": 10, "detail": "未见明显风险"},
            "compliance": {"score": 20, "detail": "缺失 1 项认证"},
            "platform": {"score": 10, "detail": "未见明显风险"},
            "supply_chain": {"score": 15, "detail": "供应商 3 个"},
        },
        "missing_certs": [{"id": "FCC", "name": "FCC 认证"}],
        "warning_flags": [],
        "category_context": {"risk_category": "electronics"},
    }

    checklist = build_prelaunch_checklist(payload)

    assert checklist["gate"] == "NEEDS_REVIEW"
    assert "实用/发明专利检索" in checklist["required_before_launch"]
    assert any(item["key"] == "patent" and item["status"] == "PENDING" for item in checklist["items"])
    assert "FCC 认证" in checklist["documents_to_collect"]


def test_design_patent_source_status_reads_local_provider_keys(monkeypatch):
    monkeypatch.setattr("app.services.design_patent_service.settings.GOOGLE_PATENTS_BIGQUERY_ENABLED", False)
    monkeypatch.setattr("app.services.design_patent_service.settings.GOOGLE_CLOUD_PROJECT", None)
    monkeypatch.setattr("app.services.design_patent_service.settings.EUIPO_API_KEY", None)
    monkeypatch.setattr("app.services.design_patent_service.settings.WIPO_API_USERNAME", None)
    monkeypatch.setattr("app.services.design_patent_service.settings.WIPO_API_PASSWORD", None)
    monkeypatch.setattr("app.services.design_patent_service._local_provider_key", lambda provider: {
        "google_patents": "google-project-id",
        "euipo": "euipo-key",
        "wipo": "wipo-user:wipo-password",
    }.get(provider, ""))

    assert _google_patents_status() == "manual_link_only_bigquery_not_configured"
    assert _euipo_status() == "api_key_configured_manual_query_pending"
    assert _wipo_status() == "credentials_configured_manual_query_pending"


@pytest.mark.asyncio
async def test_risk_assess_returns_ai_analysis_and_category_context(monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return []

    async def fake_ai(product, report, category_context):
        return {
            "source": "ai",
            "model": "test",
            "confidence": 0.7,
            "warnings": [],
            "data": {
                "headline": "需要补齐正式检索",
                "risk_notes": ["未完成法律放行"],
                "compliance_focus": ["核对 FDA 食品接触材料"],
                "platform_notes": ["检查类目准入"],
                "next_actions": ["执行 FTO"],
                "confidence_warning": "AI 不替代法律意见",
            },
        }

    monkeypatch.setattr(risk.patent_fetcher, "search", fake_search)
    monkeypatch.setattr(risk, "analyze_risk_with_ai", fake_ai)

    response = await risk.assess_risk(
        RiskScanRequest(
            title="Portable Blender",
            category="kitchen_dining",
            target_market="US",
            supplier_count=3,
            supplier_rating=4.5,
        )
    )

    assert response.source == "mixed"
    assert response.data["category_context"]["risk_category"] == "kitchen"
    assert response.data["ai_analysis"]["headline"] == "需要补齐正式检索"
    assert response.data["ai_meta"]["source"] == "ai"


@pytest.mark.asyncio
async def test_design_patent_scan_without_image_needs_review(monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return {
            "search_executed": True,
            "sources_checked": ["USPTO PatentsView"],
            "errors": [],
            "candidates": [
                {
                    "patent_number": "D100001",
                    "title": "Design for makeup organizer bag",
                    "type": "design",
                    "source": "uspto_patentsview",
                    "source_url": "https://patents.google.com/patent/USD100001S/en",
                    "relevance": 0.22,
                }
            ],
        }

    monkeypatch.setattr("app.services.design_patent_service.uspto_design_fetcher.search_design_patents", fake_search)
    monkeypatch.setattr("app.services.design_patent_service.ai_task_service._get_provider", lambda: None)
    monkeypatch.setattr("app.services.design_patent_service.settings.GOOGLE_PATENTS_BIGQUERY_ENABLED", False)

    result = await scan_design_patent(
        title="makeup organizer bag",
        category="beauty",
        target_market="US",
    )

    assert result["image_evidence"]["provided"] is False
    assert result["search_performed"] is True
    assert result["risk_gate"] == "NEEDS_REVIEW"
    assert "IMAGE_MISSING_CONFIDENCE_PENALTY" in result["reason_codes"]
    assert result["legal_status"] == "待确认"


@pytest.mark.asyncio
async def test_design_patent_scan_without_title_accepts_uploaded_image(monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return {
            "search_executed": True,
            "sources_checked": ["USPTO PatentsView"],
            "errors": [],
            "candidates": [
                {
                    "patent_number": "D100002",
                    "title": "Design for beauty care article",
                    "type": "design",
                    "source": "uspto_patentsview",
                    "source_url": "https://patents.google.com/patent/USD100002S/en",
                    "relevance": 0.28,
                }
            ],
        }

    monkeypatch.setattr("app.services.design_patent_service.uspto_design_fetcher.search_design_patents", fake_search)
    monkeypatch.setattr("app.services.design_patent_service.ai_task_service._get_provider", lambda: None)

    result = await scan_design_patent(
        title="",
        category="beauty",
        target_market="US",
        image_base64="ZmFrZS1pbWFnZQ==",
        image_filename="sample.png",
    )

    assert result["image_evidence"]["provided"] is True
    assert result["image_evidence"]["source"] == "upload"
    assert result["locarno_candidates"]
    assert result["search_queries"]


@pytest.mark.asyncio
async def test_design_patent_ai_fallback_is_explicit(monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return {
            "search_executed": False,
            "sources_checked": ["USPTO PatentsView"],
            "errors": ["PATENTSVIEW_UNAVAILABLE"],
            "candidates": [],
        }

    monkeypatch.setattr("app.services.design_patent_service.uspto_design_fetcher.search_design_patents", fake_search)
    monkeypatch.setattr("app.services.design_patent_service.ai_task_service._get_provider", lambda: None)

    result = await scan_design_patent(
        title="wearable neck fan",
        category="electronics",
        image_url="https://example.com/neck-fan.jpg",
    )

    assert result["ai_meta"]["source"] == "fallback"
    assert result["data_source"] == "mock"
    assert "DESIGN_PATENT_SEARCH_NOT_VERIFIED" in result["reason_codes"]
    assert result["risk_gate"] == "NEEDS_REVIEW"


@pytest.mark.asyncio
async def test_high_similarity_design_patent_upgrades_gate(monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return {
            "search_executed": True,
            "sources_checked": ["USPTO PatentsView"],
            "errors": [],
            "candidates": [
                {
                    "patent_number": "D999999",
                    "title": "Ornamental design for wearable neck fan",
                    "type": "design",
                    "assignee": "Known Brand",
                    "source": "uspto_patentsview",
                    "source_url": "https://patents.google.com/patent/USD999999S/en",
                    "relevance": 0.86,
                }
            ],
        }

    monkeypatch.setattr("app.services.design_patent_service.uspto_design_fetcher.search_design_patents", fake_search)
    monkeypatch.setattr("app.services.design_patent_service.ai_task_service._get_provider", lambda: None)

    design = await scan_design_patent(
        title="wearable neck fan",
        category="electronics",
        image_url="https://example.com/neck-fan.jpg",
    )
    payload = {
        "risk_score": 12,
        "risk_level": "LOW",
        "risk_gate": "PASS",
        "is_blocked": False,
        "dimensions": {},
        "warning_flags": [],
        "action_items": [],
    }
    merge_design_patent_into_risk_payload(payload, design)

    assert design["risk_gate"] == "HIGH_RISK"
    assert "HIGH_SIMILAR_DESIGN_PATENT" in design["reason_codes"]
    assert payload["risk_gate"] == "HIGH_RISK"
    assert payload["dimensions"]["design_patent"]["score"] >= 80


@pytest.mark.asyncio
async def test_unverified_design_patent_scan_never_passes(monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return {
            "search_executed": False,
            "sources_checked": ["USPTO PatentsView"],
            "errors": ["PATENTSVIEW_UNAVAILABLE"],
            "candidates": [
                {
                    "patent_number": "MOCK-D1",
                    "title": "Mock design candidate",
                    "type": "design",
                    "source": "mock",
                    "relevance": 0.1,
                }
            ],
        }

    monkeypatch.setattr("app.services.design_patent_service.uspto_design_fetcher.search_design_patents", fake_search)
    monkeypatch.setattr("app.services.design_patent_service.ai_task_service._get_provider", lambda: None)

    result = await scan_design_patent(
        title="generic desk organizer",
        category="office",
        image_url="https://example.com/desk-organizer.jpg",
    )

    assert result["search_performed"] is False
    assert result["legal_status"] == "待确认"
    assert result["risk_gate"] == "NEEDS_REVIEW"
    assert "DESIGN_PATENT_SEARCH_NOT_VERIFIED" in result["reason_codes"]


@pytest.mark.asyncio
async def test_uspto_search_executed_with_no_matches_is_distinct_from_not_searched(monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return {
            "search_executed": True,
            "sources_checked": ["USPTO PatentsView"],
            "errors": [],
            "candidates": [],
        }

    monkeypatch.setattr("app.services.design_patent_service.uspto_design_fetcher.search_design_patents", fake_search)
    monkeypatch.setattr("app.services.design_patent_service.ai_task_service._get_provider", lambda: None)

    result = await scan_design_patent(
        title="minimal ceramic spoon rest",
        category="kitchen",
        target_market="US",
        image_url="https://example.com/spoon-rest.jpg",
    )

    assert result["search_executed"] is True
    assert result["search_performed"] is True
    assert result["sources_checked"] == ["USPTO PatentsView"]
    assert result["matches"] == []
    assert "NO_RELEVANT_DESIGN_PATENT_FOUND" in result["reason_codes"]
    assert result["legal_status"] == "未发现明显候选，仍需正式 FTO"


@pytest.mark.asyncio
async def test_design_patent_scan_adds_google_wipo_euipo_review_links(monkeypatch):
    async def fake_search(*_args, **_kwargs):
        return {
            "search_executed": False,
            "sources_checked": ["USPTO PatentsView"],
            "errors": ["PATENTSVIEW_UNAVAILABLE"],
            "candidates": [],
        }

    monkeypatch.setattr("app.services.design_patent_service.uspto_design_fetcher.search_design_patents", fake_search)
    monkeypatch.setattr("app.services.design_patent_service.ai_task_service._get_provider", lambda: None)
    monkeypatch.setattr("app.services.design_patent_service.settings.GOOGLE_PATENTS_BIGQUERY_ENABLED", False)

    result = await scan_design_patent(
        title="foldable storage organizer",
        category="home",
        target_market="EU",
        image_url="https://example.com/organizer.jpg",
    )

    link_sources = {link["source"] for link in result["manual_review_links"]}
    assert "Google Patents" in link_sources
    assert "EUIPO DesignView" in link_sources
    assert "WIPO PATENTSCOPE" in link_sources
    assert result["source_status"]["google_patents"] == "not_configured"
    assert result["source_status"]["euipo"] == "not_configured"
    assert result["source_status"]["wipo"] == "not_configured"
    assert result["risk_gate"] == "NEEDS_REVIEW"
