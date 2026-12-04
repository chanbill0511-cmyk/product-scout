"""WTP (Willingness-To-Pay) 分析器 — v5.6

Selikoff 利润优先原则：先确定消费者愿意付多少钱，再反推成本是否可行。

核心流程：
  WTP_ceiling → max_allowed_cost → margin_check
  (而非传统的: cost → target_margin → selling_price)

WTP 天花板计算：
  - 基于竞品价格分布（中位数/75分位/最高价）
  - 结合品类特征（标准化程度、品牌溢价空间）
  - 差异化溢价估算
"""
import math
from dataclasses import dataclass, field
from typing import Optional, List


@dataclass
class WTPAnalysis:
    """WTP 分析结果"""
    wtp_ceiling: float = 0.0          # WTP 天花板价格
    wtp_floor: float = 0.0            # 市场价格下限
    wtp_median: float = 0.0           # 市场中位数价格
    competitor_prices: List[float] = field(default_factory=list)
    price_headroom: float = 0.0       # 价格空间 (wtp_ceiling - target_price)
    price_headroom_pct: float = 0.0   # 价格空间百分比
    max_allowed_cost: Optional[float] = None  # 最大可接受采购成本
    differentiation_premium: float = 0.0  # 差异化溢价
    source: str = "unknown"           # competitor / survey / ai / derived
    confidence: float = 0.0           # 0-1
    recommendation: str = ""          # 定价建议
    warnings: List[str] = field(default_factory=list)


