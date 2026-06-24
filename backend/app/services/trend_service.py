"""趋势监测服务 — 真实数据优先，模拟数据降级"""
import random
from datetime import date, timedelta
from typing import Optional, Tuple
from app.services.trend_detector import TrendPoint, TrendAlert, TrendDetector
from app.integrations.google_trends import trends_fetcher
from app.core.cache import cache


class TrendService:
    """趋势监测服务"""

    def __init__(self):
        self.detector = TrendDetector()

    def get_trend_data(
        self,
        keyword: str,
        days: int = 30,
        use_real: bool = True,
    ) -> Tuple[list[TrendPoint], bool]:
        """
        获取趋势数据，优先使用缓存 → Google Trends → 模拟数据
        返回: (数据点列表, 是否为真实数据)
        """
        # 同步缓存检查
        import asyncio
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                cached = asyncio.run_coroutine_threadsafe(cache.get_trend(keyword), loop).result(timeout=2)
            else:
                cached = asyncio.run(cache.get_trend(keyword))
        except Exception:
            cached = None

        if cached:
            return (
                [TrendPoint(date=date.fromisoformat(p["date"]), value=p["value"]) for p in cached],
                True,  # 缓存数据视为真实
            )

        if use_real:
            real_data = trends_fetcher.fetch(keyword, days)
            if real_data:
                self._cache_trend_points(keyword, real_data)
                return real_data, True

        points = self._generate_mock_trend(keyword, days)
        return points, False

    def _cache_trend_points(self, keyword: str, points: list[TrendPoint]):
        """异步写入趋势缓存"""
        try:
            data = [{"date": str(p.date), "value": p.value} for p in points]
            import asyncio
            loop = asyncio.get_event_loop()
            if loop.is_running():
                asyncio.run_coroutine_threadsafe(cache.set_trend(keyword, data), loop)
            else:
                asyncio.run(cache.set_trend(keyword, data))
        except Exception:
            pass

    def get_hot_keywords(self, limit: int = 10) -> Tuple[list[dict], bool]:
        """
        获取热门关键词（含趋势方向和热度）
        返回: (关键词列表, 是否有真实数据)
        """
        # 尝试从 Google Trends 获取实时热门搜索
        real_keywords = []
        try:
            rising = trends_fetcher.get_rising_queries("US", limit=20)
            if rising:
                real_keywords = [r["keyword"] for r in rising if r.get("keyword")]
                if real_keywords:
                    real_keywords = real_keywords[:limit]
        except Exception:
            pass

        if real_keywords:
            keywords = real_keywords
            has_real = True
        else:
            # 降级到内置关键词列表
            keywords = [
                "portable blender", "led desk lamp", "yoga mat",
                "wireless earbuds", "dog toys", "phone case",
                "resistance bands", "water bottle", "wall art",
                "silicone utensils", "baby bibs", "office chair cushion",
            ]
            has_real = False

        # 尝试批量获取真实趋势数据（所有关键词）
        real_trends = trends_fetcher.fetch_multiple(keywords[:min(8, len(keywords))], days=90)
        results = []

        for kw in keywords:
            if kw in real_trends:
                trend_data = real_trends[kw]
            else:
                trend_data = self._generate_mock_trend(kw, 90)

            if len(trend_data) < 2:
                continue

            # 计算趋势斜率和方向
            slope = self.detector.calculate_trend_slope(trend_data)
            current_value = trend_data[-1].value
            is_seasonal = self.detector._is_seasonal(trend_data)

            # 检测异常
            alert = self.detector.detect_anomaly(kw, "google_trends", trend_data)

            results.append({
                "keyword": kw,
                "current_value": round(current_value, 1),
                "trend_direction": "up" if slope > 0.005 else "down" if slope < -0.005 else "flat",
                "trend_slope": round(slope, 4),
                "is_seasonal": is_seasonal,
                "alert_level": alert.alert_level if alert else None,
                "growth_rate": alert.growth_rate if alert else 0,
            })

        # 按热度排序
        results.sort(key=lambda r: r["current_value"], reverse=True)
        return results[:limit], has_real

    def get_alerts(self) -> Tuple[list[dict], bool]:
        """获取趋势预警 返回: (预警列表, 是否有真实数据)"""
        hot, has_real = self.get_hot_keywords(20)
        alerts = []
        for kw in hot:
            if kw["trend_direction"] == "up" and kw["trend_slope"] > 0.01:
                alerts.append({
                    "keyword": kw["keyword"],
                    "alert_level": kw.get("alert_level") or ("RED" if kw["trend_slope"] > 0.03 else "ORANGE"),
                    "growth_rate": round(kw["trend_slope"], 3),
                    "current_value": kw["current_value"],
                    "consecutive_days": 3,
                    "is_seasonal": kw["is_seasonal"],
                })

        alerts.sort(key=lambda a: a["growth_rate"], reverse=True)
        return alerts[:5], has_real

    def _generate_mock_trend(self, keyword: str, days: int = 30) -> list[TrendPoint]:
        """生成模拟趋势数据"""
        seed = sum(ord(c) for c in keyword)
        rng = random.Random(seed)

        points = []
        base = 30 + rng.randint(10, 50)
        seasonality = 5 + rng.randint(0, 10)
        trend_factor = rng.uniform(-0.15, 0.35)

        for i in range(days):
            d = date.today() - timedelta(days=days - i - 1)
            val = base + trend_factor * i + seasonality * (1 + 0.5 * rng.randint(0, 10) / 10)
            val = max(0, min(100, val + rng.uniform(-3, 3)))
            points.append(TrendPoint(date=d, value=round(val, 1)))

        return points

    def get_related_queries(self, keyword: str) -> dict:
        """获取相关搜索词"""
        return trends_fetcher.get_related_queries(keyword)

    def get_interest_by_region(self, keyword: str) -> list:
        """获取地域分布"""
        return trends_fetcher.get_interest_by_region(keyword)