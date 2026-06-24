"""成本计算引擎 — profit_calc 和 supply_chain_service 的共享成本计算

提供统一的：
- FBA 费用计算
- 佣金计算
- 利润计算
- 敏感性分析
- break_even_acos 计算
"""
from dataclasses import dataclass
from typing import Optional


# FBA 费用参考 (2024 US)
FBA_FEES = {
    "standard_small": {"pick_pack": 2.16, "weight_per_lb": 0.15, "storage_per_cuft": 0.87},
    "standard_large": {"pick_pack": 2.88, "weight_per_lb": 0.22, "storage_per_cuft": 0.87},
    "oversize": {"pick_pack": 5.26, "weight_per_lb": 0.38, "storage_per_cuft": 0.56},
}

REFERRAL_RATES = {
    "general": 0.15,
    "electronics": 0.08,
    "beauty": 0.15,
    "clothing": 0.17,
    "home": 0.15,
    "sports": 0.15,
    "baby": 0.15,
    "health": 0.15,
    "kitchen": 0.15,
    "pet": 0.15,
    "office": 0.15,
    "tools": 0.12,
    "jewelry": 0.20,
    "shoes": 0.15,
}


@dataclass
class CostBreakdown:
    """成本明细"""
    selling_price: float = 0.0
    product_cost: float = 0.0        # 采购成本 USD
    referral_fee: float = 0.0        # 亚马逊佣金
    fba_fulfillment: float = 0.0     # FBA 配送费
    fba_storage: float = 0.0         # FBA 仓储费 (月)
    shipping_cost: float = 0.0       # 头程运费
    ad_spend: float = 0.0            # 广告费
    return_loss: float = 0.0         # 退货损失
    tariff: float = 0.0              # 关税
    total_fees: float = 0.0          # 总费用
    net_profit: float = 0.0          # 净利润
    profit_margin: float = 0.0       # 利润率
    break_even_acos: float = 0.0     # 最大可承受 ACOS


@dataclass
class FeeDetail:
    """费用明细"""
    referral_fee: float = 0.0
    fba_fulfillment: float = 0.0
    fba_storage: float = 0.0
    shipping_cost: float = 0.0
    ad_spend: float = 0.0
    return_loss: float = 0.0
    tariff: float = 0.0
    total_fees: float = 0.0


class CostEngine:
    """成本计算引擎"""

    @staticmethod
    def calculate_referral_fee(selling_price: float, category: str = "general") -> float:
        """计算亚马逊佣金"""
        rate = REFERRAL_RATES.get(category, 0.15)
        fee = round(selling_price * rate, 2)
        return min(fee, 300)  # 佣金上限 $300

    @staticmethod
    def calculate_fba_fee(
        weight_lb: float = 1.0,
        size_tier: str = "standard_large",
        assume_cuft: float = 0.5,
    ) -> tuple:
        """计算 FBA 配送费 + 仓储费

        Returns:
            (fba_fulfillment, fba_storage)
        """
        fee_tier = FBA_FEES.get(size_tier, FBA_FEES["standard_large"])

        # 配送费
        dim_weight = weight_lb if size_tier == "standard_small" else max(weight_lb, 1)
        weight_fee = round(dim_weight * fee_tier["weight_per_lb"], 2)
        fba_fulfillment = round(fee_tier["pick_pack"] + weight_fee, 2)

        # 仓储费
        fba_storage = round(fee_tier["storage_per_cuft"] * assume_cuft, 2)

        return fba_fulfillment, fba_storage

    @staticmethod
    def calculate_ad_spend(selling_price: float, ad_ratio: float = 0.10) -> float:
        """计算广告费"""
        return round(selling_price * ad_ratio, 2)

    @staticmethod
    def calculate_return_loss(selling_price: float, return_rate: float = 0.03) -> float:
        """计算退货损失（约售价的 50%）"""
        return round(selling_price * return_rate * 0.5, 2)

    @staticmethod
    def calculate_profit(
        selling_price: float,
        product_cost: float,
        fees: FeeDetail,
    ) -> tuple:
        """计算净利润和利润率

        Returns:
            (net_profit, profit_margin)
        """
        net_profit = round(selling_price - product_cost - fees.total_fees, 2)
        profit_margin = round(net_profit / selling_price * 100, 1) if selling_price > 0 else 0
        return net_profit, profit_margin

    @staticmethod
    def calculate_break_even_acos(
        selling_price: float,
        product_cost: float,
        non_ad_fees: float,
    ) -> float:
        """计算最大可承受 ACOS

        break_even_acos = (selling_price - product_cost - non_ad_fees) / selling_price
        """
        if selling_price <= 0:
            return 0.0
        return round(max(0, (selling_price - product_cost - non_ad_fees) / selling_price * 100), 1)

    @staticmethod
    def calculate_roi(net_profit: float, product_cost: float) -> float:
        """计算 ROI"""
        return round(net_profit / product_cost * 100, 1) if product_cost > 0 else 0

    # ==========================================================================
    # 一站式计算
    # ==========================================================================

    @classmethod
    def full_breakdown(
        cls,
        selling_price: float,
        product_cost: float,
        shipping_cost: float = 3.0,
        category: str = "general",
        weight_lb: float = 1.0,
        size_tier: str = "standard_large",
        assume_cuft: float = 0.5,
        ad_ratio: float = 0.10,
        return_rate: float = 0.03,
        tariff: float = 0.0,
    ) -> CostBreakdown:
        """一站式成本分解"""
        referral_fee = cls.calculate_referral_fee(selling_price, category)
        fba_fulfillment, fba_storage = cls.calculate_fba_fee(weight_lb, size_tier, assume_cuft)
        ad_spend = cls.calculate_ad_spend(selling_price, ad_ratio)
        return_loss = cls.calculate_return_loss(selling_price, return_rate)

        total_fees = round(
            referral_fee + fba_fulfillment + fba_storage +
            shipping_cost + ad_spend + return_loss + tariff, 2
        )

        net_profit, profit_margin = cls.calculate_profit(
            selling_price, product_cost,
            FeeDetail(
                referral_fee=referral_fee,
                fba_fulfillment=fba_fulfillment,
                fba_storage=fba_storage,
                shipping_cost=shipping_cost,
                ad_spend=ad_spend,
                return_loss=return_loss,
                tariff=tariff,
                total_fees=total_fees,
            ),
        )

        non_ad_fees = round(
            referral_fee + fba_fulfillment + fba_storage +
            shipping_cost + return_loss + tariff, 2
        )
        break_even_acos = cls.calculate_break_even_acos(selling_price, product_cost, non_ad_fees)

        return CostBreakdown(
            selling_price=round(selling_price, 2),
            product_cost=round(product_cost, 2),
            referral_fee=referral_fee,
            fba_fulfillment=fba_fulfillment,
            fba_storage=fba_storage,
            shipping_cost=shipping_cost,
            ad_spend=ad_spend,
            return_loss=return_loss,
            tariff=tariff,
            total_fees=total_fees,
            net_profit=net_profit,
            profit_margin=profit_margin,
            break_even_acos=break_even_acos,
        )