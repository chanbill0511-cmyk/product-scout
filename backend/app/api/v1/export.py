"""Product downloads are scoped to the current workspace and a specific preview."""
import csv
import hashlib
import io
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.workspace import workspace_scope
from app.models.product import Product
from app.schemas.common import APIResponse, now_iso
from app.services.amazon_category_taxonomy import flatten_category_options, normalize_cost_category, resolve_amazon_category

router = APIRouter()
Scope = Literal["production", "test"]


def _category_filter_values(category: str) -> list[str]:
    ctx = resolve_amazon_category(category)
    values = {
        str(category or ""),
        str(ctx.get("amazon_category_id") or ""),
        str(ctx.get("risk_category") or ""),
        normalize_cost_category(category),
    }
    selected_id = ctx.get("amazon_category_id")
    selected_label = ctx.get("amazon_category_label")
    selected_label_zh = ctx.get("amazon_category_label_zh")
    for option in flatten_category_options():
        path = option.get("path") or []
        path_zh = option.get("path_zh") or []
        if (
            option.get("id") == selected_id
            or option.get("parent_id") == selected_id
            or (selected_label and selected_label in path)
            or (selected_label_zh and selected_label_zh in path_zh)
        ):
            values.add(str(option.get("id") or ""))
            values.add(str(option.get("risk_category") or ""))
            values.add(normalize_cost_category(str(option.get("id") or "")))
    return sorted(v for v in values if v)


def product_row(product, scope):
    observed = product.data_fetched_at
    provider = product.source
    if scope == "production" and (provider not in {"amazon", "1688"} or not observed):
        return None
    return dict(id=product.id, scope=scope, source=provider, observed_at=observed.isoformat() if observed else None,
                asin=product.asin, title=product.title, brand=product.brand, category=product.category,
                price=product.price, currency=product.currency, rating=product.rating,
                review_count=product.review_count, bsr_rank=product.bsr_rank)


async def preview(db, category, scope):
    rows = []
    if scope == workspace_scope():
        query = select(Product).order_by(Product.created_at.desc(), Product.id)
        if category != "all":
            query = query.where(Product.category.in_(_category_filter_values(category)))
        try:
            products = (await db.execute(query)).scalars().all()
        except SQLAlchemyError as exc:
            raise HTTPException(503, "商品库读取失败，请重试") from exc
        rows = [row for p in products if (row := product_row(p, scope)) is not None]
    digest = hashlib.sha256(json.dumps([scope, category, rows], sort_keys=True, allow_nan=False).encode()).hexdigest()
    return dict(products=rows, total=len(rows), scope=scope, workspace=workspace_scope(), snapshot=digest)


COLUMNS = {"scope": "数据用途", "source": "原始来源", "observed_at": "观测时间", "id": "商品ID",
           "asin": "ASIN", "title": "产品名称", "brand": "品牌", "category": "品类", "price": "价格",
           "currency": "币种", "rating": "评分", "review_count": "评价数", "bsr_rank": "BSR"}


def safe_cell(value):
    if isinstance(value, str) and value.lstrip(" \t\r\n\v\f\ufeff").startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + value
    return value


def download(rows, scope, fmt):
    name = f"productscout_{scope}.{fmt}"
    headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
    if fmt == "json":
        body = json.dumps(dict(scope=scope, export_date=now_iso(), total=len(rows), products=rows),
                          ensure_ascii=False, allow_nan=False, indent=2)
        return Response(body, media_type="application/json", headers=headers)
    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(COLUMNS.values())
    for row in rows:
        writer.writerow(["测试数据" if scope == "test" else "正式数据",
                         *(safe_cell(row[k]) for k in list(COLUMNS)[1:])])
    return Response("\ufeff" + output.getvalue(), media_type="text/csv", headers=headers)


@router.get("/json")
async def export_json(category: str = "all", scope: Scope = "production", db: AsyncSession = Depends(get_db)):
    data = await preview(db, category, scope)
    return APIResponse(data=data, source=("test" if scope == "test" else "real") if data["total"] else "missing",
                       data_timestamp=now_iso())


@router.get("/csv")
async def export_csv(category: str = "all", scope: Scope = "production", db: AsyncSession = Depends(get_db)):
    data = await preview(db, category, scope)
    return download(data["products"], scope, "csv")


class Selection(BaseModel):
    category: str = "all"
    scope: Scope
    snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    ids: list[str] = Field(min_length=1)
    format: Literal["csv", "json"]


@router.post("/download")
async def export_selected(body: Selection, db: AsyncSession = Depends(get_db)):
    data = await preview(db, body.category, body.scope)
    ids = set(body.ids)
    rows = [r for r in data["products"] if r["id"] in ids]
    if data["snapshot"] != body.snapshot or len(rows) != len(body.ids) or len(ids) != len(rows):
        raise HTTPException(409, "商品或所选范围已变化，请刷新后重新选择")
    return download(rows, body.scope, body.format)
