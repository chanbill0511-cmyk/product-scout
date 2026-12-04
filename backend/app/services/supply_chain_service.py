"""供应链估价服务 v2

组合 CostEngine + FBA 计算器 + HS 编码 + 关税计算 + 敏感性分析。
"""
from dataclasses import dataclass, field
from typing import List, Optional
from app.utils.hs_code import get_hs_code, get_base_duty
from app.utils.tariff import calculate_tariff
from app.services.cost_engine import CostEngine


@dataclass
class CostBreakdown:
    """成本明细"""
    selling_price: float = 0.0
    purchase_cost: float = 0.0        # 采购成本 (RMB → USD)
    international_shipping: float = 0.0  # 国际运费
    tariff: float = 0.0               # 关税
    fba_fulfillment: float = 0.0      # FBA 配送费
    fba_storage: float = 0.0          # FBA 仓储费 (月)
    referral_fee: float = 0.0          # 亚马逊佣金
    advertising: float = 0.0          # 广告费 (预估)
    net_profit: float = 0.0           # 净利润
    profit_margin: float = 0.0        # 利润率 (ratio, 0.3308 = 33.08%)
    profit_margin_pct: float = 0.0    # v4.9: 利润率百分比 (33.1 = 33.1%)
    size_tier: str = ""
    hs_code: str = ""


@dataclass
class SupplierInfo:
    """供应商信息"""
    name: str
    price_rmb: float
    moq: int
    rating: float = 0.0
    monthly_sales: int = 0
    location: str = ""
    supports_oem: bool = False


# 模拟供应商数据 (Phase 2 接入 1688 API)
_MOCK_SUPPLIERS = {
    "kitchen": [
        SupplierInfo("深圳博创电器", 48, 500, 4.8, 2000, "深圳", True),
        SupplierInfo("义乌优品科技", 42, 1000, 4.5, 800, "义乌", False),
        SupplierInfo("广州恒达制造", 55, 300, 4.6, 1500, "广州", True),
    ],
    "electronics": [
        SupplierInfo("深圳华强电子", 85, 500, 4.7, 3000, "深圳", True),
        SupplierInfo("东莞宇通科技", 72, 1000, 4.4, 1200, "东莞", True),
        SupplierInfo("广州智造", 95, 300, 4.9, 2500, "广州", True),
    ],
    "home": [
        SupplierInfo("中山灯饰城", 35, 500, 4.6, 1800, "中山", True),
        SupplierInfo("佛山家居", 40, 800, 4.3, 900, "佛山", False),
    ],
    "office": [
        SupplierInfo("安吉椅业", 280, 100, 4.8, 1500, "安吉", True),
        SupplierInfo("顺德办公家具", 250, 200, 4.5, 800, "顺德", False),
    ],
    "sports": [
        SupplierInfo("厦门运动器材", 55, 500, 4.7, 2200, "厦门", True),
        SupplierInfo("宁波体育用品", 48, 800, 4.4, 1100, "宁波", True),
    ],
    "toys": [
        SupplierInfo("汕头玩具厂", 25, 1000, 4.6, 3000, "汕头", True),
        SupplierInfo("澄海创意玩具", 22, 2000, 4.3, 1500, "澄海", False),
    ],
    "beauty": [
        SupplierInfo("广州化妆品", 18, 500, 4.5, 2500, "广州", True),
        SupplierInfo("义乌美妆", 15, 1000, 4.2, 1200, "义乌", False),
    ],
    "baby": [
        SupplierInfo("昆山婴童用品", 45, 500, 4.8, 1800, "昆山", True),
        SupplierInfo("台州母婴", 38, 800, 4.5, 1000, "台州", False),
    ],
    "pet_supplies": [
        SupplierInfo("温州宠物用品", 20, 500, 4.4, 1500, "温州", True),
        SupplierInfo("临沂宠物", 16, 1000, 4.1, 800, "临沂", False),
    ],
    "clothing": [
        SupplierInfo("广州服装", 35, 300, 4.5, 2000, "广州", True),
        SupplierInfo("杭州女装", 42, 200, 4.7, 1800, "杭州", True),
    ],
}


