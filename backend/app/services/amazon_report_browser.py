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
from urllib.parse import urlencode, urlsplit

import websockets

from app.services.amazon_report_parser import ReportFormatError, normalized
from app.services.amazon_report_taxonomy import checked_niche_id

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
const point = node => {
  if (!node || document.visibilityState !== 'visible' || !document.hasFocus()) return null;
  node.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
  const r = node.getBoundingClientRect();
  const x=r.left+r.width/2, y=r.top+r.height/2;
  let actual=document.elementFromPoint(x,y);
  while (actual?.shadowRoot) {
    const next=actual.shadowRoot.elementFromPoint(x,y);
    if (!next || next===actual) break;
    actual=next;
  }
  return within(actual,node) ? {x,y} : null;
};
const button = (nodes, names) => point(nodes.find(el=>control(el) && names.includes(label(el))));
const within = (node, parent) => {
  for (let el=node;el;el=el.parentElement || el.getRootNode().host) if (el===parent) return true;
  return false;
};
"""


class ExportPaused(ReportFormatError):
    pass


class DownloadBudgetExceeded(ExportPaused):
    pass


class DevTools:
    def __init__(self, socket):
        self.socket = socket
        self.sequence = 0
        self.events = []
        self.page_openers = {}
        self.download_limit = DOWNLOAD_LIMIT

    async def message(self, timeout=10):
        message = json.loads(await asyncio.wait_for(self.socket.recv(), timeout))
        if message.get("method") in {"Target.targetCreated", "Target.targetInfoChanged"}:
            target = (message.get("params") or {}).get("targetInfo") or {}
            if target.get("type") == "page" and target.get("openerId"):
                self.page_openers[target["targetId"]] = target["openerId"]
        return message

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

    async def wait_ui(self, session, expression, data=None, *, seconds=28, required=True):
        deadline = asyncio.get_running_loop().time() + seconds
        while asyncio.get_running_loop().time() < deadline:
            value = await self.evaluate(session, expression, data)
            if value:
                return value
            await asyncio.sleep(0.6)
        if required:
            raise ExportPaused("卖家后台未显示所需报表控件，请核对账号权限和页面")
        return None

    async def frame_id(self, session):
        tree = await self.call("Page.getFrameTree", session=session)
        return tree["frameTree"]["frame"]["id"]

    async def click(self, session, point):
        for event in ("mousePressed", "mouseReleased"):
            await self.call("Input.dispatchMouseEvent", {"type":event, **point, "button":"left", "clickCount":1}, session)

    async def download_origin(self, params, frame_id, opener):
        frame = params.get("frameId")
        if frame_id is None or frame == frame_id:
            return True
        url = urlsplit(params.get("url", ""))
        if not opener or url.scheme != "https" or not (url.hostname or "").endswith(".amazonaws.com"):
            return False
        if self.page_openers.get(frame) == opener:
            return True
        targets = (await self.call("Target.getTargets")).get("targetInfos", [])
        return self.page_openers.get(frame) == opener or any(target.get("type") == "page" and target.get("targetId") == frame
                   and target.get("openerId") == opener for target in targets)

    async def wait_download(self, folder, frame_id=None, opener=None):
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
                    and await self.download_origin(params, frame_id, opener)):
                download = params.get("guid")
            elif download and event.get("method") == "Browser.downloadProgress" and params.get("guid") == download:
                if max(params.get("receivedBytes", 0), params.get("totalBytes", 0)) > self.download_limit:
                    await self.call("Browser.cancelDownload", {"guid": download})
                    raise DownloadBudgetExceeded(f"下载超过 {self.download_limit / 1024**2:g} MiB 的剩余配额，已停止")
                if params.get("state") == "canceled":
                    raise ExportPaused("Amazon 下载未完成，可以重试")
                if params.get("state") == "completed" and re.fullmatch(r"[a-zA-Z0-9-]+", download or ""):
                    path = folder / download
                    if path.is_file() and not path.is_symlink() and path.stat().st_size <= self.download_limit:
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

    async def launch(self, *, start_url=SELLER):
        if start_url not in (SELLER, "about:blank"):
            raise ValueError("Unsupported launch destination")
        try:
            async with self.connection() as control:
                if start_url == "about:blank":
                    return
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
                                         "--no-first-run", "--no-default-browser-check", start_url],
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
        if not checked_niche_id(niche):
            raise ExportPaused("请填写 POE 细分市场的有效链接")
        page, session = await control.page(POE_URL.format(niche=niche))
        try:
            frame = await control.frame_id(session)
            await control.wait_ui(session, """
                return location.pathname.endsWith('/search-queries') &&
                  /此细分市场中的搜索词|Search terms in this niche/i.test(text)
                  && /美国|United States/.test(text)
                  && action(elements, ['下载','Download']);
                """, seconds=50)
            return await control.wait_download(folder, frame)
        finally:
            await control.call("Target.closeTarget", {"targetId": page})

    async def poe_branch(self, path):
        async with self.connection() as control:
            page, session = await control.page(SELLER + "/opportunity-explorer/explore/search?search_type=KEYWORD")
            try:
                await control.call("Page.bringToFront", session=session)
                await control.wait_ui(session, "return action(elements,['按分类查找机会','Browse by category','Browse opportunities by category']);")
                last = []
                for name in path:
                    last = await control.wait_ui(session, """
                        const options=elements.filter(el=>el.matches('[role=option]')&&visible(el));
                        const match=options.find(el=>label(el)===data);
                        if (!match) return false;
                        const previous=options.map(label);
                        match.click(); return previous;
                        """, name)
                following = await control.wait_ui(session, """
                    const names=elements.filter(el=>el.matches('[role=option]')&&visible(el)).map(label);
                    return names.length && names.some(name=>!data.includes(name)) ? names : false;
                    """, last, seconds=4, required=False) or []
                view = await control.wait_ui(session, "return button(elements,['查看商品分类','View product category','View category']);")
                await control.click(session, view)
                result = await control.wait_ui(session, """
                    const title=elements.filter(e=>e.matches('h1,h2,h3,[role=heading]')&&visible(e)).map(label);
                    if (!title.some(value=>value.includes(data) && /美国商城|United States|US store/.test(value))) return false;
                    const rows=elements.filter(e=>e.matches('tr,[role=row]')&&visible(e));
                    const links=rows.map(row=>elements.find(e=>e.matches('a[href*="/explore/niche/"]')&&within(e,row)&&visible(e)&&label(e)));
                    const niches=links.filter(Boolean).slice(0,25).map(a=>({en:label(a), id:new URL(a.href).pathname.split('/')[4]}));
                    if (!niches.length && !/未找到|No results|No niches/i.test(text)) return false;
                    return {niches,query:new URLSearchParams(location.search).get('browsenodes')};
                    """, path[-1], seconds=40)
                return {**result, "children": following}
            finally:
                await control.call("Target.closeTarget", {"targetId": page})

    async def select_clicked_category(self, control, session, category):
        picker = """
          const ddl=elements.find(el=>el.matches('kat-dropdown')&&visible(el)&&/^(点击量最高的分类|Top Clicked Categor)/i.test(label(el.parentElement)));
          if (!ddl) return false;
        """
        start = await control.wait_ui(session, picker + """
          const b=elements.find(el=>within(el,ddl)&&el.matches('button,[role=combobox]')&&visible(el));
          return point(b||ddl);
          """)
        await control.click(session, start)
        option = await control.wait_ui(session, picker + """
          const choice=elements.find(el=>within(el,ddl)&&el.matches('option,kat-option,[role=option]')&&visible(el)&&label(el)===data);
          return point(choice);
          """, category)
        await control.click(session, option)
        return await control.wait_ui(session, picker + "return ddl.value && elements.some(e=>within(e,ddl)&&visible(e)&&label(e)===data) ? ddl.value : false;", category)

    async def search_terms(self, control, folder, job, checkpoint):
        end, start = job["period_end"], job["period_start"]
        term = next(iter(job["focus"]), "")
        clicked_category = job.get("clicked_filter")
        if not clicked_category and not re.search(r"[^\W_]", term):
            raise ExportPaused("请选择搜索词或点击量最高的分类，禁止全量下载")
        dates = [start.replace("-", "/"), end.replace("-", "/"), start, end]
        matcher = r"""
