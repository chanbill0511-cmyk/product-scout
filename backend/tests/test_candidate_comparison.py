"""Comparison respects saved scope, live eligibility and units without writes."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from app.api.v1 import comparison
from app.main import app
from app.services.candidate_comparison_service import build_candidate_comparison
from app.services.candidate_project_service import CandidateProjectStore, project_evidence_scope

NOW = datetime(2026, 11, 8, 6, tzinfo=timezone.utc)


def plan(identity="one", **cost_changes):
    project = {
        "project_id": identity, "name": identity, "revision": 4, "keyword": "bottle", "category": "general",
        "target_market": "US", "source_1688_url": "", "asin": "",
        "sales_unit": {"label": "Retail Pack", "units_per_sale": 2},
        "source": None, "variant": {"name": "500ml"}, "workflow_stage": "COLLECTED", "user_decision": None,
        "system_assessment": {
            "decision": "BLOCKED", "readiness_gaps": [{"key": "hard_blocker", "status": "failed", "label": "Risk"}],
            "evidence_gate": {"checks": {"formal_cost": {"status": "passed"}, "cost_freshness": {"status": "passed"}}},
        },
        "sections": {"supply_chain": {}},
    }
    project["sections"]["cost"] = {
        "scope": project_evidence_scope(project), "calculated_at": NOW.isoformat(), "calculation_version": "test-v1",
        "fee_version": "product-specific-" + identity,
        "fee_version_meta": {
            "currency": "USD", "verification": "user_confirmed_inputs", "last_verified_at": NOW.isoformat(),
            "source_reference": "Reviewed source " + identity,
        },
        "data_policy": {"mode": "confirmed_inputs", "is_scoring_eligible": True, "assumptions": [
            {"field":"monthly_units","value":100,"provided":True,"reviewed":True,"source_type":"INFERRED"},
        ]},
        "inputs_snapshot": {"currency": "USD", "order_units": 10, "moq": 5},
        "scenarios": {
            "base": {"profit_margin_pct": 0, "net_profit_per_unit": 0},
            "pessimistic": {"profit_margin_pct": -5},
        },
        "first_order": {"capital_required": 100, "minimum_capital_required": 60, "budget": 0, "budget_shortfall": 100},
        **cost_changes,
    }
    return project


def compare(*projects):
    return build_candidate_comparison(list(projects), as_of=NOW)


def test_readonly_alignment_preserves_zero_and_does_not_select_a_winner():
    left, right = plan(), plan("two")
    right["sections"]["cost"]["calculated_at"] = (NOW - timedelta(milliseconds=1)).isoformat()
    right["sales_unit"]["label"] = "  ＲＥＴＡＩＬ　ＰＡＣＫ "
    before = deepcopy([left, right])
    result = compare(left, right)
    assert result["comparability"]["status"] == "aligned"
    assert result["comparability"]["differences"] == []
    assert result["items"][0]["economics"]["net_profit_per_unit"] == 0
    assert result["items"][0]["economics"]["base_margin_pct"] == 0
    assert result["items"][0]["economics"]["budget"] == 0
    assert result["items"][0]["economics"]["pessimistic_margin_pct"] == -5
    assert result["items"][0]["economics"]["status"] == "confirmed_current"
    assert result["items"][0]["system_decision"] == "BLOCKED"
    assert result["items"][0]["readiness_gaps"][0]["key"] == "hard_blocker"
    assert result["items"][0]["economics"]["fee_version"] != result["items"][1]["economics"]["fee_version"]
    assert result["items"][0]["economics"]["fee_source_reference"] == "Reviewed source one"
    assert "best" not in json.dumps(result)
    assert [left, right] == before
    result["items"][0]["economics"]["assumptions"][0]["value"] = 999
    assert left["sections"]["cost"]["data_policy"]["assumptions"][0]["value"] == 100


@pytest.mark.parametrize("mutation,code", [
    ("sales_unit", "SALES_UNIT_DIFFERENT"), ("quantity", "ORDER_UNITS_DIFFERENT"),
    ("fee_method", "FEE_METHOD_DIFFERENT"), ("algorithm", "CALCULATION_VERSION_DIFFERENT"),
    ("date", "CALCULATION_DATE_DIFFERENT"), ("currency", "CURRENCY_DIFFERENT"),
])
def test_different_basis_is_explicit_and_never_silently_converted(mutation, code):
    left, right = plan(), plan("two")
    cost = right["sections"]["cost"]
    if mutation == "sales_unit":
        right["sales_unit"]["units_per_sale"] = 4
    elif mutation == "quantity":
        cost["inputs_snapshot"]["order_units"] = 20
    elif mutation == "fee_method":
        cost["fee_version_meta"]["verification"] = "reference_only"
        right["system_assessment"]["evidence_gate"]["checks"]["formal_cost"]["status"] = "failed"
    elif mutation == "algorithm":
        cost["calculation_version"] = "another-version"
    elif mutation == "date":
        cost["calculated_at"] = (NOW - timedelta(days=1)).isoformat()
    elif mutation == "currency":
        cost["inputs_snapshot"]["currency"] = "EUR"
    result = compare(left, right)
    assert result["comparability"]["status"] == "mixed_basis"
    assert code in {difference["code"] for difference in result["comparability"]["differences"]}
    assert result["items"][1]["economics"]["capital_required"] == 100
    if mutation == "currency":
        assert result["items"][1]["economics"]["currency"] == "EUR"
        assert result["items"][1]["economics"]["status"] == "scenario"


def test_missing_original_quantity_is_not_replaced_with_moq_or_assessed_quantity():
    project = plan()
    project["sections"]["cost"]["inputs_snapshot"]["order_units"] = None
    project["sections"]["cost"]["first_order"]["assessed_order_units"] = 5
    result = compare(plan("other"), project)
    assert result["comparability"]["status"] == "insufficient"
    assert result["items"][1]["economics"]["order_units"] is None
    assert result["items"][1]["economics"]["moq"] == 5


def test_scope_change_exposes_saved_plan_as_historical_only():
    project = plan()
    project["keyword"] = "changed product"
    result = compare(plan("other"), project)
    assert result["items"][1]["economics"]["status"] == "wrong_scope"
    assert result["comparability"]["status"] == "insufficient"
    assert result["items"][1]["economics"]["capital_required"] == 100


@pytest.mark.parametrize("field,days", [("calculated_at", 31), ("fee", 31), ("calculated_at", -1), ("fx", 31)])
def test_expired_or_future_saved_dates_do_not_reuse_stored_policy_eligibility(field, days):
    project = plan()
    date = (NOW - timedelta(days=days)).isoformat()
    if field == "fee":
        project["sections"]["cost"]["fee_version_meta"]["last_verified_at"] = date
    elif field == "fx":
        project["sections"]["cost"]["inputs_snapshot"]["fx_context"] = {"captured_at": date}
    else:
        project["sections"]["cost"][field] = date
    result = compare(plan("other"), project)
    assert result["items"][1]["economics"]["status"] == "stale"
    assert result["comparability"]["status"] == "mixed_basis"


def test_current_gate_failure_overrules_stored_formal_flag():
    project = plan()
    project["system_assessment"]["evidence_gate"]["checks"]["formal_cost"]["status"] = "failed"
    result = compare(plan("other"), project)
    assert result["items"][1]["economics"]["status"] == "scenario"
    assert result["comparability"]["status"] == "mixed_basis"


def test_no_calculation_and_bad_numeric_values_remain_unknown():
    missing = plan("missing", scenarios={})
    bad = plan("bad")
    bad["sections"]["cost"]["scenarios"]["base"]["net_profit_per_unit"] = "not a number"
    bad["sections"]["cost"]["scenarios"]["base"]["profit_margin_pct"] = float("nan")
    bad["sections"]["cost"]["first_order"]["budget"] = None
    result = compare(missing, bad)
    assert result["items"][0]["economics"]["status"] == "missing"
    assert result["items"][1]["economics"]["net_profit_per_unit"] is None
    assert result["items"][1]["economics"]["base_margin_pct"] is None
    assert result["items"][1]["economics"]["budget"] is None
    assert result["comparability"]["status"] == "insufficient"


async def test_http_comparison_is_stable_read_only_and_unknown_ids_are_not_omitted(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(comparison, "candidate_project_store", store)
    projects = [store.create({"keyword": "comparison fixture " + str(index)}) for index in range(5)]
    with store.db.read() as tx:
        before = [(document.id, document.revision, document.payload) for document in tx.list("candidates")]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        ids = [project["project_id"] for project in projects]
        for _ in range(2):
            result = await client.get("/api/v1/comparison/candidates", params={"project_ids": ",".join(ids)})
            assert result.status_code == 200, result.text
            data = result.json()["data"]
            assert [item["project_id"] for item in data["items"]] == ids
            assert data["comparability"]["status"] == "insufficient"
        deduped = await client.get("/api/v1/comparison/candidates", params={"project_ids": ",".join([ids[1], ids[0], ids[1]])})
        assert [item["project_id"] for item in deduped.json()["data"]["items"]] == [ids[1], ids[0]]
        for invalid in (ids[0], ",".join(ids + ["sixth"]), ids[0] + ",", ",".join([ids[0], ids[0]])):
            response = await client.get("/api/v1/comparison/candidates", params={"project_ids": invalid})
            assert response.status_code == 422
        response = await client.get("/api/v1/comparison/candidates", params={"project_ids": ids[0] + ",unknown"})
        assert response.status_code == 404
        assert response.json()["detail"]["project_ids"] == ["unknown"]
    with store.db.read() as tx:
        after = [(document.id, document.revision, document.payload) for document in tx.list("candidates")]
    assert after == before


async def test_real_candidate_reader_recomputes_stale_gate_without_writing(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(comparison, "candidate_project_store", store)
    project = store.create({"keyword": "stale saved plan"})
    fixture = plan()
    cost = fixture["sections"]["cost"]
    cost["scope"] = project_evidence_scope(project)
    cost["calculated_at"] = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    cost["fee_version_meta"]["last_verified_at"] = cost["calculated_at"]
    updated = store.update(project["project_id"], {"sections": {"cost": cost}}, expected_revision=project["revision"])
    other = store.create({"keyword": "another plan"})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/comparison/candidates", params={"project_ids": project["project_id"] + "," + other["project_id"]})
        assert response.status_code == 200, response.text
        assert response.json()["data"]["items"][0]["economics"]["status"] == "stale"
        assert store.get(project["project_id"])["revision"] == updated["revision"]