class WTPAnalyzer:
    """WTP 分析引擎

    从竞品价格数据中推导消费者的支付意愿天花板。
    """

    # 品类标准化程度 → WTP 天花板分位数选择
    # 标准化程度越高，消费者越倾向于选择低价，WTP 天花板越接近中位数
    # 差异化空间越大，WTP 天花板越高（取更高分位）
    CATEGORY_STANDARDIZATION = {
        "electronics": 0.4,   # 中标准化 → 75分位
        "baby": 0.5,          # 中标准化
        "toys": 0.5,
        "beauty": 0.7,        # 高差异化 → 90分位
        "health": 0.6,
        "clothing": 0.7,      # 高差异化
        "kitchen": 0.4,
        "sports": 0.5,
        "pet": 0.5,
        "home": 0.5,
        "jewelry": 0.8,       # 极高差异化 → 95分位
        "shoes": 0.6,
        "office": 0.3,        # 低差异化 → 中位数
        "tools": 0.4,
        "general": 0.5,
    }

    def __init__(self):
        pass

    def analyze(
        self,
        competitor_prices: List[float],
        category: str = "general",
        target_price: Optional[float] = None,
        features: Optional[List[str]] = None,
        brand_tier: str = "generic",  # generic / mid / premium
    ) -> WTPAnalysis:
        """分析 WTP 天花板

        Args:
            competitor_prices: 竞品价格列表
            category: 产品品类
            target_price: 目标售价（可选，用于计算价格空间）
            features: 产品差异化特征列表
            brand_tier: 品牌定位 (generic/mid/premium)

        Returns:
            WTPAnalysis with wtp_ceiling and pricing recommendations
        """
        if not competitor_prices or len(competitor_prices) < 3:
            return WTPAnalysis(
                source="unknown",
                confidence=0.0,
                recommendation="竞品价格数据不足，无法计算 WTP",
                warnings=["竞品价格样本不足 (需 ≥ 3)"],
            )

        sorted_prices = sorted(competitor_prices)
        n = len(sorted_prices)

        # 基础统计
        price_min = sorted_prices[0]
        price_max = sorted_prices[-1]
        price_median = sorted_prices[n // 2]

        # 过滤异常值：移除中位数 3 倍以上和 1/3 以下的极端值
        filtered = [p for p in sorted_prices if price_median / 3 < p < price_median * 3]
        if len(filtered) >= 3:
            sorted_prices = sorted(filtered)
            n = len(sorted_prices)

        # 品类标准化程度 → 分位选择
        standardization = self.CATEGORY_STANDARDIZATION.get(category.lower(), 0.5)
        percentile = 0.5 + standardization * 0.45  # 50分位 ~ 95分位
        idx = min(int(n * percentile), n - 1)
        base_wtp = sorted_prices[idx]

        # 品牌溢价
        brand_multiplier = {"generic": 1.0, "mid": 1.15, "premium": 1.35}
        brand_premium = brand_multiplier.get(brand_tier, 1.0)

        # 差异化溢价：有独特功能/设计 +5%~15%
        diff_premium = 1.0
        if features:
            diff_premium = 1.05 + min(len(features) * 0.02, 0.10)  # 最多 +10%

        wtp_ceiling = base_wtp * brand_premium * diff_premium

        # 价格空间
        wtp_floor = sorted_prices[max(0, int(n * 0.15))]  # 15分位作为下限
        price_headroom = 0.0
        price_headroom_pct = 0.0
        if target_price and target_price > 0:
            price_headroom = wtp_ceiling - target_price
            price_headroom_pct = round(price_headroom / wtp_ceiling * 100, 1)

        # 最大可接受采购成本
        # 基于 WTP 天花板反推，保留 30% 费用 + 15% 净利润
        max_allowed_cost = round(wtp_ceiling * 0.55, 2)  # 55% = 100% - 30%费用 - 15%利润

        # 置信度
        confidence = min(0.9, 0.5 + len(competitor_prices) / 20)  # 20个样本 → 0.9

        # 建议
        warnings = []
        recommendation = ""
        if target_price and target_price > wtp_ceiling:
            recommendation = "目标售价超出 WTP 天花板，建议降低售价或增强产品差异化"
            warnings.append(f"目标售价 ${target_price:.2f} > WTP 天花板 ${wtp_ceiling:.2f}")
        elif target_price and price_headroom_pct < 10:
            recommendation = "价格空间有限，利润空间紧张，建议控制采购成本"
            warnings.append(f"价格空间仅 {price_headroom_pct}%")
        elif target_price:
            recommendation = f"定价合理，有 {price_headroom_pct}% 价格空间"
        else:
            recommendation = "WTP 天花板已计算，请设定目标售价以评估定价可行性"

        return WTPAnalysis(
            wtp_ceiling=round(wtp_ceiling, 2),
            wtp_floor=round(wtp_floor, 2),
            wtp_median=round(price_median, 2),
            competitor_prices=sorted_prices,
            price_headroom=round(price_headroom, 2),
            price_headroom_pct=price_headroom_pct,
            max_allowed_cost=max_allowed_cost,
            differentiation_premium=round(diff_premium - 1.0, 2),
            source="competitor",
            confidence=round(confidence, 2),
            recommendation=recommendation,
            warnings=warnings,
        )

    def calculate_max_cost(
        self,
        wtp_ceiling: float,
        referral_rate: float = 0.15,
        fba_fee: float = 3.0,
        ad_rate: float = 0.10,
        return_rate: float = 0.03,
        shipping_per_unit: float = 1.0,
        tariff_rate: float = 0.0,
        target_margin: float = 0.15,
    ) -> float:
        """从 WTP 天花板反推最大可接受采购成本

        Selikoff 利润优先：先确定 WTP，再反推各个环节。

        max_cost = WTP * (1 - referral - ad - return - tariff) - fba - shipping - profit

        Args:
            wtp_ceiling: WTP 天花板
            referral_rate: 佣金率
            fba_fee: FBA 配送费
            ad_rate: 广告费率
            return_rate: 退货率
            shipping_per_unit: 头程运费（每件）
            tariff_rate: 关税税率
            target_margin: 目标净利润率

        Returns:
            最大可接受采购成本
        """
        total_fee_rate = referral_rate + ad_rate + return_rate + tariff_rate
        # WTP × (1 - 费用率) - FBA - 头程 - 利润
        max_cost = wtp_ceiling * (1 - total_fee_rate - target_margin) - fba_fee - shipping_per_unit
        return round(max(max_cost, 0), 2)

    def to_score_input(self, analysis: WTPAnalysis) -> dict:
        """将 WTP 分析结果转为评分引擎输入字段"""
        return {
            "wtp_ceiling": analysis.wtp_ceiling,
            "wtp_ceiling_source": analysis.source,
        }


# 全局单例
wtp_analyzer = WTPAnalyzer()