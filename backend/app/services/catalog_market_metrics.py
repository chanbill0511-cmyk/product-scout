"""Optional third-party observations for the selected US ASIN."""

import asyncio
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
import gzip
from hashlib import sha256
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import httpx

from app.config import settings
from app.services.credential_store import read_credentials

KEEPA_EPOCH = datetime(2011, 1, 1, tzinfo=timezone.utc)
PACIFIC = ZoneInfo("America/Los_Angeles")


def _record(value):
    return value if isinstance(value, dict) else {}


def _array(value):
    return value if isinstance(value, list) else []


def _keepa_time(value, now):
    if type(value) is int and 0 < value <= (now - KEEPA_EPOCH).total_seconds() // 60:
        return KEEPA_EPOCH + timedelta(minutes=value)
    return None


def _weekly_history(series, now, *, scale=1, since=None):
    since = max(since or KEEPA_EPOCH, now - timedelta(days=90))
    points = {}
    for minute, value in zip(series[::2], series[1::2]):
        at = _keepa_time(minute, now)
        if at is None or at < since or type(value) is not int:
            continue
        day = at.date()
        week = (day - timedelta(days=day.weekday())).isoformat()
        if week not in points or at >= points[week][0]:
            points[week] = (at, value / scale if value > 0 else None)
    return {week: point[1] for week, point in points.items()}


def keepa_metrics(product, now):
    listed = _keepa_time(product.get("listedSince"), now)
    tracked = _keepa_time(product.get("trackingSince"), now)
    csv = _array(product.get("csv"))
    prices = _weekly_history(_array(csv[1]), now, scale=100) if len(csv) > 1 else {}
    category = product.get("salesRankReference")
    category = category if type(category) is int and category > 0 else None
    category_series = _array(_record(product.get("salesRanks")).get(str(category))) if category else []
    rank_since = None
    if category and not category_series and len(csv) > 3:
        changes = _array(product.get("salesRankReferenceHistory"))
        known = [(at, node) for minute, node in zip(changes[::2], changes[1::2])
                 if type(node) is int and (at := _keepa_time(minute, now)) is not None]
        # Use the main rank only while it refers to the current category.
        if not known or max(known)[1] == category:
            other_since = max((at for at, node in known if node != category), default=KEEPA_EPOCH)
            rank_since = min((at for at, node in known if node == category and at > other_since), default=None)
            category_series = _array(csv[3])
    ranks = _weekly_history(category_series, now, since=rank_since)
    category_name = next((entry["name"] for entry in _array(product.get("categoryTree"))
                          if isinstance(entry, dict) and entry.get("catId") == category
                          and isinstance(entry.get("name"), str)), None)
    return {
        "listed_on": listed.date().isoformat() if listed else None,
        "tracked_on": tracked.date().isoformat() if tracked else None,
        "rank_category": category_name or (str(category) if category else None),
        "weeks": [{"week": week, "price_usd": prices.get(week), "rank": ranks.get(week)}
                  for week in sorted(prices.keys() | ranks.keys(), reverse=True)
                  if prices.get(week) is not None or ranks.get(week) is not None],
    }


