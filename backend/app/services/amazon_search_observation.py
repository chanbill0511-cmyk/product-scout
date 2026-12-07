"""Offline Amazon US result-page observations. No browser access or network fetch."""
import base64
import gzip
import hashlib
from datetime import datetime, timezone
from html.parser import HTMLParser
import re
from urllib.parse import urlsplit, parse_qs

from app.services.amazon_comparable import attributes, grouping
from app.services.market_import_service import normalize_keyword

PAGES = "amazon_search_observations"
FILES = "amazon_search_observation_html"
LIMIT = 12 * 1024 * 1024
VOID = set("area base br col embed hr img input link meta param source track wbr".split())
BADGE = re.compile(r"(?<![\d.,])([1-9]\d{0,5}(?:\.\d{1,2})?[KM]?\+)\s+bought in (?:the )?past month\b", re.I)
RATING = re.compile(r"\b([0-5](?:\.\d+)?) out of 5 stars", re.I)
REVIEWS = re.compile(r"(?<![\d.])([\d,]{1,12})\s+(?:global )?(?:ratings?|reviews?)\b", re.I)
PRICE = re.compile(r"^(?:US\s*)?\$\s*(\d{1,3}(?:,\d{3})+|\d{1,7})(?:\.(\d{2}))?$")
IMAGES = {"m.media-amazon.com", "images-na.ssl-images-amazon.com", "images.amazon.com"}


def search_term(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc.lower() not in {"www.amazon.com", "amazon.com"}
            or parts.path.rstrip("/") != "/s"):
        raise ValueError("请提供 Amazon 美国站 https://www.amazon.com/s?k=… 搜索页地址")
    terms = parse_qs(parts.query).get("k", [])
    if len(terms) != 1 or not 2 <= len(normalize_keyword(terms[0])) <= 200:
        raise ValueError("地址中需要唯一完整的搜索关键词 k")
    return normalize_keyword(terms[0])


