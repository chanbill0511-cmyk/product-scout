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


async def test_large_files_are_manual_extraction_and_keep_original_in_place(tmp_path, monkeypatch):
    from app.services import amazon_report_inbox as module

    content = weekly_csv(["cable management", "unrelated product"])
    monkeypatch.setattr(module, "WEEKLY_BYTES", len(content) - 1)
    folder = tmp_path / "files"
    folder.mkdir()
    source = folder / "Search Terms.csv"
    source.write_bytes(content)
    os.utime(source, (time.time() - 60, time.time() - 60))
    service = ReportInbox(SelectionDB(tmp_path / "selection.sqlite3"), folder)
    service.configure("owner", {"watch_downloads": True, "api_weekly": False,
                                "poe_urls": [], "focus": ["cable management"]})
    await service.run_once()
    assert not service.status("owner")["jobs"]
    service.enqueue_download("owner", service.list_sources()[0]["source_id"])
    await service.run_once()
    marked = service.status("owner")
    assert marked["jobs"][0]["status"] == "finished"
    [report] = marked["reports"]
    assert report["retained"] == 1 and report["original_state"] == "source_only"
    assert source.read_bytes() == content
    assert not original_path(service.root, report["sha256"]).exists()
    assert marked["storage"]["weekly_used"] == 0
    assert service.archive_list("owner", "storage_organization", 0)["total"] == 1


def test_monitor_requires_two_calendar_windows_and_protects_missing_weeks(tmp_path):
    from datetime import date, timedelta
    from app.services.amazon_report_inbox import REPORTS
    from app.services.amazon_keyword_monitor import NARROW, scope_labels, tag_report

    owner = "owner"
    term = "under desk cable management tray"
    latest = date.fromisoformat(latest_ready_week()[1])
    service = ReportInbox(SelectionDB(tmp_path / "selection.sqlite3"), tmp_path)
    with service.db.write() as tx:
        for offset in (0, 1, 2, 4, 5, 6):
            week = (latest - timedelta(weeks=offset)).isoformat()
            data = tag_report({"kind": "search_terms", "filter_verified": True, "phrases": ["cable management"],
                               "marketplace": "US", "period_end": week, "owner": owner,
                               "facts": [{"keyword": term, "products": [], "row": 4,
                                          "frequency_rank": 300 if offset < 4 else 500}]}, frozenset())
            tx.insert(REPORTS, week, data, created_at=week)
    [[word]] = [group["terms"] for group in service.source_groups(owner, "理线托盘", category_scope=NARROW, trend="rising")]
    assert word["category"]["niche"] == scope_labels(NARROW)["niche"]
    assert word["trend"]["recent_rank"] == 300 and word["trend"]["prior_rank"] == 500
    assert [entry["rank"] for entry in word["trend"]["weeks"]].count(None) == 2
    assert not service.source_groups(owner, category_scope="cable_management")
    assert not service.source_groups("other", category_scope=NARROW)


def test_retention_expires_managed_originals_only_and_keeps_recent_facts(tmp_path):
    from app.services.amazon_report_inbox import REPORTS

    service = ReportInbox(SelectionDB(tmp_path / "selection.sqlite3"), tmp_path)
    service.root.mkdir(parents=True)
    first, legacy = "a" * 64, "b" * 64
    (service.root / f"{first}.gcm").write_bytes(b"managed")
    (service.root / f"{legacy}.gcm").write_bytes(b"legacy")
    with service.db.write() as tx:
        for checksum, state in ((first, "managed"), (legacy, None)):
            tx.insert(REPORTS, checksum, {"sha256":checksum, "original_state":state, "original_expires_at":"2020-01-01",
                      "period_end":latest_ready_week()[1], "retained":1, "facts":[{"keyword":"cable management"}]},
                      created_at="2020-01-01")
    service.maintain()
    assert not (service.root / f"{first}.gcm").exists()
    assert (service.root / f"{legacy}.gcm").exists()
    with service.db.read() as tx:
        report = tx.get(REPORTS, first).payload
    assert report["original_state"] == "expired" and report["retained"] == 1


