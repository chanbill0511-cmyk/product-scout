"""选品库接口 — 数据库持久化"""
import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.core.database import get_db
from app.api.v1.auth import get_current_user
from app.models.user import User
from app.models.library import ProductLibrary

router = APIRouter()


class LibraryItemCreate(BaseModel):
    product_id: str
    status: str = "watching"
    notes: str = ""
    custom_tags: list[str] = []
    target_price: float = None
    target_quantity: int = None


@router.get("")
async def get_library(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """获取当前用户选品库"""
    if not user:
        return {"success": True, "data": []}

    result = await db.execute(
        select(ProductLibrary).where(ProductLibrary.user_id == user.id)
    )
    items = result.scalars().all()

    data = []
    for item in items:
        data.append({
            "id": item.id,
            "product_id": item.product_id,
            "status": item.status,
            "notes": item.notes,
            "custom_tags": json.loads(item.custom_tags) if item.custom_tags else [],
            "target_price": item.target_price,
            "target_quantity": item.target_quantity,
            "added_at": item.added_at.isoformat() if item.added_at else None,
        })

    return {"success": True, "data": data}


@router.post("")
async def add_to_library(
    item: LibraryItemCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """添加产品到选品库"""
    if not user:
        raise HTTPException(401, "请先登录")

    # 检查是否已存在
    result = await db.execute(
        select(ProductLibrary).where(
            ProductLibrary.user_id == user.id,
            ProductLibrary.product_id == item.product_id,
        )
    )
    if result.scalar_one_or_none():
        raise HTTPException(400, "该产品已在选品库中")

    record = ProductLibrary(
        user_id=user.id,
        product_id=item.product_id,
        status=item.status,
        notes=item.notes,
        custom_tags=json.dumps(item.custom_tags) if item.custom_tags else None,
        target_price=item.target_price,
        target_quantity=item.target_quantity,
    )
    db.add(record)
    await db.flush()

    return {
        "success": True,
        "message": "已添加到选品库",
        "data": {
            "id": record.id,
            "product_id": record.product_id,
            "status": record.status,
        },
    }


@router.delete("/{item_id}")
async def remove_from_library(
    item_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """从选品库移除"""
    if not user:
        raise HTTPException(401, "请先登录")

    result = await db.execute(
        select(ProductLibrary).where(
            ProductLibrary.id == item_id,
            ProductLibrary.user_id == user.id,
        )
    )
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(404, "记录不存在")

    await db.delete(record)
    return {"success": True, "message": "已移除"}