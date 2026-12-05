import csv
import gzip
import io
import json
import os
import time

import httpx
import pytest

from app.core.selection_db import SelectionDB
from app.services import amazon_report_archive
from app.services.amazon_report_archive import open_report, original_path
from app.services.amazon_report_inbox import ReportInbox, latest_ready_week
from app.services.amazon_report_parser import ReportFormatError, SP_TYPE, US, parse_report


def parse(data, **kwargs):
    return parse_report(io.BufferedReader(io.BytesIO(data)), **kwargs)


POE = ("细分市场名称: cable management\r\n细分市场详情 - “搜索词” 选项卡\r\n上次更新日期：2026/11/29\r\n\r\n"
       "搜索词,搜索量（过去 360 天）,搜索量增长（过去 90 天）,搜索转化率（过去 360 天）,点击率最高的商品1 (ASIN)\r\n"
       "under desk cable management tray,313562,-0.03,0.0328,B012345678\r\n"
       "cord organizer,1483,0,0,B012345679\r\n").encode("utf-8-sig")


def weekly_csv(terms):
    body = io.StringIO(newline="")
    writer = csv.writer(body)
    writer.writerow(['报告范围=["每周"]', '选择周=["周 48 | 2026-11-22 - 2026-11-28 2026"]'])
    writer.writerow(["搜索频率排名","搜索词","点击量最高的分类","点击量第1的商品：ASIN","点击量最高的商品：点击份额",
                     "点击量第1的商品：转化贡献占比","点击量第2的商品：ASIN","点击量第二的商品：点击份额",
                     "热门点击商品第2名：转化贡献占比","报告日期"])
    for index, term in enumerate(terms, 1):
        writer.writerow([index,term,"Home","B012345678","9.24","0.63","B012345679","0.8","0","2026-11-28"])
    return body.getvalue().encode("utf-8-sig")


def test_reads_poe_preamble_and_distinguishes_rolling_volume_from_a_week():
    parsed = parse(POE, focus=["unrelated"])
    assert (parsed["niche"], parsed["period_end"], parsed["window_days"], parsed["rows"]) == ("cable management", "2026-11-29", 360, 2)
    assert parsed["facts"][0]["row"] == 6
    assert parsed["facts"][0]["search_volume"] == 313562
    assert parsed["facts"][0]["search_conversion_rate"] == .0328
    assert parsed["facts"][1]["search_conversion_rate"] == 0


def test_weekly_web_csv_percent_points_and_export_range_validation():
    raw = weekly_csv(["cable management tray", "other product"])
    data = parse(raw, focus=["cable management"], expected_week=("2026-11-22","2026-11-28"))
    assert data["rows"] == 2 and data["matched_rows"] == 1
    [word] = data["facts"]
    assert word["frequency_rank"] == 1 and word["department"] is None
    assert word["clicked_category"] == "Home"
    assert word["products"][0]["click_share"] == pytest.approx(.0924)
    assert word["products"][1]["click_share"] == pytest.approx(.008)
    assert word["products"][1]["conversion_share"] == 0
    with pytest.raises(ReportFormatError, match="范围外关键词"):
        parse(raw, focus=["cable management"], minimum_scope_share=.9)
    with pytest.raises(ReportFormatError, match="周期"):
        parse(raw, expected_week=("2026-11-15","2026-11-21"))
    scoped = parse(weekly_csv([f"cable management {index}" for index in range(9)] + ["other product"]),
                   focus=["cable management"], minimum_scope_share=.9)
    assert scoped["filter_verified"] and scoped["matched_rows"] == 9
    assert all("cable management" in fact["keyword"] for fact in scoped["facts"])


def test_sp_api_gzip_stream_validates_spec_and_keeps_fractional_shares():
    spec = dict(reportType=SP_TYPE, marketplaceIds=[US], reportOptions={"reportPeriod":"WEEK"},
                dataStartTime="2026-11-22", dataEndTime="2026-11-28")
    rows = [dict(searchTerm="under desk cable management", searchFrequencyRank=3, departmentName="Amazon.com",
                 clickedAsin=f"B01234567{i}", clickShareRank=i, clickShare=.29, conversionShare=.11) for i in (1,2)]
    data = gzip.compress(json.dumps({"dataByDepartmentAndSearchTerm":rows, "reportSpecification":spec}).encode())
    [word] = parse(data, focus=["cable management"])["facts"]
    assert [item["click_rank"] for item in word["products"]] == [1,2]
    assert word["products"][0]["click_share"] == .29
    bad = json.dumps({"reportSpecification":spec, "unrelated":rows}).encode()
    with pytest.raises(ReportFormatError, match="不匹配"):
        parse(bad)


