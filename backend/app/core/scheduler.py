"""后台趋势监控调度器

FastAPI lifespan 中启动，每 30 分钟扫描一次热门关键词趋势，
检测异常波动并写入数据库。
"""
import asyncio
import logging
from app.services.trend_service import TrendService
from app.core.cache import cache

logger = logging.getLogger("productscout.scheduler")

# 热门关键词池（监控列表）
MONITORED_KEYWORDS = [
    "portable blender", "led desk lamp", "yoga mat", "wireless earbuds",
    "dog toys", "phone case", "resistance bands", "water bottle",
    "wall art", "silicone utensils", "baby bibs", "office chair cushion",
    "cat toys", "camping gear", "car accessories", "bluetooth speaker",
    "air fryer", "coffee maker", "massage gun", "electric toothbrush",
    "humidifier", "gaming mouse", "monitor stand", "standing desk",
    "plant pot", "throw pillow", "shower curtain", "bath mat",
    "lunch box", "food container", "water filter", "solar lights",
]


async def run_trend_monitor(interval_minutes: int = 30):
    """后台趋势监控循环"""
    trend_service = TrendService()
    logger.info(f"趋势监控已启动，扫描间隔 {interval_minutes} 分钟，监控 {len(MONITORED_KEYWORDS)} 个关键词")

    while True:
        try:
            await asyncio.sleep(interval_minutes * 60)
            logger.info("趋势监控: 开始扫描...")

            alerts_count = 0
            for keyword in MONITORED_KEYWORDS:
                try:
                    # 获取趋势数据（会自动缓存）
                    points, _ = trend_service.get_trend_data(keyword, days=30, use_real=True)

                    if points and len(points) >= 8:
                        # 检测异常
                        alert = trend_service.detector.detect_anomaly(keyword, "monitor", points)
                        if alert and alert.alert_level in ("RED", "ORANGE"):
                            alerts_count += 1
                            logger.warning(
                                f"趋势预警: {keyword} | 等级={alert.alert_level} | "
                                f"增长率={alert.growth_rate} | 当前值={alert.current_value}"
                            )

                except Exception as e:
                    logger.debug(f"趋势扫描跳过 {keyword}: {e}")
                    continue

            logger.info(f"趋势监控: 扫描完成，发现 {alerts_count} 个预警")

        except asyncio.CancelledError:
            logger.info("趋势监控已停止")
            break
        except Exception as e:
            logger.error(f"趋势监控异常: {e}")
            await asyncio.sleep(60)  # 出错后等待 1 分钟重试


# 监控任务句柄
_monitor_task = None


def start_monitor(interval_minutes: int = 30):
    """启动后台趋势监控"""
    global _monitor_task
    if _monitor_task is None or _monitor_task.done():
        _monitor_task = asyncio.create_task(run_trend_monitor(interval_minutes))
        return True
    return False


def stop_monitor():
    """停止后台趋势监控"""
    global _monitor_task
    if _monitor_task and not _monitor_task.done():
        _monitor_task.cancel()
        return True
    return False