from datetime import datetime, timedelta, timezone
from importlib import import_module

import httpx
import pytest

from app.api.v1 import candidates, profit_calc
from app.main import app
from app.schemas.profit import REVIEW_FIELDS
from app.services import competitor_evidence_store, decision_run_service, evidence_service
from app.services.candidate_project_service import CandidateProjectStore
from app.services.fee_version_service import FeeVersionStore


def timestamp(days_ago=0):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


@pytest.fixture
async def client(tmp_path, monkeypatch):
    store = CandidateProjectStore(tmp_path / "candidates.sqlite3")
    monkeypatch.setattr(import_module("app.api.v1.import"), "IMPORT_ARCHIVE_DIR", tmp_path / "import_archives")
    monkeypatch.setattr(candidates, "candidate_project_store", store)
    monkeypatch.setattr(profit_calc, "fee_version_store", FeeVersionStore(tmp_path / "fees.json"))
    monkeypatch.setattr(evidence_service.evidence_store, "path", tmp_path / "evidence.jsonl")
    monkeypatch.setattr(evidence_service.evidence_store, "_memory", [])
    # API aliases and default helper arguments hold this same store instance.
    monkeypatch.setattr(decision_run_service.decision_run_store, "path", tmp_path / "decision_runs.jsonl")
    monkeypatch.setattr(decision_run_service.decision_run_store, "_memory", [])
    monkeypatch.setattr(competitor_evidence_store, "_MEMORY_STORE", {})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as session:
        yield session


async def revision_header(client, path):
    project_path = "/".join(path.split("/")[:5])
    project = (await client.get(project_path)).json()["data"]
    return {"If-Match": str(project["revision"])}


