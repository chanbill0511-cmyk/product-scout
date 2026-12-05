"""Explicitly identified, dedicated Chrome profile for Seller Central exports."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlencode

import websockets

from app.services.amazon_report_parser import ReportFormatError, normalized

SELLER = "https://sellercentral.amazon.com"
ANALYTICS = SELLER + "/brand-analytics/dashboard/top-search-terms"
DOWNLOADS = SELLER + "/brand-analytics/download-manager"
POE_URL = SELLER + "/opportunity-explorer/explore/niche/{niche}/search-queries"
DOWNLOAD_LIMIT = 64 * 1024**2
AGENT = "Agent/ProductScout"
LOGIN_REQUIRED = "请先通过「打开卖家后台」登录 ProductScout 的专用 Chrome，然后重试"
PROBE = r"""
if (location.href === 'about:blank' || document.readyState === 'loading') return null;
const seller = window.location.hostname === 'sellercentral.amazon.com';
const text = document.body?.innerText || '';
const blocked = !seller || /captcha|\/ap\/signin|mfa/i.test(location.href)
  || /请输入验证码|两步验证|Solve this puzzle|Enter the characters|Access Denied|无权访问/.test(text);
if (blocked) return {blocked:true,url:location.pathname};
const elements = [];
function collect(root) {
  for (const el of root.querySelectorAll('*')) {
    elements.push(el);
    if (el.shadowRoot) collect(el.shadowRoot);
  }
}
collect(document);
const visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
const label = el => ((el.innerText || el.textContent || el.getAttribute('aria-label') || '').trim()).replace(/\s+/g, ' ');
const control = (el) => el.matches('button, a, [role=button], kat-button') && visible(el)
  && !el.disabled && el.getAttribute('aria-disabled') !== 'true';
