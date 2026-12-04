"""风险资料包测试。"""
from app.services.risk_checklist_service import build_prelaunch_checklist
from app.services.risk_package_service import build_risk_evidence_package


def test_risk_package_requires_missing_design_and_compliance_documents():
    payload = {
        "risk_gate": "NEEDS_REVIEW",
        "risk_level": "MEDIUM",
        "patent_search_performed": False,
        "compliance_status": "待确认",
        "category_context": {"risk_category": "electronics"},
        "dimensions": {
            "patent": {"score": 20, "detail": "未执行正式检索"},
            "trademark": {"score": 10, "detail": "未见明显商标风险"},
            "compliance": {"score": 45, "detail": "缺失 FCC"},
            "platform": {"score": 10, "detail": "未见明显平台风险"},
            "supply_chain": {"score": 10, "detail": "供应商待确认"},
        },
        "warning_flags": [],
        "missing_certs": [{"id": "FCC", "name": "FCC 认证"}],
    }
    payload["prelaunch_checklist"] = build_prelaunch_checklist(payload)

    package = build_risk_evidence_package(payload, {
        "title": "neck fan",
        "category": "electronics",
        "target_market": "US",
    })

    assert package["schema_version"] == "risk_evidence_package.v1"
    assert package["gate"] == "NEEDS_REVIEW"
    assert package["completion"]["total"] >= 7
    assert any(doc["key"] == "design_patent_search" and doc["status"] in {"MISSING", "NEEDS_REVIEW"} for doc in package["documents"])
    assert any(doc["key"] == "cert_FCC" and doc["status"] == "MISSING" for doc in package["documents"])
    assert package["blockers"]
    assert package["next_actions"]


def test_risk_package_blocks_when_checklist_has_blocked_item():
    payload = {
        "risk_gate": "BLOCKED",
        "risk_level": "BLOCKED",
        "patent_search_performed": True,
        "compliance_status": "待确认",
        "category_context": {"risk_category": "general"},
        "dimensions": {
            "patent": {"score": 90, "detail": "命中高相关专利"},
            "trademark": {"score": 10, "detail": ""},
            "compliance": {"score": 10, "detail": ""},
            "platform": {"score": 10, "detail": ""},
            "supply_chain": {"score": 10, "detail": ""},
        },
        "warning_flags": [],
        "missing_certs": [],
    }
    payload["prelaunch_checklist"] = build_prelaunch_checklist(payload)

    package = build_risk_evidence_package(payload, {"title": "patented product"})

    assert package["gate"] == "BLOCKED"
    assert any(doc["status"] == "BLOCKED" for doc in package["documents"])
