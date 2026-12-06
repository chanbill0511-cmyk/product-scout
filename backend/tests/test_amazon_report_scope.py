"""Isolated queue and archive checks. No browser or Amazon access."""
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from app.core.selection_db import SelectionDB
from app.services import amazon_report_inbox as inbox
from app.services.amazon_report_parser import POE, SEARCH_TERMS, ReportFormatError

PHONE = "poe:bfabd261b9f7ad710d330559544cbf19"
DESK = "under_desk_cable_management"
OWNER = "isolated-functional-owner"


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(inbox, "external_calls_disabled", lambda: False)
    return inbox.ReportInbox(SelectionDB(tmp_path / "isolated.sqlite3"), tmp_path)


def save(service, scope, clicked="", owner=OWNER):
    service.configure(owner, dict(monitor_scope=scope, focus=["unrelated old keywords"], clicked_filter=clicked,
                                  browser_weekly=True, browser_poe=False, poe_urls=[], api_weekly=False,
                                  watch_downloads=False))


async def test_unsaved_scope_replaces_filters_for_one_request_only(service, monkeypatch):
    from app.main import app
    from app.api.v1 import amazon_reports
    monkeypatch.setattr(amazon_reports, "report_inbox", service)
    save(service, "amazon:industrial", "Tools")
    original = service.settings(OWNER)
    path = "/api/v1/amazon-reports/browser/download"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for invalid in ({"scope": ""}, {"scope": " "}, {"scope": "amazon:industrial"},
                        {"scope": "storage_organization"}, {"scope": "poe:unknown"}, {"clicked_filter": "Home"}):
            assert (await client.post(path, json={"kind": SEARCH_TERMS, **invalid})).status_code == 422
        assert not service.status(OWNER)["jobs"]
        response = await client.post(path, json={"kind": SEARCH_TERMS, "scope": PHONE})
        assert response.status_code == 202
        [job] = response.json()["data"]["jobs"]
        assert job["focus"] == ["portable charger"] and job["clicked_filter"] == ""
        assert job["requested_scope"] == PHONE
        response = await client.post(path, json={"kind": POE, "scope": PHONE, "clicked_filter": "Tools"})
        assert response.status_code == 202
        assert response.json()["data"]["jobs"][0]["requested_scope"] == PHONE
        response = await client.post(path, json={"kind": SEARCH_TERMS, "scope": DESK, "clicked_filter": " Home "})
        [desk] = response.json()["data"]["jobs"]
        assert desk["focus"] == ["under desk cable management"] and desk["clicked_filter"] == "Home"
    assert service.settings(OWNER) == original


def test_parent_skips_scheduled_week_and_does_not_block_other_owner(service):
    save(service, "amazon:industrial", "Tools")
    save(service, "desk_cable_management", owner="another")
    service._plan()
    assert service.status(OWNER)["jobs"] == []
    [job] = service.status("another")["jobs"]
    assert job["channel"] == "browser_weekly" and job["focus"] == ["desk cable management"]
    with pytest.raises(ReportFormatError):
        service.enqueue_browser(OWNER, SEARCH_TERMS)


def test_matching_legacy_job_and_verified_archive_reused(service):
    start, end = inbox.latest_ready_week()
    old = service._submit(OWNER, f"browser-week:{start}:{end}:portable charger",
        dict(channel="browser_weekly", requested_scope=PHONE, period_end=end,
             focus=["portable charger"], clicked_filter=""))
    service.update(old, status="finished", report_id="prior")
    [existing] = service.enqueue_browser(OWNER, SEARCH_TERMS, scope=PHONE)
    assert existing["job_id"] == old["job_id"] and existing["status"] == "finished"
    with service.db.write() as tx:
        tx.insert(inbox.REPORTS, "restored", dict(owner=OWNER, kind=SEARCH_TERMS, period_end=end,
                  requested_scope=DESK, phrases=["under desk cable management"], filter_verified=True),
                  created_at=inbox.now().isoformat())
    [restored] = service.enqueue_browser(OWNER, SEARCH_TERMS, scope=DESK)
    assert restored["report_id"] == "restored" and restored["reused"] and not service._next_due()
    [different] = service.enqueue_browser(OWNER, SEARCH_TERMS, scope=PHONE, clicked_filter="Wireless")
    assert different["status"] == "queued" and different["job_id"] != old["job_id"]


