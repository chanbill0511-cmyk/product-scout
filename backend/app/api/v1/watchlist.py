"""关注列表 API"""
import json
import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
from app.core.database import get_db
from app.models.watchlist import Watchlist
from app.schemas.common import APIResponse, now_iso
from app.services.watchlist_monitor_service import (
    record_watchlist_snapshot_with_evidence,
    summarize_snapshot,
    summarize_monitor_run,
    watchlist_snapshot_store,
)

router = APIRouter()


class AddWatchItem(BaseModel):
    asin: str = Field(..., min_length=5, max_length=20)
    title: str = Field(..., max_length=500)
    brand: str = Field(default="")
    category: str = Field(default="")
    image_url: str = Field(default="")
    price: float = Field(default=0)
    rating: float = Field(default=0)
    review_count: int = Field(default=0)
    bsr_rank: int = Field(default=0)
    notes: str = Field(default="")
    tags: list = Field(default_factory=list)


class UpdateWatchItem(BaseModel):
    title: str = Field(default="")
    brand: str = Field(default="")
    category: str = Field(default="")
    price: float = Field(default=0)
    rating: float = Field(default=0)
    review_count: int = Field(default=0)
    bsr_rank: int = Field(default=0)
    notes: str = Field(default="")
    tags: list = Field(default_factory=list)
    status: str = Field(default="tracking")


class ToggleStatusRequest(BaseModel):
    status: str = Field(..., pattern="^(tracking|paused|archived)$")


@router.get("")
async def list_watchlist(
    status: str = "",
    db: AsyncSession = Depends(get_db),
):
    """获取关注列表"""
    query = select(Watchlist).order_by(desc(Watchlist.created_at))
    if status:
        query = query.where(Watchlist.status == status)

    result = await db.execute(query.limit(100))
    items = result.scalars().all()
    latest_snapshots = watchlist_snapshot_store.list_latest_by_item(limit=200)

    return APIResponse(data={
        "items": [
            {
                "id": item.id,
                "asin": item.asin, "title": item.title, "brand": item.brand,
                "category": item.category, "image_url": item.image_url,
                "price": item.price, "rating": item.rating,
                "review_count": item.review_count, "bsr_rank": item.bsr_rank,
                "notes": item.notes,
                "tags": json.loads(item.tags) if item.tags else [],
                "status": item.status,
                "created_at": item.created_at.isoformat(),
                "updated_at": item.updated_at.isoformat() if item.updated_at else None,
                "monitoring": summarize_snapshot(latest_snapshots.get(item.id)),
            }
            for item in items
        ],
        "total": len(items),
    }, source="real", data_timestamp=now_iso())


@router.post("/add")
async def add_to_watchlist(req: AddWatchItem, db: AsyncSession = Depends(get_db)):
    """添加产品到关注列表"""
    # 检查是否已存在
    result = await db.execute(
        select(Watchlist).where(Watchlist.asin == req.asin)
    )
    if result.scalar_one_or_none():
        raise HTTPException(400, "该产品已在关注列表中")

    item = Watchlist(
        id=str(uuid.uuid4()),
        user_id="local",
        asin=req.asin, title=req.title, brand=req.brand,
        category=req.category, image_url=req.image_url,
        price=req.price, rating=req.rating,
        review_count=req.review_count, bsr_rank=req.bsr_rank,
        notes=req.notes, tags=json.dumps(req.tags, ensure_ascii=False),
    )
    db.add(item)
    await db.commit()
    return APIResponse(data={"id": item.id}, message="已添加")


@router.put("/{item_id}")
async def update_watch_item(item_id: str, req: UpdateWatchItem, db: AsyncSession = Depends(get_db)):
    """更新关注项"""
    result = await db.execute(select(Watchlist).where(Watchlist.id == item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(404, "不存在")

    if req.title:
        item.title = req.title
    if req.brand:
        item.brand = req.brand
    if req.category:
        item.category = req.category
    if req.price:
        item.price = req.price
    if req.rating:
        item.rating = req.rating
    if req.review_count:
        item.review_count = req.review_count
    if req.bsr_rank:
        item.bsr_rank = req.bsr_rank
    item.notes = req.notes
    item.tags = json.dumps(req.tags, ensure_ascii=False)
    if req.status:
        item.status = req.status
    await db.commit()
    return APIResponse(message="已更新")


@router.patch("/{item_id}/status")
async def toggle_status(item_id: str, req: ToggleStatusRequest, db: AsyncSession = Depends(get_db)):
    """切换状态"""
    result = await db.execute(select(Watchlist).where(Watchlist.id == item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(404, "不存在")
    item.status = req.status
    await db.commit()
    return APIResponse(data={"status": req.status}, message="状态已更新")


@router.get("/monitor/summary")
async def watchlist_monitor_summary(db: AsyncSession = Depends(get_db)):
    """关注列表监控总览。"""
    result = await db.execute(select(Watchlist).where(Watchlist.status == "tracking"))
    items = result.scalars().all()
    latest = watchlist_snapshot_store.list_latest_by_item(limit=500)
    summaries = [summarize_snapshot(latest.get(item.id)) for item in items]
    return APIResponse(data={
        "tracking_total": len(items),
        "snapshotted": sum(1 for s in summaries if s.get("status") == "present"),
        "alerts": sum(1 for s in summaries if s.get("alert_level") in {"MEDIUM", "HIGH"}),
        "high_alerts": sum(1 for s in summaries if s.get("alert_level") == "HIGH"),
    }, source="real", data_timestamp=now_iso())


@router.post("/{item_id}/snapshot")
async def create_watch_snapshot(item_id: str, db: AsyncSession = Depends(get_db)):
    """记录当前关注产品指标快照。"""
    result = await db.execute(select(Watchlist).where(Watchlist.id == item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(404, "不存在")
    record = await record_watchlist_snapshot_with_evidence(item)
    return APIResponse(data=record, source="real", data_timestamp=now_iso(), message="已记录快照")


@router.post("/monitor/run")
async def run_watchlist_monitor(db: AsyncSession = Depends(get_db)):
    """为所有追踪中的关注项记录一次监控快照。"""
    result = await db.execute(select(Watchlist).where(Watchlist.status == "tracking"))
    items = result.scalars().all()
    records = []
    for item in items:
        records.append(await record_watchlist_snapshot_with_evidence(item, source="monitor_run"))
    summary = summarize_monitor_run(records)
    return APIResponse(
        data=summary,
        source="real",
        data_timestamp=now_iso(),
        message=f"已监控 {len(records)} 个追踪产品",
    )


@router.get("/{item_id}/snapshots")
async def list_watch_snapshots(item_id: str, limit: int = 30):
    """查看单个关注产品的监控快照历史。"""
    records = watchlist_snapshot_store.list_item(item_id, limit=limit)
    return APIResponse(data={
        "total": len(records),
        "records": records,
        "latest": summarize_snapshot(records[0] if records else None),
    }, source="real", data_timestamp=now_iso())


@router.delete("/{item_id}")
async def remove_from_watchlist(item_id: str, db: AsyncSession = Depends(get_db)):
    """移除关注项"""
    result = await db.execute(select(Watchlist).where(Watchlist.id == item_id))
    item = result.scalar_one_or_none()
    if item:
        await db.delete(item)
        await db.commit()
    return APIResponse(message="已移除")