const signature = el => {
  const cells = [...el.children];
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
            if not job.get("download_confirmed"):
                before = await control.evaluate(ms, matcher + "return rows.map(signature);", dates)
                target = ANALYTICS + "?" + urlencode({"view-id":"top-search-terms-default-view",
                    "reporting-range":"weekly", "weekly-week": end, "country-id":"us"})
                page, session = await control.page(target)
                try:
                    await control.call("Page.bringToFront", session=session)
                    await control.wait_ui(session, """
                      const box = elements.find(el=>el.matches('input') && visible(el) &&
                        /按关键[字词]搜索|search by keyword|search terms?/i.test(el.placeholder || el.getAttribute('aria-label') || ''));
                      const choices = elements.filter(el=>el.matches('kat-dropdown,select,[role=combobox]') && visible(el));
                      const values = new Set(choices.map(el=>el.value || el.getAttribute('value')));
                      if (!box || !/热门搜索词|Top Search Terms/i.test(text) || ![data,'weekly','us'].every(v=>values.has(v))) return false;
                      if (!elements.some(el=>el.matches('a[href*="amazon.com/s?"]') && visible(el))) return false;
                      box.focus(); box.select();
                      return true;
                      """, end, seconds=50)
                    if term:
                        await control.call("Input.insertText", {"text": term}, session)
                    selected = await self.select_clicked_category(control, session, clicked_category) if clicked_category else None
                    refine = await control.wait_ui(session, "return button(elements, ['细化结果','Refine results','Refine Results']);")
                    await control.click(session, refine)
                    await control.wait_ui(session, r"""
                      const shown = elements.filter(el=>el.matches('a[href*="amazon.com/s?"]') && visible(el));
                      const terms = shown.map(el=>new URL(el.href).searchParams.get('k'));
                      const ddl=elements.find(el=>el.matches('kat-dropdown')&&visible(el)&&/^(点击量最高的分类|Top Clicked Categor)/i.test(label(el.parentElement)));
                      const tokens=value=>value.normalize('NFKC').toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
                      const requested=tokens(data[0]);
                      // Amazon also returns "travel size essentials" for "travel essentials".
                      // Verify every visible result before allowing SIMPLE export.
                      const matches=term=>term && (term.normalize('NFKC').toLowerCase().includes(data[0])
                        || requested.every(word=>tokens(term).includes(word)));
                      const box=elements.find(el=>el.matches('input') && visible(el) &&
                        /按关键[字词]搜索|search by keyword|search terms?/i.test(el.placeholder || el.getAttribute('aria-label') || ''));
                      return (requested.length>0 || !!data[1]) && (!data[1] || ddl?.value===data[1])
                        && box?.value.trim().toLowerCase()===data[0] && terms.length>0 && terms.every(matches);
                      """, [normalized(term), selected], seconds=50)
                    generate = await control.wait_ui(session, "return button(elements,['生成下载项','Generate Download']);")
                    await control.click(session, generate)
                    confirmation = await control.wait_ui(session, """
                      const dialog = elements.find(el=>el.matches('[role=dialog],dialog,kat-modal') && visible(el)
                        && /选择下载类型|Select download type/i.test(label(el))
                        && /热门搜索词|Top Search Terms/i.test(label(el)));
                      if (!dialog) return false;
                      const controls = elements.filter(el=>within(el,dialog));
                      const simple = controls.some(el=>el.matches('input[type=radio]') && el.value==='SIMPLE' && el.checked);
                      return simple && button(controls,['生成下载项','Generate Download']);
                      """, seconds=45)
                    checkpoint(download_before=before, download_confirmed=True)
                    await control.click(session, confirmation)
                    await control.wait_ui(session, """
                      const dialog = elements.find(el=>el.matches('[role=dialog],dialog,kat-modal') && visible(el)
                        && /选择下载类型|Select download type/i.test(label(el)));
                      return !!dialog && elements.some(el=>within(el,dialog) && control(el)
                        && ['打开下载管理器','Open Download Manager'].includes(label(el)));
                      """, seconds=45)
                finally:
                    await control.call("Target.closeTarget", {"targetId": page})
                return None
            before = job["download_before"]
            await control.call("Page.bringToFront", session=ms)
            await control.call("Target.setDiscoverTargets", {"discover": True})
            new_file = await control.wait_ui(ms, matcher + """
                const fresh = rows.filter(el=>!data[4].includes(signature(el)));
                if (fresh.length !== 1) return false;
                const choices = elements.filter(el=>within(el,fresh[0]) && visible(el) &&
                  el.matches('span,a,button,kat-button,[role=button]') && ['下载','Download'].includes(label(el)));
                return point(choices.at(-1));
                """, [*dates, before], seconds=15, required=False)
            if not new_file:
                return None
            await control.click(ms, new_file)
            return await control.wait_download(folder, frame, opener=manager)
        finally:
            await control.call("Target.closeTarget", {"targetId": manager})


seller_central_browser = SellerCentralBrowser()
