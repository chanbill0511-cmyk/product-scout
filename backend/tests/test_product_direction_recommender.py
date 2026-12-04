"""Evidence-fused product direction recommender tests."""

from app.services.product_direction_recommender import build_evidence_fused_directions


def test_direction_recommender_fuses_traffic_competition_and_reviews():
    directions = build_evidence_fused_directions(
        keyword="neck fan",
        category="electronics",
        target_price=29.99,
        keyword_signal={
            "opportunity_matrix": {"items": []},
        },
        competition_evidence={
            "status": "present",
            "source": "real_competitor_csv",
            "review_barrier": {"median": 180, "level": "LOW"},
            "low_review_ratio": 0.35,
            "brand_hhi": 900,
            "market_capacity": {
                "entry_window": "OPEN",
                "price_band": {"min": 19.99, "median": 27.99, "max": 39.99},
            },
        },
        competitor_record={
            "source": "import_center.csv",
            "traffic_keywords": [
                {
                    "keyword": "rechargeable neck fan quiet",
                    "search_volume": 12500,
                    "click_share": 0.2,
                    "conversion_share": 0.12,
                    "reason_codes": ["REAL_TRAFFIC_KEYWORD", "REAL_LONG_TAIL"],
                }
            ],
            "competitors": [{"asin": "B0A1", "price": 29.99, "review_count": 120}],
        },
        review_signal={
            "status": "present",
            "source": "import_center.review_csv",
            "sentiment_risk": "MEDIUM",
            "score_adjustment": 6,
            "top_negative_terms": [
                {"term": "noise", "count": 8},
                {"term": "battery", "count": 5},
            ],
        },
        supply_result={
            "status": "present",
            "source": "real",
            "data": {
                "selected_supplier": {"name": "Factory A", "price_rmb": 12, "quality_score": 84},
                "cost_breakdown": {"profit_margin_pct": 28.5},
            },
        },
        risk_result={"source": "real", "risk_gate": "PASS"},
    )

    top = directions[0]
    assert top["keyword"] == "rechargeable neck fan quiet"
    assert top["source_mix"]["traffic"] == "real"
    assert top["source_mix"]["reviews"] == "real"
    assert top["evidence_strength"] >= 90
    assert top["recommendation"] == "TEST_SAMPLE"
    assert any("低噪" in hook for hook in top["differentiation_hooks"])
    assert any("续航" in spec or "充电" in spec for spec in top["product_spec_hypothesis"])
    assert any("真实搜索量 12500" in item for item in top["evidence"])


def test_direction_recommender_downgrades_when_evidence_is_missing():
    directions = build_evidence_fused_directions(
        keyword="neck fan",
        category="electronics",
        competition_evidence={"status": "missing", "source": "missing"},
        review_signal={"status": "missing"},
        supply_result={"status": "missing"},
        risk_result={"source": "mock", "risk_gate": "NEEDS_REVIEW"},
    )

    top = directions[0]
    assert top["recommendation"] == "NEEDS_DATA"
    assert top["evidence_strength"] < 55
    assert top["source_mix"]["reviews"] == "missing"
    assert "导入真实流量词 CSV，验证该方向需求" in top["validation_actions"]
    assert any("风险" in item for item in top["risk_notes"])