def test_click_category_filter_reads_all_three_columns_before_entering_poe_taxonomy():
    from app.services.amazon_keyword_monitor import matches_scope, tag_report, term_category
    from app.services.amazon_report_taxonomy import official_nodes

    raw = (
        '报告范围=["每周"],选择周=["周 48 | 2026-11-22 - 2026-11-28 2026"]\n'
        '搜索频率排名,搜索词,点击量最高的分类,点击量第二的分类,点击量第 3 的分类,点击量第1的商品:ASIN,报告日期\n'
        '2400,iphone 17 pro max case,Electronics,Wireless,Home,B012345678,2026-11-28\n'
    ).encode()
    report = parse(raw, clicked_filter="Wireless", minimum_scope_share=.9)
    assert report["filter_verified"] and report["clicked_filter"] == "Wireless"
    assert report["facts"][0]["clicked_categories"] == ["Electronics", "Wireless", "Home"]
    with pytest.raises(ReportFormatError):
        parse(raw, clicked_filter="Kitchen", minimum_scope_share=.9)
    nodes = official_nodes()
    scope = "poe:cd424f43-3534-4ecd-8133-111193a89956"
    tagged = tag_report(report, frozenset(), nodes, {"iphone 17 pro max case": scope})
    category = term_category(tagged["facts"][0], nodes=nodes)
    assert [part["en"] for part in category["path"]] == ["Cell Phones & Accessories", "Cases, Holsters & Sleeves", "iphone 17 pro max case"]
    assert matches_scope(category, "amazon:phones")
    assert matches_scope(category, scope)
    assert not matches_scope(category, "amazon:electronics")


async def test_owner_scoped_live_browse_nodes_preserve_poe_identity(tmp_path, monkeypatch):
    from app.services import amazon_report_inbox as module
    from app.services.amazon_report_taxonomy import browse_key

    async def fake_branch(path):
        assert path == ["Cell Phones & Accessories", "Accessories"]
        return {"children":["Cases, Test Fixtures & Pouches"],
                "query":'[%7B%22browseNodeName%22%3A%22Accessories%22%2C%22browseNodeId%22%3A%222407755011%22%7D]',
                "niches":[{"id":"bfabd261b9f7ad710d330559544cbf19", "en":"portable charger"}]}

    service = ReportInbox(SelectionDB(tmp_path / "isolated.sqlite3"))
    monkeypatch.setattr(module, "external_calls_disabled", lambda: False)
    monkeypatch.setattr(module.seller_central_browser, "poe_branch", fake_branch)
    leaf = browse_key("amazon:phones", "Accessories")
    owners_nodes = await service.sync_branch("owner", leaf)
    assert next(node for node in owners_nodes if node["id"] == leaf)["amazon_browse_id"] == "2407755011"
    assert service.taxonomy("owner")["poe:bfabd261b9f7ad710d330559544cbf19"]["parent_id"] == leaf
    assert service.taxonomy("other")["poe:bfabd261b9f7ad710d330559544cbf19"]["parent_id"] == "amazon:phones"


def test_poe_glossary_backfills_cached_nodes_and_keeps_owner_label(tmp_path):
    from app.services.amazon_report_inbox import TAXONOMY, now
    from app.services.amazon_report_taxonomy import browse_key

    service = ReportInbox(SelectionDB(tmp_path / "isolated.sqlite3"))
    identity = browse_key("amazon:tools", "Lighting & Ceiling Fans")
    record = {"id": identity, "parent_id": "amazon:tools", "en": "Lighting & Ceiling Fans", "zh": None, "kind": "browse"}
    with service.db.write() as tx:
        tx.insert(TAXONOMY, "owner", {"nodes": {identity: record}}, created_at=now().isoformat())

    current = service.taxonomy("owner")[identity]
    assert current["zh"] == "照明与吊扇"
    assert current["en"] == record["en"]
    service.save_taxonomy("owner", {})
    with service.db.read() as tx:
        assert tx.get(TAXONOMY, "owner").payload["nodes"][identity]["zh_source"] == "glossary"

    service.save_taxonomy("owner", {identity: {**current, "zh": "照明与天花吊扇", "zh_source": "manual"}}, manual=True)
    service.save_taxonomy("owner", {identity: {**current, "amazon_browse_id": "123456"}})
    result = service.taxonomy("owner")[identity]
    assert result["zh"] == "照明与天花吊扇"
    assert result["zh_source"] == "manual"
    assert result["amazon_browse_id"] == "123456"


def test_poe_ambiguous_niche_uses_verified_id_and_keeps_unverified_english():
    from app.services.amazon_report_taxonomy import localize_node

    raw = {"en": "tap", "kind": "niche", "zh": None}
    assert localize_node(raw)["zh"] is None
    verified = localize_node({**raw, "niche_id": "50b038aa-d315-4b40-9889-30bd91e1258c"})
    assert verified["zh"] == "包装胶带"
    assert verified["en"] == "tap"
    assert localize_node({"en": "Post-it Notes", "kind": "niche"})["zh"] == "Post-it 便利贴"
