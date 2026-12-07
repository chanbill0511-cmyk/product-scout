from copy import deepcopy

import pytest

from app.services.supplier_title_match import title_match, annotate_title_matches


@pytest.mark.parametrize("query,title,tier", [
    ("Macmini m4 散热", "适用苹果macmini M4 ProM6便捷开机底座防尘散热支架", "boundary"),
    ("Macmini m4 散热", "Macmini M4 Pro散热底座", "boundary"),
    ("Macmini m4 散热", "适用于Macmini M4/M4 Pro铝合金散热支架", "core"),
    ("Macmini m4 散热", "Applemacminim4 散热底座", "core"),
    ("Macmini m4散热", "Ｍａｃ　ｍｉｎｉ Ｍ４ 散热支架", "core"),
    ("Macmini m4 散热", "Macmini4M5散热底座", "boundary"),
    ("Macmini m4 散热", "Pro4Macmini散热底座", "boundary"),
    ("Macmini m4 散热", "Macmini M40散热底座", "boundary"),
    ("Macmini m4 散热", "MacBook M4笔记本散热包", "weak"),
    ("Macmini m4 散热", "Macmini M4 USB扩展坞", "boundary"),
    ("Macmini m4 散热", "Macmini M4散热风扇", "core"),
    ("Mac mini M4 散热底座", "Macmini M4散热风扇", "boundary"),
    ("Mac mini M4 散热底座", "Macmini M4通风支架", "core"),
    ("Mac mini M4 Pro 散热", "Macmini M4散热底座", "boundary"),
    ("Mac mini M4 Pro 散热", "Macmini M4 Pro散热底座", "core"),
    ("Mac mini 散热", "Macmini M2散热底座", "core"),
    ("Mac mini M2 散热", "Macmini M2散热底座", "neutral"),
    ("保温杯", "Macmini M4散热底座", "weak"),
])
def test_title_rules_are_conservative_and_do_not_guess_compatibility(query, title, tier):
    result = title_match(query, title)
    assert result["tier"] == tier
    assert result["source_type"] == "DERIVED" and result["basis"] == "title_only"


def test_annotation_keeps_all_records_in_original_order_and_does_not_change_quality_gate():
    payload = {
        "keyword": "Macmini m4 散热",
        "results": [{"offer_id": "1", "description": "MacBook M4散热包"},
                    {"offer_id": "2", "description": "Macmini M4散热支架"}],
        "quality_gate": {"passed": False},
    }
    original = deepcopy(payload)
    result = annotate_title_matches(payload)
    assert [x["offer_id"] for x in result["results"]] == ["1", "2"]
    assert [x["description"] for x in result["results"]] == [x["description"] for x in original["results"]]
    assert result["quality_gate"] == original["quality_gate"]
    assert result["title_match_summary"]["total"] == 2
    assert result["title_match_summary"]["core"] == 1 and result["title_match_summary"]["weak"] == 1


def test_generic_specs_normalize_dimensions_and_do_not_promote_conflicting_detail():
    query = "硅胶保鲜袋 500ml 3件套"
    title = "厨房硅胶保鲜袋 0.5升 3件装"
    assert title_match(query, title)["tier"] == "core"
    assert title_match(query, "硅胶保鲜袋 500ml")["tier"] == "boundary"
    assert title_match(query, "硅胶保鲜盒 500ml 3件套")["tier"] == "weak"
    result = title_match(query, title, [{"name": "材质", "value": "玻璃"}, {"name": "容量", "value": "300ml"}])
    assert result["tier"] == "weak" and len(result["conflicts"]) == 2
    assert result["basis"] == "title_and_specs"
    assert len(result["checks"]) == 5
    assert title_match("10cm 不锈钢收纳架", "不锈钢收纳架 100mm")["tier"] == "core"
    assert title_match("宠物硅胶刷", "厨房硅胶刷")["tier"] == "boundary"
    assert title_match("不明确的文字", "不明确的文字")["tier"] == "neutral"


@pytest.mark.parametrize("query, title, detail", [
    ("硅藻土吸水垫", "硅藻泥吸水垫", {"材质": "硅胶"}),
    ("竹制台面式刀架", "台面款竹制刀架", {"材质": "松木"}),
    ("竹制台面式刀架", "台面式竹制刀架", {"形态": "抽屉内斜插刀架"}),
])
def test_material_and_form_conflicts_cannot_be_core(query, title, detail):
    assert title_match(query, title)["tier"] == "core"
    assert title_match(query, title, detail)["tier"] == "weak"


@pytest.mark.parametrize("query, title, expected", [
    ("桌下理线槽", "桌下理线槽免打孔", "core"),
    ("桌下理线槽", "工业电缆桥架", "weak"),
    ("桌下理线槽", "工业塑料走线管", "weak"),
    ("调料抽屉收纳盒", "调味料抽屉收纳盒", "core"),
    ("调料抽屉收纳盒", "刀叉盘餐具收纳盒", "weak"),
    ("调料抽屉收纳盒", "壁挂式调味盒", "weak"),
    ("竹制四层调料架", "竹制4层调味架", "core"),
])
def test_sourcing_workbench_examples(query, title, expected):
    assert title_match(query, title)["tier"] == expected


def test_title_cannot_outweigh_material_and_use_conflicts_in_spice_rack_attributes():
    result = title_match("竹制四层抽屉调料架", "竹制四层抽屉调料架",
                         {"材质": "松木", "品名": "刀叉抽屉收纳盒", "安装方式": "桌面式"})
    assert result["tier"] == "weak"
    assert any("松木" in reason for reason in result["conflicts"])
    assert any("刀叉" in reason for reason in result["conflicts"])
    assert any("台面式" in reason for reason in result["conflicts"])
