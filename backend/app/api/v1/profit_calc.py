"""利润计算器 API"""
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.schemas.common import APIResponse

router = APIRouter()


class ProfitCalcRequest(BaseModel):
    product_cost: float = Field(..., ge=0, description="产品成本(USD)")
    selling_price: float = Field(..., ge=0, description="售价(USD)")
    weight_lb: float = Field(default=1.0, ge=0, description="重量(磅)")
    size_tier: str = Field(default="standard", description="尺寸等级: standard_small/standard_large/oversize")
    category: str = Field(default="general", description="品类")
    monthly_units: int = Field(default=100, ge=1, description="月销量")
    shipping_cost: float = Field(default=3.0, ge=0, description="头程运费/件")
    ad_spend_ratio: float = Field(default=0.10, ge=0, le=0.5, description="广告费占比")
    return_rate: float = Field(default=0.03, ge=0, le=0.3, description="退货率")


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


@router.post("/calculate")
async def calculate_profit(req: ProfitCalcRequest):
    """FBA 利润计算"""
    fee_tier = FBA_FEES.get(req.size_tier, FBA_FEES["standard_large"])
    referral_rate = REFERRAL_RATES.get(req.category, 0.15)

    # 1. 佣金
    referral_fee = round(req.selling_price * referral_rate, 2)
    referral_fee = min(referral_fee, 300)  # 佣金上限

    # 2. FBA 配送费
    dim_weight = req.weight_lb if req.size_tier == "standard_small" else max(req.weight_lb, 1)
    weight_fee = round(dim_weight * fee_tier["weight_per_lb"], 2)
    fba_fee = round(fee_tier["pick_pack"] + weight_fee, 2)

    # 3. FBA 仓储费
    storage_fee = round(fee_tier["storage_per_cuft"] * 0.5, 2)  # 假设 0.5 cuft

    # 4. 广告费
    ad_spend = round(req.selling_price * req.ad_spend_ratio, 2)

    # 5. 退货损失
    return_loss = round(req.selling_price * req.return_rate * 0.5, 2)  # 退货损失约售价的50%

    # 总费用
    total_fees = round(referral_fee + fba_fee + storage_fee + req.shipping_cost + ad_spend + return_loss, 2)
    net_profit = round(req.selling_price - req.product_cost - total_fees, 2)
    profit_margin = round(net_profit / req.selling_price * 100, 1) if req.selling_price > 0 else 0
    roi = round(net_profit / req.product_cost * 100, 1) if req.product_cost > 0 else 0

    # 月度/年度
    monthly_profit = round(net_profit * req.monthly_units, 2)
    yearly_profit = round(monthly_profit * 12, 2)

    # 非广告费用（用于 break_even_acos 计算）
    non_ad_fees = round(referral_fee + fba_fee + storage_fee + req.shipping_cost + return_loss, 2)
    # break_even_acos: 最大可承受 ACOS（超过此值则亏损）
    break_even_acos = round(max(0, (req.selling_price - req.product_cost - non_ad_fees) / req.selling_price * 100), 1) if req.selling_price > 0 else 0

    return APIResponse(data={
        "revenue": {
            "selling_price": req.selling_price,
            "monthly_units": req.monthly_units,
            "monthly_revenue": round(req.selling_price * req.monthly_units, 2),
        },
        "fees": {
            "referral_fee": referral_fee,
            "fba_fee": fba_fee,
            "storage_fee": storage_fee,
            "shipping_cost": req.shipping_cost,
            "ad_spend": ad_spend,
            "return_loss": return_loss,
            "total_fees": total_fees,
        },
        "profit": {
            "product_cost": req.product_cost,
            "net_profit_per_unit": net_profit,
            "profit_margin": profit_margin,
            "roi": roi,
            "monthly_profit": monthly_profit,
            "yearly_profit": yearly_profit,
        },
        "breakdown": [
            {"name": "产品成本", "value": round(req.product_cost, 2), "percentage": round(req.product_cost / req.selling_price * 100, 1)},
            {"name": "平台佣金", "value": referral_fee, "percentage": round(referral_fee / req.selling_price * 100, 1)},
            {"name": "FBA费用", "value": round(fba_fee + storage_fee, 2), "percentage": round((fba_fee + storage_fee) / req.selling_price * 100, 1)},
            {"name": "头程运费", "value": req.shipping_cost, "percentage": round(req.shipping_cost / req.selling_price * 100, 1)},
            {"name": "广告费", "value": ad_spend, "percentage": round(ad_spend / req.selling_price * 100, 1)},
            {"name": "退货损失", "value": return_loss, "percentage": round(return_loss / req.selling_price * 100, 1)},
            {"name": "净利润", "value": net_profit, "percentage": round(net_profit / req.selling_price * 100, 1)},
        ],
        "benchmark": {
            "avg_margin": 22.5,
            "good_margin": 30,
            "break_even_price": round(req.product_cost + total_fees, 2),
            "break_even_acos": break_even_acos,
            "recommended_price": round((req.product_cost + total_fees) / 0.7, 2),
        },
        "sensitivity": _sensitivity_analysis(
            product_cost=req.product_cost,
            selling_price=req.selling_price,
            base_fees=total_fees,
            ad_spend=ad_spend,
            shipping_cost=req.shipping_cost,
            return_loss=return_loss,
            return_rate=req.return_rate,
            net_profit=net_profit,
            profit_margin=profit_margin,
        ),
    })


def _sensitivity_analysis(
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
        {
            "name": "采购成本 +10%",
            "cost_change": 0.10,
            "operation": "product_cost",
            "new_profit": None,
        },
        {
            "name": "采购成本 +20%",
            "cost_change": 0.20,
            "operation": "product_cost",
            "new_profit": None,
        },
        {
            "name": "售价下降 10%",
            "cost_change": -0.10,
            "operation": "price",
            "new_profit": None,
        },
        {
            "name": "广告费翻倍",
            "cost_change": 1.0,
            "operation": "advertising",
            "new_profit": None,
        },
        {
            "name": "退货率翻倍",
            "cost_change": 1.0,
            "operation": "returns",
            "new_profit": None,
        },
        {
            "name": "头程运费 +20%",
            "cost_change": 0.20,
            "operation": "shipping",
            "new_profit": None,
        },
    ]

    for s in scenarios:
        if s["operation"] == "product_cost":
            new_cost = product_cost * (1 + s["cost_change"])
            # new_profit = selling_price - new_product_cost - all_fees
            s["new_profit"] = round(selling_price - new_cost - base_fees, 2)
        elif s["operation"] == "price":
            new_price = selling_price * (1 + s["cost_change"])
            s["new_profit"] = round(new_price - product_cost - base_fees, 2)
        elif s["operation"] == "advertising":
            # 广告费翻倍：额外广告费 = 当前广告费 × cost_change
            extra_ad = ad_spend * s["cost_change"]
            s["new_profit"] = round(net_profit - extra_ad, 2)
        elif s["operation"] == "returns":
            # 退货率翻倍：额外退货损失 = 当前退货损失 × cost_change
            extra_return = return_loss * s["cost_change"]
            s["new_profit"] = round(net_profit - extra_return, 2)
        elif s["operation"] == "shipping":
            # 头程运费 +20%：额外运费 = 当前头程 × cost_change
            extra_shipping = shipping_cost * s["cost_change"]
            s["new_profit"] = round(net_profit - extra_shipping, 2)

        s["new_margin"] = round(s["new_profit"] / selling_price * 100, 1) if selling_price > 0 else 0
        s["profit_change"] = round(s["new_profit"] - net_profit, 2)

    # 风险判断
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