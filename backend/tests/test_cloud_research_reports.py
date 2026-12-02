from io import BytesIO
import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest

from app.api.v1 import cloud_review_reports as api
from app.core.selection_db import SelectionDB
from app.integrations.ai_provider import ModelConfig
from app.services import cloud_review_reports as queue, review_report_analysis as analysis
from app.services.market_opportunity_service import MarketOpportunityStore, OpportunityError
from app.services.review_report_markdown import render_markdown
from app.services.review_report_samples import parse_samples

ASIN = "B0FYLYCM5X"
PARENT = "B0FYLVDNDW"
MODEL = ModelConfig("fixture-cloud", api_key="fixture")
FINDING = {"id": "F1", "label": "建议保留", "section": "keep", "title": "保留分格收纳", "support": ["R1"],
           "observation": "有评论提到台面更有序。", "hypothesis": "", "action": "检查常用瓶型适配。", "counter": []}


def fixture_csv():
    lines = ["Review ID,Review Content,Rating,Date,ASIN,Parent ASIN,Variant,VP,Images,Videos"]
    ratings = [5] * 100 + [4] * 9 + [3] * 3 + [1]
    for index, rating in enumerate(ratings, 1):
        text = ("Storage keeps the counter organized" if index <= 64 else
                "Large bottle does not fit" if index >= 110 else "Easy to clean")
        lines.append(f"original{index},{text} use {index}.,{rating},2026-11-29,{ASIN},{PARENT},White,yes,0,0")
    return ("\n".join(lines) + "\n").encode()


def assignments(batch):
    output = []
    for row in batch:
        text = row["text"]
        storage = text.startswith("Storage")
        negative = text.startswith("Large")
        output.append({"id": row["id"], "tone": "negative" if negative else "positive", "stages": [],
                       "context": "", "context_quote": None, "stage_quote": None,
                       "tags": [{"theme": "function" if storage else "fit" if negative else "care",
                                 "point": "收纳效率" if storage else "格间尺寸" if negative else "清洁便利",
                                 "tone": "negative" if negative else "positive", "quote": text}]})
    return output


@pytest.mark.asyncio
async def test_113_reviews_partial_retry_and_immutable_adoption(monkeypatch, tmp_path):
    db = SelectionDB(tmp_path / "selection.sqlite")
    reports = queue.CloudReviewReports(db)
    store = MarketOpportunityStore(db.path)
    op = store.create({"keyword": "bathroom counter organizer set", "user_scenario": "浴室台面"}, request_id="create")["opportunity"]
    op = store.add_reference(op["opportunity_id"], {"asin": ASIN, "role": "direct"}, expected_revision=op["revision"],
                             request_id="ref")["opportunity"]
    subject = {"asin": ASIN, "marketplace": "US", "opportunity_id": op["opportunity_id"], "scope_version": 1}
    source = parse_samples("samples.csv", fixture_csv())
    calls, bad = [], {"R101"}

    async def classify(batch, config):
        first = batch[0]["id"]
        calls.append(first)
        if first in bad:
            raise ValueError("fixture failure")
        return assignments(batch)

    async def synthesize(*args):
        return [FINDING]

    monkeypatch.setattr(queue, "classify_batch", classify)
    monkeypatch.setattr(queue, "synthesize", synthesize)
    monkeypatch.setattr(queue, "deepseek_config", lambda: MODEL)
    monkeypatch.setattr(queue, "external_calls_disabled", lambda: False)

    preview = reports.preview("owner", subject, source, "")
    job = reports.submit("owner", preview["preview_id"], MODEL, subject)
    assert reports.submit("owner", preview["preview_id"], MODEL, subject)["job_id"] == job["job_id"]
    assert not calls
    assert await reports.process_one()
    partial = reports.get("owner", job["job_id"])
    assert partial["status"] == "partial" and partial["analyzed"] == 103
    first_report = reports.report("owner", partial["report_id"])
    assert first_report["analysis"]["points"][0]["pct"] == round(64 / 103 * 100, 1)
    with pytest.raises(queue.ReviewReportError, match="REVIEW_REPORT_NOT_FOUND"):
        reports.report("someone else", partial["report_id"])
    bad.clear()
    reports.retry("owner", job["job_id"], MODEL, subject)
    assert await reports.process_one()
    final = reports.get("owner", job["job_id"])
    assert final["status"] == "succeeded" and len(final["versions"]) == 2
    assert calls.count("R101") == 2 and len(calls) == 13
    report = reports.report("owner", final["report_id"])
    assert report["total"] == report["analyzed"] == 113
    assert [row["count"] for row in report["sample_statistics"]["stars"]] == [100, 9, 3, 0, 1]
    assert report["sample_statistics"]["asins"]["values"] == [{"label": ASIN, "count": 113}]
    assert (report["analysis"]["points"][0]["count"], report["analysis"]["points"][0]["pct"]) == (64, 56.6)
    assert reports.report("owner", partial["report_id"]) == first_report
    markdown = render_markdown(report)
    assert "64 | 56.6%" in markdown and "113／113" in markdown and "R113" in markdown

    request = {"name": "浴室收纳架", "variant": {"name": "白色"}, "sales_unit": {"label": "套", "units_per_sale": 1},
               "reference_ids": [op["references"][0]["reference_id"]],
               "cloud_review_selections": [{"report_id": report["id"], "finding_id": "F1"}] * 2}
    with pytest.raises(OpportunityError, match="当前范围"):
        store.add_concept(op["opportunity_id"], request, expected_revision=op["revision"], owner_id="other", request_id="bad")
    saved = store.add_concept(op["opportunity_id"], request, expected_revision=op["revision"], owner_id="owner", request_id="save")
    reference = saved["opportunity"]["concepts"][0]["versions"][0]["cloud_review_evidence"]
    assert len(reference) == 1 and reference[0]["action"] == FINDING["action"]


