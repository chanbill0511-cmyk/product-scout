"""Redis 缓存层

三大缓存策略：
1. product:score:{asin}  — 评分缓存（2h TTL），BSR 变化慢
2. trend:{keyword}     — 趋势缓存（12h TTL），Google Trends 数据变化慢
3. supplier:{product}  — 供应商缓存（24h TTL），1688 报价稳定
"""
import json
from typing import Optional
from datetime import timedelta
import redis.asyncio as aioredis
from app.config import settings

# TTL 常量
SCORE_TTL = timedelta(hours=2)
TREND_TTL = timedelta(hours=12)
SUPPLIER_TTL = timedelta(hours=24)
DASHBOARD_TTL = timedelta(minutes=5)


class RedisCache:
    """Redis 异步缓存客户端"""

    def __init__(self):
        self._redis: Optional[aioredis.Redis] = None

    async def _get_client(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = await aioredis.from_url(
                settings.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
            )
        return self._redis

    async def get(self, key: str) -> Optional[dict]:
        """获取缓存"""
        try:
            r = await self._get_client()
            val = await r.get(key)
            return json.loads(val) if val else None
        except Exception:
            return None

    async def set(self, key: str, value: dict, ttl: timedelta):
        """设置缓存"""
        try:
            r = await self._get_client()
            await r.set(key, json.dumps(value), ex=int(ttl.total_seconds()))
        except Exception:
            pass

    async def delete(self, key: str):
        """删除缓存"""
        try:
            r = await self._get_client()
            await r.delete(key)
        except Exception:
            pass

    async def delete_pattern(self, pattern: str):
        """按模式批量删除"""
        try:
            r = await self._get_client()
            keys = await r.keys(pattern)
            if keys:
                await r.delete(*keys)
        except Exception:
            pass

    # ── 便捷方法 ──

    async def get_score(self, asin: str) -> Optional[dict]:
        return await self.get(f"product:score:{asin}")

    async def set_score(self, asin: str, data: dict):
        await self.set(f"product:score:{asin}", data, SCORE_TTL)

    async def get_trend(self, keyword: str) -> Optional[dict]:
        return await self.get(f"trend:{keyword}")

    async def set_trend(self, keyword: str, data: dict):
        await self.set(f"trend:{keyword}", data, TREND_TTL)

    async def get_supplier(self, product: str) -> Optional[dict]:
        return await self.get(f"supplier:{product}")

    async def set_supplier(self, product: str, data: dict):
        await self.set(f"supplier:{product}", data, SUPPLIER_TTL)

    async def get_dashboard(self, user_id: str = "default") -> Optional[dict]:
        return await self.get(f"dashboard:overview:{user_id}")

    async def set_dashboard(self, user_id: str, data: dict):
        await self.set(f"dashboard:overview:{user_id}", data, DASHBOARD_TTL)


# 全局单例
cache = RedisCache()