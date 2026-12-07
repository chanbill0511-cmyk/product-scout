"""Google Trends 数据获取 — 多级降级策略，支持代理"""
import time
import random
import logging
import threading
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date, timedelta
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from pytrends.request import TrendReq
    from urllib3.util.retry import Retry

    _retry_init = Retry.__init__

    def _retry_init_compat(self, *args, **kwargs):
        if "method_whitelist" in kwargs and "allowed_methods" not in kwargs:
            kwargs["allowed_methods"] = kwargs.pop("method_whitelist")
        return _retry_init(self, *args, **kwargs)

    if "method_whitelist" not in Retry.__init__.__code__.co_varnames:
        Retry.__init__ = _retry_init_compat

    PYTREADS_AVAILABLE = True
except ImportError:
    PYTREADS_AVAILABLE = False
    logger.warning("pytrends 未安装，Google Trends 功能不可用。pip install pytrends")

# 代理配置
SETTINGS_FILE = None  # Optional test override; production uses the private credential store.


def _load_proxy_config():
    """Read only the configured private store; never the retired tracked file."""
    from app.services.credential_store import read_credentials
    gt = read_credentials(SETTINGS_FILE).get("google_trends", {})
    return gt.get("proxy", ""), gt.get("timeout", 15)


class TrendPoint:
    """趋势数据点"""
    def __init__(self, date: date, value: float):
        self.date = date
        self.value = value