const action = (elements, names) => {
  const found = elements.find(el => control(el) && names.includes(label(el)));
  if (!found) return false;
  found.click();
  return true;
};
"""


class ExportPaused(ReportFormatError):
    pass


class DevTools:
    def __init__(self, socket):
        self.socket = socket
        self.sequence = 0
        self.events = []

    async def message(self, timeout=10):
        return json.loads(await asyncio.wait_for(self.socket.recv(), timeout))

    async def call(self, method, params=None, session=None):
        self.sequence += 1
        identity = self.sequence
        data = dict(id=identity, method=method, params=params or {})
        if session:
            data["sessionId"] = session
        await self.socket.send(json.dumps(data))
        deadline = asyncio.get_running_loop().time() + 15
        while asyncio.get_running_loop().time() < deadline:
            answer = await self.message(max(0.1, deadline - asyncio.get_running_loop().time()))
            if answer.get("id") == identity:
                if "error" in answer:
                    raise ExportPaused("Chrome 下载控制暂不可用，请重新打开专用浏览器")
                return answer.get("result", {})
            if answer.get("method", "").startswith("Browser.download"):
                self.events.append(answer)
        raise ExportPaused("Chrome 下载控制未响应")

    async def page(self, url):
        target = (await self.call("Target.createTarget", {"url": url, "background": True}))["targetId"]
        session = (await self.call("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
        return target, session

    async def evaluate(self, session, expression, data=None):
        script = "(() => { const data = " + json.dumps(data, ensure_ascii=True) + ";\n" + PROBE + expression + "})()"
        result = await self.call("Runtime.evaluate", {"expression": script, "returnByValue": True}, session)
        if result.get("exceptionDetails"):
            raise ExportPaused("卖家后台控件已变化，请查看页面状态")
        value = (result.get("result") or {}).get("value")
        if isinstance(value, dict) and value.get("blocked"):
            raise ExportPaused(LOGIN_REQUIRED)
        return value

    async def wait_ui(self, session, expression, data=None, *, seconds=28):
        deadline = asyncio.get_running_loop().time() + seconds
        while asyncio.get_running_loop().time() < deadline:
            value = await self.evaluate(session, expression, data)
            if value:
                return value
            await asyncio.sleep(0.6)
        raise ExportPaused("卖家后台未显示所需报表控件，请核对账号权限和页面")

    async def frame_id(self, session):
        tree = await self.call("Page.getFrameTree", session=session)
        return tree["frameTree"]["frame"]["id"]

    async def wait_download(self, folder, frame_id=None):
        download = None
        deadline = asyncio.get_running_loop().time() + 90
        while asyncio.get_running_loop().time() < deadline:
            if self.events:
                event = self.events.pop(0)
            else:
                try:
                    event = await self.message(min(5, max(0.1, deadline - asyncio.get_running_loop().time())))
                except asyncio.TimeoutError:
                    continue
            params = event.get("params") or {}
            if (event.get("method") == "Browser.downloadWillBegin" and download is None
                    and (frame_id is None or params.get("frameId") == frame_id)):
                download = params.get("guid")
            elif download and event.get("method") == "Browser.downloadProgress" and params.get("guid") == download:
                if max(params.get("receivedBytes", 0), params.get("totalBytes", 0)) > DOWNLOAD_LIMIT:
                    await self.call("Browser.cancelDownload", {"guid": download})
                    raise ExportPaused("下载超出 64 MiB，已停止。需要核对 Amazon 是否实际应用筛选")
                if params.get("state") == "canceled":
                    raise ExportPaused("Amazon 下载未完成，可以重试")
                if params.get("state") == "completed" and re.fullmatch(r"[a-zA-Z0-9-]+", download or ""):
                    path = folder / download
                    if path.is_file() and not path.is_symlink() and path.stat().st_size <= DOWNLOAD_LIMIT:
                        return path
        if download:
            with suppress(ExportPaused):
                await self.call("Browser.cancelDownload", {"guid": download})
        raise ExportPaused("等待下载超时，可以重试")


class SellerCentralBrowser:
    def __init__(self, profile=None):
        self.profile = Path(profile or Path.home() / "Library/Application Support/ProductScout Report Browser")
        self.process = None

    def _endpoint(self):
        try:
            port, path, *_ = (self.profile / "DevToolsActivePort").read_text().splitlines()
            if port.isdigit() and 1024 < int(port) < 65536 and re.fullmatch(r"/devtools/browser/[a-zA-Z0-9-]+", path):
                return f"ws://127.0.0.1:{port}{path}"
        except (OSError, ValueError):
            pass
        return None

    @asynccontextmanager
    async def connection(self):
        endpoint = self._endpoint()
        if not endpoint:
            raise ExportPaused(LOGIN_REQUIRED)
        try:
            socket = await websockets.connect(endpoint, open_timeout=3, max_size=4 * 1024**2)
        except (OSError, asyncio.TimeoutError, websockets.WebSocketException) as exc:
            raise ExportPaused(LOGIN_REQUIRED) from exc
        try:
            control = DevTools(socket)
            product = await control.call("Browser.getVersion")
            if AGENT not in product.get("userAgent", ""):
                raise ExportPaused("请从 ProductScout 打开标记了自动化身份的专用 Chrome")
            yield control
        finally:
            await socket.close()

    async def launch(self):
        try:
            async with self.connection() as control:
                targets = (await control.call("Target.getTargets")).get("targetInfos", [])
                target = next((t for t in targets if t.get("type") == "page" and
                    str(t.get("url", "")).startswith(SELLER + "/")), None)
                if target:
                    await control.call("Target.activateTarget", {"targetId": target["targetId"]})
                else:
                    await control.call("Target.createTarget", {"url": SELLER})
                return
        except ExportPaused:
            if self.process and self.process.poll() is None:
                raise ExportPaused("专用 Chrome 正在启动，稍后再试")
        chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        executable = str(chrome) if chrome.is_file() else shutil.which("google-chrome")
        if not executable:
            raise ExportPaused("需要本机 Google Chrome 才能使用卖家后台下载")
        self.profile.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.profile, 0o700)
        ua = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko) Chrome Safari/537.36 " + AGENT
        self.process = subprocess.Popen([executable, f"--user-data-dir={self.profile}", "--remote-debugging-port=0",
                                         "--remote-debugging-address=127.0.0.1", f"--user-agent={ua}",
                                         "--no-first-run", "--no-default-browser-check", SELLER],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    @asynccontextmanager
    async def temporary_export(self):
        with tempfile.TemporaryDirectory(prefix="productscout-amazon-export-") as directory:
            folder = Path(directory)
            async with self.connection() as control:
                await control.call("Browser.setDownloadBehavior", {"behavior":"allowAndName",
                    "downloadPath": str(folder), "eventsEnabled": True})
                try:
                    yield control, folder
                finally:
                    with suppress(ExportPaused, OSError, websockets.WebSocketException):
                        await control.call("Browser.setDownloadBehavior", {"behavior":"default"})

    async def poe(self, control, folder, niche):
        if not re.fullmatch(r"[0-9a-f]{32}", niche):
            raise ExportPaused("请填写 POE 细分市场的有效链接")
        page, session = await control.page(POE_URL.format(niche=niche))
        try:
            frame = await control.frame_id(session)
            await control.wait_ui(session, """
                return location.pathname.endsWith('/search-queries') &&
                  /此细分市场中的搜索词|Search terms in this niche/i.test(text)
                  && /美国|United States/.test(text)
                  && action(elements, ['下载','Download']);
                """)
            return await control.wait_download(folder, frame)
        finally:
            await control.call("Target.closeTarget", {"targetId": page})

    async def search_terms(self, control, folder, job, checkpoint):
        end, start, term = job["period_end"], job["period_start"], job["focus"][0]
        dates = [start.replace("-", "/"), end.replace("-", "/"), start, end]
        matcher = r"""
