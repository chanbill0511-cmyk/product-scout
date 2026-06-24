"""Celery 异步任务配置

使用 Redis 作为 broker 和 result backend。
评分/风险扫描可能耗时（多 API 调用），异步化避免前端超时。
"""
from celery import Celery
from app.config import settings

celery_app = Celery(
    "product_scout",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    result_expires=3600,  # 结果 1 小时后过期
)

# 自动发现任务模块
import app.tasks.scoring  # noqa: F401 — 确保 Celery Worker 能发现任务