from datetime import datetime, timezone

from app.services.candidate_project_service import CandidateProjectStore, build_candidate_backtest


def _complete_sections():
    return {
        "market": {
            "target_market": "US",
            "keyword": "neck fan",
            "competitor_count": 10,
            "competitor_price": 29.99,
            "competitor_rating": 4.3,
            "competitor_review_count": 900,
            "demand_evidence": "Google Trends",
            "captured_at": "2026-07-29T00:00:00Z",
        },
        "supply_chain": {
            "purchase_cost": 4.2,
            "moq": 100,
            "weight_or_volume": "0.4kg",
            "supplier_count": 4,
            "contactable_supplier": "Factory A",
            "packaging_customization": "彩盒可定制",
        },
        "cost": {
            "selling_price": 29.99,
            "purchase_cost": 4.2,
            "shipping_cost": 3.1,
            "amazon_fees": 8.2,
            "ad_ratio": 0.12,
            "return_rate": 0.04,
            "tax_tariff": 0.03,
            "scenarios": {
                "base": {"profit_margin_pct": 24},
                "pessimistic": {"profit_margin_pct": 9},
            },
        },
        "risk": {
            "category": "electronics",
            "target_market": "US",
            "compliance_status": "reviewed",
            "patent_status": "searched",
            "trademark_status": "searched",
            "platform_restriction_status": "clear",
        },
    }


def test_candidate_starts_as_insufficient_and_saves_snapshot(tmp_path):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    project = store.create({"keyword": "neck fan", "category": "electronics"})
    assert project["assessment"]["decision"] == "INSUFFICIENT_DATA"

    project = store.update(project["project_id"], {"sections": _complete_sections()})
    assert project["assessment"]["evidence_completeness"] == 1
    assert project["assessment"]["decision"] == "INSUFFICIENT_DATA"
    assert project["assessment"]["amazon_official_gate"]["passed"] is False
    assert project["assessment"]["amazon_official_gate"]["checks"]["amazon_demand"]["status"] == "missing"

    evaluated = store.evaluate(project["project_id"])
    assert [item["snapshot_kind"] for item in evaluated["decision_snapshots"]] == ["assessment_change", "evaluation"]
    assert evaluated["decision_snapshots"][-1]["scoring_version"] == "self_use_v1.3"
    assert evaluated["decision_snapshots"][-1]["system_assessment"]["assessment_id"] == evaluated["system_assessment"]["assessment_id"]


def test_simulated_core_field_is_excluded_and_blocker_wins(tmp_path):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    project = store.create({"keyword": "neck fan"})
    sections = _complete_sections()
    sections["market"]["competitor_count"] = {
        "value": 10,
        "source_type": "SIMULATED",
        "confidence": 1,
        "is_scoring_eligible": True,
    }
    sections["risk"]["risk_gate"] = "BLOCKED"
    sections["risk"]["block_reason"] = "明确外观专利高风险"
    updated = store.update(project["project_id"], {"sections": sections})
    assert updated["assessment"]["decision"] == "BLOCKED"
    assert "market.竞品数量" in updated["assessment"]["simulated_fields_excluded"]
    assert updated["assessment"]["hard_blockers"] == ["明确外观专利高风险"]


def test_explicit_compliance_hazmat_and_platform_statuses_are_hard_blockers(tmp_path):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    project = store.create({"keyword": "battery pack"})
    project = store.update(project["project_id"], {
        "sections": {
            "risk": {
                "compliance_status": "non_compliant",
                "hazmat_status": "hazmat_blocked",
                "platform_restriction_status": "restricted",
            },
        },
    })
    assert project["status"] == "BLOCKED"
    assert {"认证或合规硬阻断", "危险品硬阻断", "平台政策硬阻断"} <= set(
        project["assessment"]["hard_blockers"]
    )


def test_candidate_task_execution_and_review_close_the_loop(tmp_path):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    project = _review_candidate(store)
    project = store.update(project["project_id"], {"sections": _complete_sections()})
    project = store.evaluate(project["project_id"])

    project = store.add_task(project["project_id"], {
        "type": "SAMPLE",
        "title": "向 Factory A 申请样品",
    })
    task = project["tasks"][0]
    assert project["assessment"]["workflow"]["task_counts"]["PENDING"] == 1

    project = store.update_task(project["project_id"], task["task_id"], {"status": "FAILED", "last_error": "供应商未回复"})
    assert project["tasks"][0]["last_error"] == "供应商未回复"
    project = store.update_task(project["project_id"], task["task_id"], {"retry": True})
    assert project["tasks"][0]["status"] == "PENDING"
    assert project["tasks"][0]["attempts"] == 1

    project = store.add_execution_record(project["project_id"], {
        "type": "LAUNCH", "request_id": "launch-fixture",
        "occurred_at": "2026-01-01T00:00:00+00:00",
        "data": {"asin": "B0TEST"},
    })
    assert project["workflow_stage"] == "LAUNCHED"
    assert project["status"] == "INSUFFICIENT_DATA"
    assert set(project["assessment"]["workflow"]["due_review_horizons"]) == {30, 60, 90}

    project = store.add_review(project["project_id"], {
        "launch_id": project["execution_records"][-1]["launch_id"], "horizon_days": 30, "request_id": "review-fixture",
        "actual": _review_actual(),
        "lessons": "广告成本高于预期",
    })
    review = project["reviews"][0]
    assert review["completed"] is True
    assert review["eligibility"]["has_learning_values"] is False
    assert project["workflow_stage"] == "REVIEWED"
    assert project["assessment"]["workflow"]["due_review_horizons"] == [60, 90]


