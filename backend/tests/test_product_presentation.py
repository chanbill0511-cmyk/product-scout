from app.integrations.sp_api import SPAPIClient
from app.services.market_opportunity_service import MarketOpportunityStore
from app.services.product_presentation import AMAZON_US, catalog_product_image

PHOTO = "https://m.media-amazon.com/images/I/reference.jpg"
ASIN = "B012345678"


def catalog_item():
    return {"asin": ASIN, "images": [
        {"marketplaceId": "other", "images": [{"variant": "MAIN", "link": "https://m.media-amazon.com/images/I/foreign.jpg"}]},
        {"marketplaceId": AMAZON_US, "images": [
            {"variant": "MAIN", "link": "data:image/png,placeholder"},
            {"variant": "PT01", "link": PHOTO},
        ]},
    ]}


def test_catalog_fallback_prefers_a_real_same_market_image():
    item = catalog_item()
    assert catalog_product_image(item) == PHOTO
    assert SPAPIClient()._parse_search_results({"items": [item]})[0]["image_url"] == PHOTO
    assert SPAPIClient()._parse_item_details({"items": [item]})[0]["image_url"] == PHOTO


def test_recent_opportunity_reads_image_from_legacy_raw_catalog_and_keeps_name(tmp_path):
    store = MarketOpportunityStore(tmp_path / "selection.sqlite3")
    opportunity = store.create({"keyword": "desk fan", "name_zh": "桌面风扇"}, request_id="create")["opportunity"]
    identity = opportunity["opportunity_id"]
    assert opportunity["presentation"]["image"] is None
    result = {
        "snapshot_id": "catalog-1", "operation": "catalog_search", "scope": opportunity["research_scope"], "references": [],
        "components": {"catalog_search": {"last_success": {"payload": {"items": [catalog_item()]}}}},
    }
    current = store.attach_research_result(identity, result, expected_revision=opportunity["revision"])
    current = store.add_reference(identity, {"asin": ASIN}, expected_revision=current["revision"], request_id="reference")["opportunity"]
    assert current["references"][0].get("main_image_url") is None
    row = store.list_opportunities()[0]
    assert row["presentation"]["name_zh"] == "桌面风扇"
    assert row["presentation"]["image"]["url"] == PHOTO
    assert store.get(identity)["research_results"][0] == result
    changed = store.update(identity, {"keyword": "track lighting"}, expected_revision=current["revision"])["opportunity"]
    assert changed["presentation"]["image"] is None
