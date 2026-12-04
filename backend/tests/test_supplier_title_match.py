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
    ("保温杯", "Macmini M4散热底座", "neutral"),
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
