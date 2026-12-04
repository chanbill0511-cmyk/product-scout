"""选品库接口 — 数据库持久化"""
import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from typing import Optional

from app.core.database import get_db
from app.api.v1.auth import get_current_user
from app.models.user import User
from app.models.library import ProductLibrary
from app.models.product import Product

router = APIRouter()


class LibraryItemCreate(BaseModel):
    product_id: str
    status: str = "watching"
    notes: str = ""
    custom_tags: list[str] = []
    target_price: float = None
    target_quantity: int = None


class LibraryItemUpdate(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None
    target_price: Optional[float] = None
    target_quantity: Optional[int] = None


class SupplierLibraryCreate(BaseModel):
    """v5.3: 从供应商搜索结果直接添加到选品库"""
    name: str
    price_rmb: Optional[float] = None
    price_range_rmb: Optional[list[float]] = None
    moq: Optional[int] = None
    rating: Optional[float] = None
    monthly_sales: Optional[int] = None
    location: str = ""
    years: Optional[int] = None
    supports_oem: bool = False
    is_gold_supplier: bool = False
    is_verified: bool = False
    is_factory: bool = False
    certifications: list[str] = []
    product_url: str = ""
    image_url: str = ""
    supplier_store_url: str = ""  # v5.4: 供应商店铺链接
    description: str = ""
    sales_amount: Optional[float] = None
    repurchase_rate: Optional[float] = None
    keyword: str = ""           # 搜索关键词
    status: str = "watching"    # 选品库状态
    notes: str = ""


@router.get("")
async def get_library(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """获取当前用户选品库（含产品详情）"""
    if not user:
        return {"success": True, "data": []}

    from sqlalchemy.orm import selectinload

    result = await db.execute(
        select(ProductLibrary)
        .options(selectinload(ProductLibrary.product))
        .where(ProductLibrary.user_id == user.id)
    )
    items = result.unique().scalars().all()

    data = []
    for item in items:
        p = item.product
        data.append({
            "id": item.id,
            "product_id": item.product_id,
            "status": item.status,
            "notes": item.notes,
            "custom_tags": json.loads(item.custom_tags) if item.custom_tags else [],
            "target_price": item.target_price,
            "target_quantity": item.target_quantity,
            "added_at": item.added_at.isoformat() if item.added_at else None,
            # 产品详情
            "title": p.title if p else None,
            "brand": p.brand if p else None,
            "category": p.category if p else None,
            "price": p.price if p else None,
            "rating": p.rating if p else None,
            "review_count": p.review_count if p else None,
            "bsr_rank": p.bsr_rank if p else None,
            "image_url": p.image_url if p else None,
            "listing_url": p.listing_url if p else None,
            "source": p.source if p else None,
            "asin": p.asin if p else None,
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


@router.patch("/{item_id}")
async def update_library_item(
    item_id: str,
    update: LibraryItemUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """更新选品库记录状态"""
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

    # 只更新传入的字段
    if update.status is not None:
        valid_statuses = {"watching", "planned", "launched", "dropped"}
        if update.status not in valid_statuses:
            raise HTTPException(400, f"无效状态，有效值: {', '.join(valid_statuses)}")
        record.status = update.status
    if update.notes is not None:
        record.notes = update.notes
    if update.target_price is not None:
        record.target_price = update.target_price
    if update.target_quantity is not None:
        record.target_quantity = update.target_quantity

    await db.flush()
    return {
        "success": True,
        "message": "已更新",
        "data": {
            "id": record.id,
            "status": record.status,
            "notes": record.notes,
            "target_price": record.target_price,
            "target_quantity": record.target_quantity,
        },
    }


@router.post("/add-supplier")
async def add_supplier_to_library(
    item: SupplierLibraryCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """v5.3: 从 1688 供应商搜索结果直接添加到选品库

    自动创建最小化 Product 记录并关联到选品库。
    """
    if not user:
        raise HTTPException(401, "请先登录")

    import uuid

    # 构建供应商数据摘要（存入 Product 的 title 字段）
    title = item.name
    if item.description:
        title = f"{item.name} - {item.description}"

    # 构建备注（JSON 格式存储完整供应商数据）
    supplier_notes = json.dumps({
        "name": item.name,
        "price_rmb": item.price_rmb,
        "price_range_rmb": item.price_range_rmb,
        "moq": item.moq,
        "rating": item.rating,
        "monthly_sales": item.monthly_sales,
        "location": item.location,
        "years": item.years,
        "supports_oem": item.supports_oem,
        "is_gold_supplier": item.is_gold_supplier,
        "is_verified": item.is_verified,
        "is_factory": item.is_factory,
        "certifications": item.certifications,
        "product_url": item.product_url,
        "image_url": item.image_url,
        "supplier_store_url": item.supplier_store_url,
        "sales_amount": item.sales_amount,
        "repurchase_rate": item.repurchase_rate,
        "keyword": item.keyword,
        "source": "1688",
    }, ensure_ascii=False)

    # 创建最小化 Product 记录
    product_id = str(uuid.uuid4())
    product = Product(
        id=product_id,
        title=title[:500],  # 截断防止过长
        price=item.price_rmb,
        rating=item.rating,
        image_url=item.image_url,
        listing_url=item.product_url,
        source="1688",
        category=item.keyword if item.keyword else None,
    )
    db.add(product)

    # 添加选品库记录
    record = ProductLibrary(
        user_id=user.id,
        product_id=product_id,
        status=item.status,
        notes=item.notes or supplier_notes,
        custom_tags=json.dumps(["1688", "supplier"]),
        target_price=item.price_rmb,
        target_quantity=item.moq,
    )
    db.add(record)
    await db.flush()

    return {
        "success": True,
        "message": f"已添加 {item.name} 到选品库",
        "data": {
            "id": record.id,
            "product_id": product_id,
            "supplier_name": item.name,
            "status": record.status,
        },
    }