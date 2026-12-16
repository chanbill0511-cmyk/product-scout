"""1688 爬虫服务 API 客户端

连接独立部署的 1688-scraper 微服务，获取真实 1688 数据。
当服务不可用时自动降级到模拟数据。
"""
import asyncio
import logging
import hashlib
import time
from typing import Optional
from urllib.parse import urlsplit
import httpx
from app.config import settings
from app.services.integration_runtime_service import SCRAPER_1688, RuntimeDenied, integration_runtime

logger = logging.getLogger(__name__)

# 爬虫服务地址 — 通过环境变量配置
SCRAPER_BASE_URL = getattr(settings, "S1688_SCRAPER_URL", None) or "http://localhost:8002"

# 可用性缓存 TTL（秒）
AVAILABILITY_CACHE_TTL = 10
HEALTH_TIMEOUT_SECONDS = 2
BROWSER_ATTACH_TIMEOUT_SECONDS = 18
SCRAPER_DENIALS = {
    "SCRAPER_DISABLED": "采集器导航策略已关闭",
    "AUTH_REQUIRED": "1688 会话需要登录验证或仍处于冷却中",
    "COLLECTION_PAUSED": "连续采集异常，已自动暂停，请在运行中心查看恢复时间",
    "PAGE_BUDGET_EXCEEDED": "旧版采集服务限制了访问，请检查服务版本",
    "TASK_PAGE_LIMIT": "已达到本次采集的导航页上限",
    "LISTING_PAGE_LIMIT": "超出允许的搜索列表页数",
    "CRAWLER_BUSY": "采集器已有导航任务执行中",
    "CRAWL_QUEUE_FULL": "采集器待处理队列已满",
    "ENRICHMENT_UNAVAILABLE": "原记录没有可靠商品或店铺身份，无法补全",
    "ENRICHMENT_REQUEST_CONFLICT": "同一补全请求标识不能用于不同商品或资料类型",
    "SOURCE_TASK_ACTIVE": "列表仍在采集，请完成或停止后再补充选中商品",
    "SOURCE_TASK_NOT_FOUND": "原采集记录不存在",

}