async def post(client, path, payload):
    headers = await revision_header(client, path) if path.startswith("/api/v1/candidates/") and path != "/api/v1/candidates/from-1688" else {}
    response = await client.post(path, json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def create_project(client):
    created = await post(client, "/api/v1/candidates/from-1688", {
        "marketplace": "US", "keyword": "decision gate fixture", "category": "general",
        "source": {"kind": "OFFER_URL", "url": "https://detail.1688.com/offer/123456.html"},
        "variant": {"name": "Black, 500mL", "attributes": {"material": "glass"}},
        "sales_unit": {"label": "retail pack", "units_per_sale": 2},
    })
    project = created["project"]
    return f"/api/v1/candidates/{project['project_id']}", project


def reviewed_demand(**overrides):
    return {
        "source": "MANUAL", "data_mode": "observed",
        "reference": "Merchant demand report dated today", "captured_at": timestamp(),
        "marketplace": "US", "keyword": "decision gate fixture",
        "observations": {
            "summary": "Recorded the metric and inspected comparable listings.",
            "metric": "SEARCH_VOLUME", "value": 120, "period": "2026-10",
            "competition_sample_size": 5, "competition_observation": "Five comparable listings show a packaging gap.",
        },
        "limitations": "Five listing observations on one US search page only.",
        "review_reason": "Matched the metric keyword and compared product variants.",
        **overrides,
    }


def quote():
    return {
        "supplier_name": "Fixture supplier", "role": "PRIMARY", "match_confirmed": True,
        "quoted_price": 20, "quote_currency": "CNY", "quoted_at": timestamp(),
        "sku_id": "fixture-SKU", "quantity_min": 10, "freight_terms": "excluded", "quote_source": "supplier_written",
        "quote_reference": "Fixture quotation Q-001", "offer_id": "123456", "variant": "Black, 500mL",
        "quote_sales_unit": {"label": "retail pack", "units_per_sale": 2},
        "moq": 10, "reason": "Written supplier quote names the selected product and pack size.",
    }


def risk_checks(result="CLEARED"):
    return {
        "checks": {
            key: {"result": result, "reference": f"Project-specific {key} review evidence",
                  "reason": "Compared current listing, material and design scope."}
            for key in ("patent", "trademark", "compliance", "platform")
        },
    }


def confirmed_cost(quote_id, evidence_ids):
    body = {field: 0 for field in REVIEW_FIELDS}
    body.update({
        "product_cost": 3, "selling_price": 20, "shipping_cost": 2, "monthly_units": 100,
        "order_units": 10, "moq": 10, "budget": 200, "sample_units": 1, "sample_cost_total": 5,
        "category": "general", "marketplace": "US", "currency": "USD",
        "size_tier": "standard_small", "quote_id": quote_id, "evidence_ids": evidence_ids,
        "reviewed_assumptions": list(REVIEW_FIELDS),
        "fx_context": {
            "from_currency": "CNY", "to_currency": "USD", "rate": 0.15,
            "source_reference": "Fixture dated FX quote", "captured_at": timestamp(),
        },
        "confirmed_fees": {
            "fba_per_unit": 2, "storage_per_unit": 0.5, "referral_rate": 0.15,
            "referral_minimum_per_unit": 0, "other_per_unit": 0,
            "source": "Manually verified fee preview", "source_reference": "Fixture fee evidence A-001",
            "verified_at": timestamp(), "marketplace": "US", "currency": "USD",
            "category": "general", "size_tier": "standard_small",
        },
    })
    return body


async def import_traffic(client):
    response = await client.post("/api/v1/import/center/csv", data={
        "platform": "amazon", "marketplace": "US", "keyword": "decision gate fixture",
        "import_type": "traffic_keywords",
    }, files={"file": ("traffic.csv", "keyword,search_volume\ndecision gate fixture,120\n", "text/csv")})
    assert response.json()["success"]
    return (await competitor_evidence_store.load_competitor_evidence("decision gate fixture", marketplace="US"))["traffic_evidence_id"]


async def test_csv_import_keeps_decision_log_inside_fixture(client, tmp_path):
    import json

    await import_traffic(client)
    log_path = tmp_path / "decision_runs.jsonl"
    assert import_module("app.api.v1.import").decision_run_store.path == log_path
    rows = [json.loads(line) for line in log_path.read_text().splitlines() if line]
    assert len(rows) == 1
    assert rows[0]["keyword"] == "decision gate fixture"


@pytest.mark.parametrize(("case", "check", "decision"), [
    ("manual", None, "SAMPLE"),
    ("csv", "amazon_demand", "INSUFFICIENT_DATA"),
    ("no_demand", "amazon_demand", "INSUFFICIENT_DATA"),
    ("qualitative", "amazon_demand", "INSUFFICIENT_DATA"),
    ("zero_demand", "amazon_demand", "INSUFFICIENT_DATA"),
    ("no_competition", "amazon_gap_or_competition", "INSUFFICIENT_DATA"),
    ("no_quote", "supplier_match", "VALIDATE"),
    ("stale_quote", "supplier_freshness", "VALIDATE"),
    ("no_fx", "formal_cost", "VALIDATE"),
    ("wrong_fx", "formal_cost", "VALIDATE"),
    ("old_fx", "formal_cost", "VALIDATE"),
    ("no_fees", "formal_cost", "VALIDATE"),
    ("unknown_referral_minimum", "formal_cost", "VALIDATE"),
    ("unreviewed", "formal_cost", "VALIDATE"),
    ("no_order_quantity", "cash_pressure", "VALIDATE"),
    ("cash_shortfall", "cash_pressure", "VALIDATE"),
    ("no_risk", "risk_review", "VALIDATE"),
    ("unclear_risk", "risk_review", "VALIDATE"),
    ("blocked_risk", "hard_blocker", "BLOCKED"),
    ("negative_profit", "hard_blocker", "BLOCKED"),
    ("pessimistic_loss", "pessimistic_profit", "WATCH"),
])
async def test_no_api_candidate_evidence_gate(client, case, check, decision):
    path, _ = await create_project(client)
    refs = []
    if case != "no_demand":
        body = reviewed_demand()
        if case == "csv":
            body.update(source="CSV", evidence_id=await import_traffic(client))
        if case == "qualitative":
            body["observations"] = {"summary": "Sampled listings with no reliable quantitative metric."}
        if case == "zero_demand":
            body["observations"]["value"] = 0
        if case == "no_competition":
            body["observations"]["competition_observation"] = ""
        project = await post(client, path + "/demand-evidence", body)
        saved = project["sections"]["market"]["demand_bundles"][-1]
        refs.append(saved["bundle_id"])
        if case == "csv":
            assert saved["data_mode"] == "unknown"
            assert saved["source_type"] == "UNKNOWN"
            assert project["sections"]["market"]["demand_evidence"]["is_scoring_eligible"] is False

    if case != "no_risk":
        checklist = risk_checks()
        if case in {"unclear_risk", "blocked_risk"}:
            checklist["checks"]["compliance"]["result"] = "NEEDS_REVIEW" if case == "unclear_risk" else "BLOCKED"
        project = await post(client, path + "/risk-review", checklist)
        refs.append(project["sections"]["risk"]["manual_reviews"][-1]["review_id"])

    quote_id = None
    if case != "no_quote":
        quotation = quote()
        if case == "stale_quote":
            quotation["quoted_at"] = timestamp(31)
        project = await post(client, path + "/supplier-confirmations", quotation)
        quote_id = project["sections"]["supply_chain"]["supplier_confirmations"][-1]["quote_id"]
        assert quote_id

    payload = confirmed_cost(quote_id, refs)
    if case == "no_fx":
        payload.pop("fx_context")
    if case == "wrong_fx":
        payload["fx_context"]["rate"] = 0.2
    if case == "old_fx":
        payload["fx_context"]["captured_at"] = timestamp(31)
    if case == "no_fees":
        payload.pop("confirmed_fees")
    if case == "unknown_referral_minimum":
        payload["confirmed_fees"].pop("referral_minimum_per_unit")
    if case == "unreviewed":
        payload["reviewed_assumptions"].remove("ad_spend_ratio")
    if case == "no_order_quantity":
        payload.pop("order_units")
    if case == "cash_shortfall":
        payload["budget"] = 50
    if case == "negative_profit":
        payload["selling_price"] = 1
    if case == "pessimistic_loss":
        payload["selling_price"] = 10

    result = await post(client, path + "/profit-scenarios", payload)
    project = result["project"]
    cost = project["sections"]["cost"]
    assessment = project["system_assessment"]
    gate = assessment["evidence_gate"]
    assert not project["amazon_official"]["api_snapshots"]
    assert not project["amazon_official"]["opportunity_explorer_snapshots"]
    assert assessment["decision"] == decision
    assert gate["passed"] is (check is None), gate
    if check:
        assert gate["checks"][check]["status"] != "passed", gate
    assert project["status"] == assessment["decision"]
    for field in ("selling_price", "monthly_units", "ad_ratio", "return_rate", "shipping_cost", "tax_tariff"):
        assert cost[field]["fact_kind"] == "ASSUMPTION"
        assert cost[field]["source_type"] == "INFERRED"
        assert cost[field]["is_scoring_eligible"] is False
    assert cost["data_policy"] == result["calculation"]["data_policy"]

    if case in {"manual", "pessimistic_loss"}:
        sheet = (await client.get(path + "/decision-sheet")).json()["data"]
        assert "cost.售价" in assessment["missing_fields"]
        assert sheet["assessment"]["readiness_gaps"] == assessment["readiness_gaps"]
        assert sheet["assessment"]["next_actions"] == assessment["next_actions"]
        assert sheet["market"]["demand_evidence"]["unit"] == "searches"
        if case == "manual":
            assert assessment["readiness_gaps"] == []
            assert sheet["assessment"]["missing_fields"] == []
            assert assessment["next_actions"] == ["安排打样并记录验收清单"]
        else:
            [gap] = assessment["readiness_gaps"]
            assert gap["key"] == "pessimistic_profit" and gap["status"] == "failed"
            assert sheet["assessment"]["missing_fields"] == [gap["label"]]
            assert assessment["next_actions"] == [gap["next_action"]]


    if case == "manual":
        candidates.candidate_project_store.add_opportunity_explorer_snapshot(project["project_id"], {
            "snapshot_id": "official-positive-fixture", "marketplace": "US", "report_date": timestamp(),
            "metrics": {"search_volume": 500}, "unmet_demand": ["Packaging"],
        })
        changed = reviewed_demand()
        changed["observations"]["value"] = 0
        rechecked = await post(client, path + "/demand-evidence", changed)
        assert rechecked["status"] == "INSUFFICIENT_DATA"
        rechecked_gate = rechecked["system_assessment"]["evidence_gate"]
        assert rechecked_gate["checks"]["amazon_demand"]["status"] == "missing"
        assert rechecked_gate["active_demand_bundle_id"] == rechecked["sections"]["market"]["demand_bundles"][-1]["bundle_id"]
        changed_scope = (await client.patch(path, headers=await revision_header(client, path), json={"category": "home"})).json()["data"]
        scoped_gate = changed_scope["system_assessment"]["evidence_gate"]
        for key in ("amazon_demand", "risk_review", "supplier_match", "formal_cost"):
            assert scoped_gate["checks"][key]["status"] == "missing"
        assert scoped_gate["conflicts"] == []


async def test_user_decisions_and_actual_launch_never_replace_blocked_assessment(client):
    path, created = await create_project(client)
    assert created["workflow_stage"] == "COLLECTED"
    researched = await post(client, path + "/execution-records", {"type": "RESEARCH", "notes": "Compared listings."})
    assert researched["workflow_stage"] == "RESEARCH"
    inquired = await post(client, path + "/execution-records", {"type": "INQUIRY", "notes": "Asked for a quote."})
    assert inquired["workflow_stage"] == "INQUIRY"
    assert inquired["status"] == "INSUFFICIENT_DATA"
    blocked = await post(client, path + "/risk-review", risk_checks("BLOCKED"))
    assessment_id = blocked["system_assessment"]["assessment_id"]
    assert blocked["status"] == "BLOCKED"
    updated = await client.patch(path, headers=await revision_header(client, path), json={"user_decision": {"decision": "WATCH", "reason": "Wait for documents."}})
    updated = updated.json()["data"]
    assert updated["user_decision"]["assessment_id"] == assessment_id
    assert updated["overrides"][-1]["source"] == "patch"
    override = await post(client, path + "/overrides", {"decision": "REJECT", "reason": "Use a safer alternative."})
    assert override["overrides"][-1]["source"] == "override"
    assert override["overrides"][-1]["system_decision"] == "BLOCKED"
    await post(client, path + "/execution-records", {"type": "ORDER", "notes": "An order occurred."})
    launched = await post(client, path + "/execution-records", {"type": "LAUNCH", "request_id": "launch-fixture", "notes": "A listing was published."})
    assert launched["workflow_stage"] == "LAUNCHED"
    assert launched["user_decision"]["decision"] == "REJECT"
    assert launched["system_assessment"]["assessment_id"] == assessment_id
    assert launched["system_assessment"]["hard_blockers"]
    assert launched["status"] == "BLOCKED"
    for payload in (
        {"status": "SAMPLE"}, {"assessment": {}}, {"workflow_stage": "LAUNCHED"},
        {"sections": {"cost": {"data_policy": {"is_scoring_eligible": True}}}},
        {"user_decision": {"decision": "SAMPLE", "reason": " "}},
        {"user_decision": {"decision": "SAMPLE", "reason": "Try samples."}, "manual_decision": "WATCH"},
    ):
        assert (await client.patch(path, headers=await revision_header(client, path), json=payload)).status_code == 422
    saved = (await client.get(path)).json()["data"]
    assert len(saved["overrides"]) == 2
    assert saved["system_assessment"]["assessment_id"] == assessment_id


async def test_old_csv_cannot_be_rebound_as_fresh_and_foreign_ids_cannot_qualify(client, monkeypatch):
    path, _ = await create_project(client)
    monkeypatch.setattr(evidence_service, "now_iso", lambda: timestamp(31))
    stale_id = await import_traffic(client)
    body = reviewed_demand(source="CSV", evidence_id=stale_id)
    project = await post(client, path + "/demand-evidence", body)
    record = project["sections"]["market"]["demand_bundles"][-1]
    assert record["captured_at"] < body["captured_at"]
    assert record["observations"]["period_source"] == "USER_REVIEW"
    assert project["system_assessment"]["evidence_gate"]["checks"]["amazon_demand"]["status"] == "missing"

    mismatch = reviewed_demand(source="CSV", evidence_id=stale_id)
    mismatch["observations"]["value"] = 999
    assert (await client.post(path + "/demand-evidence", headers=await revision_header(client, path), json=mismatch)).status_code == 422

    quoted = await post(client, path + "/supplier-confirmations", quote())
    quote_id = quoted["sections"]["supply_chain"]["supplier_confirmations"][-1]["quote_id"]
    assert (await client.post(path + "/profit-scenarios", headers=await revision_header(client, path), json=confirmed_cost(quote_id, ["forged-id"]))).status_code == 422
    updated = (await client.patch(path, headers=await revision_header(client, path), json={"category": "home"})).json()["data"]
    assert updated["system_assessment"]["evidence_gate"]["checks"]["supplier_match"]["status"] == "missing"
    assert (await client.post(path + "/profit-scenarios", headers=await revision_header(client, path), json=confirmed_cost(quote_id, []))).status_code == 422


async def test_catalog_files_bind_to_candidate_and_drive_decision_sheet(client, tmp_path, monkeypatch):
    from app.services import candidate_project_service, market_import_service

    fixed_review_time = timestamp()
    monkeypatch.setattr(candidate_project_service, "_now_iso", lambda: fixed_review_time)
    catalog = market_import_service.MarketImportStore(
        candidates.candidate_project_store.path, archive_dir=tmp_path / "market_originals",
    )
    monkeypatch.setattr(market_import_service, "market_import_store", catalog)
    monkeypatch.setattr(import_module("app.api.v1.import"), "market_import_store", catalog)
    path, project = await create_project(client)
    keyword = project["keyword"]

    async def archive(
        csv, *, import_type="traffic_keywords", scoped_keyword=keyword, data_mode="observed", column_mapping=None,
    ):
        data = {
            "import_type": import_type, "keyword": scoped_keyword, "marketplace": "US", "report_date": timestamp(),
            "data_mode": data_mode, "source_reference": "Fixture Seller Central report with identified methodology",
        }
        if column_mapping:
            data["column_mapping"] = column_mapping
        response = await client.post(
            "/api/v1/import/market", files={"file": ("fixture.csv", csv, "text/csv")}, data=data,
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]["record"]

    traffic_csv = f"keyword,search_volume\n{keyword},120\n"
    preview = await client.post(
        "/api/v1/import/market/preview", files={"file": ("traffic.csv", traffic_csv, "text/csv")},
        data={"import_type": "traffic_keywords", "keyword": keyword, "marketplace": "US"},
    )
    assert preview.status_code == 200
    assert preview.json()["data"]["mapping"]["search_volume"] == "search_volume"
    traffic = await archive(traffic_csv)
    listing = await client.get("/api/v1/import/market", params={"keyword": keyword, "marketplace": "US"})
    assert [row["import_id"] for row in listing.json()["data"]["records"]] == [traffic["import_id"]]
    raw = await client.get(traffic["raw_download_url"])
    assert raw.content == traffic_csv.encode()
    [traffic_metric] = traffic["available_metrics"]
    assert traffic_metric["period"] is None
    assert traffic_metric["source_type"] == "OBSERVED"
    assert traffic_metric["is_scoring_eligible"] is True
    traffic_request = {
        "import_id": traffic["import_id"], "metric_id": traffic_metric["metric_id"],
        "review_reason": "Verified exact keyword against the US report.",
    }
    first = await post(client, path + "/market-import-bindings", traffic_request)
    assert first["system_assessment"]["evidence_gate"]["checks"]["amazon_demand"]["status"] == "missing"
    candidate = await post(client, path + "/market-import-bindings", {**traffic_request, "period": "October 2026"})
    traffic_binding = candidate["sections"]["market"]["market_import_bindings"][-1]
    assert traffic_binding["period_source"] == "USER_REVIEW"
    assert traffic_binding["metric"]["period"] is None
    assert catalog.get(traffic["import_id"]) == traffic
    assert candidate["system_assessment"]["evidence_gate"]["checks"]["amazon_demand"]["status"] == "passed"
    assert candidate["system_assessment"]["evidence_gate"]["checks"]["amazon_gap_or_competition"]["status"] == "missing"

    competition_csv = "asin,title,brand,price,rating,review_count\nB012345678,Glass bottle,Example,20,4.6,0\n"
    competitors = await archive(competition_csv, import_type="competition")
    candidate = await post(client, path + "/market-import-bindings", {
        "import_id": competitors["import_id"],
        "review_reason": "Compared the US listing against the intended variant.",
        "competition_observation": "The sample uses a single pack and no carry pouch.",
    })
    competition_binding = candidate["sections"]["market"]["market_import_bindings"][-1]
    assert competition_binding["competition_summary"]["avg_review_count"] == 0
    assert candidate["system_assessment"]["evidence_gate"]["active_competition_binding_id"] == competition_binding["binding_id"]
    assert candidate["status"] == "VALIDATE"
    foreign = await archive("keyword,search_volume,period\nother keyword,120,October 2026\n", scoped_keyword="other keyword")
    rejected = await client.post(
        path + "/market-import-bindings", headers=await revision_header(client, path),
        json={"import_id": foreign["import_id"], "metric_id": foreign["available_metrics"][0]["metric_id"],
              "review_reason": "Wrong scope must fail."},
    )
    assert rejected.status_code == 422

    candidate = await post(client, path + "/supplier-confirmations", quote())
    quote_id = candidate["sections"]["supply_chain"]["supplier_confirmations"][-1]["quote_id"]
    candidate = await post(client, path + "/risk-review", risk_checks())
    assert candidate["reference_options"]["evidence_ids"] == sorted([
        traffic_binding["binding_id"], competition_binding["binding_id"],
        candidate["sections"]["risk"]["manual_reviews"][-1]["review_id"],
        first["sections"]["market"]["market_import_bindings"][-1]["binding_id"],
    ])
    result = await post(client, path + "/profit-scenarios", confirmed_cost(quote_id, [
        traffic_binding["binding_id"], competition_binding["binding_id"],
    ]))
    evaluated = result["project"]
    assert evaluated["status"] == "SAMPLE"
    assert not evaluated["amazon_official"]["api_snapshots"]
    sheet_response = await client.get(path + "/decision-sheet")
    assert sheet_response.status_code == 200
    sheet = sheet_response.json()["data"]
    assert sheet["project"]["revision"] == evaluated["revision"]
    assert sheet["project"]["sales_unit"]["units_per_sale"] == 2
    assert sheet["assessment"]["assessment_id"] == evaluated["system_assessment"]["assessment_id"]
    assert sheet["assessment"]["snapshot_id"] == evaluated["decision_snapshots"][-1]["snapshot_id"]
    assert sheet["market"]["demand_evidence"]["value"] == 120
    assert sheet["market"]["competition"]["avg_review_count"] == 0
    assert sheet["quote"]["quote_id"] == quote_id
    assert sheet["profit"]["first_order"]["capital_required"] == result["calculation"]["first_order"]["capital_required"]
    assert sheet["risk"]["review"]["review_id"]
    assert (await client.get(path)).json()["data"]["revision"] == evaluated["revision"]

    launched = await post(client, path + "/execution-records", {"type": "LAUNCH", "request_id": "launch-fixture", "notes": "Published the listing."})
    assert launched["workflow_stage"] == "LAUNCHED"
    assert launched["system_assessment"]["assessment_id"] == evaluated["system_assessment"]["assessment_id"]
    assert launched["system_assessment"]["readiness_gaps"] == []
    assert launched["system_assessment"]["next_actions"] == ["安排上架后 30 / 60 / 90 天复盘"]
    launched_sheet = (await client.get(path + "/decision-sheet")).json()["data"]
    assert launched_sheet["assessment"]["missing_fields"] == []
    assert launched_sheet["assessment"]["next_actions"] == launched["system_assessment"]["next_actions"]

    manual_zero = reviewed_demand()
    manual_zero["observations"]["value"] = 0
    manual_project = await post(client, path + "/demand-evidence", manual_zero)
    manual_bundle = manual_project["sections"]["market"]["demand_bundles"][-1]
    assert traffic_binding["reviewed_at"] == manual_bundle["reviewed_at"] == fixed_review_time
    assert manual_bundle["recorded_revision"] == manual_project["revision"] > traffic_binding["recorded_revision"]
    manual_gate = manual_project["system_assessment"]["evidence_gate"]
    assert manual_gate["active_demand_bundle_id"] == manual_bundle["bundle_id"]
    assert manual_gate["checks"]["amazon_demand"]["status"] == "missing"
    assert manual_project["status"] == "INSUFFICIENT_DATA"

    rebound = await post(client, path + "/market-import-bindings", {**traffic_request, "period": "October 2026"})
    rebound_binding = rebound["sections"]["market"]["market_import_bindings"][-1]
    assert rebound_binding["reviewed_at"] == manual_bundle["reviewed_at"]
    assert rebound_binding["recorded_revision"] == rebound["revision"] > manual_bundle["recorded_revision"]
    rebound_gate = rebound["system_assessment"]["evidence_gate"]
    assert rebound_gate["active_traffic_binding_id"] == rebound_binding["binding_id"]
    assert rebound_gate["checks"]["amazon_demand"]["status"] == "passed"
    assert rebound["status"] == "SAMPLE"

    for data_mode, expected_source in ((None, "UNKNOWN"), ("estimated", "INFERRED")):
        body = reviewed_demand()
        if data_mode is None:
            body.pop("data_mode")
        else:
            body["data_mode"] = data_mode
        unverified = await post(client, path + "/demand-evidence", body)
        manual_market = unverified["sections"]["market"]
        manual_gate = unverified["system_assessment"]["evidence_gate"]
        assert manual_gate["active_demand_bundle_id"] == manual_market["demand_bundles"][-1]["bundle_id"]
        assert manual_gate["checks"]["amazon_demand"]["status"] == "missing"
        assert unverified["status"] == "INSUFFICIENT_DATA"
        assert manual_market["demand_evidence"]["source_type"] == expected_source
        assert manual_market["demand_evidence"]["is_scoring_eligible"] is False
        assert "需求或趋势证据" not in unverified["system_assessment"]["dimensions"]["market"]["present"]

    for data_mode, header, expected_source, mapping in (
        ("unknown", "search_volume", "UNKNOWN", None),
        ("estimated", "search_volume", "INFERRED", None),
        ("observed", "Estimated Search Volume", "INFERRED", '{"search_volume":"Estimated Search Volume"}'),
    ):
        research = await archive(
            f"keyword,{header},period\n{keyword},900,November 2026\n",
            data_mode=data_mode, column_mapping=mapping,
        )
        [research_metric] = research["available_metrics"]
        assert research_metric["source_type"] == expected_source
        assert research_metric["is_scoring_eligible"] is False
        research_project = await post(client, path + "/market-import-bindings", {
            "import_id": research["import_id"], "metric_id": research_metric["metric_id"],
            "review_reason": "Retain this report as a research lead.",
        })
        research_gate = research_project["system_assessment"]["evidence_gate"]
        research_market = research_project["sections"]["market"]
        assert research_gate["active_traffic_binding_id"] == research_market["market_import_bindings"][-1]["binding_id"]
        assert research_gate["checks"]["amazon_demand"]["status"] == "missing"
        assert research_project["status"] == "INSUFFICIENT_DATA"
        for field in ("demand_evidence", "captured_at"):
            assert research_market[field]["source_type"] == expected_source
            assert research_market[field]["is_scoring_eligible"] is False
        present = research_project["system_assessment"]["dimensions"]["market"]["present"]
        assert "需求或趋势证据" not in present
        assert "市场数据时间" not in present

    candidate = await post(client, path + "/market-import-bindings", {**traffic_request, "period": "October 2026"})
    assert candidate["status"] == "SAMPLE"
    estimated_competition = await archive(competition_csv, import_type="competition", data_mode="estimated")
    assert estimated_competition["competition_summary"]["is_scoring_eligible"] is False
    competitor_project = await post(client, path + "/market-import-bindings", {
        "import_id": estimated_competition["import_id"],
        "review_reason": "Reviewed the estimated sample as a research lead.",
        "competition_observation": "Indicative competitors only.",
    })
    competitor_gate = competitor_project["system_assessment"]["evidence_gate"]
    assert competitor_gate["checks"]["amazon_demand"]["status"] == "passed"
    assert competitor_gate["checks"]["amazon_gap_or_competition"]["status"] == "missing"
    assert competitor_project["status"] == "INSUFFICIENT_DATA"
    assert competitor_project["sections"]["market"]["competitor_price"]["source_type"] == "DERIVED"
    assert competitor_project["sections"]["market"]["competitor_price"]["is_scoring_eligible"] is False
    assert "竞品价格" not in competitor_project["system_assessment"]["dimensions"]["market"]["present"]

    zero = await archive(f"keyword,search_volume,period\n{keyword},0,November 2026\n")
    [zero_metric] = zero["available_metrics"]
    base_zero = {"import_id": zero["import_id"], "metric_id": zero_metric["metric_id"],
                 "review_reason": "Checked the new report even though volume is zero."}
    contradictory_period = await client.post(
        path + "/market-import-bindings", headers=await revision_header(client, path),
        json={**base_zero, "period": "Different period"},
    )
    assert contradictory_period.status_code == 422
    changed = await post(client, path + "/market-import-bindings", base_zero)
    assert changed["system_assessment"]["evidence_gate"]["checks"]["amazon_demand"]["status"] == "missing"
    assert changed["status"] == "INSUFFICIENT_DATA"
    zero_sheet = (await client.get(path + "/decision-sheet")).json()["data"]
    assert zero_sheet["market"]["demand_evidence"]["value"] == 0
    assert zero_sheet["market"]["competition"]["avg_review_count"] == 0

    renamed_keyword = await client.patch(
        path, headers=await revision_header(client, path), json={"keyword": "different product research"},
    )
    renamed = renamed_keyword.json()["data"]
    assert renamed["reference_options"]["evidence_ids"] == []
    assert renamed["system_assessment"]["evidence_gate"]["active_traffic_binding_id"] is None
    assert renamed["system_assessment"]["evidence_gate"]["active_competition_binding_id"] is None
    renamed_sheet = (await client.get(path + "/decision-sheet")).json()["data"]
    assert renamed_sheet["market"] == {"bindings": [], "demand_evidence": None, "competition": None}


async def test_review_and_backtest_use_only_frozen_formal_launch_prediction(client, monkeypatch):
    from app.schemas import review as review_schema
    from app.services import candidate_project_service

    path, _ = await create_project(client)
    demand = await post(client, path + "/demand-evidence", reviewed_demand())
    bundle_id = demand["sections"]["market"]["demand_bundles"][-1]["bundle_id"]
    supplied = await post(client, path + "/supplier-confirmations", quote())
    quote_id = supplied["sections"]["supply_chain"]["supplier_confirmations"][-1]["quote_id"]
    await post(client, path + "/risk-review", risk_checks())
    inputs = confirmed_cost(quote_id, [bundle_id])
    formal = await post(client, path + "/profit-scenarios", inputs)
    assert formal["project"]["system_assessment"]["evidence_gate"]["checks"]["formal_cost"]["status"] == "passed"
    launched = await post(client, path + "/execution-records", {"type": "LAUNCH", "request_id": "formal-baseline"})
    [launch] = launched["execution_records"]
    assert not launch["retrospective"] and launch["predicted"]["formal_profit_eligible"]
    assert launch["predicted"]["selling_price"] == 20
    baseline = next(item for item in launched["decision_snapshots"] if item["snapshot_id"] == launch["assessment_snapshot_id"])
    assert baseline["snapshot_kind"] == "launch_baseline"
    assert baseline["created_at"] == launch["baseline_recorded_at"] == launch["occurred_at"]

    updated = await post(client, path + "/profit-scenarios", {**inputs, "selling_price": 35})
    assert updated["project"]["sections"]["cost"]["selling_price"]["value"] == 35
    edited = await client.patch(path, headers=await revision_header(client, path), json={"category": "home"})
    assert edited.json()["data"]["workflow_stage"] == "COLLECTED"

    launched_at = datetime.fromisoformat(launch["occurred_at"])
    simulated_today = launched_at + timedelta(days=66)

    class ReviewClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return simulated_today.astimezone(tz)

    monkeypatch.setattr(review_schema, "datetime", ReviewClock)
    monkeypatch.setattr(candidate_project_service, "_now_iso", lambda: simulated_today.isoformat())
    monkeypatch.setattr(candidate_project_service, "extract_prediction", lambda _: pytest.fail("Existing baselines must not be recomputed"))
    request = {
        "launch_id": launch["launch_id"], "horizon_days": 30, "request_id": "formal-review-30",
        "actual": {
            "period_start": launch["occurred_at"], "period_end": (launched_at + timedelta(days=30)).isoformat(),
            "currency": "USD", "sales_unit": {"label": "retail pack", "units_per_sale": 2},
            "data_mode": "observed", "source_reference": "Merchant settlement statement",
            "sold_units": 88, "selling_price": 25, "net_profit_per_unit": 7.5,
        },
    }
    reviewed = await post(client, path + "/reviews", request)
    [original] = reviewed["reviews"]
    assert original["completed"] and original["eligibility"]["profit_learning_eligible"]
    assert original["predicted"]["selling_price"] == 20 and original["variance"]["selling_price"]["delta"] == 5
    assert reviewed["workflow_stage"] == "COLLECTED"
    assert next(item for item in reviewed["decision_snapshots"] if item["snapshot_id"] == baseline["snapshot_id"]) == baseline
    revised = await post(client, path + "/reviews", {
        **request, "request_id": "formal-review-30-correction", "supersedes_review_id": original["review_id"],
        "actual": {**request["actual"], "selling_price": 22, "net_profit_per_unit": 6.6},
    })
    assert revised["reviews"][0] == original
    corrected = revised["reviews"][-1]
    assert corrected["assessment_snapshot_id"] == original["assessment_snapshot_id"]
    await post(client, path + "/reviews", {
        **request, "horizon_days": 60, "request_id": "formal-review-60",
        "actual": {**request["actual"], "period_end": (launched_at + timedelta(days=60)).isoformat(), "selling_price": 30},
    })

    report = (await client.get("/api/v1/candidates/analytics/backtest")).json()["data"]
    horizon30, horizon60 = (report["by_horizon"][str(days)] for days in (30, 60))
    assert horizon30["metrics"]["selling_price"] == {"sample_count": 1, "project_count": 1, "mae": 2}
    assert horizon60["metrics"]["selling_price"] == {"sample_count": 1, "project_count": 1, "mae": 10}
    assert horizon30["profit_margin_mae"] == abs(corrected["variance"]["profit_margin_pct"]["delta"])
    assert horizon30["category_profit_margin_mae"] == {"general": horizon30["profit_margin_mae"]}
    assert report["reviewed_project_count"] == 1 and not horizon30["weight_calibration"]["eligible"]