def sellersprite_metrics(product, sales_points, role, now):
    timestamp = product.get("availableDate")
    listed = (datetime.fromtimestamp(timestamp / 1000, timezone.utc).date().isoformat()
              if type(timestamp) in (int, float) and 0 < timestamp <= now.timestamp() * 1000 else None)
    rating, ratings = product.get("rating"), product.get("ratings")
    local_date = now.astimezone(PACIFIC).date()
    month = (local_date.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    # A child estimate requires the child field. Never substitute the parent's amount.
    scope = "parent" if role == "parent" else "child"
    field = "parentSalesRevenue" if scope == "parent" else "childSalesRevenue"
    points = [item for item in _array(sales_points) if isinstance(item, dict) and item.get("month") == month]
    revenue = points[0].get(field) if len(points) == 1 else None
    if type(revenue) not in (int, float) or not 0 <= revenue <= 1e12:
        revenue = None
    return {
        "listed_on": listed,
        "rating": rating if type(rating) in (int, float) and 0 < rating <= 5 else None,
        "rating_count": ratings if type(ratings) is int and ratings >= 0 else None,
        "revenue_usd": revenue,
        "revenue_month": month,
        "revenue_scope": scope,
    }


def _request_keepa(key, asin):
    # urllib does not log request URLs containing the Keepa key.
    query = urlencode({"key": key, "domain": 1, "asin": asin, "days": 90})
    request = Request(f"https://api.keepa.com/product?{query}", headers={"Accept-Encoding": "gzip"})
    with urlopen(request, timeout=8) as response:
        raw = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return _record(json.loads(raw))


class CatalogMarketMetrics:
    def __init__(self):
        self._cache = OrderedDict()
        self._pending = {}

    async def _fetch(self, provider, key, asin):
        try:
            if provider == "keepa":
                payload = await asyncio.to_thread(_request_keepa, key, asin)
                if payload.get("error") and not payload.get("products"):
                    return "unavailable", None
                for item in _array(payload.get("products")):
                    if isinstance(item, dict) and item.get("asin") == asin and item.get("domainId") == 1:
                        return "available", item
                return "no_data", None
            async with httpx.AsyncClient(timeout=8, headers={"secret-key": key}) as client:
                url = f"https://api.sellersprite.com/v1/asin/US/{asin}"
                response = await client.get(f"{url}/sales-trend")
                if response.status_code == 429:
                    return "unavailable", None
                payload = _record(response.json()) if response.is_success else {}
                data = _record(payload.get("data"))
                product = _record(data.get("asin"))
                if payload.get("code") == "OK" and product.get("asin") == asin and product.get("marketplace") == "US":
                    return "available", (product, data.get("salesTrendPoints"))
                response = await client.get(url)
                payload = _record(response.json()) if response.is_success else {}
                product = _record(payload.get("data"))
                if payload.get("code") == "OK" and product.get("asin") == asin and product.get("marketplace") == "US":
                    return "partial", (product, None)
                return "unavailable", None
        except (OSError, ValueError, httpx.HTTPError):
            return "unavailable", None

    async def _get(self, provider, key, asin):
        if not key:
            return "unconfigured", None
        identity = provider, asin, sha256(key.encode()).digest()
        now = datetime.now(timezone.utc)
        cached = self._cache.get(identity)
        if cached and cached[0] > now:
            return cached[1]
        task = self._pending.get(identity)
        if task is None:
            async def collect():
                try:
                    result = await self._fetch(provider, key, asin)
                    ttl = timedelta(minutes=2 if result[0] == "unavailable" else 30)
                    self._cache[identity] = (datetime.now(timezone.utc) + ttl, result)
                    self._cache.move_to_end(identity)
                    if len(self._cache) > 64:
                        self._cache.popitem(last=False)
                    return result
                finally:
                    self._pending.pop(identity, None)

            task = asyncio.create_task(collect())
            self._pending[identity] = task
        return await asyncio.shield(task)

    async def lookup(self, row):
        saved = read_credentials()
        keepa_key = saved.get("keepa", {}).get("key", settings.KEEPA_API_KEY)
        sprite_key = saved.get("sellersprite", {}).get("key")
        asin = row["asin"]
        (keepa_status, keepa), (sprite_status, sprite) = await asyncio.gather(
            self._get("keepa", (keepa_key or "").strip(), asin),
            self._get("sellersprite", (sprite_key or "").strip(), asin),
        )
        now = datetime.now(timezone.utc)
        return {
            "keepa_status": keepa_status,
            "sellersprite_status": sprite_status,
            "keepa": keepa_metrics(keepa, now) if keepa else None,
            "sellersprite": sellersprite_metrics(sprite[0], sprite[1], row.get("variation_role"), now) if sprite else None,
        }


catalog_market_metrics = CatalogMarketMetrics()