class Scraper1688Client:
    """1688 爬虫服务客户端"""

    def __init__(self, base_url: str = ""):
        self.base_url = base_url or SCRAPER_BASE_URL
        self._client: Optional[httpx.AsyncClient] = None
        self._available: Optional[bool] = None
        self._available_checked_at: float = 0

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(30.0, connect=5.0),
                trust_env=False,
            )
        return self._client

    @property
    def runtime_scope(self) -> str:
        return hashlib.sha256(self.base_url.encode()).hexdigest()

    async def runtime_request(self, method: str, path: str, **kwargs) -> dict:
        if urlsplit(self.base_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Scraper control requires a loopback service")
        client = await self._get_client()
        response = await client.request(method, f"/api/v1{path}", timeout=5, **kwargs)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Unexpected scraper control response")
        return payload

    async def _delegate(self, operation: str, method: str, path: str, **kwargs) -> Optional[dict]:
        try:
            async with integration_runtime.attempt(SCRAPER_1688, operation) as attempt:
                client = await self._get_client()
                sender = client.get if method == "GET" else client.post
                response = await attempt.send(sender(path, **kwargs))
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("Unexpected scraper response")
                if operation == "search" and payload.get("source") == "1688" and payload.get("products"):
                    attempt.verification_scope = self.runtime_scope
                if operation == "browser_start" and payload.get("browser_ready") is not True:
                    attempt.error_code = "BROWSER_UNAVAILABLE"
                return payload
        except RuntimeDenied:
            raise
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {404, 409, 422, 423, 429}:
                try:
                    code = exc.response.json().get("detail", {}).get("code")
                except (ValueError, AttributeError):
                    code = None
                if isinstance(code, str) and code in SCRAPER_DENIALS:
                    raise RuntimeDenied(code, SCRAPER_DENIALS[code], status) from exc
                raise RuntimeDenied("SCRAPER_REQUEST_BLOCKED", "采集器未允许本次请求，请查看采集器运行状态", status) from exc
            return None
        except Exception:
            logger.warning("1688 scraper operation failed: %s", operation)
            return None

    async def is_available(self) -> bool:
        """检查爬虫服务是否可用（缓存 10 秒）"""
        now = time.time()
        if self._available is not None and (now - self._available_checked_at) < AVAILABILITY_CACHE_TTL:
            return self._available
        health = await self.get_health()
        self._available = bool(health and health.get("status") == "ok")
        self._available_checked_at = now
        return self._available

    async def refresh_availability(self) -> bool:
        """强制刷新可用性检查（绕过缓存）"""
        self._available = None
        return await self.is_available()

    async def search(
        self,
        keyword: str,
        page: int = 1,
        page_size: int = 20,
        sort: str = "default",
        filters: dict = None,
        force_refresh: bool = False,
    ) -> Optional[dict]:
        """搜索 1688 商品"""
        params = {"keyword": keyword, "page": page, "page_size": page_size, "sort": sort}
        if filters:
            for key in ("price_min", "price_max", "net_type", "tags", "prov", "city"):
                if filters.get(key):
                    params[key] = filters[key]
        if force_refresh:
            params["force_refresh"] = "true"
        return await self._delegate("search", "GET", "/api/v1/search", params=params)

    async def submit_search_task(
        self,
        keyword: str,
        page: int = 1,
        page_size: int = 20,
        sort: str = "default",
        filters: dict = None,
        force_refresh: bool = False,
        max_pages: int = 1,
        target_results: int = 40,
    ) -> Optional[dict]:
        """提交 1688 异步采集任务"""
        payload = {"keyword": keyword, "page": page, "page_size": page_size, "sort": sort, "force_refresh": force_refresh, "max_pages": max_pages, "target_results": target_results}
        if filters:
            for key in ("price_min", "price_max", "net_type", "tags", "prov", "city"):
                value = filters.get(key)
                if value not in (None, "", []):
                    payload[key] = value
        return await self._delegate("submit_search", "POST", "/api/v1/crawl/search", json=payload)

    async def submit_enrichment(self, payload: dict) -> Optional[dict]:
        return await self._delegate("submit_enrichment", "POST", "/api/v1/crawl/enrich", json=payload)

    async def get_crawl_task(self, task_id: str) -> Optional[dict]:
        """查询 1688 异步采集任务状态"""
        try:
            client = await self._get_client()
            resp = await client.get(f"/api/v1/crawl/tasks/{task_id}")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.warning("1688 scraper crawl task failed: %s", e)
            return None

    async def get_crawl_metrics(self) -> Optional[dict]:
        """获取 1688 采集队列指标"""
        try:
            client = await self._get_client()
            resp = await client.get("/api/v1/crawl/metrics")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.debug("1688 scraper crawl metrics failed: %s", e)
            return None

    async def get_latest_success(self, keyword: Optional[str] = None) -> Optional[dict]:
        """获取最近一次成功采集快照，用于前端先展示历史结果。"""
        try:
            client = await self._get_client()
            params = {"keyword": keyword} if keyword else {}
            resp = await client.get("/api/v1/crawl/runs/latest", params=params)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.debug("1688 scraper latest snapshot failed: %s", e)
            return None

    async def list_crawl_runs(self, keyword: Optional[str] = None, limit: int = 30) -> list[dict]:
        """列出持久化采集记录，供 ProductScout 历史抽屉展示。"""
        try:
            client = await self._get_client()
            params = {"limit": max(1, min(100, int(limit or 30)))}
            if keyword:
                params["keyword"] = keyword
            resp = await client.get("/api/v1/crawl/runs", params=params)
            resp.raise_for_status()
            payload = resp.json()
            return payload.get("runs") or []
        except Exception as e:
            logger.debug("1688 scraper crawl history failed: %s", e)
            return []

    async def get_crawl_run(self, task_id: str) -> Optional[dict]:
        """读取单次持久化采集记录及当次商品快照。"""
        try:
            client = await self._get_client()
            resp = await client.get(f"/api/v1/crawl/runs/{task_id}")
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.debug("1688 scraper crawl run detail failed: %s", e)
            return None

    async def get_product(self, offer_id: str) -> Optional[dict]:
        """获取商品详情"""
        return await self._delegate("product_detail", "GET", f"/api/v1/product/{offer_id}")

    async def get_supplier(self, supplier_id: str) -> Optional[dict]:
        """获取供应商详情"""
        return await self._delegate("supplier_detail", "GET", f"/api/v1/supplier/{supplier_id}")

    async def get_health(self) -> Optional[dict]:
        """获取爬虫服务完整健康状态（含 browser_ready）"""
        try:
            client = await self._get_client()
            resp = await asyncio.wait_for(
                client.get("/api/v1/health", timeout=HEALTH_TIMEOUT_SECONDS), timeout=HEALTH_TIMEOUT_SECONDS,
            )
            resp.raise_for_status()
            payload = resp.json()
            return payload if isinstance(payload, dict) else None
        except Exception as e:
            logger.debug("Scraper health check failed: %s", e)
            return None

    async def start_browser(self) -> Optional[dict]:
        """触发爬虫浏览器预热/启动"""
        return await self._delegate("browser_start", "POST", "/api/v1/browser/start", timeout=BROWSER_ATTACH_TIMEOUT_SECONDS)

    async def get_store_profile_status(self) -> Optional[dict]:
        """获取店铺二级补全状态"""
        try:
            client = await self._get_client()
            resp = await client.get("/api/v1/store-profile/status")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.debug("Scraper store profile status failed: %s", e)
            return None

    async def reset_store_profile_antibot(self) -> Optional[dict]:
        """用户完成 1688 验证后，清除店铺补全反爬熔断"""
        try:
            client = await self._get_client()
            resp = await client.post("/api/v1/store-profile/reset-antibot")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.warning("Scraper store profile reset failed: %s", e)
            return None

    async def get_product_detail_status(self) -> Optional[dict]:
        """获取商品详情二级补全状态"""
        try:
            client = await self._get_client()
            resp = await client.get("/api/v1/product-detail/status")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.debug("Scraper product detail status failed: %s", e)
            return None

    async def reset_product_detail_antibot(self) -> Optional[dict]:
        """用户完成 1688 验证后，清除详情页补全反爬熔断"""
        try:
            client = await self._get_client()
            resp = await client.post("/api/v1/product-detail/reset-antibot")
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.warning("Scraper product detail reset failed: %s", e)
            return None

    async def close(self):
        if self._client:
            await self._client.aclose()


# 全局单例
scraper_1688 = Scraper1688Client()
