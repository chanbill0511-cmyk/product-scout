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
import time
from threading import Lock
from urllib.parse import quote, urlsplit
from urllib.parse import unquote
from uuid import uuid4

import httpx
from cryptography.exceptions import InvalidTag

from app.core.selection_db import SelectionDB
from app.integrations.sp_api import sp_api, sp_api_error_code
from app.services.amazon_keyword_monitor import (
    ARCHIVE_BYTES, MONITOR_SCOPES, ORIGINAL_DAYS, POE_CABLE_URL, STRUCTURED_WEEKS, WEEKLY_BYTES,
    cable_anchors, is_cable_niche, matches_scope, scope_labels, scope_options, tag_report, term_category, trend_summary, weekly_seed,
)
from app.services.amazon_report_taxonomy import ABA_CATEGORIES, amazon_scope, checked_niche_id, localize_node, make_node, official_nodes, trail
from app.services.amazon_report_browser import DownloadBudgetExceeded, ExportPaused, seller_central_browser
from app.services.integration_runtime_service import AMAZON_SP, RuntimeDenied, external_calls_disabled, integration_runtime
from app.services.amazon_report_archive import CHUNK, MAX_BYTES, EncryptedReport, open_report, original_path
from app.services.amazon_report_parser import POE, SEARCH_TERMS, SP_TYPE, US, ReportFormatError, normalized, parse_report, visible_csv_header

LOG = logging.getLogger(__name__)
PERMISSIONS = "amazon_report_permissions"
JOBS = "amazon_report_jobs"
REPORTS = "amazon_keyword_report_snapshots"
SETTINGS = "amazon_report_settings"
TAXONOMY = "amazon_report_taxonomy"
ROOT_PATH = "/reports/2021-06-30"
AGENT = "ProductScout/1.3.51 (Language=Python) Agent/ProductScout"
BROWSER_WEEKLY_LIMIT = 2 * 1024**2
MINIMUM_BROWSER_SCOPE_SHARE = 0.9
BASENAME = re.compile(r"search[ _-]*terms?|热门搜索词|搜索词|搜索术语|opportunity[ _-]*explorer|niche", re.I)
DEFAULT_FOCUS = ("cable management", "under desk drawer", "under sink organizer", "drawer dividers",
                 "shelf dividers", "spice rack", "water bottle organizer", "coffee pod holder",
                 "hair tool organizer", "travel cable organizer")
DEFAULT_NICHES = [POE_CABLE_URL]
NICHE_LINK = re.compile(r"https://sellercentral\.amazon\.com/opportunity-explorer/explore/niche/([0-9a-f-]{32,36})(?:/search-queries)?/?\Z")
PUBLIC_JOBS = ("job_id", "channel", "name", "status", "error", "period_end", "next_check",
               "created_at", "updated_at", "size", "report_id", "error_code", "request_id", "failed_stage",
               "requested_scope", "clicked_filter", "focus")
