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

from app.services.amazon_category_taxonomy import normalize_cost_category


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
    "food": 0.15,
    "office": 0.15,
    "tools": 0.12,
    "automotive": 0.12,
    "toys": 0.15,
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
    # v4.8: FBA 尺寸信息
    size_tier: Optional[str] = None          # 尺寸等级 (small_standard / large_standard / ...)
    billable_weight_lb: Optional[float] = None       # 计费重量 (lb)
    dimensional_weight_lb: Optional[float] = None    # 体积重 (lb)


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
        rate = REFERRAL_RATES.get(normalize_cost_category(category), 0.15)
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
        # v4.8: 精确尺寸（传入时使用 FbaCalculator 替代粗略 FBA 估算）
        length_inch: Optional[float] = None,
        width_inch: Optional[float] = None,
        height_inch: Optional[float] = None,
    ) -> CostBreakdown:
        """一站式成本分解"""
        referral_fee = cls.calculate_referral_fee(selling_price, category)

        # v4.8: 有精确尺寸时使用 FbaCalculator
        resolved_size_tier = size_tier
        billable_weight_lb = None
        dimensional_weight_lb = None

        if length_inch is not None and width_inch is not None and height_inch is not None:
            from app.utils.fba_calculator import FbaCalculator
            fba_result = FbaCalculator.estimate(
                length_inch, width_inch, height_inch, weight_lb, selling_price,
            )
            fba_fulfillment = fba_result["fba_fulfillment"]
            fba_storage = fba_result["fba_storage_monthly"]
            resolved_size_tier = fba_result["size_tier"]
            billable_weight_lb = fba_result["billable_weight_lb"]
            dimensional_weight_lb = fba_result["dimensional_weight_lb"]
        else:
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
            # v4.8: FBA 尺寸信息
            size_tier=resolved_size_tier,
            billable_weight_lb=billable_weight_lb,
            dimensional_weight_lb=dimensional_weight_lb,
        )

    # ==========================================================================
    # 敏感性分析
    # ==========================================================================

    @staticmethod
    def sensitivity_analysis(
        product_cost: float,
        selling_price: float,
        base_fees: float,
        ad_spend: float,
        shipping_cost: float,
        return_loss: float,
        return_rate: float,
        net_profit: float,
        profit_margin: float,
    ) -> dict:
        """敏感性分析：关键变量波动对利润的影响"""
        if selling_price <= 0:
            return {"scenarios": [], "risk_level": "unknown", "summary": "售价为零，无法分析"}

        scenarios = [
            {"name": "采购成本 +10%", "cost_change": 0.10, "operation": "product_cost", "new_profit": None},
            {"name": "采购成本 +20%", "cost_change": 0.20, "operation": "product_cost", "new_profit": None},
            {"name": "售价下降 10%", "cost_change": -0.10, "operation": "price", "new_profit": None},
            {"name": "广告费翻倍", "cost_change": 1.0, "operation": "advertising", "new_profit": None},
            {"name": "退货率翻倍", "cost_change": 1.0, "operation": "returns", "new_profit": None},
            {"name": "头程运费 +20%", "cost_change": 0.20, "operation": "shipping", "new_profit": None},
        ]

        for s in scenarios:
            if s["operation"] == "product_cost":
                new_cost = product_cost * (1 + s["cost_change"])
                s["new_profit"] = round(selling_price - new_cost - base_fees, 2)
            elif s["operation"] == "price":
                new_price = selling_price * (1 + s["cost_change"])
                s["new_profit"] = round(new_price - product_cost - base_fees, 2)
            elif s["operation"] == "advertising":
                extra_ad = ad_spend * s["cost_change"]
                s["new_profit"] = round(net_profit - extra_ad, 2)
            elif s["operation"] == "returns":
                extra_return = return_loss * s["cost_change"]
                s["new_profit"] = round(net_profit - extra_return, 2)
            elif s["operation"] == "shipping":
                extra_shipping = shipping_cost * s["cost_change"]
                s["new_profit"] = round(net_profit - extra_shipping, 2)

            s["new_margin"] = round(s["new_profit"] / selling_price * 100, 1) if selling_price > 0 else 0
            s["profit_change"] = round(s["new_profit"] - net_profit, 2)

        worst_case = min(s["new_profit"] for s in scenarios)
        if worst_case < 0:
            risk_level = "HIGH"
            summary = "部分场景下利润为负，产品利润安全垫不足，建议优化成本结构或提高售价。"
        elif worst_case < net_profit * 0.3:
            risk_level = "MEDIUM"
            summary = "利润对成本波动敏感，建议建立库存缓冲和供应商谈判。"
        else:
            risk_level = "LOW"
            summary = "利润安全垫充足，抗风险能力较强。"

        return {
            "scenarios": scenarios,
            "risk_level": risk_level,
            "summary": summary,
            "safe_margin": f"当前利润安全垫: {profit_margin}%",
        }

    # ==========================================================================
    # v5.6: WTP 反向定价 (Selikoff 利润优先)
    # ==========================================================================

    @staticmethod
    def wtp_based_cost_check(
        wtp_ceiling: float,
        selling_price: float,
        product_cost: float,
        category: str = "general",
        fba_fee: float = 3.0,
        fba_storage: float = 0.5,
        shipping_cost: float = 1.0,
        ad_rate: float = 0.10,
        return_rate: float = 0.03,
        tariff_rate: float = 0.0,
        target_margin: float = 0.15,
    ) -> dict:
        """WTP 反向定价检查

        Selikoff 核心原则：从 WTP 天花板反推，而非从成本加成。

        Returns:
            {
                "wtp_ceiling": float,
                "selling_price": float,
                "max_allowed_cost": float,      # WTP 反推的最大采购成本
                "actual_cost": float,            # 实际采购成本
                "cost_feasible": bool,           # 实际成本是否可行
                "cost_gap": float,               # 成本差距 (actual - max_allowed)
                "recommended_actions": list,     # 建议动作
            }
        """
        referral_rate = REFERRAL_RATES.get(normalize_cost_category(category), 0.15)
        total_fee_rate = referral_rate + ad_rate + return_rate + tariff_rate

        # WTP 天花板反推最大采购成本
        max_allowed_cost = wtp_ceiling * (1 - total_fee_rate - target_margin) - fba_fee - fba_storage - shipping_cost
        max_allowed_cost = round(max(max_allowed_cost, 0), 2)

        cost_feasible = product_cost <= max_allowed_cost
        cost_gap = round(product_cost - max_allowed_cost, 2)

        recommended_actions = []
        if not cost_feasible:
            if cost_gap > 0:
                recommended_actions.append({
                    "action": "降低采购成本",
                    "detail": f"当前采购成本 ${product_cost:.2f} 超出 WTP 天花板允许的 ${max_allowed_cost:.2f}，需降低 ${cost_gap:.2f}",
                    "target": max_allowed_cost,
                })
            recommended_actions.append({
                "action": "提升产品差异化",
                "detail": "增加产品功能或设计差异，提升消费者支付意愿，从而提高 WTP 天花板",
            })
            recommended_actions.append({
                "action": "优化费用结构",
                "detail": "降低 FBA 尺寸等级、优化包装减少仓储费、谈判头程运费",
            })

        return {
            "wtp_ceiling": round(wtp_ceiling, 2),
            "selling_price": round(selling_price, 2),
            "max_allowed_cost": max_allowed_cost,
            "actual_cost": round(product_cost, 2),
            "cost_feasible": cost_feasible,
            "cost_gap": cost_gap,
            "recommended_actions": recommended_actions,
        }