class GoogleTrendsFetcher:
    """Google Trends 数据获取器 — 支持重试、代理、多级降级"""

    def __init__(self):
        self._lock = threading.Lock()
        self._last_request_time = 0
        self._min_interval = 3.0
        self._max_retries = 2
        self._pytrends: Optional[TrendReq] = None
        self._build_time = 0
        self._build_ttl = 600  # 实例 10 分钟过期
        self._executor = ThreadPoolExecutor(max_workers=2)
        self._connection_fail_time = 0  # 连接失败时间戳
        self._connection_cooldown = 300  # 连接失败后 5 分钟内不重试

    def _get_proxy_config(self):
        """获取代理和时间配置"""
        proxy_url, timeout = _load_proxy_config()
        return proxy_url, max(timeout, 5)  # 最少 5 秒超时

    def _get_pytrends(self) -> Optional[TrendReq]:
        """获取 pytrends 实例，带过期重建和冷却机制"""
        if not PYTREADS_AVAILABLE:
            return None

        now = time.time()

        # 连接失败冷却：5 分钟内不重试
        if self._connection_fail_time > 0 and (now - self._connection_fail_time) < self._connection_cooldown:
            return None

        if self._pytrends is None or (now - self._build_time) > self._build_ttl:
            try:
                proxy_url, timeout_val = self._get_proxy_config()
                kwargs = {
                    "hl": "en-US",
                    "tz": 360,
                    "timeout": (timeout_val, timeout_val + 10),
                    "retries": 1,
                    "backoff_factor": 0.3,
                }
                if proxy_url:
                    kwargs["proxies"] = proxy_url
                    logger.info("Google Trends 使用已配置代理")
                self._pytrends = TrendReq(**kwargs)
                self._build_time = now
                self._connection_fail_time = 0
                logger.info("Google Trends 连接成功")
            except Exception as e:
                logger.warning("Google Trends 连接失败，冷却 %ss", self._connection_cooldown)
                self._pytrends = None
                self._connection_fail_time = now
        return self._pytrends

    def _rate_limit(self):
        """请求频率限制"""
        with self._lock:
            now = time.time()
            elapsed = now - self._last_request_time
            if elapsed < self._min_interval:
                sleep_time = self._min_interval - elapsed + random.uniform(0.5, 1.5)
                time.sleep(sleep_time)
            self._last_request_time = time.time()

    def fetch(self, keyword: str, days: int = 90, timeout: int = 20, *, weekly: bool = False) -> Optional[list]:
        """
        获取单个关键词的趋势数据（在独立线程中运行，避免阻塞事件循环）
        返回 list[TrendPoint] 或 None
        """
        if not PYTREADS_AVAILABLE:
            return None

        # 快速检查：如果连接在冷却期，直接返回 None
        if self._connection_fail_time > 0 and (time.time() - self._connection_fail_time) < self._connection_cooldown:
            return None

        def _do_fetch():
            for attempt in range(self._max_retries):
                try:
                    pytrends = self._get_pytrends()
                    if pytrends is None:
                        return None

                    self._rate_limit()

                    end_date = date.today()
                    start_date = end_date - timedelta(days=days)
                    timeframe = f"{start_date.strftime('%Y-%m-%d')} {end_date.strftime('%Y-%m-%d')}"

                    pytrends.build_payload(
                        [keyword],
                        cat=0,
                        timeframe=timeframe,
                        geo='US',
                        gprop='',
                    )

                    data = pytrends.interest_over_time()
                    if data is None or data.empty:
                        return None

                    points = []
                    for idx, row in data.iterrows():
                        if weekly and (bool(row.get("isPartial", False)) or keyword not in row):
                            continue
                        val = float(row.get(keyword, 0))
                        if val > 0 or (weekly and val == 0):
                            points.append(TrendPoint(date=idx.date(), value=round(val, 1)))

                    if points:
                        logger.info(f"Google Trends: {keyword} 获取 {len(points)} 个数据点")
                        return points

                    return None

                except Exception as e:
                    logger.warning(f"Google Trends 请求失败 (尝试 {attempt + 1}/{self._max_retries}): {keyword} — {type(e).__name__}")
                    if attempt < self._max_retries - 1:
                        time.sleep(random.uniform(2, 5))
                        self._pytrends = None
                    else:
                        logger.error(f"Google Trends: {keyword} 所有重试均失败")

            return None

        try:
            future = self._executor.submit(_do_fetch)
            return future.result(timeout=timeout)
        except FutureTimeout:
            logger.warning(f"Google Trends: {keyword} 请求超时 ({timeout}s)")
            return None
        except Exception as e:
            logger.warning(f"Google Trends: {keyword} 线程执行异常: {e}")
            return None

    def fetch_multiple(self, keywords: list, days: int = 90, timeout: int = 15) -> dict:
        """
        批量获取多个关键词的趋势数据
        返回 {keyword: [TrendPoint, ...]}
        """
        if not PYTREADS_AVAILABLE:
            return {}

        results = {}
        for kw in keywords:
            data = self.fetch(kw, days, timeout=timeout)
            if data:
                results[kw] = data
            time.sleep(random.uniform(0.5, 1.0))  # v5.2: 减少间隔，避免超时
        return results

    def get_related_queries(self, keyword: str) -> dict:
        """获取相关搜索词"""
        if not PYTREADS_AVAILABLE:
            return {"rising": [], "top": []}

        def _do():
            try:
                pytrends = self._get_pytrends()
                if pytrends is None:
                    return {"rising": [], "top": []}

                self._rate_limit()
                pytrends.build_payload(
                    [keyword], cat=0, timeframe='today 12-m', geo='US', gprop='',
                )

                related = pytrends.related_queries()
                if keyword in related:
                    data = related[keyword]
                    return {
                        "rising": data.get("rising", {}).to_dict("records") if data.get("rising") is not None else [],
                        "top": data.get("top", {}).to_dict("records") if data.get("top") is not None else [],
                    }
                return {"rising": [], "top": []}
            except Exception as e:
                logger.warning(f"Google Trends 相关查询失败 {keyword}: {e}")
                return {"rising": [], "top": []}

        try:
            return self._executor.submit(_do).result(timeout=15)
        except FutureTimeout:
            return {"rising": [], "top": []}

    def get_interest_by_region(self, keyword: str) -> list:
        """获取地域分布"""
        if not PYTREADS_AVAILABLE:
            return []

        def _do():
            try:
                pytrends = self._get_pytrends()
                if pytrends is None:
                    return []

                self._rate_limit()
                pytrends.build_payload(
                    [keyword], cat=0, timeframe='today 12-m', geo='US', gprop='',
                )

                region = pytrends.interest_by_region(resolution='REGION', inc_low_vol=True, inc_geo_code=False)
                if region is not None and not region.empty:
                    return region.reset_index().to_dict("records")
                return []
            except Exception as e:
                logger.warning(f"Google Trends 地域分布失败 {keyword}: {e}")
                return []

        try:
            return self._executor.submit(_do).result(timeout=15)
        except FutureTimeout:
            return []

    def get_rising_queries(self, geo: str = "US", limit: int = 20) -> list:
        """获取热门上升关键词（实时趋势）"""
        if not PYTREADS_AVAILABLE:
            return []

        def _do():
            try:
                pytrends = self._get_pytrends()
                if pytrends is None:
                    return []

                self._rate_limit()
                trending = pytrends.trending_searches(pn=geo)
                if trending is not None and not trending.empty:
                    results = []
                    for _, row in trending.head(limit).iterrows():
                        results.append({"keyword": str(row[0]) if len(row) > 0 else ""})
                    return results
                return []
            except Exception as e:
                logger.warning(f"Google Trends 热门查询失败: {e}")
                return []

        try:
            return self._executor.submit(_do).result(timeout=15)
        except FutureTimeout:
            return []

    def get_daily_trends(self, geo: str = "US", limit: int = 20) -> list:
        """获取今日热门搜索"""
        if not PYTREADS_AVAILABLE:
            return []

        def _do():
            try:
                pytrends = self._get_pytrends()
                if pytrends is None:
                    return []

                self._rate_limit()
                daily = pytrends.today_searches(pn=geo)
                if daily is not None and not daily.empty:
                    results = []
                    for _, row in daily.head(limit).iterrows():
                        results.append({"keyword": str(row[0]) if len(row) > 0 else ""})
                    return results
                return []
            except Exception as e:
                logger.warning(f"Google Trends 每日趋势失败: {e}")
                return []

        try:
            return self._executor.submit(_do).result(timeout=15)
        except FutureTimeout:
            return []


# 全局单例
trends_fetcher = GoogleTrendsFetcher()
