"""FBA 费用计算器

纯计算模块，无外部依赖。
参考 Amazon FBA 费率卡 (2024 US)。
"""
from dataclasses import dataclass
from enum import Enum


class SizeTier(str, Enum):
    SMALL_STANDARD = "small_standard"
    LARGE_STANDARD = "large_standard"
    SMALL_OVERSIZE = "small_oversize"
    MEDIUM_OVERSIZE = "medium_oversize"
    LARGE_OVERSIZE = "large_oversize"
    SPECIAL_OVERSIZE = "special_oversize"


@dataclass
class FbaEstimate:
    fulfillment_fee: float
    monthly_storage_fee: float  # per unit per month
    size_tier: SizeTier
    dimensional_weight_lb: float
    billable_weight_lb: float


# FBA 配送费 (2024 US, 非服装类)
FBA_RATES = {
    SizeTier.SMALL_STANDARD: {
        (0, 0.25): 3.22, (0.25, 0.5): 3.40, (0.5, 0.75): 3.58,
        (0.75, 1.0): 3.77, (1.0, float("inf")): 4.08,
    },
    SizeTier.LARGE_STANDARD: {
        (0, 0.25): 3.86, (0.25, 0.5): 4.08, (0.5, 0.75): 4.24,
        (0.75, 1.0): 4.75, (1.0, 2.0): 5.40, (2.0, 3.0): 5.69,
        (3.0, float("inf")): 6.08,
    },
    SizeTier.SMALL_OVERSIZE: {(0, float("inf")): 8.66},
    SizeTier.MEDIUM_OVERSIZE: {(0, float("inf")): 11.30},
    SizeTier.LARGE_OVERSIZE: {(0, float("inf")): 75.78},
    SizeTier.SPECIAL_OVERSIZE: {(0, float("inf")): 137.32},
}

# 月度仓储费 ($/立方英尺)
STORAGE_RATES = {
    SizeTier.SMALL_STANDARD: 0.83,
    SizeTier.LARGE_STANDARD: 0.83,
    SizeTier.SMALL_OVERSIZE: 0.53,
    SizeTier.MEDIUM_OVERSIZE: 0.53,
    SizeTier.LARGE_OVERSIZE: 0.43,
    SizeTier.SPECIAL_OVERSIZE: 0.43,
}


class FbaCalculator:
    """FBA 费用计算器"""

    AMAZON_REFERRAL_RATE = 0.15  # 大部分品类 15%
    DIMENSIONAL_WEIGHT_DIVISOR = 139  # 体积重除数

    @classmethod
    def estimate(
        cls,
        length_inch: float,
        width_inch: float,
        height_inch: float,
        weight_lb: float,
        selling_price: float,
    ) -> dict:
        """
        计算 FBA 费用

        Args:
            length_inch: 长度 (英寸)
            width_inch: 宽度 (英寸)
            height_inch: 高度 (英寸)
            weight_lb: 实际重量 (磅)
            selling_price: 售价 (USD)

        Returns:
            费用明细
        """
        fba = cls._calc_fba_fee(length_inch, width_inch, height_inch, weight_lb)
        referral = selling_price * cls.AMAZON_REFERRAL_RATE

        return {
            "fba_fulfillment": round(fba.fulfillment_fee, 2),
            "fba_storage_monthly": round(fba.monthly_storage_fee, 2),
            "referral_fee": round(referral, 2),
            "size_tier": fba.size_tier.value,
            "billable_weight_lb": fba.billable_weight_lb,
            "dimensional_weight_lb": fba.dimensional_weight_lb,
            "total_amazon_fee": round(fba.fulfillment_fee + referral, 2),
        }

    @classmethod
    def _calc_fba_fee(
        cls, length: float, width: float, height: float, weight: float
    ) -> FbaEstimate:
        """计算 FBA 配送费"""
        dims = sorted([length, width, height], reverse=True)
        longest = dims[0]
        median = dims[1]
        shortest = dims[2]
        girth = longest + 2 * (median + shortest)

        dim_weight = (length * width * height) / cls.DIMENSIONAL_WEIGHT_DIVISOR
        billable_weight = max(weight, dim_weight)

        # 判断尺寸等级
        if longest <= 15 and median <= 12 and shortest <= 0.75 and weight <= 0.75:
            tier = SizeTier.SMALL_STANDARD
        elif longest <= 18 and median <= 14 and shortest <= 8 and weight <= 20:
            tier = SizeTier.LARGE_STANDARD
        elif longest <= 60 and median <= 30 and girth <= 130 and weight <= 70:
            tier = SizeTier.SMALL_OVERSIZE
        elif longest <= 108 and girth <= 130 and weight <= 150:
            tier = SizeTier.MEDIUM_OVERSIZE
        elif longest <= 108 and girth <= 165 and weight <= 150:
            tier = SizeTier.LARGE_OVERSIZE
        else:
            tier = SizeTier.SPECIAL_OVERSIZE

        # 查找对应费率
        rates = FBA_RATES[tier]
        fee = 0
        for (lo, hi), rate in rates.items():
            if lo < billable_weight <= hi:
                fee = rate
                break

        # 月度仓储费
        volume_cuft = (length * width * height) / 1728
        storage_rate = STORAGE_RATES[tier]
        monthly_storage = volume_cuft * storage_rate

        return FbaEstimate(
            fulfillment_fee=fee,
            monthly_storage_fee=round(monthly_storage, 4),
            size_tier=tier,
            dimensional_weight_lb=round(dim_weight, 2),
            billable_weight_lb=round(billable_weight, 2),
        )


# 测试
if __name__ == "__main__":
    calc = FbaCalculator()
    # 标准蓝牙耳机
    result = calc.estimate(6, 4, 2, 0.5, 29.99)
    print(f"蓝牙耳机: FBA配送=${result['fba_fulfillment']}, 佣金=${result['referral_fee']}, "
          f"Amazon总费=${result['total_amazon_fee']}, 尺寸={result['size_tier']}")

    # 大件办公椅
    result2 = calc.estimate(30, 24, 8, 25, 199.99)
    print(f"办公椅: FBA配送=${result2['fba_fulfillment']}, 佣金=${result2['referral_fee']}, "
          f"Amazon总费=${result2['total_amazon_fee']}, 尺寸={result2['size_tier']}")