PUBLIC_REPORTS = ("kind", "display_name", "report_id", "sha256", "size", "period_start", "period_end", "window_days",
                  "niche", "rows", "valid_rows", "matched_rows", "retained", "phrases", "source", "filter_verified", "marketplace", "imported_at",
                  "categories", "original_state", "original_expires_at", "requested_scope", "clicked_filter")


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
        self.translation_task = None
        self.wake = None
        self.lease = None
        self.stopping = False
        self.maintained_on = None
        self.sync_guard = Lock()
        self.probe_guard = Lock()

    def settings(self, owner):
        with self.db.read() as tx:
            row = tx.get(SETTINGS, owner)
        return {"owner": owner, "watch_downloads": False, "api_weekly": False, "browser_weekly": False, "browser_poe": False,
                "poe_urls": list(DEFAULT_NICHES), "focus": list(DEFAULT_FOCUS), "monitor_scope": "", "clicked_filter": "",
                **(row.payload if row else {})}

    def configure(self, owner, data):
        if data.get("monitor_scope") and data["monitor_scope"] != "storage_organization" and data["monitor_scope"] not in MONITOR_SCOPES and data["monitor_scope"] not in self.taxonomy(owner):
            raise ReportFormatError("请选择有效的细分类目")
        phrases = list(dict.fromkeys(normalized(value) for value in data["focus"] if normalized(value)))
        if any(not (match := NICHE_LINK.fullmatch(link)) or not checked_niche_id(match[1]) for link in data["poe_urls"]):
            raise ReportFormatError("请填写美国 Seller Central 的 POE 细分市场链接")
        data["poe_urls"] = list(dict.fromkeys(data["poe_urls"]))
        if "clicked_filter" in data:
            data["clicked_filter"] = data["clicked_filter"].strip()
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
        return _public(self.settings(owner), ("watch_downloads", "api_weekly", "browser_weekly", "browser_poe", "poe_urls", "focus", "monitor_scope", "clicked_filter"))

    def planned_focus(self, config):
        scope = config.get("monitor_scope") or ""
        if not scope:
            return tuple(config["focus"])
        if scope.startswith("poe:"):
            node = self.taxonomy(config.get("owner")).get(scope)
            term = normalized(node["en"]) if node and node["kind"] == "niche" else ""
        else:
            term = weekly_seed(scope)
        # Browse nodes have no equivalent Search Terms filter. Never substitute
        # unrelated saved keywords or an ABA department for a selected branch.
        return (term,) if term and re.search(r"[^\W_]", term) else ()

    def _import_focus(self, config):
        # Local files are already downloaded. Keep their broader research aliases.
        scope = config.get("monitor_scope") or ""
        if scope.startswith("poe:"):
            return self.planned_focus(config)
        if amazon_scope(scope) and config.get("clicked_filter"):
            return ()
        return MONITOR_SCOPES.get(scope, config["focus"])

    def taxonomy(self, owner):
        data = official_nodes()
        if owner:
            with self.db.read() as tx:
                row = tx.get(TAXONOMY, owner)
            if row:
                data.update({identity: localize_node(node) for identity, node in row.payload["nodes"].items()})
        return data

    def save_taxonomy(self, owner, changes, *, manual=False):
        stamp = now().isoformat()
        with self.db.write() as tx:
            row = tx.get(TAXONOMY, owner)
            previous = row.payload["nodes"] if row else {}
            nodes = dict(previous)
            for identity, node in changes.items():
                saved = previous.get(identity, {})
                if (not manual and saved.get("zh_source") in {"glossary", "local_model"}
                        and any(saved.get(k) != node.get(k) for k in ("en", "kind", "parent_id"))):
                    node = {**node, "zh": None, "zh_source": None}
                elif saved.get("zh") and saved.get("zh_source") != "glossary" and not manual:
                    node = {**node, "zh": saved["zh"], "zh_source": saved.get("zh_source")}
                nodes[identity] = node
            if len(nodes) > 1000:
                raise ReportFormatError("已达到本机类目缓存上限")
            nodes = {identity: localize_node(node) for identity, node in nodes.items()}
            if nodes == previous:
                return
            if row:
                tx.replace(TAXONOMY, owner, {"nodes": nodes}, expected_revision=row.revision, updated_at=stamp)
            else:
                tx.insert(TAXONOMY, owner, {"nodes": nodes}, created_at=stamp)

    def pending_translations(self, cooldown):
        from app.services.amazon_poe_translation import BATCH_SIZE
        with self.db.read() as tx:
            rows = tx.list(TAXONOMY)
        for row in rows:
            nodes = {**official_nodes(), **row.payload["nodes"]}
            batch = []
            for key, node in row.payload["nodes"].items():
                if (row.id, key) in cooldown or localize_node(node).get("zh"):
                    continue
                parent = " > ".join(part["en"] for part in trail(nodes, key)[:-1])
                batch.append({**node, "parent": parent})
                if len(batch) == BATCH_SIZE:
                    break
            if batch:
                return row.id, batch
        return None

    def apply_translations(self, owner, entries, labels):
        from app.services.amazon_poe_translation import valid_translation
        with self.db.write() as tx:
            row = tx.get(TAXONOMY, owner)
            if not row:
                return 0
            nodes = dict(row.payload["nodes"])
            changed = 0
            for entry in entries:
                key = entry["id"]
                node = nodes.get(key)
                name = valid_translation(labels.get(key))
                if not name or not node or localize_node(node).get("zh"):
                    continue
                if any(node.get(k) != entry.get(k) for k in ("en", "kind", "parent_id")):
                    continue
                nodes[key] = {**node, "zh": name, "zh_source": "local_model"}
                changed += 1
            if changed:
                tx.replace(TAXONOMY, owner, {**row.payload, "nodes": nodes},
                           expected_revision=row.revision, updated_at=now().isoformat())
            return changed

    async def _run_translations(self):
        from app.services.amazon_poe_translation import translate_category_batch
        cooldown = {}
        while not self.stopping:
            delay = 10
            try:
                cooldown = {k: end for k, end in cooldown.items() if end > time.monotonic()}
                pending = None if external_calls_disabled() else await asyncio.to_thread(
                    self.pending_translations, cooldown)
                if pending:
                    owner, entries = pending
                    labels = await translate_category_batch(entries)
                    await asyncio.to_thread(self.apply_translations, owner, entries, labels)
                    for entry in entries:
                        if entry["id"] not in labels:
                            cooldown[owner, entry["id"]] = time.monotonic() + 600
                    delay = 1
            except Exception as exc:
                LOG.warning("Local POE translation paused (%s), retrying in 60s", type(exc).__name__)
                delay = 60
            await asyncio.sleep(delay)

    async def sync_branch(self, owner, scope):
        nodes = self.taxonomy(owner)
        path = trail(nodes, scope)
        if not path or any(item["kind"] != "browse" for item in path) or len(path) > 8:
            raise ReportFormatError("请选择需要同步的 Amazon 商品分类")
        if external_calls_disabled() or not self.sync_guard.acquire(blocking=False):
            raise ExportPaused("卖家后台正在处理报表，稍后再同步类目")
        try:
            value = await seller_central_browser.poe_branch([item["en"] for item in path])
        finally:
            self.sync_guard.release()
        updates = {}
        for name in value["children"][:120]:
            if 0 < len(name) <= 120:
                child = make_node(scope, name)
                updates[child["id"]] = nodes.get(child["id"], child)
        # A niche can be returned under multiple browse nodes. Keep the deepest
        # observed path as its display path, and retain other observed parents.
        for item in value["niches"]:
            if not checked_niche_id(item["id"]) or not 0 < len(item["en"]) <= 120:
                continue
            key = f"poe:{item['id']}"
            known = nodes.get(key, {})
            better = len(path) >= len(trail(nodes, known.get("parent_id")))
            updates[key] = {**known, "id": key, "parent_id": scope if better else known["parent_id"],
                            "en": item["en"], "zh": known.get("zh"), "kind": "niche", "niche_id": item["id"],
                            "also_in": sorted(set(known.get("also_in", [])) | {scope})}
        raw = value.get("query")
        if raw:
            try:
                selected = json.loads(unquote(raw))[-1]
                if selected["browseNodeName"] == path[-1]["en"] and re.fullmatch(r"\d+", str(selected["browseNodeId"])):
                    updates[scope] = {**nodes[scope], "amazon_browse_id": str(selected["browseNodeId"])}
            except (TypeError, IndexError, KeyError, ValueError):
                pass
        self.save_taxonomy(owner, updates)
        return scope_options(self.taxonomy(owner))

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
                if latest.payload["status"] != "archived" or payload["channel"] != "api" or payload.get("scheduled"):
                    return self._public_job(latest.payload)
                # Explicitly requesting the same week resumes the original report or ambiguous POST.
                value = self._requeue(tx, latest, stamp)
            else:
                value = dict(job_id=job_id, owner=owner, status="queued", created_at=stamp, updated_at=stamp, **payload)
                tx.insert(JOBS, job_id, value, created_at=stamp)
        self.kick()
        return _public(value, PUBLIC_JOBS)

    def enqueue_download(self, owner, source_id):
        selection = next((row for row in self.list_sources() if row["source_id"] == source_id), None)
        if not selection:
            raise ReportFormatError("下载文件不可用或仍在写入，请刷新列表")
        config = self.settings(owner)
        focus = self._import_focus(config)
        clicked = config["clicked_filter"] if selection["kind"] == SEARCH_TERMS else ""
        if selection["kind"] == SEARCH_TERMS and not (focus or clicked):
            raise ReportFormatError("当前类目没有可用的研究词，请重新选择后导入")
        identity = f"file:{source_id}:{config['monitor_scope']}:{clicked}" if config["monitor_scope"] or clicked else f"file:{source_id}"
        return self._submit(owner, identity, dict(channel="downloads", focus=focus, clicked_filter=clicked,
                            requested_scope=config["monitor_scope"], **selection))

    def _check_report_access(self, owner, *, tx=None):
        if tx is None:
            with self.db.read() as reader:
                return self._check_report_access(owner, tx=reader)
        probe = tx.get(PERMISSIONS, owner)
        if (probe and probe.payload["generation"] == self.client.credential_scope
                and probe.payload["result"].get("status") == "denied"):
            raise ReportFormatError("当前授权无法读取全量周报。请重新检测权限，或使用卖家后台筛选周报。")

    def enqueue_week(self, owner, end, *, scheduled=False):
        if not self.client.is_configured:
            raise ReportFormatError("请先配置 Amazon SP-API")
        self._check_report_access(owner)
        start, end = _report_week(end)
        config = self.settings(owner)
        generation = self.client.credential_scope
        return self._submit(owner, f"api:{generation}:{start}:{end}", dict(channel="api", name=f"Search Terms {start} – {end}",
            focus=config["focus"], period_start=start, period_end=end, generation=generation, scheduled=scheduled))

    def enqueue_browser(self, owner, kind, *, scheduled=False, term=None, scope=None, clicked_filter=None):
        config = self.settings(owner)
        if scope is not None or clicked_filter is not None:
            if not (scope or "").strip() or scheduled:
                raise ReportFormatError("单次筛选周报需要选择具体细分类目")
            scope = scope.strip()
            if kind == POE and scope not in self.taxonomy(owner) and scope not in MONITOR_SCOPES and scope != "storage_organization":
                raise ReportFormatError("请选择有效的 POE 类目")
            config = {**config, "monitor_scope": scope, "clicked_filter": (clicked_filter or "").strip()}
        start, end = latest_ready_week()
        if kind == SEARCH_TERMS:
            focus = self.planned_focus(config)
            if not focus or (term is not None and term not in focus):
                if scheduled:
                    return []
                raise ReportFormatError("请选择具体 POE 细分市场或研究子类目，不能按上级分类申请筛选周报")
            term = term or focus[0]
            clicked = config["clicked_filter"]
            scope = config["monitor_scope"]
            label = " · ".join(filter(None, (term, clicked)))
            legacy = f"browser-week:{start}:{end}:{term}" + (f":{clicked}" if clicked else "")
            identity = "browser-week-v2:" + digest(start, end, scope, term, clicked)
            with self.db.read() as tx:
                # Jobs created before scope-aware identities are reusable only
                # when their frozen request matches every current filter.
                current = tx.get(JOBS, digest(owner, identity)[:32])
                if current:
                    return [self._public_job(current.payload)]
                old = tx.get(JOBS, digest(owner, legacy)[:32])
                if old and (old.payload.get("requested_scope") or "") == scope and (
                    old.payload.get("focus") == [term] and (old.payload.get("clicked_filter") or "") == clicked
                ):
                    return [self._public_job(old.payload)]
                if scope:
                    reports = tx.list_fields(REPORTS, ("$.phrases", "$.clicked_filter"),
                        where={"$.owner": owner, "$.kind": SEARCH_TERMS, "$.period_end": end,
                               "$.requested_scope": scope, "$.filter_verified": True}, limit=128)
                    for report_id, phrases, category in reports:
                        if (category or "") == clicked and json.loads(phrases or "[]") == [term]:
                            # A restored archive can predate the local job queue.
                            return [dict(status="finished", channel="browser_weekly", report_id=report_id,
                                         period_end=end, requested_scope=scope, clicked_filter=clicked,
                                         focus=[term], name=f"Search Terms · {label} · {end}.csv",
                                         job_id=None, reused=True)]
            return [self._submit(owner, identity, dict(channel="browser_weekly",
                name=f"Search Terms · {label} · {end}.csv", focus=[term], period_start=start, period_end=end,
                requested_scope=scope, clicked_filter=clicked, require_scope=True, scheduled=scheduled))]
        urls = config["poe_urls"]
        scopes = self.taxonomy(owner)
        scope = config["monitor_scope"]
        if amazon_scope(scope):
            niches = [node["niche_id"] for node in scopes.values() if node["kind"] == "niche" and (
                scope in {part["id"] for part in trail(scopes, node["id"])} or scope in node.get("also_in", []))]
            urls = [f"https://sellercentral.amazon.com/opportunity-explorer/explore/niche/{identity}/search-queries" for identity in niches[:3]]
        elif scope and "cable management" not in MONITOR_SCOPES.get(scope, ()):
            urls = [url for url in urls if url != POE_CABLE_URL]
        return [self._submit(owner, f"browser-poe:{end}:{NICHE_LINK.fullmatch(url)[1]}", dict(channel="browser_poe",
                name=f"POE · {NICHE_LINK.fullmatch(url)[1][:8]} · {end}.csv", niche_id=NICHE_LINK.fullmatch(url)[1],
                focus=[], period_end=end, scheduled=scheduled, requested_scope=scope)) for url in urls]

    def _public_job(self, job):
        result = _public(job, PUBLIC_JOBS)
        if job["channel"] != "api" or job["status"] not in {"blocked", "failed"}:
            return result
        current = self.client.credential_scope
        if not current or job.get("failed_stage") == "lwa" and current == job.get("generation"):
            result["action"] = "configure"
        elif current != job.get("generation"):
            result["action"] = "reapply"
        elif job.get("failed_stage") != "download" and (
                job.get("http_status") in (401, 403) or
                re.fullmatch(r"Amazon 周报 API 授权失败（HTTP 40[13]）", job.get("error") or "")):
            result["action"] = "check_permission"
            if not job.get("failed_stage"):
                result["error"] = "全量周报 API 访问被拒，历史任务未保存详细原因。请核对品牌分析权限。" + (
                    "（HTTP 403）" if "403" in job["error"] else "（HTTP 401）")
        else:
            result["action"] = "retry"
        return result

    async def probe_permission(self, owner):
        from app.services.amazon_report_permissions import check_permission
        if external_calls_disabled():
            raise ReportFormatError("恢复会话已暂停外部请求")
        generation = self.client.credential_scope
        if not generation:
            raise ReportFormatError("请先配置 Amazon SP-API")
        if not self.probe_guard.acquire(blocking=False):
            raise ReportFormatError("正在检查周报权限，请稍后再试")
        try:
            result = await check_permission(self.client)
            if generation != self.client.credential_scope:
                raise ReportFormatError("授权已变更，请重新检测")
            stamp = now().isoformat()
            with self.db.write() as tx:
                previous = tx.get(PERMISSIONS, owner)
                value = {"generation": generation, "result": result}
                if previous:
                    tx.replace(PERMISSIONS, owner, value, expected_revision=previous.revision, updated_at=stamp)
                else:
                    tx.insert(PERMISSIONS, owner, value, created_at=stamp)
            return result
        finally:
            self.probe_guard.release()

    def archive_job(self, owner, job_id):
        with self.db.write() as tx:
            row = tx.get(JOBS, job_id)
            if (not row or row.payload["owner"] != owner or row.payload["channel"] != "api"
                    or row.payload["status"] not in {"blocked", "failed"}):
                raise ReportFormatError("只能归档已失败或暂停的全量 API 任务")
            stamp = now().isoformat()
            value = {**row.payload, "status": "archived", "updated_at": stamp}
            tx.replace(JOBS, job_id, value, expected_revision=row.revision, updated_at=stamp)
        return _public(value, PUBLIC_JOBS)

    @staticmethod
    def _requeue(tx, row, stamp):
        value = {**row.payload, "status": "queued", "next_check": None, "error": None,
                 "manager_attempts": 0, "updated_at": stamp}
        for field in ("error_code", "request_id", "failed_stage", "http_status"):
            value.pop(field, None)
        tx.replace(JOBS, row.id, value, expected_revision=row.revision, updated_at=stamp)
        return value

    def retry(self, owner, job_id):
        with self.db.write() as tx:
            row = tx.get(JOBS, job_id)
            if not row or row.payload["owner"] != owner or row.payload["status"] not in {"failed", "blocked"}:
                raise ReportFormatError("此任务无法重试")
            if row.payload["channel"] == "api" and row.payload["generation"] != self.client.credential_scope:
                raise ReportFormatError("Amazon 授权已变更，请按原周重新申请")
            if row.payload["channel"] == "api" and not row.payload.get("amazon_report_id"):
                self._check_report_access(owner, tx=tx)
            value = self._requeue(tx, row, now().isoformat())
        self.kick()
        return _public(value, PUBLIC_JOBS)

    def status(self, owner):
        with self.db.read() as tx:
            permission = tx.get(PERMISSIONS, owner)
            jobs = []
            last_success = {}
            for row in tx.list(JOBS):
                job = row.payload
                if job["owner"] != owner or job["status"] == "archived":
                    continue
                if job["status"] == "finished":
                    last_success.setdefault(job["channel"], row.updated_at)
                if len(jobs) < 20:
                    public = self._public_job(job)
                    if (public.get("action") == "check_permission" and permission
                            and permission.payload["generation"] == self.client.credential_scope
                            and permission.payload["result"].get("status") == "ok"
                            and permission.payload["result"]["checked_at"] > row.updated_at):
                        public["action"] = "retry"
                    jobs.append(public)
            reports = tx.list_fields(REPORTS, tuple(f"$.{key}" for key in PUBLIC_REPORTS), where={"$.owner": owner}, limit=16)
        return {"settings": self.public_settings(owner), "scopes": scope_options(self.taxonomy(owner)), "inbox_path": str(self.downloads),
                "aba_categories": [{"en": en, "zh": zh} for en, zh in ABA_CATEGORIES.items()],
                "storage": {"weekly_limit": WEEKLY_BYTES, "weekly_used": WEEKLY_BYTES - self.weekly_remaining(owner),
                            "browser_weekly_limit": BROWSER_WEEKLY_LIMIT,
                            "original_limit": ARCHIVE_BYTES, "original_days": ORIGINAL_DAYS,
                            "structured_weeks": STRUCTURED_WEEKS},
                "sources": self.list_sources(), "week": list(latest_ready_week()),
                "jobs": jobs, "last_success": last_success,
                "permission": permission.payload["result"] if permission and
                    permission.payload["generation"] == self.client.credential_scope else None,
                "reports": [dict(zip(PUBLIC_REPORTS, body[1:])) for body in reports]}

    def report(self, owner, report_id):
        with self.db.read() as tx:
            row = tx.get(REPORTS, report_id)
        if row and row.payload["owner"] == owner:
            return row.payload if "categories" in row.payload else tag_report(row.payload, self.anchors(owner), self.taxonomy(owner))
        return None

    def archive_list(self, owner, scope, offset):
        with self.db.read() as tx:
            rows = tx.list_fields(REPORTS, tuple(f"$.{key}" for key in PUBLIC_REPORTS),
                                  where={"$.owner": owner}, limit=1024)
        entries = [dict(zip(PUBLIC_REPORTS, row[1:])) for row in rows]
        nodes = self.taxonomy(owner)
        for entry in entries:
            entry["categories"] = [scope_labels(category["niche"]["id"], nodes)
                                   for category in json.loads(entry["categories"] or "[]")]
        if scope:
            entries = [entry for entry in entries if any(matches_scope(category, scope) for category in entry["categories"])]
        return {"reports": entries[offset:offset + 24], "total": len(entries)}

    def category_summary(self, owner, scope):
        nodes = self.taxonomy(owner)
        sort_week = latest_ready_week()[1]
        first = (date.fromisoformat(sort_week) - timedelta(weeks=7)).isoformat()
        with self.db.read() as tx:
            rows = tx.list_fields(REPORTS, ("$.kind", "$.niche", "$.period_end", "$.facts", "$.filter_verified"),
                                  where={"$.owner": owner, "$.marketplace": "US"}, limit=128)
        words = {}
        periods = set()
        for _, kind, niche, end, raw, _ in sorted(rows, key=lambda row: not row[5]):
            if not raw or not end or end < first:
                continue
            for fact in json.loads(raw):
                category = term_category(fact, niche=niche, nodes=nodes)
                if not matches_scope(category, scope):
                    continue
                key = normalized(fact["keyword"])
                item = words.setdefault(key, {"keyword": fact["keyword"], "category": category, "ranks": {}, "poe": None})
                if kind == SEARCH_TERMS and end <= sort_week and (rank := fact.get("frequency_rank")):
                    item["ranks"].setdefault(end, rank)
                    periods.add(end)
                elif kind == POE and fact.get("search_volume") is not None and (not item["poe"] or item["poe"]["date"] < end):
                    item["poe"] = {"date": end, "search_volume": fact["search_volume"], "growth90": fact.get("growth90")}
        counts = dict(rising=0, falling=0, stable=0, insufficient=0)
        emerging, impacts = [], []
        for value in words.values():
            trend = trend_summary(value.pop("ranks"), sort_week)
            counts[trend["status"]] += 1
            if trend["status"] == "rising":
                emerging.append({**value, "trend": trend})
            if value["poe"]:
                impacts.append(value)
        options = scope_options(nodes)
        children = [item for item in options if item.get("parent_id") == (scope or None)]
        return {"scope": scope_labels(scope, nodes) if scope else None, "children": children, "periods": sorted(periods),
                "terms": len(words), "trends": counts,
                "rising": sorted(emerging, key=lambda row: row["trend"]["recent_rank"])[:6],
                "poe": sorted(impacts, key=lambda row: row["poe"]["search_volume"], reverse=True)[:6]}

    def anchors(self, owner):
        with self.db.read() as tx:
            rows = tx.list_fields(REPORTS, ("$.niche", "$.facts"), where={"$.owner": owner, "$.kind": POE}, limit=20)
        facts = next((json.loads(raw) for _, niche, raw in rows if raw and is_cable_niche(niche)), [])
        return cable_anchors(facts)

    def niche_membership(self, owner, nodes):
        with self.db.read() as tx:
            rows = tx.list_fields(REPORTS, ("$.niche_id", "$.facts"), where={"$.owner": owner, "$.kind": POE}, limit=128)
        by_keyword = {}
        for _, niche_id, raw in rows:
            scope = f"poe:{niche_id}"
            if scope in nodes and raw:
                for fact in json.loads(raw):
                    by_keyword.setdefault(normalized(fact["keyword"]), set()).add(scope)
        return {term: next(iter(scopes)) for term, scopes in by_keyword.items() if len(scopes) == 1}

    def source_groups(self, owner, seed="", *, category_scope="", trend=""):
        """Short, reproducible suggestions from the latest selected research reports."""
        seed = normalized(seed)
        with self.db.read() as tx:
            rows = tx.list_fields(REPORTS, ("$.kind", "$.niche", "$.period_end", "$.facts", "$.filter_verified", "$.phrases", "$.source"),
                                  where={"$.owner": owner, "$.marketplace": "US"}, limit=128)
        latest = latest_ready_week()[1]
        begun = (date.fromisoformat(latest) - timedelta(weeks=7)).isoformat()
        recent = [(rid, kind, niche, end, json.loads(raw), verified, phrases, source)
                  for rid, kind, niche, end, raw, verified, phrases, source in rows
                  if raw and end and end >= begun]
        anchors = cable_anchors(next((facts for _, kind, niche, _, facts, _, _, _ in recent
                                      if kind == POE and is_cable_niche(niche)), []))
        ranks = {}
        references = {}
        nodes = self.taxonomy(owner)
        for report_id, kind, _, end, facts, _, _, _ in sorted(recent, key=lambda row: not row[5]):
            if kind == SEARCH_TERMS:
                for item in facts:
                    if rank := item.get("frequency_rank"):
                        key = normalized(item["keyword"])
                        ranks.setdefault(key, {}).setdefault(end, rank)
                        references.setdefault(key, {}).setdefault(end, {"report_id": report_id, "row": item["row"]})
        groups = {}
        seen = set()
        ordered = sorted(recent, key=lambda row: (row[1] == POE, row[3], bool(row[5])), reverse=True)
        for report_id, kind, niche, end, facts, verified, phrases, _ in ordered:
            scope = ", ".join(json.loads(phrases or "[]")) if verified and kind == SEARCH_TERMS else ""
            group_key = (kind, niche if kind == POE else end, scope)
            if group_key in groups:
                continue
            candidates = []
            for item in facts:
                key = normalized(item["keyword"])
                if key in seen:
                    continue
                category = term_category(item, niche=niche, anchors=anchors, nodes=nodes)
                search_text = (key, normalized(category["keyword_zh"]), normalized(niche))
                if seed and not any(seed in field for field in search_text):
                    continue
                direction = trend_summary(ranks.get(key, {}), latest)
                if not matches_scope(category, category_scope) or (trend and trend != direction["status"]):
                    continue
                for week in direction["weeks"]:
                    week.update(references.get(key, {}).get(week["end"], {}))
                seen.add(key)
                products = item["products"]
                candidates.append({"keyword": item["keyword"], "kind": kind, "brands": 0, "families": 0,
                    "observed_at": end, "category": category, "trend": direction,
                    "sources": [{"asin": product["asin"], "observed_at": end} for product in products],
                    "report": {"id": report_id, "row": item["row"], "period_end": end, "niche": niche,
                               "search_volume": item.get("search_volume"), "frequency_rank": item.get("frequency_rank"),
                               "department": item.get("department"), "clicked_category": item.get("clicked_category"),
                               "window_days": 360 if kind == POE else None}})
                if len(candidates) >= (12 if category_scope or trend else 4):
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

    def weekly_remaining(self, owner):
        today = now().date()
        week = (today - timedelta(days=today.weekday())).isoformat()
        with self.db.read() as tx:
            entries = tx.list_fields(JOBS, ("$.budget_bytes",), where={"$.owner": owner, "$.budget_week": week}, limit=1000)
        return max(0, WEEKLY_BYTES - sum(size or 0 for _, size in entries))

    def charge(self, job, size):
        today = now().date()
        week = (today - timedelta(days=today.weekday())).isoformat()
        previous = job.get("budget_bytes", 0) if job.get("budget_week") == week else 0
        self.update(job, budget_week=week, budget_bytes=previous + size)

    def managed_space(self):
        with self.db.read() as tx:
            files = tx.list_fields(REPORTS, ("$.sha256", "$.size"), where={"$.original_state": "managed"}, limit=10000)
        sizes = {checksum: size for _, checksum, size in files}
        return max(0, ARCHIVE_BYTES - sum(size + 33 for size in sizes.values()))

    def maintain(self):
        today = now().date()
        if self.maintained_on == today:
            return
        expiry = today.isoformat()
        oldest = (today - timedelta(weeks=STRUCTURED_WEEKS)).isoformat()
        stamp = now().isoformat()
        with self.db.write() as tx:
            selected = tx.list_fields(REPORTS, ("$.sha256", "$.original_state", "$.original_expires_at", "$.period_end", "$.retained"), where={}, limit=10000)
            protected = {sha for _, sha, state, end, _, _ in selected if not state or (state == "managed" and end and end > expiry)}
            for rid, checksum, state, end, period, retained in selected:
                aged = state == "managed" and end and end <= expiry
                old = retained and period and period < oldest
                if not aged and not old:
                    continue
                row = tx.get(REPORTS, rid)
                patch = {}
                if aged:
                    if checksum not in protected:
                        original_path(self.root, checksum).unlink(missing_ok=True)
                    patch.update(original_state="expired", encrypted_original=None)
                if old:
                    patch.update(facts=[], retained=0, covered_phrases=[])
                tx.replace(REPORTS, rid, {**row.payload, **patch}, expected_revision=row.revision, updated_at=stamp)
        self.maintained_on = today

    def _commit(self, job, archive, checksum, parsed, *, size=None, state="source_only"):
        report_id = digest(job["owner"], checksum, *parsed["phrases"],
                           *([parsed["clicked_filter"]] if parsed.get("clicked_filter") else []),
                           *(["requested_scope", job["requested_scope"]] if job.get("requested_scope") else []))[:32]
        stamp = now().isoformat()
        anchors = self.anchors(job["owner"])
        if is_cable_niche(parsed.get("niche")):
            anchors |= cable_anchors(parsed["facts"])
        nodes = self.taxonomy(job["owner"])
        membership = self.niche_membership(job["owner"], nodes) if parsed["kind"] == SEARCH_TERMS else None
        parsed = tag_report({**parsed, "niche_id": job.get("niche_id"), "requested_scope": job.get("requested_scope")},
                            anchors, nodes, membership)
        facts = parsed["facts"]
        if archive:
            state, size = "managed", archive.size
        value = dict(**parsed, owner=job["owner"], marketplace="US", source=job["channel"],
                     report_id=report_id, sha256=checksum, size=size, display_name=job["name"],
                     imported_at=stamp, retained=len(facts), original_state=state,
                     original_expires_at=(now().date() + timedelta(days=ORIGINAL_DAYS)).isoformat() if archive else None,
                     encrypted_original=checksum + ".gcm" if archive else None)
        with self.db.write() as tx:
            existing = tx.get(REPORTS, report_id)
            if (archive and (not existing or existing.payload.get("original_state") in {None, "managed"})
                    and not original_path(self.root, checksum).is_file()):
                archive.commit(checksum)
            if not existing:
                tx.insert(REPORTS, report_id, value, created_at=stamp)
            row = tx.get(JOBS, job["job_id"])
            tx.replace(JOBS, row.id, {**row.payload, "status": "finished", "report_id": report_id,
                "error": None, "next_check": None, "updated_at": stamp}, expected_revision=row.revision, updated_at=stamp)

    def parse(self, job, binary, expected_week):
        prefix = binary.peek(4)[:4]
        record = parse_report(binary, focus=job.get("focus") or (), expected_week=expected_week,
                              minimum_scope_share=MINIMUM_BROWSER_SCOPE_SHARE if job.get("require_scope") else None,
                              clicked_filter=job.get("clicked_filter", ""))
        record["original_suffix"] = ".json.gz" if prefix.startswith(b"\x1f\x8b") else (
            ".json" if prefix.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"{") else ".csv")
        return record

    def store_file(self, job, file, *, expected_week=None):
        before = os.fstat(file.fileno())
        if before.st_size > WEEKLY_BYTES or before.st_size + 33 > self.managed_space():
            checksum = hashlib.sha256()
            for chunk in iter(lambda: file.read(CHUNK), b""):
                checksum.update(chunk)
            file.seek(0)
            with os.fdopen(os.dup(file.fileno()), "rb") as parsing:
                record = self.parse(job, parsing, expected_week)
            after = os.fstat(file.fileno())
            if (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (before.st_size, before.st_mtime_ns, before.st_ctime_ns):
                raise ReportFormatError("报表在读取期间发生变化，请重试")
            self._commit(job, None, checksum.hexdigest(), record, size=before.st_size,
                         state="source_only" if job["channel"] == "downloads" else "structured_only")
            return
        with EncryptedReport(self.root) as archive:
            for chunk in iter(lambda: file.read(CHUNK), b""):
                archive.write(chunk)
            after = os.fstat(file.fileno())
            if (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (before.st_size, before.st_mtime_ns, before.st_ctime_ns):
                raise ReportFormatError("报表在读取期间发生变化，请重试")
            self._process(job, archive, archive.seal(), expected_week=expected_week)

    def _process(self, job, encrypted, checksum, *, expected_week=None):
        with open_report(encrypted.path) as binary:
            record = self.parse(job, binary, expected_week)
        self._commit(job, encrypted, checksum, record)

    def _import_download(self, job):
        selected = next((row for row in self.list_sources() if row["source_id"] == job["source_id"]), None)
        if not selected:
            raise ReportFormatError("下载文件已移动或被替换，请重新选取")
        path = self.downloads / selected["name"]
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as file:
            before = os.fstat(file.fileno())
            if digest(path.name, before.st_size, before.st_mtime_ns, before.st_ino) != job["source_id"]:
                raise ReportFormatError("下载文件发生变化，请等待完成后重试")
            if job.get("scheduled"):
                if before.st_size > self.weekly_remaining(job["owner"]):
                    raise ExportPaused("本周自动导入配额不足，可手动提取或下周重试")
                self.charge(job, before.st_size)
            self.store_file(job, file)

    async def _sp_request(self, job, method, path, **kwargs):
        if self.client.credential_scope != job["generation"]:
            raise ReportFormatError("Amazon 账号或授权已变更，请重新申请")
        job["_stage"] = ("create" if method == "POST" else "list" if path.endswith("/reports")
                         else "document" if "/documents/" in path else "status")
        return await self.client._official_request(method, path, single_attempt=True,
            _business_operation="search_terms_report", _marketplace_id=US,
            headers={"User-Agent": AGENT}, **kwargs)

    async def _api(self, job):
        if job.get("scheduled"):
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
        limit = min(self.weekly_remaining(job["owner"]), self.managed_space() - 33)
        if limit <= 0:
            raise ExportPaused("报表下载或原件归档配额已用完")
        with EncryptedReport(self.root) as archive:
            job["_stage"] = "download"
            async with httpx.AsyncClient(timeout=45, follow_redirects=False) as downloader:
                async with downloader.stream("GET", url.geturl(), headers={"User-Agent": AGENT}) as response:
                    response.raise_for_status()
                    async for chunk in response.aiter_raw(CHUNK):
                        if archive.size + len(chunk) > limit:
                            self.charge(job, min(limit, archive.size + len(chunk)))
                            raise ExportPaused("SP-API 周报超过报表下载配额，可手动下载后提取")
                        await asyncio.to_thread(archive.write, chunk)
            self.charge(job, archive.size)
            if self.client.credential_scope != job["generation"]:
                raise ReportFormatError("Amazon 账号或授权已变更，请重新申请")
            checksum = await asyncio.to_thread(archive.seal)
            await asyncio.to_thread(self._process, job, archive, checksum, expected_week=expected)

    async def _browser(self, job):
        if external_calls_disabled():
            raise ExportPaused("恢复会话已暂停外部下载")
        if job.get("scheduled") and not self.settings(job["owner"])[job["channel"]]:
            raise ExportPaused("定时下载已暂停")
        if job["channel"] == "browser_weekly" and not job.get("download_confirmed"):
            saved = self.settings(job["owner"])
            scope = job.get("requested_scope") or ""
            if job.get("scheduled") and (
                scope != saved["monitor_scope"] or (job.get("clicked_filter") or "") != saved["clicked_filter"]
                or not job.get("focus") or job["focus"][0] not in self.planned_focus(saved)
            ):
                raise ExportPaused("监测范围已变更，已暂停旧筛选周报")
            if scope and (not job.get("focus") or tuple(job["focus"]) != self.planned_focus(
                    {**saved, "monitor_scope": scope})):
                raise ExportPaused("旧任务的筛选词与细分类目不一致，请重新选择后下载")
        # Respect the application-wide Amazon integration switch. The browser
        # budget is additionally bounded by the dedicated download adapter.
        integration_runtime.check_enabled(AMAZON_SP)
        limit = self.weekly_remaining(job["owner"])
        if job["channel"] == "browser_weekly":
            limit = min(limit, BROWSER_WEEKLY_LIMIT)
        if limit <= 0:
            raise ExportPaused("本周自动报表配额已用完")
        async with seller_central_browser.temporary_export() as (control, directory):
            control.download_limit = limit
            try:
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
            except DownloadBudgetExceeded:
                self.charge(job, limit)
                raise
            size = path.stat().st_size
            self.charge(job, size)
            self.update(job, size=size)
            await asyncio.to_thread(self._store_browser_file, job, path)

    def _store_browser_file(self, job, path):
        with path.open("rb") as file:
            expected = (job["period_start"], job["period_end"]) if job["channel"] == "browser_weekly" else None
            self.store_file(job, file, expected_week=expected)

    def _plan(self):
        self.maintain()
        with self.db.read() as tx:
            settings = tx.list(SETTINGS)
        _start, end = latest_ready_week()
        for row in settings:
            policy = {"owner": row.id, **row.payload}
            remaining = self.weekly_remaining(row.id)
            if not remaining:
                continue
            if policy.get("watch_downloads"):
                for source in self.list_sources(after=policy["watch_from"]):
                    if source["size"] <= remaining:
                        clicked = policy.get("clicked_filter", "") if source["kind"] == SEARCH_TERMS else ""
                        file_focus = self._import_focus(policy)
                        if source["kind"] == SEARCH_TERMS and not (file_focus or clicked):
                            continue
                        identity = f"file:{source['source_id']}"
                        if policy.get("monitor_scope") or clicked:
                            identity += f":{policy.get('monitor_scope') or ''}:{clicked}"
                        self._submit(row.id, identity, dict(channel="downloads", scheduled=True,
                                     focus=file_focus, clicked_filter=clicked,
                                     requested_scope=policy.get("monitor_scope"), **source))
            if external_calls_disabled():
                continue
            if policy.get("browser_poe"):
                self.enqueue_browser(row.id, POE, scheduled=True)
            if not policy.get("browser_weekly"):
                continue
            focus = self.planned_focus(policy)
            if not focus:
                continue
            with self.db.read() as tx:
                current = tx.list_fields(REPORTS, ("$.covered_phrases", "$.facts", "$.clicked_filter", "$.requested_scope"),
                    where={"$.owner": row.id, "$.kind": SEARCH_TERMS, "$.period_end": end}, limit=32)
                jobs = tx.list_fields(JOBS, ("$.status", "$.download_confirmed"),
                    where={"$.owner": row.id, "$.channel": "browser_weekly", "$.period_end": end}, limit=4)
            scope = policy.get("monitor_scope") or ""
            clicked = policy.get("clicked_filter") or ""
            current = [entry for entry in current if (entry[3] or "") == clicked and (entry[4] or "") == scope]
            covered = {term for _, phrases, *_ in current for term in json.loads(phrases or "[]")}
            if not scope:
                observed = [normalized(fact["keyword"]) for _, _, facts, *_ in current for fact in json.loads(facts or "[]")]
                covered.update(term for term in focus if any(term in word for word in observed))
            need = next((term for term in focus if term not in covered), None)
            # Keep the weekly cap and serialize requests already confirmed in Amazon.
            if need and len(jobs) < 3 and all(status == "finished" or (
                status in {"blocked", "failed"} and not confirmed
            ) for _, status, confirmed in jobs):
                self.enqueue_browser(row.id, SEARCH_TERMS, scheduled=True, term=need)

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
                if not self.sync_guard.acquire(blocking=False):
                    self.update(job, status="waiting", next_check=(now() + timedelta(seconds=10)).isoformat())
                    return
                try:
                    await self._browser(job)
                finally:
                    self.sync_guard.release()
        except RuntimeDenied as exc:
            self.update(job, status="blocked", error=str(exc))
        except ExportPaused as exc:
            self.update(job, status="blocked", error=str(exc))
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 429:
                try:
                    delay = min(300, max(60, float(exc.response.headers.get("Retry-After", "60"))))
                except ValueError:
                    delay = 60
                self.update(job, status="waiting", next_check=(now() + timedelta(seconds=delay)).isoformat())
            else:
                if job["channel"] == "api":
                    from app.services.amazon_report_permissions import describe_error
                    stage = "lwa" if exc.request.url.path.endswith("/auth/o2/token") else job.get("_stage", "create")
                    self.update(job, status="blocked" if status in {401, 403} else "failed",
                                http_status=status, **describe_error(exc, stage))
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
        self.translation_task = asyncio.create_task(self._run_translations())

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
        if self.translation_task:
            self.translation_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.translation_task
            self.translation_task = None
        if self.lease is not None:
            os.close(self.lease)
            self.lease = None
        self.wake = None


report_inbox = ReportInbox()
