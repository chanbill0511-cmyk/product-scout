"""统一数据导入中心测试。"""
import importlib
import io

import pytest
from fastapi import UploadFile

import_center = importlib.import_module("app.api.v1.import")


@pytest.fixture(autouse=True)
def isolate_import_archives(monkeypatch, tmp_path):
    monkeypatch.setattr(import_center, "IMPORT_ARCHIVE_DIR", tmp_path / "import_archives")


def _upload_file(name: str, content: str) -> UploadFile:
    return UploadFile(filename=name, file=io.BytesIO(content.encode("utf-8")))


def _capture_decision_runs(monkeypatch):
    records = []

    def fake_append(record):
        records.append(record)
        return record

    monkeypatch.setattr(import_center.decision_run_store, "append", fake_append)
    return records


@pytest.mark.asyncio
async def test_import_center_templates_include_operational_metadata():
    response = await import_center.import_center_templates()

    assert response.success is True
    meta = response.data["template_meta"]
    assert meta["competition_csv"]["required_fields"] == ["asin", "title", "brand", "price", "review_count", "rating"]
    assert meta["traffic_keywords_csv"]["minimum_rows"] == 3
    assert "机会雷达" in meta["reviews_csv"]["next_action"]


@pytest.mark.asyncio
async def test_import_center_reviews_csv_writes_review_evidence(monkeypatch):
    saved_records = []
    decision_runs = _capture_decision_runs(monkeypatch)

    async def fake_save_evidence_record(**kwargs):
        saved_records.append(kwargs)
        return {"record_id": "review-record", **kwargs}

    monkeypatch.setattr("app.api.v1.import.save_evidence_record", fake_save_evidence_record)

    response = await import_center.import_center_csv(
        file=_upload_file(
            "reviews.csv",
            "asin,rating,title,content,date\n"
            "B0A1,2,Broke fast,Motor stopped after one week,2026-01-01\n"
            "B0A1,5,Great,Works well and easy to use,2026-01-02\n",
        ),
        keyword="neck fan",
        asin="B0A1",
        import_type="reviews",
    )

    assert response.success is True
    assert response.data["detected_types"] == ["reviews"]
    assert response.data["reviews"]["review_count"] == 2
    assert saved_records[0]["entity_type"] == "keyword"
    assert saved_records[0]["entity_id"] == "neck fan"
    assert saved_records[0]["normalized_payload"]["evidence_type"] == "review_signals"
    assert saved_records[0]["normalized_payload"]["negative_pct"] == 50.0
    assert response.data["validation_summary"]["status"] == "warning"
    assert response.data["validation_summary"]["type_summaries"]["reviews"]["parsed_rows"] == 2
    assert response.data["decision_run"]["entrypoint"] == "data_import_center"
    assert decision_runs[0]["decision"] == "EVIDENCE_IMPORTED"
    assert "评论痛点" not in decision_runs[0]["missing_data"]


@pytest.mark.asyncio
async def test_import_center_traffic_keywords_csv_uses_competitor_evidence_store(monkeypatch):
    saved = []
    decision_runs = _capture_decision_runs(monkeypatch)
    deleted_patterns = []

    async def fake_save_competitor_evidence(**kwargs):
        saved.append(kwargs)
        return {"source": kwargs["source"], "saved_at": "2026-06-29T00:00:00Z"}

    async def fake_delete_pattern(pattern):
        deleted_patterns.append(pattern)
        return None

    monkeypatch.setattr("app.api.v1.import.save_competitor_evidence", fake_save_competitor_evidence)
    monkeypatch.setattr("app.api.v1.import.cache.delete_pattern", fake_delete_pattern)

    response = await import_center.import_center_csv(
        file=_upload_file(
            "traffic.csv",
            "Keyword,Search Volume,ABA Rank,Click Share,Conversion Share,Organic Rank,ASIN\n"
            "neck fan,8200,1200,18%,11%,8,B0A1\n",
        ),
        keyword="neck fan",
        import_type="traffic_keywords",
    )

    assert response.success is True
    assert response.data["detected_types"] == ["traffic_keywords"]
    assert response.data["traffic_keywords"]["count"] == 1
    assert not any("CSV 缺少必要列" in warning for warning in response.data["warnings"])
    assert saved[0]["keyword"] == "neck fan"
    assert saved[0]["traffic_keywords"][0]["search_volume"] == 8200
    assert saved[0]["source"] == "import_center.csv"
    assert response.data["validation_summary"]["ready_for_radar"] is True
    assert response.data["next_actions"][0] == "运行机会雷达，关键词使用「neck fan」"
    assert decision_runs[0]["module_summaries"]["import"]["traffic_keywords"]["count"] == 1
    assert "niche:score:neck fan:*" in deleted_patterns


@pytest.mark.asyncio
async def test_import_center_returns_failure_for_unrecognized_csv(monkeypatch):
    decision_runs = _capture_decision_runs(monkeypatch)

    response = await import_center.import_center_csv(
        file=_upload_file("bad.csv", "foo,bar\n1,2\n"),
        keyword="neck fan",
        import_type="auto",
    )

    assert response.success is False
    assert "未识别" in response.message
    assert response.data["detected_types"] == []
    assert response.data["validation_summary"]["status"] == "fail"
    assert response.data["decision_run"]["decision"] == "NEEDS_DATA"
    assert decision_runs[0]["missing_data"] == ["真实竞品结构", "真实流量词", "评论痛点"]


def test_inspect_csv_fields_reports_missing_required_and_row_count():
    validation = import_center._inspect_csv_fields("asin,title,price\nB0A,Neck Fan,19.99\n")

    assert validation["row_count"] == 1
    competition = validation["validation_by_type"]["competition"]
    assert competition["status"] == "fail"
    assert "brand" in competition["missing_required"]
    assert competition["minimum_rows"] == 5


@pytest.mark.asyncio
async def test_import_risk_material_saves_file_and_writes_evidence(monkeypatch, tmp_path):
    saved = []

    async def fake_save_evidence_record(**kwargs):
        saved.append(kwargs)
        return {"record_id": "risk-material-record", **kwargs}

    monkeypatch.setattr("app.api.v1.import.save_evidence_record", fake_save_evidence_record)
    monkeypatch.setattr(import_center, "RISK_MATERIAL_DIR", tmp_path)

    response = await import_center.import_risk_material(
        file=_upload_file("fcc report.pdf", "fake-pdf-content"),
        keyword="neck fan",
        material_type="certification",
        target_market="US",
        notes="supplier provided",
    )

    assert response.success is True
    assert response.data["material_type"] == "certification"
    assert response.data["entity_type"] == "keyword"
    assert len(list(tmp_path.iterdir())) == 1
    assert saved[0]["normalized_payload"]["evidence_type"] == "risk_material"
    assert saved[0]["normalized_payload"]["material_label"] == "认证/检测报告"
    assert "risk_package" in saved[0]["tags"]
