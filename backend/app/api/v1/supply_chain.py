"""供应链接口 — 1688/阿里国际站搜索，Redis 缓存 24 小时"""
from fastapi import APIRouter, Query
from app.services.supply_chain_v2 import SupplyChainServiceV2
from app.integrations.alibaba_api import alibaba_api
from app.core.cache import cache
from app.schemas.common import APIResponse

router = APIRouter()
supply_service = SupplyChainServiceV2()


@router.get("/search/1688")
async def search_1688(keyword: str = Query(..., min_length=1, description="搜索关键词")):
    """搜索 1688 供应商 — 缓存 24 小时"""
    cached = await cache.get_supplier(f"1688:{keyword}")
    if cached:
        return APIResponse(data=cached, cache_hit=True)

    result = supply_service.search_1688(keyword)
    await cache.set_supplier(f"1688:{keyword}", result)
    return APIResponse(data=result)


@router.get("/search/alibaba")
async def search_alibaba(keyword: str = Query(..., min_length=1, description="搜索关键词")):
    """搜索阿里国际站供应商"""
    result = supply_service.search_alibaba(keyword)
    return APIResponse(data=result)


@router.get("/search/alibaba-api")
async def search_alibaba_api(
    keyword: str = Query(..., min_length=1),
    category: str = Query(""),
):
    """搜索阿里国际站（直接调用 API 客户端）— 缓存 24 小时"""
    cached = await cache.get_supplier(f"alibaba:{keyword}")
    if cached:
        return APIResponse(data=cached, cache_hit=True)

    products = await alibaba_api.search_products(keyword, category)
    await cache.set_supplier(f"alibaba:{keyword}", products)
    return APIResponse(data=products)


@router.get("/supplier-detail")
async def get_alibaba_supplier_detail(name: str = Query(...)):
    """获取阿里国际站供应商详情"""
    detail = await alibaba_api.get_supplier_detail(name)
    if not detail:
        return APIResponse(data=None, message="供应商未找到")
    return APIResponse(data=detail)


@router.get("/full-estimate")
async def full_estimate(
    keyword: str = Query(..., description="产品关键词"),
    category: str = Query(..., description="产品类别"),
    selling_price: float = Query(..., description="售价 (USD)"),
    weight_kg: float = Query(0.5, description="重量 (kg)"),
    length_inch: float = Query(8),
    width_inch: float = Query(4),
    height_inch: float = Query(2),
):
    """完整供应链分析：搜索供应商 + 成本计算"""
    result = supply_service.full_estimate(
        keyword, category, selling_price, weight_kg,
        (length_inch, width_inch, height_inch),
    )
    return APIResponse(data=result)


@router.get("/estimate")
async def estimate_cost(
    category: str = Query(...),
    selling_price: float = Query(...),
    purchase_price_rmb: float = Query(0),
    weight_kg: float = Query(0.5),
    length_inch: float = Query(8),
    width_inch: float = Query(4),
    height_inch: float = Query(2),
):
    """估算成本"""
    if purchase_price_rmb <= 0:
        result = supply_service.auto_estimate(category, selling_price, weight_kg, (length_inch, width_inch, height_inch))
        return APIResponse(data=result)

    breakdown = supply_service.estimate_cost(category, selling_price, purchase_price_rmb, weight_kg, length_inch, width_inch, height_inch)
    return APIResponse(data={
        "breakdown": {
            "selling_price": breakdown.selling_price, "purchase_cost": breakdown.purchase_cost,
            "international_shipping": breakdown.international_shipping, "tariff": breakdown.tariff,
            "fba_fulfillment": breakdown.fba_fulfillment, "fba_storage": breakdown.fba_storage,
            "referral_fee": breakdown.referral_fee, "advertising": breakdown.advertising,
            "net_profit": breakdown.net_profit, "profit_margin": breakdown.profit_margin,
            "size_tier": breakdown.size_tier, "hs_code": breakdown.hs_code,
        },
        "suppliers": [],
    })


@router.get("/suppliers")
async def get_suppliers(category: str = Query(...)):
    """获取供应商列表"""
    suppliers = supply_service.get_suppliers(category)
    return APIResponse(data=[{
        "name": s.name, "price_rmb": s.price_rmb, "moq": s.moq,
        "rating": s.rating, "monthly_sales": s.monthly_sales,
        "location": s.location, "supports_oem": s.supports_oem,
    } for s in suppliers])