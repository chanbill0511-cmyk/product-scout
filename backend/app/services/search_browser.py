"""One explicit US results page. Reuse the local Chrome controller, never export account HTML."""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from contextlib import suppress

from app.services.amazon_report_browser import SellerCentralBrowser, ExportPaused
from app.services.amazon_search_observation import search_term
from app.services.integration_runtime_service import external_calls_disabled
from app.services.market_import_service import normalize_keyword

browser = SellerCentralBrowser(Path.home()/"Library/Application Support/ProductScout Search Browser")
lock = asyncio.Lock()
# Capture only rendered product cards. Drop script, tracking, account and form attributes.
CARDS = r"""
if(location.hostname==='www.amazon.com' && /captcha|signin|validateCaptcha|challenge/i.test(location.pathname)) return {challenge:true};
if (location.origin !== 'https://www.amazon.com' || location.pathname !== '/s') return null;
const visible = e => e.getClientRects().length && getComputedStyle(e).visibility!=='hidden';
if (document.querySelector('form[action*="validateCaptcha"],input#captchacharacters')) return {challenge:true};
const q=document.querySelector('input#twotabsearchtextbox');
const cards=[...document.querySelectorAll('[data-component-type="s-search-result"][data-asin]')].filter(visible);
if(!q || !cards.length || document.readyState==='loading')return null;
const field=document.createElement('input');field.id=q.id;field.setAttribute('value',q.value);
const html=[field.outerHTML];
for(const card of cards.slice(0,250)){
 const clone=card.cloneNode(true);
 clone.querySelectorAll('script,style,template,noscript,form,input,button[type=submit],iframe,object,svg').forEach(n=>n.remove());
 for(const el of [clone,...clone.querySelectorAll('*')]){
  for(const a of [...el.attributes]){
   if(a.name==='href' && el.tagName==='A'){
    const link=el.getAttribute('href') || '';
    el.setAttribute('href',link.includes('customerReviews')?'#customerReviews':''); continue;
   }
   if(['src','data-src'].includes(a.name) && el.tagName==='IMG' && /^https:\/\/(m\.media-amazon\.com|images-na\.ssl-images-amazon\.com|images\.amazon\.com)\//.test(a.value)){
    el.setAttribute(a.name,a.value.split('?')[0]);continue;
   }
   if(!['class','aria-label','alt','data-asin','data-component-type','data-cy','hidden'].includes(a.name)) el.removeAttribute(a.name);
  }
 }
 html.push(clone.outerHTML);
}
return {url:location.href,html:html.join('\n')};
"""


async def collect_cards(term):
    if external_calls_disabled():
        raise ValueError("此恢复环境不允许外部访问")
    if lock.locked():
        raise ValueError("已有搜索页在读取，请稍后重试")
    term=normalize_keyword(term)
    url="https://www.amazon.com/s?"+urlencode({"k":term})
    search_term(url)
    async with lock:
        started = not browser._endpoint()
        if started:
            await browser.launch(start_url="about:blank")
        for _ in range(40):
            if browser._endpoint():
                break
            await asyncio.sleep(.2)
        async with browser.connection() as control:
            target, session = await control.page(url)
            try:
                for _ in range(25):
                    await asyncio.sleep(.65)
                    result = await control.call("Runtime.evaluate",{
                        "expression":"(()=>{"+CARDS+"})()", "returnByValue":True},session)
                    if result.get("exceptionDetails"):
                        raise ValueError("页面结构变化，无法提取商品卡")
                    data = result.get("result",{}).get("value")
                    if not data:
                        continue
                    if data.get("challenge"):
                        raise ValueError("Amazon 要求验证，已停止。可在浏览器正常打开并手动导入 HTML")
                    if search_term(data["url"]) != term:
                        raise ValueError("页面关键词已变化，请重新核对")
                    return data["html"].encode(), url, datetime.now(timezone.utc)
                raise ValueError("未读取到完整商品卡，可能需要登录、验证或切换美国站。可改用手动导入")
            finally:
                with suppress(ExportPaused, OSError, asyncio.TimeoutError):
                    await control.call("Target.closeTarget",{"targetId":target})
                    if started:
                        remaining = (await control.call("Target.getTargets"))["targetInfos"]
                        if all(t.get("url")=="about:blank" for t in remaining if t.get("type")=="page"):
                            await control.call("Browser.close")
