"""Disposable, workspace-scoped cache. Recovery sessions never use live Redis."""
import asyncio
import hashlib
import json
import time
from datetime import timedelta

import redis.asyncio as aioredis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from app.config import settings
from app.core.selection_db import SelectionDB
from app.core.workspace import workspace_scope
from app.services.integration_runtime_service import external_calls_disabled

SCORE_TTL = timedelta(hours=2)
TREND_TTL = timedelta(hours=12)
SUPPLIER_TTL = timedelta(hours=24)
DASHBOARD_TTL = timedelta(minutes=5)


class RedisCache:
    def __init__(self):
        self._redis = None
        self._retry_at = 0.0
        self._errors = 0
        self._hits = 0
        self._misses = 0

    @staticmethod
    def _key(key):
        path = str(SelectionDB().path.resolve())
        scope = hashlib.sha256(path.encode()).hexdigest()[:20]
        return f"productscout:v2:{workspace_scope()}:{scope}:{key}"

    async def _run(self, operation):
        if external_calls_disabled() or time.monotonic() < self._retry_at:
            return None
        try:
            if self._redis is None:
                self._redis = aioredis.from_url(
                    settings.REDIS_URL, decode_responses=True, socket_timeout=0.35,
                    socket_connect_timeout=0.35, max_connections=24, retry=Retry(NoBackoff(), 0))
            return await asyncio.wait_for(operation(self._redis), timeout=0.8)
        except Exception:
            self._errors += 1
            self._retry_at = time.monotonic() + 2
            return None

    async def close(self):
        client, self._redis = self._redis, None
        if client is not None:
            await client.aclose()

    async def status(self):
        ok = await self._run(lambda client: client.ping())
        return {"connected": bool(ok), "disabled": external_calls_disabled(),
                "hits": self._hits, "misses": self._misses, "errors": self._errors}

    async def get(self, key):
        raw = await self._run(lambda client: client.get(self._key(key)))
        if raw:
            try:
                value = json.loads(raw)
                if isinstance(value, (dict, list)):
                    self._hits += 1
                    return value
            except (ValueError, RecursionError):
                pass
        self._misses += 1
        return None

    async def set(self, key, value, ttl: timedelta):
        return bool(await self._run(lambda client: client.set(
            self._key(key), json.dumps(value, allow_nan=False), ex=int(ttl.total_seconds()))))

    async def delete(self, key):
        return await self._run(lambda client: client.delete(self._key(key))) is not None

    async def delete_pattern(self, pattern):
        prefix = self._key("")
        async def remove(client):
            cursor = count = 0
            while True:
                cursor, keys = await client.scan(cursor, match=prefix + pattern, count=100)
                if keys:
                    count += await client.delete(*keys)
                if not cursor:
                    return count
        return await self._run(remove)

    # ── 便捷方法 ──

    async def get_score(self, asin: str) -> dict | None:
        return await self.get(f"product:score:{asin}")

    async def set_score(self, asin: str, data: dict):
        await self.set(f"product:score:{asin}", data, SCORE_TTL)

    async def get_trend(self, keyword: str) -> dict | None:
        return await self.get(f"trend:{keyword}")

    async def set_trend(self, keyword: str, data: dict):
        await self.set(f"trend:{keyword}", data, TREND_TTL)

    async def get_supplier(self, product: str) -> dict | None:
        return await self.get(f"supplier:{product}")

    async def set_supplier(self, product: str, data: dict):
        await self.set(f"supplier:{product}", data, SUPPLIER_TTL)

    async def get_dashboard(self, user_id: str = "default") -> dict | None:
        return await self.get(f"dashboard:overview:{user_id}")

    async def set_dashboard(self, user_id: str, data: dict):
        await self.set(f"dashboard:overview:{user_id}", data, DASHBOARD_TTL)


# 全局单例
cache = RedisCache()