def test_same_words_not_evidence_of_same_niche_or_coverage(service):
    second = "poe:" + "a"*32
    service.save_taxonomy(OWNER, {second: {"id": second, "en": "portable charger", "kind": "niche",
                                          "parent_id": "amazon:industrial", "niche_id": second[4:]}})
    with pytest.raises(ReportFormatError):
        service.enqueue_browser("other", SEARCH_TERMS, scope=second)
    save(service, second)
    service.enqueue_browser(OWNER, SEARCH_TERMS, scope=PHONE)
    report_ids = []
    for scope in (PHONE, second):
        job = service._next_due()
        assert job["requested_scope"] == scope and job["focus"] == ["portable charger"]
        parsed = dict(kind=SEARCH_TERMS, phrases=job["focus"], period_end=job["period_end"], filter_verified=True,
                      covered_phrases=job["focus"], facts=[dict(keyword="portable charger", products=[])])
        service._commit(job, None, "a"*64, parsed, size=100)
        [same] = service.enqueue_browser(OWNER, SEARCH_TERMS, scope=scope)
        assert same["job_id"] == job["job_id"] and same["status"] == "finished"
        record = service.report(OWNER, same["report_id"])
        assert record["requested_scope"] == scope and record["facts"][0]["category_id"] != scope
        report_ids.append(same["report_id"])
        service._plan()
    assert len(set(report_ids)) == 2 and not service._next_due()
    assert len(service.status(OWNER)["jobs"]) == 2


@pytest.mark.parametrize("kind,remaining,expected", [(SEARCH_TERMS, 10*1024**2, 2*1024**2),
                                                    (SEARCH_TERMS, 34567, 34567), (POE, 10*1024**2, 10*1024**2)])
async def test_export_cap_and_no_real_browser(service, monkeypatch, kind, remaining, expected):
    [job] = service.enqueue_browser(OWNER, kind, scope=PHONE)
    assert service.status(OWNER)["storage"]["browser_weekly_limit"] == 2*1024**2
    monkeypatch.setattr(inbox.integration_runtime, "check_enabled", lambda provider: None)
    monkeypatch.setattr(service, "weekly_remaining", lambda owner: remaining)
    seen = []

    @asynccontextmanager
    async def fake_export():
        yield SimpleNamespace(), None

    async def fake_download(control, *_):
        seen.append(control.download_limit)
        raise inbox.DownloadBudgetExceeded("limit")

    monkeypatch.setattr(inbox.seller_central_browser, "temporary_export", fake_export)
    monkeypatch.setattr(inbox.seller_central_browser, "search_terms" if kind == SEARCH_TERMS else "poe", fake_download)
    with pytest.raises(inbox.DownloadBudgetExceeded):
        await service._browser(service._next_due())
    assert seen == [expected]
    with service.db.read() as tx:
        assert tx.get(inbox.JOBS, job["job_id"]).payload["budget_bytes"] == expected


async def test_stale_scheduled_job_stops_before_export(service):
    save(service, DESK)
    service._plan()
    old = service._next_due()
    save(service, "amazon:industrial")
    with pytest.raises(inbox.ExportPaused, match="范围已变更"):
        await service._browser(old)


@pytest.mark.parametrize("clicked", ["", "Tools"])
def test_parent_file_pickup_preserves_import_filter_and_never_downloads(service, monkeypatch, clicked):
    service.configure(OWNER, dict(monitor_scope="amazon:industrial", focus=["desk organizer"],
                                 clicked_filter=clicked, watch_downloads=True, browser_weekly=True,
                                 browser_poe=False, api_weekly=False, poe_urls=[]))
    source = dict(kind=SEARCH_TERMS, source_id="a"*64, name="Search Terms.csv", size=1024)
    monkeypatch.setattr(service, "list_sources", lambda **kwargs: [source])
    service._plan()
    [automatic] = service.status(OWNER)["jobs"]
    manual = service.enqueue_download(OWNER, source["source_id"])
    assert manual["job_id"] == automatic["job_id"]
    assert automatic["channel"] == "downloads" and automatic["requested_scope"] == "amazon:industrial"
    assert automatic["clicked_filter"] == clicked
    assert automatic["focus"] == ([] if clicked else ["desk organizer"])
