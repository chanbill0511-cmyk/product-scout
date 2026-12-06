import csv
import io

import pytest

from app.core.selection_db import SelectionDB
from app.services.amazon_report_browser import ExportPaused, SellerCentralBrowser
from app.services.amazon_report_inbox import ReportInbox
from app.services.amazon_report_parser import ReportFormatError, parse_report


def filtered(terms, category=""):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['报告范围=["每周"]', '选择周=["周 48 | 2026-11-22 - 2026-11-28 2026"]'])
    writer.writerow(["搜索频率排名", "搜索词", "点击量最高的分类", "点击量第1的商品：ASIN", "报告日期"])
    for i, term in enumerate(terms, 1):
        writer.writerow([i, term, "Home", "B012345678", "2026-11-28"])
    return parse_report(io.BufferedReader(io.BytesIO(out.getvalue().encode())),
                        focus=["travel essentials"], clicked_filter=category, minimum_scope_share=.9)


@pytest.mark.parametrize("category", ["", "Home"])
def test_filtered_week_accepts_all_query_words_but_rejects_unrelated_rows(category):
    parsed = filtered(["travel size essentials", "travel hygiene essentials"], category)
    assert parsed["filter_verified"] and parsed["matched_rows"] == 2
    assert parsed["covered_phrases"] == ["travel essentials"]
    with pytest.raises(ReportFormatError, match="范围外"):
        filtered(["travel essentials", "travel bag", "home essentials"], category)


async def test_week_without_scope_never_opens_download_manager():
    with pytest.raises(ExportPaused, match="禁止全量"):
        await SellerCentralBrowser().search_terms(None, None, {
            "period_start": "2026-11-22", "period_end": "2026-11-28", "focus": []
        }, None)


@pytest.mark.parametrize("confirmed", [False, True])
def test_planner_serializes_confirmed_requests_but_allows_changed_filter(tmp_path, confirmed):
    service = ReportInbox(SelectionDB(tmp_path / "db.sqlite3"))
    config = dict(watch_downloads=False, api_weekly=False, browser_weekly=True, poe_urls=[])
    service.configure("owner", dict(config, focus=["travel essentials"]))
    service._plan()
    [old] = service.status("owner")["jobs"]
    service.update(old, status="blocked", download_confirmed=confirmed)
    service._plan()
    assert len(service.status("owner")["jobs"]) == 1
    service.configure("owner", dict(config, focus=["cable management"]))
    service._plan()
    jobs = service.status("owner")["jobs"]
    assert len(jobs) == (1 if confirmed else 2)
    if not confirmed:
        assert any("cable management" in job["name"] and job["status"] == "queued" for job in jobs)