async def test_watch_dedup_crypto_and_exact_source_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(amazon_report_archive, "archive_key", lambda: b"K"*32)
    service = ReportInbox(SelectionDB(tmp_path / "selection.sqlite3"))
    files = tmp_path / "amazon-report-inbox"
    files.mkdir()
    exported = files / "Niche详情搜索术语选项卡.csv"
    exported.write_bytes(POE)
    os.utime(exported, (time.time()-10, time.time()-10))
    (files / "Niche详情搜索术语选项卡.crdownload").write_bytes(POE)
    service.configure("owner", {"watch_downloads":True, "api_weekly":False, "focus":["cable management"], "poe_urls":[]})
    await service.run_once()
    first = service.status("owner")
    assert first["inbox_path"] == str(files.resolve())
    await service.run_once()
    assert service.status("owner") == first
    [report] = first["reports"]
    assert report["rows"] == report["retained"] == 2
    assert service.report("another-owner",report["report_id"]) is None
    assert service.source_groups("another-owner") == []
    [group] = service.source_groups("owner","under desk cable management tray")
    assert group["terms"][0]["report"]["search_volume"] == 313562
    original = original_path(service.root,report["sha256"])
    assert b"cable management" not in original.read_bytes()
    with open_report(original) as restored:
        assert restored.read() == POE


async def test_sp_api_permission_failure_pauses_and_keeps_retry_safe(tmp_path):
    class Denied:
        credential_scope = "fixture"
        is_configured = True

        async def _official_request(self, method, *args, **kwargs):
            response = httpx.Response(403, request=httpx.Request(method,"https://example.test"))
            response.raise_for_status()

    service = ReportInbox(SelectionDB(tmp_path/"selection.sqlite3"), tmp_path, client=Denied())
    first = service.enqueue_week("owner", latest_ready_week()[1])
    await service.run_once()
    [job] = service.status("owner")["jobs"]
    assert job["status"] == "blocked"
    assert "403" in job["error"]
    assert service.enqueue_week("owner",latest_ready_week()[1]) == job
    assert service.retry("owner",first["job_id"])["status"] == "queued"


def test_inspiration_shows_distinct_verified_scopes_from_the_same_week(tmp_path):
    from app.services.amazon_report_inbox import REPORTS

    service = ReportInbox(SelectionDB(tmp_path / "selection.sqlite3"), tmp_path)
    with service.db.write() as tx:
        for term in ("cable management", "under desk drawer"):
            record = parse(weekly_csv([term]), focus=[term], minimum_scope_share=.9)
            tx.insert(REPORTS, term, dict(record, owner="owner", marketplace="US"),
                      created_at="2026-12-05T02:00:00+00:00")
    groups = service.source_groups("owner")
    assert {group["terms"][0]["keyword"] for group in groups} == {"cable management", "under desk drawer"}


@pytest.mark.owner_auth_boundary
async def test_inbox_requires_owner():
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
        response = await client.get("/api/v1/amazon-reports")
    assert response.status_code == 401


@pytest.mark.parametrize("popup", [False, True])
async def test_browser_download_limit_cancels_only_the_browser_export(tmp_path, popup):
    from app.services.amazon_report_browser import DOWNLOAD_LIMIT, DevTools, ExportPaused

    class Transport:
        def __init__(self):
            self.events = [
                {"method":"Browser.downloadWillBegin","params":{"guid":"other-guid","frameId":"other-frame"}},
                {"method":"Browser.downloadProgress","params":{"guid":"other-guid","totalBytes":DOWNLOAD_LIMIT+1}},
                {"method":"Browser.downloadWillBegin","params":{"guid":"report-guid",
                    "frameId":"report-popup" if popup else "report-frame", "url":"https://fixture.s3.amazonaws.com/report.csv"}},
                {"method":"Browser.downloadProgress","params":{"guid":"report-guid","totalBytes":DOWNLOAD_LIMIT+1}},
            ]
            if popup:
                self.events.insert(2, {"method":"Target.targetCreated", "params":{"targetInfo":{
                    "type":"page", "targetId":"report-popup", "openerId":"manager"}}})
                self.events.insert(4, {"method":"Target.targetDestroyed", "params":{"targetId":"report-popup"}})
            self.sent=[]

        async def send(self, data):
            query=json.loads(data)
            self.sent.append(query)
            self.events.append({"id":query["id"],"result":{}})

        async def recv(self):
            return json.dumps(self.events.pop(0))

    wire = Transport()
    with pytest.raises(ExportPaused, match="64 MiB"):
        await DevTools(wire).wait_download(tmp_path, "report-frame", opener="manager")
    assert [p["params"] for p in wire.sent if p["method"] == "Browser.cancelDownload"] == [{"guid":"report-guid"}]


async def test_planner_prefers_filtered_browser_scope_over_full_api(tmp_path):
    class Configured:
        credential_scope = "fixture"
        is_configured = True

    service = ReportInbox(SelectionDB(tmp_path/"selection.sqlite3"),tmp_path,client=Configured())
    service.configure("owner", {"watch_downloads":False, "api_weekly":True, "browser_weekly":True,
        "focus":["cable management","drawer organizer"], "poe_urls":[]})
    service._plan()
    [job] = service.status("owner")["jobs"]
    assert job["channel"] == "browser_weekly"
    assert "cable management" in job["name"]
    service._plan()
    assert service.status("owner")["jobs"] == [job]