def test_manual_override_requires_reason_and_keeps_audit_log(tmp_path):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    project = store.create({"keyword": "neck fan"})
    assert store.add_override(project["project_id"], {"decision": "REJECT", "reason": ""}) is None
    project = store.add_override(project["project_id"], {
        "decision": "REJECT",
        "reason": "供应商样品质量不达标",
        "scope": "decision",
    })
    assert project["user_decision"]["decision"] == "REJECT"
    assert project["status"] == "INSUFFICIENT_DATA"
    assert project["overrides"][0]["reason"] == "供应商样品质量不达标"


def test_supplier_confirmation_and_risk_relevance_are_auditable(tmp_path):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    project, _ = store.create_from_source(
        {"name": "Glass bottle", "keyword": "glass bottle"},
        {"kind": "OFFER_URL", "offer_id": "123456", "offer_url": "https://detail.1688.com/offer/123456.html"},
        {"name": "500mL clear glass", "attributes": {}}, {"label": "box", "units_per_sale": 1},
    )

    project = store.add_supplier_confirmation(project["project_id"], {
        "supplier_name": "义乌玻璃厂",
        "role": "PRIMARY",
        "match_confirmed": True,
        "quoted_price": 12.5,
        "quote_currency": "CNY",
        "sku_id": "fixture-SKU", "quantity_min": 300, "freight_terms": "excluded", "quote_source": "supplier_written",
        "quote_reference": "Supplier message with reference A01",
        "quoted_at": datetime.now(timezone.utc).isoformat(),
        "variant": "500mL clear glass",
        "quote_sales_unit": {"label": "box", "units_per_sale": 1},
        "moq": 300,
        "reason": "材质、尺寸和包装要求均由供应商书面确认",
    })
    supply = project["sections"]["supply_chain"]
    assert supply["confirmed_primary_supplier"]["supplier_name"] == "义乌玻璃厂"
    assert supply["purchase_cost"]["value"] == 12.5
    assert supply["purchase_cost"]["source_type"] == "OBSERVED"

    project = store.add_risk_relevance_review(project["project_id"], {
        "subject_type": "PATENT",
        "subject_id": "USD123456",
        "title": "Bottle design",
        "relevance": "RELEVANT",
        "reason": "核心轮廓与拟售产品高度一致",
    })
    assert project["status"] == "BLOCKED"
    assert project["sections"]["risk"]["relevance_reviews"][0]["subject_id"] == "USD123456"
    assert "人工复核" in project["assessment"]["hard_blockers"][0]


def _review_candidate(store):
    project, _ = store.create_from_source(
        {"keyword": "neck fan", "category": "electronics"},
        {"kind": "OFFER_URL", "offer_id": "123456", "offer_url": "https://detail.1688.com/offer/123456.html"},
        {"name": "retail", "attributes": {}}, {"label": "retail pack", "units_per_sale": 2},
    )
    return project


def _review_actual():
    return {
        "period_start": "2026-01-01T00:00:00Z", "period_end": "2026-02-01T00:00:00Z", "currency": "USD",
        "sales_unit": {"label": "retail pack", "units_per_sale": 2}, "data_mode": "observed",
        "source_reference": "Fixture settlement statement", "sold_units": 20,
        "selling_price": 28.99, "net_profit_per_unit": 5.22, "purchase_cost": 5.2, "shipping_cost": 4.1,
    }


def test_backtest_keeps_experience_and_excludes_retrospective_unverified_forecast(tmp_path):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    project = _review_candidate(store)
    project = store.update(project["project_id"], {"sections": _complete_sections()})
    project = store.evaluate(project["project_id"])
    project = store.add_execution_record(project["project_id"], {
        "type": "LAUNCH", "request_id": "launch-fixture", "occurred_at": "2026-01-01T00:00:00Z",
    })
    project = store.add_review(project["project_id"], {
        "launch_id": project["execution_records"][-1]["launch_id"], "horizon_days": 30, "request_id": "review-fixture",
        "actual": _review_actual(),
        "failure_reasons": ["广告成本偏高", "供应商交期延误"],
    })
    assert project["reviews"][0]["completed"] is True
    report = build_candidate_backtest([project])
    assert report["category_profit_margin_mae"] == {}
    assert report["by_horizon"]["30"]["learning_project_count"] == 0
    assert report["experience_tags"][0]["count"] == 1
    assert report["weight_calibration"]["eligible"] is False
    assert report["weight_calibration"]["mode"] == "recommendation_only"