def image_url(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme == "https" and parsed.netloc.lower() in IMAGES and len(value) <= 2048:
            return value
    except ValueError:
        pass
    return None


class ResultsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack, self.rows, self.terms, self.origins = [], [], set(), []
        self.card = None
        self.hidden = 0

    def handle_comment(self, data):
        match = re.search(r"saved from url=\(\d+\)(https?://\S+)", data, re.I)
        if match:
            self.origins.append(match[1])

    def handle_starttag(self, tag, values):
        attrs = {k: v or "" for k,v in values}
        classes = set(attrs.get("class","").split())
        if tag == "input" and attrs.get("id") == "twotabsearchtextbox" and attrs.get("value"):
            self.terms.add(normalize_keyword(attrs["value"]))
        if tag == "link" and attrs.get("rel") == "canonical" and attrs.get("href","").startswith("https://"):
            self.origins.append(attrs["href"])
        hidden = tag in {"script","style","template","noscript"} or "hidden" in attrs or bool(re.search(
            r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", attrs.get("style",""), re.I))
        if tag not in VOID:
            if len(self.stack) >= 512:
                raise ValueError("页面嵌套异常")
            self.stack.append((tag, hidden, classes, attrs.get("data-cy",""), attrs.get("href","")))
            self.hidden += int(hidden)
        if self.hidden or hidden:
            return
        asin = attrs.get("data-asin", "").upper()
        if not self.card and (attrs.get("data-component-type") == "s-search-result" or "s-result-item" in classes) and re.fullmatch("[A-Z0-9]{10}", asin):
            if len(self.rows) >= 250:
                raise ValueError("请逐页导入，每页最多 250 张商品卡")
            self.card = dict(asin=asin, depth=len(self.stack), chunks=[], title=[], brand=[], prices=[],
                             image=None, alt="", ad=False, count=None, stars=None)
        c = self.card
        if not c:
            return
        if tag == "img" and "s-image" in classes and not c["image"]:
            c["image"] = image_url(attrs.get("src","")) or image_url(attrs.get("data-src",""))
            c["alt"] = attrs.get("alt","")
        if tag == "h2" and attrs.get("aria-label"):
            c["heading"] = attrs["aria-label"]
        if "AdHolder" in classes or "s-sponsored-label-info-icon" in classes or attrs.get("data-component-type") == "sp-sponsored-result":
            c["ad"] = True
        for label in [attrs.get("aria-label",""), attrs.get("title","")]:
            if label:
                self._metrics(label)

    def _metrics(self, text):
        c = self.card
        if re.search(r"\bSponsored\b", text, re.I):
            c["ad"] = True
        if (stars := RATING.search(text)) and float(stars[1]) <= 5:
            c["stars"] = float(stars[1])
        if (count := REVIEWS.search(text)) and count[1].replace(",","").isdigit():
            c["count"] = int(count[1].replace(",",""))

    def handle_data(self, data):
        c = self.card
        text = " ".join(data.split())
        if not c or self.hidden or not text:
            return
        c["chunks"].append(text)
        self._metrics(text)
        context = self.stack[c["depth"]-1:]
        classes = set().union(*(item[2] for item in context))
        if any(item[0] == "h2" for item in context):
            c["title"].append(text)
        elif ("s-brand-name" in classes or any(item[3] == "brand" or item[0] == "h2-brand" for item in context)
              or any(item[0] == "h3" and item[3] == "title-recipe" for item in context)):
            c["brand"].append(text)
        if "a-price" in classes and "a-offscreen" in classes and "a-text-price" not in classes:
            if (price := PRICE.fullmatch(text)) and float(price[1].replace(",","")) < 1e7:
                c["prices"].append(float(price[1].replace(",","")+"."+(price[2] or "00")))
        if c["count"] is None and any("customerReviews" in item[4] or "product-reviews" in item[4] or item[3] == "reviews-block" for item in context):
            if re.fullmatch(r"\(?\d{1,3}(?:,\d{3})*\)?|\(?\d{1,9}\)?", text):
                c["count"] = int(text.strip("()").replace(",",""))

    def handle_endtag(self, tag):
        for index in range(len(self.stack)-1, -1, -1):
            if self.stack[index][0] == tag:
                if self.card and index < self.card["depth"]:
                    self._finish()
                self.hidden -= sum(int(item[1]) for item in self.stack[index:])
                del self.stack[index:]
                break

    def _finish(self):
        c, self.card = self.card, None
        text = " ".join(c["chunks"])
        title = " ".join(c["title"]) or c.get("heading") or c["alt"]
        if not title.strip():
            return
        badge = BADGE.search(text)
        label = badge[1].upper() if badge else None
        lower = int(float(label.rstrip("+KM")) * (1000000 if label.endswith("M+") else 1000 if label.endswith("K+") else 1)) if label else None
        attrs = attributes(title[:500])
        price = c["prices"][0] if len(set(c["prices"])) == 1 and c["prices"][0] > 0 else None
        self.rows.append(dict(asin=c["asin"], title=title[:500], main_image_url=c["image"],
            position=len(self.rows)+1, sponsored=c["ad"], brand=" ".join(c["brand"])[:150] or None,
            price_usd=price, rating=c["stars"], review_count=c["count"], badge_label=label,
            badge_text=badge[0] if badge else None, badge_lower_bound=lower,
            low_review_signal=bool(not c["ad"] and lower and lower >= 100 and c["count"] is not None and c["count"] <= 100),
            attributes=attrs, group=grouping(attrs), is_demand_evidence=False, is_scoring_eligible=False))


def parse_page(raw, keyword, url):
    keyword = normalize_keyword(keyword)
    if search_term(url) != keyword:
        raise ValueError("页面地址的关键词与当前关键词不一致")
    if not raw or len(raw) > LIMIT:
        raise ValueError("请上传不超过 12 MB 的原始 HTML 文件")
    parser = ResultsParser()
    parser.feed(raw.decode("utf-8-sig"))
    parser.close()
    if parser.card or not parser.rows:
        raise ValueError("未找到完整商品卡，请从美国站搜索结果页另存 HTML 后重试")
    for origin in parser.origins:
        parts = urlsplit(origin)
        if parts.netloc.lower() not in {"www.amazon.com", "amazon.com"}:
            raise ValueError("文件中的页面站点与美国站不一致")
        if "k" in parse_qs(parts.query) and search_term(origin) != keyword:
            raise ValueError("文件内的关键词与当前搜索词不同")
    if parser.terms and parser.terms != {keyword}:
        raise ValueError("文件搜索框中的关键词与当前搜索词不同")
    if not parser.terms and not any("k" in parse_qs(urlsplit(origin).query) for origin in parser.origins):
        raise ValueError("文件中缺少搜索词依据，请保留浏览器保存的来源地址或完整搜索框")
    return parser.rows


def archive(db, raw, keyword, url, captured_at, *, source_type="MANUAL_HTML"):
    now = datetime.now(timezone.utc)
    if not captured_at.tzinfo or captured_at > now:
        raise ValueError("请填写包含时区且不晚于当前的观察时间")
    rows = parse_page(raw, keyword, url)
    digest = hashlib.sha256(raw).hexdigest()
    record = dict(snapshot_id=digest, keyword=normalize_keyword(keyword), marketplace="US",
                  source_url=url, captured_at=captured_at.isoformat(), imported_at=now.isoformat(),
                  source_type=source_type, products=rows, count=len(rows),
                  signals=len({row["asin"] for row in rows if row["low_review_signal"]}))
    content = base64.b64encode(gzip.compress(raw, mtime=0)).decode()
    with db.write() as tx:
        existing = tx.get(PAGES, digest)
        if existing:
            return {**existing.payload, "reused": True}
        tx.insert(FILES, digest, {"gzip_base64":content}, created_at=now.isoformat())
        tx.insert(PAGES, digest, record, created_at=now.isoformat())
    return {**record, "reused": False}
