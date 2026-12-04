import pytest

from app.api.v1 import niche_finder
from app.api.v1.categories import get_amazon_categories
from app.api.v1.competition import analyze_competitor_categories
from app.api.v1.export import _category_filter_values
from app.services.competition_service import CompetitorInput
from app.services.amazon_category_taxonomy import flatten_category_options, normalize_cost_category
from app.services.cost_engine import CostEngine
from app.services.niche_ai_service import _enrich_candidate


def test_category_options_include_bilingual_multilevel_home_kitchen():
    options = flatten_category_options()
    kitchen = next(item for item in options if item["id"] == "kitchen_dining")

    assert kitchen["label"] == "Kitchen & Dining"
    assert kitchen["label_zh"] == "厨房与餐厨"
    assert kitchen["path"] == ["Home & Kitchen", "Kitchen & Dining"]
    assert kitchen["path_zh"] == ["家居与厨房", "厨房与餐厨"]
    assert "food_contact" in kitchen["selection_tags"]


def test_niche_candidate_carries_category_context_and_selection_tags():
    item = _enrich_candidate(
        {
            "keyword": "portable blender",
            "category": "kitchen",
            "search_volume": 12000,
            "avg_price": 25,
            "competition": "low",
            "margin": 35,
            "growth": 12,
        },
        source="mock",
        confidence=0.4,
    )

    assert item["category"] == "kitchen_dining"
    assert item["category_context"]["amazon_category_path"] == ["Home & Kitchen", "Kitchen & Dining"]
    assert item["category_context"]["amazon_category_path_zh"] == ["家居与厨房", "厨房与餐厨"]
    assert "food_contact" in item["selection_tags"]


def test_parent_category_filter_includes_child_category():
    child = _enrich_candidate({"keyword": "portable blender", "category": "kitchen_dining"}, "mock", 0.3)

    filtered = niche_finder._filter_niches(
        [child],
        category="home_kitchen",
        min_price=0,
        max_price=999,
        max_competition="high",
        niche_level="",
    )

    assert filtered == [child]


def test_selection_tag_filter_uses_category_dimensions():
    kitchen = _enrich_candidate({"keyword": "portable blender", "category": "kitchen_dining"}, "mock", 0.3)
    office = _enrich_candidate({"keyword": "desk organizer", "category": "office_products"}, "mock", 0.3)

    filtered = niche_finder._filter_niches(
        [kitchen, office],
        category="",
        min_price=0,
        max_price=999,
        max_competition="high",
        niche_level="",
        selection_tag="food_contact",
    )

    assert filtered == [kitchen]


@pytest.mark.asyncio
async def test_niche_categories_endpoint_returns_dimensions():
    response = await niche_finder.get_niche_categories()

    assert response.source == "real"
    assert any(item["id"] == "home_kitchen" for item in response.data["categories"])
    assert any(item["id"] == "repeat_purchase" for item in response.data["selection_dimensions"])


@pytest.mark.asyncio
async def test_global_categories_endpoint_matches_niche_categories():
    response = await get_amazon_categories()

    assert response.source == "real"
    assert any(item["id"] == "kitchen_dining" for item in response.data["categories"])
    assert any(item["id"] == "food_contact" for item in response.data["selection_dimensions"])


def test_cost_category_normalizes_second_level_amazon_category():
    assert normalize_cost_category("kitchen_dining") == "kitchen"
    assert normalize_cost_category("pet_food") == "pet"
    assert CostEngine.calculate_referral_fee(100, "power_tools") == 12


def test_export_category_filter_keeps_legacy_and_child_values():
    values = set(_category_filter_values("home_kitchen"))

    assert "home_kitchen" in values
    assert "kitchen_dining" in values
    assert "kitchen" in values
    assert "home" in values


@pytest.mark.asyncio
async def test_category_matrix_returns_estimated_rows_without_claiming_real_data():
    response = await niche_finder.category_matrix(seed="portable blender", parent_category="home_kitchen")

    assert response.success is True
    assert response.source == "estimated"
    assert response.data["evidence_status"] == "estimated_only"
    assert "CATEGORY_MATRIX_ESTIMATED_NO_REAL_COMPETITOR_DATA" in response.data["warnings"]
    assert response.data["confidence_cap"] == 0.45
    assert response.data["matrix"]
    first = response.data["matrix"][0]
    assert first["category_id"]
    assert first["category_label_zh"]
    assert "category_modifiers" in first


def test_competitor_category_mismatch_compares_against_selected_category():
    competitors = [
        CompetitorInput(asin=f"B0{i}", title="dog bowl", brand=f"Brand{i}", price=20, rating=4.4, review_count=500, category_path="Pet Supplies > Dogs > Feeding Supplies")
        for i in range(7)
    ] + [
        CompetitorInput(asin=f"C0{i}", title="kitchen bowl", brand=f"Other{i}", price=18, rating=4.2, review_count=200, category_path="Home & Kitchen > Kitchen & Dining")
        for i in range(3)
    ]

    analysis = analyze_competitor_categories(competitors, selected_category="kitchen_dining")

    assert analysis["category_paths_found"] is True
    assert analysis["top_category"] == "Pet Supplies > Dogs > Feeding Supplies"
    assert analysis["top_category_pct"] == 70
    assert analysis["selected_category_path"] == "Home & Kitchen > Kitchen & Dining"
    assert analysis["selected_matches_top_category"] is False
    assert analysis["mismatch_detected"] is True


def test_competitor_category_no_mismatch_when_selected_category_matches():
    competitors = [
        CompetitorInput(asin=f"B0{i}", title="kitchen bowl", brand=f"Brand{i}", price=20, rating=4.4, review_count=500, category_path="Home & Kitchen > Kitchen & Dining")
        for i in range(10)
    ]

    analysis = analyze_competitor_categories(competitors, selected_category="kitchen_dining")

    assert analysis["category_paths_found"] is True
    assert analysis["top_category_pct"] == 100
    assert analysis["selected_matches_top_category"] is True
    assert analysis["mismatch_detected"] is False
