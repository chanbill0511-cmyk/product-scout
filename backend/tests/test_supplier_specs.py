"""Legacy detail snapshots must not turn platform notices into product facts."""
from copy import deepcopy

from app.integrations.supplier_fetcher import SupplierFetcher, _product_specs


def test_legacy_detail_boilerplate_is_not_a_product_specification():
    specs = [
        {"name": "划线价格", "value": "指商家自营销活动场景下的商品价格，并非原价，仅供参考。"},
        {"name": "未划线价格", "value": "商品在1688平台上由商家自行设置的销售标价。"},
        {"name": " 同 款： ", "value": "指商品名称等多维度要素具有高度的相似性，但不视为二者具有完全相同的品牌。"},
        {"name": "材质", "value": "铝合金"},
    ]
    raw = {"products": [{"offer_id": "1013398655447", "title": "Mac mini 散热底座", "specs": specs}]}
    before = deepcopy(raw)
    result = SupplierFetcher()._convert_scraper_result("Macmini m4 散热", raw)
    assert result.suppliers[0].specs == [{"name": "材质", "value": "铝合金"}]
    assert raw == before


def test_long_specs_and_legitimate_same_style_and_price_attributes_survive():
    specs = [
        {"name": "同款", "value": "M4 Pro"},
        {"name": "适用型号", "value": ("Mac mini M4 / M4 Pro; " * 12).strip()},
        {"name": "参考价格", "value": "19.8 元"},
        {"name": "同款", "value": "具有高度的相似性"},
    ]
    assert _product_specs(specs) == specs


def test_malformed_specs_are_unknown_and_legacy_mapping_is_supported():
    assert _product_specs(None) == []
    assert _product_specs([None, {}, {"name": "", "value": "a"}, {"name": "a", "value": None}]) == []
    assert _product_specs({"材质": "铝合金", "未 划 线 价：": "仅供参考"}) == [{"name": "材质", "value": "铝合金"}]