class SupplyChainService:
    """供应链估价服务"""

    RMB_TO_USD = 0.14  # 简化汇率
    ADVERTISING_RATE = 0.10  # 预估广告费占售价 10%
    SHIPPING_COST_PER_KG = 5.0  # 国际运费 $5/kg

    def estimate_cost(
        self,
        category: str,
        selling_price: float,
        purchase_price_rmb: float,
        weight_kg: float = 0.5,
        length_inch: float = 8,
        width_inch: float = 4,
        height_inch: float = 2,
    ) -> CostBreakdown:
        """估算成本结构 — 使用 CostEngine 统一计算"""
        purchase_usd = round(purchase_price_rmb * self.RMB_TO_USD, 2)
        shipping = round(weight_kg * self.SHIPPING_COST_PER_KG, 2)
        tariff_info = calculate_tariff(category, purchase_usd)
        tariff = round(tariff_info["total_tariff_amount"], 2)

        # 使用 CostEngine 统一计算 FBA + 佣金 + 利润
        cost_engine = CostEngine()
        breakdown = cost_engine.full_breakdown(
            selling_price=selling_price,
            product_cost=purchase_usd,
            shipping_cost=shipping,
            category=category,
            weight_lb=round(weight_kg * 2.20462, 2),
            # v4.9: 传入精确尺寸，让 FBA 费用反映真实尺寸
            length_inch=length_inch,
            width_inch=width_inch,
            height_inch=height_inch,
        )

        hs_info = get_hs_code(category)

        return CostBreakdown(
            selling_price=round(selling_price, 2),
            purchase_cost=purchase_usd,
            international_shipping=shipping,
            tariff=tariff,
            fba_fulfillment=breakdown.fba_fulfillment,
            fba_storage=breakdown.fba_storage,
            referral_fee=breakdown.referral_fee,
            advertising=breakdown.ad_spend,
            net_profit=round(selling_price - purchase_usd - shipping - tariff - breakdown.fba_fulfillment - breakdown.fba_storage - breakdown.referral_fee - breakdown.ad_spend, 2),
            profit_margin=round((selling_price - purchase_usd - shipping - tariff - breakdown.fba_fulfillment - breakdown.fba_storage - breakdown.referral_fee - breakdown.ad_spend) / selling_price, 4) if selling_price > 0 else 0,
            # v4.9: 百分比字段，统一利润率单位
            profit_margin_pct=round((selling_price - purchase_usd - shipping - tariff - breakdown.fba_fulfillment - breakdown.fba_storage - breakdown.referral_fee - breakdown.ad_spend) / selling_price * 100, 1) if selling_price > 0 else 0,
            # v4.9: 使用 CostEngine 返回的真实 size_tier，不硬编码
            size_tier=breakdown.size_tier or "standard_large",
            hs_code=hs_info["primary"] if hs_info else "",
        )

    def get_suppliers(self, category: str) -> List[SupplierInfo]:
        """获取供应商列表"""
        return _MOCK_SUPPLIERS.get(category.lower(), [])

    def auto_estimate(
        self,
        category: str,
        selling_price: float,
        weight_kg: float = 0.5,
        dims_inch: tuple = (8, 4, 2),
    ) -> dict:
        """自动估价（使用供应商最低价）"""
        suppliers = self.get_suppliers(category)
        best_price = min((s.price_rmb for s in suppliers), default=50)

        breakdown = self.estimate_cost(
            category, selling_price, best_price,
            weight_kg, *dims_inch,
        )

        return {
            "breakdown": breakdown,
            "suppliers": suppliers,
            "best_purchase_price_rmb": best_price,
            "best_purchase_price_usd": round(best_price * self.RMB_TO_USD, 2),
            "recommendation": (
                "利润率良好，建议推进" if breakdown.profit_margin > 0.25
                else "利润率偏低，建议优化采购成本" if breakdown.profit_margin > 0.10
                else "利润空间不足，建议重新评估"
            ),
        }