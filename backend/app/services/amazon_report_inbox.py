"""Durable local report pickup, planning, and opt-in Reports API retrieval."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import date, datetime, timedelta, timezone
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import stat
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
from cryptography.exceptions import InvalidTag

from app.core.selection_db import SelectionDB
from app.integrations.sp_api import sp_api, sp_api_error_code
from app.services.amazon_report_browser import ExportPaused, seller_central_browser
from app.services.integration_runtime_service import AMAZON_SP, RuntimeDenied, external_calls_disabled, integration_runtime
from app.services.amazon_report_archive import CHUNK, MAX_BYTES, EncryptedReport, open_report, original_path
from app.services.amazon_report_parser import POE, SEARCH_TERMS, SP_TYPE, US, ReportFormatError, normalized, parse_report, visible_csv_header

LOG = logging.getLogger(__name__)
JOBS = "amazon_report_jobs"
REPORTS = "amazon_keyword_report_snapshots"
SETTINGS = "amazon_report_settings"
ROOT_PATH = "/reports/2021-06-30"
AGENT = "ProductScout/1.3.36 (Language=Python) Agent/ProductScout"
MINIMUM_BROWSER_SCOPE_SHARE = 0.9
BASENAME = re.compile(r"search[ _-]*terms?|热门搜索词|搜索词|搜索术语|opportunity[ _-]*explorer|niche", re.I)
DEFAULT_FOCUS = ("cable management", "under desk drawer", "under sink organizer", "drawer dividers",
                 "shelf dividers", "spice rack", "water bottle organizer", "coffee pod holder",
                 "hair tool organizer", "travel cable organizer")
DEFAULT_NICHES = ["https://sellercentral.amazon.com/opportunity-explorer/explore/niche/932e6b85d8d6fd8bfc38650808974393/search-queries"]
NICHE_LINK = re.compile(r"https://sellercentral\.amazon\.com/opportunity-explorer/explore/niche/([0-9a-f]{32})(?:/search-queries)?/?\Z")
PUBLIC_JOBS = ("job_id", "channel", "name", "status", "error", "period_end", "next_check",
               "created_at", "updated_at", "size", "report_id")
PUBLIC_REPORTS = ("kind", "display_name", "report_id", "sha256", "size", "period_start", "period_end", "window_days",
                  "niche", "rows", "valid_rows", "matched_rows", "retained", "phrases", "source", "filter_verified", "marketplace", "imported_at")


def now():
    return datetime.now(timezone.utc)


def digest(*values):
    return hashlib.sha256("\0".join(map(str, values)).encode()).hexdigest()


def latest_ready_week():
    # Amazon generally publishes within 72 hours of the close of the period.
    ready = now().date() - timedelta(days=3)
    end = ready - timedelta(days=(ready.weekday() - 5) % 7)
    return (end - timedelta(days=6)).isoformat(), end.isoformat()


def _report_week(end):
    stop = date.fromisoformat(end)
    if stop.weekday() != 5 or (stop.isoformat() > latest_ready_week()[1]):
        raise ReportFormatError("请选择已发布周期的周六作为截止日期")
    return (stop - timedelta(days=6)).isoformat(), end


def _public(payload, fields):
    return {key: payload.get(key) for key in fields}


class ReportInbox:
    def __init__(self, db=None, downloads=None, client=None):
        self.db = db or SelectionDB()
        self.downloads = Path(downloads) if downloads else self.db.path.parent.resolve() / "amazon-report-inbox"
        self.root = self.db.path.parent / "import_archives/amazon-keyword-reports"
        self.client = client or sp_api
        self.task = None
        self.wake = None
        self.lease = None
        self.stopping = False

    def settings(self, owner):
        with self.db.read() as tx:
            row = tx.get(SETTINGS, owner)
        return {"watch_downloads": False, "api_weekly": False, "browser_weekly": False, "browser_poe": False,
                "poe_urls": list(DEFAULT_NICHES), "focus": list(DEFAULT_FOCUS),
                **(row.payload if row else {})}

    def configure(self, owner, data):
        phrases = list(dict.fromkeys(normalized(value) for value in data["focus"] if normalized(value)))
        if any(not NICHE_LINK.fullmatch(link) for link in data["poe_urls"]):
            raise ReportFormatError("请填写美国 Seller Central 的 POE 细分市场链接")
        data["poe_urls"] = list(dict.fromkeys(data["poe_urls"]))
        stamp = now().isoformat()
        with self.db.write() as tx:
            row = tx.get(SETTINGS, owner)
            watch_from = (row.payload.get("watch_from") if row and row.payload["watch_downloads"] else
                          (now() - timedelta(days=1)).timestamp())
            previous = row.payload if row else {}
            value = {**previous, **data, "focus": phrases or list(DEFAULT_FOCUS), "watch_from": watch_from,
                     "generation": (self.client.credential_scope if data["api_weekly"] else None)}
            if row:
                tx.replace(SETTINGS, owner, value, expected_revision=row.revision, updated_at=stamp)
            else:
                tx.insert(SETTINGS, owner, value, created_at=stamp)
        self.kick()
        return self.public_settings(owner)

    def public_settings(self, owner):
        return _public(self.settings(owner), ("watch_downloads", "api_weekly", "browser_weekly", "browser_poe", "poe_urls", "focus"))

    def list_sources(self, *, after=0):
        try:
            self.downloads.mkdir(mode=0o700, parents=True, exist_ok=True)
            paths = list(self.downloads.iterdir())
        except OSError:
            return []
        results = []
        for path in paths:
            if path.suffix.lower() != ".csv" or not BASENAME.search(path.name) or path.is_symlink():
                continue
            try:
                info = path.stat()
                if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES
                        or info.st_mtime < after or now().timestamp() - info.st_mtime < 2):
                    continue
                kind = visible_csv_header(path)
                fingerprint = digest(path.name, info.st_size, info.st_mtime_ns, info.st_ino)
            except (OSError, UnicodeError, ValueError):
                continue
            results.append(dict(source_id=fingerprint, name=path.name, kind=kind, size=info.st_size, mtime=info.st_mtime))
        return sorted(results, key=lambda item: item["mtime"], reverse=True)[:30]

    def _submit(self, owner, identity, payload):
        job_id = digest(owner, identity)[:32]
        stamp = now().isoformat()
        with self.db.write() as tx:
            latest = tx.get(JOBS, job_id)
            if latest:
                return _public(latest.payload, PUBLIC_JOBS)
            value = dict(job_id=job_id, owner=owner, status="queued", created_at=stamp, updated_at=stamp, **payload)
            tx.insert(JOBS, job_id, value, created_at=stamp)
        self.kick()
        return _public(value, PUBLIC_JOBS)

    def enqueue_download(self, owner, source_id):
        selection = next((row for row in self.list_sources() if row["source_id"] == source_id), None)
        if not selection:
            raise ReportFormatError("下载文件不可用或仍在写入，请刷新列表")
        config = self.settings(owner)
        return self._submit(owner, f"file:{source_id}", dict(channel="downloads", focus=config["focus"], **selection))

    def enqueue_week(self, owner, end, *, scheduled=False):
        if not self.client.is_configured:
            raise ReportFormatError("请先配置 Amazon SP-API")
        start, end = _report_week(end)
        config = self.settings(owner)
        generation = self.client.credential_scope
        return self._submit(owner, f"api:{generation}:{start}:{end}", dict(channel="api", name=f"Search Terms {start} – {end}",
            focus=config["focus"], period_start=start, period_end=end, generation=generation, scheduled=scheduled))

    def enqueue_browser(self, owner, kind, *, scheduled=False, term=None):
        config = self.settings(owner)
        start, end = latest_ready_week()
        if kind == SEARCH_TERMS:
            term = term or config["focus"][0]
            return [self._submit(owner, f"browser-week:{start}:{end}:{term}", dict(channel="browser_weekly",
                name=f"Search Terms · {term} · {end}.csv", focus=[term], period_start=start, period_end=end,
                require_scope=True, scheduled=scheduled))]
        return [self._submit(owner, f"browser-poe:{end}:{NICHE_LINK.fullmatch(url)[1]}", dict(channel="browser_poe",
                name=f"POE · {NICHE_LINK.fullmatch(url)[1][:8]} · {end}.csv", niche_id=NICHE_LINK.fullmatch(url)[1],
                focus=[], period_end=end, scheduled=scheduled)) for url in config["poe_urls"]]

    def retry(self, owner, job_id):
        with self.db.write() as tx:
            row = tx.get(JOBS, job_id)
            if not row or row.payload["owner"] != owner or row.payload["status"] not in {"failed", "blocked"}:
                raise ReportFormatError("此任务无法重试")
            stamp = now().isoformat()
            value = {**row.payload, "status": "queued", "next_check": None, "error": None, "manager_attempts": 0, "updated_at": stamp}
            tx.replace(JOBS, job_id, value, expected_revision=row.revision, updated_at=stamp)
        self.kick()
        return _public(value, PUBLIC_JOBS)

    def status(self, owner):
        with self.db.read() as tx:
            jobs = tx.list_fields(JOBS, tuple(f"$.{key}" for key in PUBLIC_JOBS), where={"$.owner": owner}, limit=20)
            reports = tx.list_fields(REPORTS, tuple(f"$.{key}" for key in PUBLIC_REPORTS), where={"$.owner": owner}, limit=16)
        return {"settings": self.public_settings(owner), "inbox_path": str(self.downloads),
                "sources": self.list_sources(), "week": list(latest_ready_week()),
                "jobs": [dict(zip(PUBLIC_JOBS, body[1:])) for body in jobs],
                "reports": [dict(zip(PUBLIC_REPORTS, body[1:])) for body in reports]}

    def report(self, owner, report_id):
        with self.db.read() as tx:
            row = tx.get(REPORTS, report_id)
        if row and row.payload["owner"] == owner:
            return row.payload
        return None

    def source_groups(self, owner, seed=""):
        """Short, reproducible suggestions from the latest selected research reports."""
        seed = normalized(seed)
        with self.db.read() as tx:
            rows = tx.list_fields(REPORTS, ("$.kind", "$.niche", "$.period_end", "$.facts", "$.filter_verified", "$.phrases"),
                                  where={"$.owner": owner, "$.marketplace": "US"}, limit=12)
        groups = {}
        seen = set()
        ordered = [row for row in rows if row[1] == POE] + [row for row in rows if row[1] == SEARCH_TERMS]
        for report_id, kind, niche, end, raw, verified, phrases in ordered:
            scope = ", ".join(json.loads(phrases or "[]")) if verified and kind == SEARCH_TERMS else ""
            group_key = (kind, niche if kind == POE else end, scope)
            if group_key in groups:
                continue
            candidates = []
            facts = json.loads(raw)
            for item in facts:
                key = normalized(item["keyword"])
                if key in seen or (seed and seed not in key and not (niche and seed in normalized(niche))):
                    continue
                seen.add(key)
                products = item["products"]
                candidates.append({"keyword": item["keyword"], "kind": kind, "brands": 0, "families": 0,
                    "observed_at": end, "sources": [{"asin": product["asin"], "observed_at": end} for product in products],
                    "report": {"id": report_id, "row": item["row"], "period_end": end, "niche": niche,
                               "search_volume": item.get("search_volume"), "frequency_rank": item.get("frequency_rank"),
                               "department": item.get("department"),
                               "window_days": 360 if kind == POE else None}})
                if len(candidates) >= 4:
                    break
            if candidates:
                label = f"POE · {niche}" if kind == POE else " · ".join(filter(None, ("Search Terms", end, scope)))
                groups[group_key] = {"label": label, "terms": candidates}
            if len(groups) >= 4:
                break
        return list(groups.values())

    def update(self, job, **patch):
        stamp = now().isoformat()
        with self.db.write() as tx:
            row = tx.get(JOBS, job["job_id"])
            value = {**row.payload, **patch, "updated_at": stamp}
            tx.replace(JOBS, row.id, value, expected_revision=row.revision, updated_at=stamp)
        job.update(value)

    def _commit(self, job, archive, checksum, parsed):
        report_id = digest(job["owner"], checksum, *parsed["phrases"])[:32]
        stamp = now().isoformat()
        facts = parsed["facts"]
        value = dict(**parsed, owner=job["owner"], marketplace="US", source=job["channel"],
                     report_id=report_id, sha256=checksum, size=archive.size, display_name=job["name"],
                     niche_id=job.get("niche_id"), imported_at=stamp, retained=len(facts), encrypted_original=checksum + ".gcm")
        with self.db.write() as tx:
            if not tx.get(REPORTS, report_id) or not original_path(self.root, checksum).is_file():
                archive.commit(checksum)
                if not tx.get(REPORTS, report_id):
                    tx.insert(REPORTS, report_id, value, created_at=stamp)
            row = tx.get(JOBS, job["job_id"])
            tx.replace(JOBS, row.id, {**row.payload, "status": "finished", "report_id": report_id,
                "error": None, "next_check": None, "updated_at": stamp}, expected_revision=row.revision, updated_at=stamp)

    def _process(self, job, encrypted, checksum, *, expected_week=None):
        with open_report(encrypted.path) as binary:
            prefix = binary.peek(4)[:4]
            original_suffix = ".json.gz" if prefix.startswith(b"\x1f\x8b") else (
                ".json" if prefix.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"{") else ".csv")
            record = parse_report(binary, focus=job.get("focus") or (), expected_week=expected_week,
                                  minimum_scope_share=MINIMUM_BROWSER_SCOPE_SHARE if job.get("require_scope") else None)
            record["original_suffix"] = original_suffix
        self._commit(job, encrypted, checksum, record)

    def _import_download(self, job):
        selected = next((row for row in self.list_sources() if row["source_id"] == job["source_id"]), None)
        if not selected:
            raise ReportFormatError("下载文件已移动或被替换，请重新选取")
        path = self.downloads / selected["name"]
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as file, EncryptedReport(self.root) as archive:
            before = os.fstat(file.fileno())
            if digest(path.name, before.st_size, before.st_mtime_ns, before.st_ino) != job["source_id"]:
                raise ReportFormatError("下载文件发生变化，请等待完成后重试")
            for chunk in iter(lambda: file.read(CHUNK), b""):
                archive.write(chunk)
            after = os.fstat(file.fileno())
            if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
                raise ReportFormatError("下载文件仍在写入，请稍后重试")
            checksum = archive.seal()
            self._process(job, archive, checksum)

    async def _sp_request(self, job, method, path, **kwargs):
        if self.client.credential_scope != job["generation"]:
            raise ReportFormatError("Amazon 账号或授权已变更，请重新申请")
        return await self.client._official_request(method, path, single_attempt=True,
            _business_operation="search_terms_report", _marketplace_id=US,
            headers={"User-Agent": AGENT}, **kwargs)

    async def _api(self, job):
        if job.get("scheduled") and not self.settings(job["owner"])["api_weekly"]:
            self.update(job, status="blocked", error="定时下载已暂停")
            return
        expected = job["period_start"], job["period_end"]
        report = job.get("amazon_report_id")
        when = {"dataStartTime": f"{expected[0]}T00:00:00Z", "dataEndTime": f"{expected[1]}T23:59:59Z"}
        if not report:
            if job.get("create_started"):
                # Reconcile an ambiguous POST after a timeout or restart.
                available = await self._sp_request(job, "GET", f"{ROOT_PATH}/reports",
                    params={"reportTypes": SP_TYPE, "marketplaceIds": US, "pageSize": 50})
                match = next((row for row in available.get("reports", []) if row.get("reportType") == SP_TYPE
                    and str(row.get("dataStartTime") or "")[:10] == expected[0]
                    and str(row.get("dataEndTime") or "")[:10] == expected[1]
                    and row.get("marketplaceIds") == [US]
                    and row.get("processingStatus") in {"IN_QUEUE", "IN_PROGRESS", "DONE"}), None)
                if not match:
                    self.update(job, status="blocked", error="Amazon 申请结果待确认，重试将继续核对历史任务")
                    return
                report = match.get("reportId")
            else:
                self.update(job, create_started=True)
                try:
                    created = await self._sp_request(job, "POST", f"{ROOT_PATH}/reports",
                        json={"reportType": SP_TYPE, "marketplaceIds": [US], "reportOptions": {"reportPeriod": "WEEK"}, **when})
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code in {400, 401, 403, 429}:
                        self.update(job, create_started=False)
                    raise
                report = created.get("reportId")
            if not report:
                raise ReportFormatError("Amazon 未返回有效的报告编号")
            self.update(job, status="waiting", amazon_report_id=report,
                        next_check=(now() + timedelta(seconds=20)).isoformat())
            return
        progress = await self._sp_request(job, "GET", f"{ROOT_PATH}/reports/{quote(str(report), safe='')}")
        state = progress.get("processingStatus")
        if state in {"IN_QUEUE", "IN_PROGRESS"}:
            self.update(job, status="waiting", next_check=(now() + timedelta(seconds=45)).isoformat())
            return
        if state != "DONE" or not progress.get("reportDocumentId"):
            self.update(job, status="failed", error=f"Amazon 未生成周报（{state or '未知状态'}）")
            return
        document = quote(str(progress["reportDocumentId"]), safe="")
        info = await self._sp_request(job, "GET", f"{ROOT_PATH}/documents/{document}")
        url = urlsplit(info.get("url") or "")
        if (url.scheme != "https" or url.username or url.password or url.port not in {443, None}
                or not (url.hostname or "").endswith((".amazonaws.com", ".cloudfront.net", ".amazon.com"))):
            raise ReportFormatError("Amazon 下载地址无法核验")
        with EncryptedReport(self.root) as archive:
            async with httpx.AsyncClient(timeout=45, follow_redirects=False) as downloader:
                async with downloader.stream("GET", url.geturl(), headers={"User-Agent": AGENT}) as response:
                    response.raise_for_status()
                    async for chunk in response.aiter_raw(CHUNK):
                        await asyncio.to_thread(archive.write, chunk)
            if self.client.credential_scope != job["generation"]:
                raise ReportFormatError("Amazon 账号或授权已变更，请重新申请")
            checksum = await asyncio.to_thread(archive.seal)
            await asyncio.to_thread(self._process, job, archive, checksum, expected_week=expected)

    async def _browser(self, job):
        if external_calls_disabled():
            raise ExportPaused("恢复会话已暂停外部下载")
        if job.get("scheduled") and not self.settings(job["owner"])[job["channel"]]:
            raise ExportPaused("定时下载已暂停")
        # Respect the application-wide Amazon integration switch. The browser
        # budget is additionally bounded by the dedicated download adapter.
        integration_runtime.check_enabled(AMAZON_SP)
        async with seller_central_browser.temporary_export() as (control, directory):
            if job["channel"] == "browser_poe":
                path = await seller_central_browser.poe(control, directory, job["niche_id"])
            else:
                path = await seller_central_browser.search_terms(control, directory, job,
                                                                 lambda **patch: self.update(job, **patch))
                if path is None:
                    attempts = job.get("manager_attempts", 0) + 1
                    if attempts >= 15:
                        raise ExportPaused("下载管理器未出现唯一的新报告，请核对筛选导出并重试")
                    self.update(job, status="waiting", manager_attempts=attempts,
                                next_check=(now() + timedelta(seconds=30)).isoformat())
                    return
            await asyncio.to_thread(self._store_browser_file, job, path)

    def _store_browser_file(self, job, path):
        with path.open("rb") as file, EncryptedReport(self.root) as archive:
            for chunk in iter(lambda: file.read(CHUNK), b""):
                archive.write(chunk)
            checksum = archive.seal()
            expected = (job["period_start"], job["period_end"]) if job["channel"] == "browser_weekly" else None
            self._process(job, archive, checksum, expected_week=expected)

    def _plan(self):
        with self.db.read() as tx:
            settings = tx.list(SETTINGS)
        _start, end = latest_ready_week()
        for row in settings:
            policy = row.payload
            if policy.get("watch_downloads"):
                for source in self.list_sources(after=policy["watch_from"]):
                    self._submit(row.id, f"file:{source['source_id']}", dict(channel="downloads", focus=policy["focus"], **source))
            if external_calls_disabled():
                continue
            if policy.get("browser_poe"):
                self.enqueue_browser(row.id, POE, scheduled=True)
            with self.db.read() as tx:
                current = tx.list_fields(REPORTS, ("$.covered_phrases",),
                    where={"$.owner": row.id, "$.kind": SEARCH_TERMS, "$.period_end": end}, limit=32)
                jobs = tx.list_fields(JOBS, ("$.status",),
                    where={"$.owner": row.id, "$.channel": "browser_weekly", "$.period_end": end}, limit=4)
            covered = {term for _, phrases in current for term in json.loads(phrases or "[]")}
            need = next((term for term in policy["focus"] if term not in covered), None)
            if not need:
                continue
            if policy.get("browser_weekly"):
                if len(jobs) < 3 and all(status == "finished" for _, status in jobs):
                    self.enqueue_browser(row.id, SEARCH_TERMS, scheduled=True, term=need)
                # A selected targeted route wins against scheduled full downloads.
                continue
            if (policy.get("api_weekly") and not current and self.client.is_configured
                    and self.client.credential_scope == policy.get("generation")):
                self.enqueue_week(row.id, end, scheduled=True)

    def _next_due(self):
        stamp = now().isoformat()
        with self.db.read() as tx:
            jobs = tx.list(JOBS)
        return next((row.payload for row in reversed(jobs)
                     if row.payload["status"] in {"queued", "working", "waiting"}
                     and (row.payload.get("next_check") or "") <= stamp), None)

    async def run_once(self):
        await asyncio.to_thread(self._plan)
        job = await asyncio.to_thread(self._next_due)
        if not job:
            return
        self.update(job, status="working")
        try:
            if job["channel"] == "downloads":
                await asyncio.to_thread(self._import_download, job)
            elif job["channel"] == "api":
                await self._api(job)
            else:
                await self._browser(job)
        except RuntimeDenied as exc:
            self.update(job, status="blocked", error=str(exc))
        except ExportPaused as exc:
            self.update(job, status="blocked", error=str(exc))
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403}:
                self.update(job, status="blocked", error=f"Amazon 周报 API 授权失败（HTTP {status}）")
            elif status == 429:
                try:
                    delay = min(300, max(60, float(exc.response.headers.get("Retry-After", "60"))))
                except ValueError:
                    delay = 60
                self.update(job, status="waiting", next_check=(now() + timedelta(seconds=delay)).isoformat())
            else:
                self.update(job, status="failed", error=f"Amazon 报表服务返回 HTTP {status}")
        except ReportFormatError as exc:
            self.update(job, status="failed", error=str(exc))
        except (InvalidTag, UnicodeError, ValueError, OSError):
            self.update(job, status="failed", error="报表文件不完整、损坏或无法读取")
        except Exception as exc:
            self.update(job, status="failed", error=f"报表处理未完成（{sp_api_error_code(exc)}）")

    async def _run(self):
        while not self.stopping:
            self.wake.clear()
            try:
                await self.run_once()
            except Exception:
                LOG.error("Amazon report worker could not read its queue")
            if not self.stopping:
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self.wake.wait(), timeout=5)

    async def start(self):
        if self.task and not self.task.done():
            return
        self.db.path.parent.mkdir(parents=True, exist_ok=True)
        lease = os.open(str(self.db.path) + ".amazon-report-jobs.lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(lease)
            return
        self.lease = lease
        self.stopping = False
        self.wake = asyncio.Event()
        self.task = asyncio.create_task(self._run())

    def kick(self):
        if self.wake is not None:
            self.wake.set()

    async def stop(self):
        if self.task:
            self.stopping = True
            self.kick()
            with suppress(asyncio.CancelledError):
                await self.task
            self.task = None
        if self.lease is not None:
            os.close(self.lease)
            self.lease = None
        self.wake = None


report_inbox = ReportInbox()