def test_import_xlsx_jsonl_remap_redaction_and_missing_values():
    book = Workbook()
    sheet = book.active
    sheet.append(("unknown column", "星级", "图评"))
    sheet.append(("Email: contact@example.com. Fine product", "5 stars", False))
    sheet.append(("Email: contact@example.com. Fine product", "5 stars", False))
    file = BytesIO()
    book.save(file)
    assert parse_samples("sample.xlsx", file.getvalue())["needs_mapping"]
    imported = parse_samples("sample.xlsx", file.getvalue(), mapping={"text": "unknown column"})
    sample = imported["samples"][0]
    assert "contact@example.com" not in sample["text"]
    assert imported["duplicates"] == 1 and sample["rating"] == 5 and sample["image"] is False
    lines = '\n'.join([json.dumps({"content": "No size problems", "rating": "", "date": "December 2, 2026"}), "{bad", "{}"])
    output = parse_samples("data.jsonl", lines.encode())
    assert len(output["samples"]) == 1 and len(output["rejected"]) == 2
    assert output["samples"][0]["date"] == "2026-12-02" and output["samples"][0]["rating"] is None


@pytest.mark.asyncio
async def test_model_projection_and_exact_quote_contract(monkeypatch):
    imported = parse_samples("data.csv", fixture_csv())["samples"][:2]
    captured = []
    labels = assignments(imported)

    async def fake(config, payload, system, tokens):
        captured.append(payload)
        return json.dumps({"rows": labels})

    monkeypatch.setattr(analysis, "_json_call", fake)
    assert len(await analysis.classify_batch(imported, MODEL)) == 2
    assert set(captured[0][0]) == {"id", "text"}
    labels[0]["tags"][0]["quote"] = "fabricated quotation"
    with pytest.raises(ValueError, match="quotation"):
        await analysis.classify_batch(imported, MODEL)
    labels.pop()
    with pytest.raises(ValueError, match="coverage"):
        await analysis.classify_batch(imported, MODEL)


def test_api_confirmation_local_preview_and_idempotent_queue(monkeypatch, tmp_path):
    reports = queue.CloudReviewReports(SelectionDB(tmp_path / "selection.sqlite"))
    monkeypatch.setattr(api, "cloud_review_reports", reports)
    monkeypatch.setattr(api, "deepseek_config", lambda: MODEL)
    monkeypatch.setattr(api, "external_calls_disabled", lambda: False)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_owner] = lambda: SimpleNamespace(id="owner")
    client = TestClient(app)
    url = "/research-reports"
    preview = client.post(url + "/preview", data={"asin": ASIN}, files={"file": ("samples.csv", fixture_csv(), "text/csv")})
    assert preview.status_code == 200, preview.text
    req = {"expected_model": MODEL.model, "preview_id": preview.json()["data"]["preview_id"], "confirmed": False}
    assert client.post(url + "/jobs", json=req).status_code == 422
    assert client.get(url + "/jobs", params={"asin": ASIN}).json()["data"] == []
    req["confirmed"] = True
    first = client.post(url + "/jobs", json=req)
    assert first.status_code == 202 and first.json()["data"]["status"] == "queued"
    assert client.post(url + "/jobs", json=req).json()["data"] == first.json()["data"]
    job_id = first.json()["data"]["job_id"]
    assert client.post(f"{url}/jobs/{job_id}/cancel").json()["data"]["status"] == "cancelled"
    app.dependency_overrides[api.require_owner] = lambda: SimpleNamespace(id="other")
    assert client.get(f"{url}/jobs/{job_id}").status_code == 404
