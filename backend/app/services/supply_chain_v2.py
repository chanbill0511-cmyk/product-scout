"""供应链估价服务 — 接入 1688/阿里供应商数据"""
from typing import List
from app.utils.fba_calculator import FbaCalculator
from app.utils.hs_code import get_hs_code
from app.utils.tariff import calculate_tariff
from app.integrations.supplier_fetcher import SupplierFetcher, AlibabaFetcher
from app.services.supply_chain_service import SupplyChainService as BaseSupplyService, CostBreakdown, SupplierInfo


class SupplyChainServiceV2(BaseSupplyService):
    """增强版供应链服务 — 集成 1688/阿里国际站"""

    def __init__(self):
        super().__init__()
        self.supplier_fetcher = SupplierFetcher()
        self.alibaba_fetcher = AlibabaFetcher()

    def search_1688(self, keyword: str) -> dict:
        """搜索 1688 供应商"""
        result = self.supplier_fetcher.search(keyword)
        return {
            "keyword": result.keyword,
            "platform": "1688",
            "total_results": result.total_results,
            "price_range_rmb": list(result.price_range),
            "avg_price_rmb": round(result.avg_price, 2),
            "avg_moq": result.avg_moq,
            "avg_rating": result.avg_rating,
            "suppliers": [
                {
                    "name": s.name, "price_range_rmb": [s.price_min, s.price_max],
                    "moq": s.moq, "rating": s.rating,
                    "monthly_sales": s.monthly_sales, "location": s.location,
                    "years": s.years_in_business, "supports_oem": s.supports_oem,
                    "supports_sample": s.supports_sample, "description": s.description,
                }
                for s in result.suppliers
            ],
        }

    def search_alibaba(self, keyword: str) -> dict:
        """搜索阿里国际站供应商"""
        result = self.alibaba_fetcher.search(keyword)
        return {
            "keyword": result.keyword,
            "platform": "alibaba",
            "total_results": result.total_results,
            "price_range_usd": [round(p * 0.14, 2) for p in result.price_range],
            "avg_price_usd": round(result.avg_price * 0.14, 2),
            "avg_moq": result.avg_moq,
            "suppliers": [
                {
                    "name": s.name, "price_range_rmb": [s.price_min, s.price_max],
                    "price_range_usd": [round(s.price_min * 0.14, 2), round(s.price_max * 0.14, 2)],
                    "moq": s.moq, "rating": s.rating,
                    "monthly_sales": s.monthly_sales, "location": s.location,
                    "years": s.years_in_business, "supports_oem": s.supports_oem,
                }
                for s in result.suppliers
            ],
        }

    def full_estimate(self, keyword: str, category: str, selling_price: float,
                       weight_kg: float = 0.5, dims: tuple = (8, 4, 2)) -> dict:
        """完整供应链估价：搜索供应商 + 计算成本"""
        supplier_data = self.search_1688(keyword)
        suppliers = supplier_data["suppliers"]

        best_price = min((s["price_range_rmb"][0] for s in suppliers), default=50) if suppliers else 50
        breakdown = self.estimate_cost(category, selling_price, best_price, weight_kg, *dims)

        return {
            "supplier_search": supplier_data,
            "cost_breakdown": {
                "selling_price": breakdown.selling_price,
                "purchase_cost": breakdown.purchase_cost,
                "international_shipping": breakdown.international_shipping,
                "tariff": breakdown.tariff,
                "fba_fulfillment": breakdown.fba_fulfillment,
                "fba_storage": breakdown.fba_storage,
                "referral_fee": breakdown.referral_fee,
                "advertising": breakdown.advertising,
                "net_profit": breakdown.net_profit,
                "profit_margin": breakdown.profit_margin,
                "size_tier": breakdown.size_tier,
                "hs_code": breakdown.hs_code,
            },
            "best_purchase_price_rmb": best_price,
            "best_purchase_price_usd": round(best_price * self.RMB_TO_USD, 2),
            "recommendation": (
                "利润率良好，建议推进" if breakdown.profit_margin > 0.25
                else "利润率偏低，建议优化采购成本" if breakdown.profit_margin > 0.10
                else "利润空间不足，建议重新评估"
            ),
        }