const signature = el => {
  const cells = [...el.querySelectorAll('td,[role=cell]')];
  return cells.slice(0,-1).map(label).join('|') || label(el);
};
const rows = elements.filter(el => el.matches('tr,[role=row]') && visible(el)
  && /热门搜索词|Top Search Terms|Amazon Search Terms/.test(label(el))
  && /(?:\bUS\b|美国|United States)/.test(label(el))
  && (label(el).includes(data[0]) || label(el).includes(data[2]))
  && (label(el).includes(data[1]) || label(el).includes(data[3])));
"""
        manager, ms = await control.page(DOWNLOADS)
        try:
            frame = await control.frame_id(ms)
            await control.wait_ui(ms, """
              return /下载管理器|Download Manager/i.test(text)
                && elements.some(el=>el.matches('table,[role=table],kat-table'));
              """)
            if job.get("download_before") is None:
                before = await control.evaluate(ms, matcher + "return rows.map(signature);", dates)
                target = ANALYTICS + "?" + urlencode({"view-id":"top-search-terms-default-view",
                    "reporting-range":"weekly", "weekly-week": end, "country-id":"us"})
                page, session = await control.page(target)
                try:
                    await control.wait_ui(session, """
                      const box = elements.find(el=>el.matches('input') && visible(el) &&
                        /按关键字搜索|search by keyword|search terms?/i.test(el.placeholder || el.getAttribute('aria-label') || ''));
                      if (!box || !/热门搜索词|Top Search Terms/i.test(text) || !text.includes(data.end)) return false;
                      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
                      set.call(box,data.term); box.dispatchEvent(new Event('input',{bubbles:true,composed:true}));
                      box.dispatchEvent(new Event('change',{bubbles:true,composed:true}));
                      return true;
                      """, dict(end=end,term=term))
                    await control.wait_ui(session, "return action(elements, ['细化结果','Refine results','Refine Results']);")
                    await control.wait_ui(session, """
                      const shown = elements.filter(e=>e.matches('a[href*="amazon.com/s?"]') && visible(e));
                      return shown.length && shown.every(e=>label(e).toLowerCase().includes(data));
                      """, normalized(term))
                    if not await control.evaluate(session, "return elements.some(el=>control(el) && ['生成下载项','Generate Download'].includes(label(el)));"):
                        raise ExportPaused("未找到热门搜索词的生成下载项按钮")
                    checkpoint(download_before=before)
                    if not await control.evaluate(session, "return action(elements,['生成下载项','Generate Download']);"):
                        checkpoint(download_before=None)
                        raise ExportPaused("未提交周报下载请求，可重试")
                    await control.evaluate(session, """
                      const dialogs = elements.filter(el=>el.matches('[role=dialog],dialog,kat-modal') && visible(el));
                      return dialogs.some(dialog=>action(elements.filter(el=>dialog.contains(el)),['生成下载项','Generate Download']));
                      """)
                finally:
                    await control.call("Target.closeTarget", {"targetId": page})
                job["download_before"] = before
            before = job["download_before"]
            await control.call("Page.reload", {}, ms)
            new_file = await control.evaluate(ms, matcher + """
                const fresh = rows.filter(el=>!data[4].includes(signature(el)));
                if (fresh.length !== 1) return false;
                return action([...fresh[0].querySelectorAll('a,button,kat-button,[role=button]')],['下载','Download']);
                """, [*dates, before])
            if not new_file:
                return None
            return await control.wait_download(folder, frame)
        finally:
            await control.call("Target.closeTarget", {"targetId": manager})


seller_central_browser = SellerCentralBrowser()
