"""趋势异常检测算法

纯算法模块，无外部依赖。
"""
from dataclasses import dataclass, field
from typing import List, Optional
from datetime import date


@dataclass
class TrendPoint:
    date: date
    value: float


@dataclass
class TrendAlert:
    keyword: str
    source: str
    alert_level: str  # ORANGE / RED
    growth_rate: float
    current_value: float
    baseline_value: float
    consecutive_days: int
    is_seasonal: bool


class TrendDetector:
    """趋势异常检测器

    检测维度：
    1. 日环比增长 > 50% → ORANGE 预警
    2. 周环比增长 > 100% → RED 预警
    3. 连续 3 天上升 → 趋势确认
    """

    DAILY_THRESHOLD = 0.50    # 日环比 50%
    WEEKLY_THRESHOLD = 1.00   # 周环比 100%
    CONSECUTIVE_DAYS = 3      # 连续上升天数

    def detect_anomaly(self, keyword: str, source: str, data: List[TrendPoint]) -> Optional[TrendAlert]:
        """检测趋势异常"""
        if len(data) < 8:
            return None

        data = sorted(data, key=lambda x: x.date)
        current = data[-1]
        yesterday = data[-2] if len(data) >= 2 else current
        week_ago = data[-8] if len(data) >= 8 else data[0]

        if yesterday.value <= 0:
            return None

        daily_growth = (current.value - yesterday.value) / yesterday.value
        weekly_growth = (week_ago.value > 0 and (current.value - week_ago.value) / week_ago.value) or 0

        # 连续上升天数
        consecutive = self._count_consecutive_up(data)

        # 季节性检测
        is_seasonal = self._is_seasonal(data)

        if weekly_growth > self.WEEKLY_THRESHOLD and consecutive >= self.CONSECUTIVE_DAYS:
            return TrendAlert(
                keyword=keyword, source=source, alert_level="RED",
                growth_rate=round(weekly_growth, 3), current_value=current.value,
                baseline_value=week_ago.value, consecutive_days=consecutive,
                is_seasonal=is_seasonal,
            )

        if daily_growth > self.DAILY_THRESHOLD:
            return TrendAlert(
                keyword=keyword, source=source, alert_level="ORANGE",
                growth_rate=round(daily_growth, 3), current_value=current.value,
                baseline_value=yesterday.value, consecutive_days=consecutive,
                is_seasonal=is_seasonal,
            )

        return None

    def calculate_trend_slope(self, data: List[TrendPoint]) -> float:
        """线性回归计算趋势斜率"""
        if len(data) < 2:
            return 0.0

        data = sorted(data, key=lambda x: x.date)
        n = len(data)
        x_mean = (n - 1) / 2
        y_mean = sum(p.value for p in data) / n

        numerator = sum((i - x_mean) * (p.value - y_mean) for i, p in enumerate(data))
        denominator = sum((i - x_mean) ** 2 for i in range(n))

        if denominator == 0:
            return 0.0

        return numerator / denominator

    def _count_consecutive_up(self, data: List[TrendPoint]) -> int:
        """计算连续上升天数"""
        data = sorted(data, key=lambda x: x.date)
        count = 0
        for i in range(len(data) - 1, 0, -1):
            if data[i].value > data[i - 1].value:
                count += 1
            else:
                break
        return count

    def _is_seasonal(self, data: List[TrendPoint]) -> bool:
        """简单季节性检测：检查是否有周期性波动"""
        if len(data) < 30:
            return False
        # 简化为检测方差是否较大
        values = [p.value for p in data]
        mean = sum(values) / len(values)
        variance = sum((v - mean) ** 2 for v in values) / len(values)
        return variance > (mean * 0.3) ** 2 if mean > 0 else False