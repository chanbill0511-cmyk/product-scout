"""统一评估入口 v4.8 — 成本利润唯一真相源 + 品类/尺寸/重量真实成本模型

流程: product_info → normalize_category → resolve cost → CostEngine(weight/dim) → context → ScoringEngine

核心原则:
1. 所有评分、展示、对比、导出都使用同一个成本利润结果对象
2. 不允许展示一套利润、评分一套利润
3. SupplyChain 估算利润必须标注 cost_source="estimated" 且降低置信度
4. 缺 break_even_acos/total_fees 时，利润评分必须降级
5. 品类从商品数据进入 CostEngine，不默认 general
6. 重量和尺寸必须反映到 FBA 费用和利润中

利润单位约定:
- CostEngine.full_breakdown 返回百分比 (25.0 = 25%) → 直接使用
- SupplyChain.auto_estimate 返回小数 (0.25 = 25%) → 乘 100
- 所有进入 ScoringEngine 的 profit_margin 必须是百分比数值
"""
import logging
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from app.services.cost_engine import CostEngine, CostBreakdown as CEBreakdown
from app.services.score_input_builder import build_score_input

logger = logging.getLogger("productscout.builder")

# 全局单例
_cost_engine = CostEngine()


# ============================================================================
# 品类归一化
# ============================================================================

# 亚马逊品类 → 内部成本分类映射
CATEGORY_MAP = {
    "electronics": "electronics",
    "electronics & accessories": "electronics",
    "electronic": "electronics",
    "beauty": "beauty",
    "beauty & personal care": "beauty",
    "clothing": "clothing",
    "clothing shoes & jewelry": "clothing",
    "clothing, shoes & jewelry": "clothing",
    "home": "home",
    "home & kitchen": "home",
    "kitchen": "kitchen",
    "kitchen & dining": "kitchen",
    "sports": "sports",
    "sports & outdoors": "sports",
    "baby": "baby",
    "baby products": "baby",
    "health": "health",
    "health & household": "health",
    "health, household & baby care": "health",
    "pet": "pet",
    "pet supplies": "pet",
    "office": "office",
    "office products": "office",
    "tools": "tools",
    "tools & home improvement": "tools",
    "jewelry": "jewelry",
    "shoes": "shoes",
    "shoes & handbags": "shoes",
}


def normalize_category(value: str) -> str:
    """统一品类归一化：Amazon 品类字符串 → 内部成本分类 key

    >>> normalize_category("Electronics")
    'electronics'
    >>> normalize_category("Electronics & Accessories")
    'electronics'
    >>> normalize_category("Home & Kitchen")
    'home'
    >>> normalize_category("Unknown Category")
    'general'
    """
    if not value:
        return "general"
    key = value.strip().lower()
    return CATEGORY_MAP.get(key, "general")


# ============================================================================
# 输入清洗
# ============================================================================

def _resolve_product_cost(
    product_cost: Optional[float],
    enriched: dict,
) -> Optional[float]:
    """v4.8: 显式成本输入清洗，不靠 Python truthy/falsy

    优先级:
    1. product_cost 参数（显式传入，需验证有效）
    2. enriched["product_cost"]（商品自带，需验证有效）
    3. enriched["cost_per_unit"]（商品自带，需验证有效）

    Args:
        product_cost: 调用方显式传入的采购成本
        enriched: 商品数据 dict

    Returns:
        有效的采购成本 (float)，或 None
    """
    # 检查 product_cost 参数
    if product_cost is not None:
        if isinstance(product_cost, (int, float)) and not isinstance(product_cost, bool):
            if product_cost > 0:
                return float(product_cost)
            logger.debug(f"忽略无效 product_cost 参数: {product_cost}")

    # 检查商品自带字段
    for field in ("product_cost", "cost_per_unit"):
        val = enriched.get(field)
        if val is not None and isinstance(val, (int, float)) and not isinstance(val, bool):
            if val > 0:
                return float(val)

    return None


# ============================================================================
# 统一评估上下文
# ============================================================================

@dataclass
class ProductEvaluationContext:
    """v4.8 统一评估上下文 — 成本利润唯一真相源

    所有评分、展示、导出、对比、详情都必须使用此对象中的 profit 字段。
    不允许在 API 层单独调用 SupplyChainService 算第二套利润。
    """
    # 评分输入（可直接传给 ScoringEngine.calculate）
    score_input: Any = None  # ProductInput

    # 利润详情（统一口径，展示和评分共用）
    profit: dict = field(default_factory=lambda: {
        "net_profit": None,
        "profit_margin": None,
        "break_even_acos": None,
        "total_fees": None,
        "referral_fee": None,
        "fba_fee": None,
        "ad_spend": None,
        "shipping_cost": None,
        "return_loss": None,
        # v4.8: FBA 尺寸信息
        "size_tier": None,
        "billable_weight_lb": None,
        "dimensional_weight_lb": None,
    })

    # 成本来源
    cost_source: str = "none"  # "cost_engine" / "supply_chain" / "none"
    cost_confidence: float = 0.0  # 0-1

    # 警告信息
    warnings: List[str] = field(default_factory=list)

    # 原始 breakdown（供展示用，SupplyChain 路径才有）
    raw_breakdown: Any = None  # CostBreakdown (supply_chain_service) or None

    # 供应链元数据（供展示用）
    supply_meta: dict = field(default_factory=lambda: {
        "best_purchase_price_rmb": 0,
        "supply_recommendation": "",
    })

    def has_complete_cost(self) -> bool:
        """是否有完整四字段成本数据"""
        return (
            self.profit["net_profit"] is not None
            and self.profit["profit_margin"] is not None
            and self.profit["break_even_acos"] is not None
            and self.profit["total_fees"] is not None
        )

    def has_estimated_profit(self) -> bool:
        """是否仅有估算利润（缺少 break_even_acos 或 total_fees）"""
        return (
            self.profit["net_profit"] is not None
            and self.profit["profit_margin"] is not None
            and not self.has_complete_cost()
        )


def normalize_profit_margin(value: float, source: str) -> float:
    """统一利润率单位：始终返回百分比数值 (15.0 = 15%)"""
    if source == "supply_chain":
        return round(value * 100, 1)
    return value


def build_product_evaluation_context(
    product_info: dict,
    source: str = "unknown",
    product_cost: Optional[float] = None,
    weight_kg: float = 0.5,
    dims_inch: tuple = (8, 4, 2),
    category: Optional[str] = None,
    ad_ratio: float = 0.10,
    return_rate: float = 0.03,
    shipping_cost: float = 3.0,
) -> ProductEvaluationContext:
    """v4.8 统一评估上下文构建 — 成本利润唯一真相源 + 真实成本模型

    流程:
    1. 品类归一化：category 参数 > 商品 category > "general"
    2. 成本解析：显式验证 product_cost（拒绝负数/非数值）
    3. 有 product_cost → CostEngine.full_breakdown（完整四字段 + 尺寸重量，高置信度）
    4. 仅有 price → SupplyChain.auto_estimate（估算，低置信度，缺 ACOS/total_fees）
    5. 无 price → 无利润数据

    Args:
        product_info: 产品信息 dict
        source: 数据源 ("real" / "ai" / "mock")
        product_cost: 采购成本（可选，优先级最高，负数无效）
        weight_kg: 重量 (kg)
        dims_inch: 尺寸 (length, width, height) 英寸
        category: 品类（可选，None 时从商品数据取）
        ad_ratio, return_rate, shipping_cost: 成本参数

    Returns:
        ProductEvaluationContext（包含 score_input 和 profit）
    """
    ctx = ProductEvaluationContext()
    enriched = dict(product_info)

    # v4.8: 品类归一化 — 参数优先，否则从商品数据取
    resolved_category = normalize_category(
        category or enriched.get("category") or "general"
    )

    selling_price = enriched.get("price", 0) or 0

    # v4.8: 显式输入清洗
    cost = _resolve_product_cost(product_cost, enriched)

    if cost is not None and cost > 0:
        enriched["cost_per_unit"] = cost
        enriched["product_cost"] = cost

    # v4.8: 重量和尺寸转换
    weight_lb = round(weight_kg * 2.20462, 2)
    length_in, width_in, height_in = dims_inch

    if selling_price > 0 and cost is not None and cost > 0:
        # === CostEngine 完整路径：高置信度 + 真实品类/尺寸/重量 ===
        try:
            breakdown = _cost_engine.full_breakdown(
                selling_price=selling_price,
                product_cost=cost,
                shipping_cost=shipping_cost,
                category=resolved_category,
                weight_lb=weight_lb,
                ad_ratio=ad_ratio,
                return_rate=return_rate,
                # v4.8: 精确尺寸 → FbaCalculator
                length_inch=length_in,
                width_inch=width_in,
                height_inch=height_in,
            )
            enriched["net_profit"] = breakdown.net_profit
            enriched["profit_margin"] = breakdown.profit_margin
            enriched["break_even_acos"] = breakdown.break_even_acos
            enriched["total_fees"] = breakdown.total_fees

            ctx.profit = {
                "net_profit": breakdown.net_profit,
                "profit_margin": breakdown.profit_margin,
                "break_even_acos": breakdown.break_even_acos,
                "total_fees": breakdown.total_fees,
                "referral_fee": breakdown.referral_fee,
                "fba_fee": breakdown.fba_fulfillment + breakdown.fba_storage,
                "ad_spend": breakdown.ad_spend,
                "shipping_cost": breakdown.shipping_cost,
                "return_loss": breakdown.return_loss,
                # v4.8: FBA 尺寸信息
                "size_tier": breakdown.size_tier or "",
                "billable_weight_lb": breakdown.billable_weight_lb,
                "dimensional_weight_lb": breakdown.dimensional_weight_lb,
            }
            ctx.cost_source = "cost_engine"
            ctx.cost_confidence = 0.85

            logger.debug(
                f"context (cost_engine): {enriched.get('asin')} "
                f"category={resolved_category} size_tier={breakdown.size_tier} "
                f"profit_margin={breakdown.profit_margin:.1f}% net_profit=${breakdown.net_profit:.2f}"
            )
        except Exception as e:
            logger.warning(f"CostEngine 失败 {enriched.get('asin')}: {e}")
            ctx.warnings.append(f"CostEngine 计算失败: {e}")

    elif selling_price > 0:
        # === SupplyChain 估算路径：低置信度 ===
        try:
            from app.services.supply_chain_service import SupplyChainService
            supply = SupplyChainService()
            estimate = supply.auto_estimate(
                category=resolved_category,
                selling_price=selling_price,
                weight_kg=weight_kg,
                dims_inch=dims_inch,
            )
            breakdown = estimate["breakdown"]
            raw_margin = breakdown.profit_margin
            normalized_margin = normalize_profit_margin(raw_margin, "supply_chain")

            enriched["net_profit"] = breakdown.net_profit
            enriched["profit_margin"] = normalized_margin

            ctx.profit = {
                "net_profit": breakdown.net_profit,
                "profit_margin": normalized_margin,
                "break_even_acos": None,
                "total_fees": None,
                "referral_fee": None,
                "fba_fee": None,
                "ad_spend": None,
                "shipping_cost": breakdown.international_shipping if hasattr(breakdown, 'international_shipping') else None,
                "return_loss": None,
                "size_tier": None,
                "billable_weight_lb": None,
                "dimensional_weight_lb": None,
            }
            ctx.cost_source = "estimated"
            ctx.cost_confidence = 0.5
            ctx.warnings.append(
                f"利润来自供应链估算（估算利润率 {raw_margin:.1%}），缺少完整费用拆解。"
                f"ACOS 安全垫和总费用未计算，建议补充真实采购成本后重新评估。"
            )
            ctx.raw_breakdown = breakdown
            ctx.supply_meta = {
                "best_purchase_price_rmb": estimate.get("best_purchase_price_rmb", 0),
                "supply_recommendation": estimate.get("recommendation", ""),
            }

            logger.debug(
                f"context (supply_chain): {enriched.get('asin')} "
                f"raw_margin={raw_margin:.4f} → normalized={normalized_margin:.1f}% "
                f"net_profit=${breakdown.net_profit:.2f} cost_confidence={ctx.cost_confidence}"
            )
        except Exception as e:
            logger.warning(f"SupplyChain 失败 {enriched.get('asin')}: {e}")
            ctx.warnings.append(f"供应链估算失败: {e}")

    else:
        ctx.warnings.append("缺少售价数据，无法计算利润")

    ctx.score_input = build_score_input(enriched, source=source)

    return ctx


def enrich_product_for_scoring(
    product_info: dict,
    source: str = "unknown",
    product_cost: Optional[float] = None,
    weight_kg: float = 0.5,
    dims_inch: tuple = (8, 4, 2),
    category: Optional[str] = None,
    ad_ratio: float = 0.10,
    return_rate: float = 0.03,
    shipping_cost: float = 3.0,
) -> dict:
    """v4.8 兼容旧接口：直接返回 ProductInput"""
    ctx = build_product_evaluation_context(
        product_info=product_info,
        source=source,
        product_cost=product_cost,
        weight_kg=weight_kg,
        dims_inch=dims_inch,
        category=category,
        ad_ratio=ad_ratio,
        return_rate=return_rate,
        shipping_cost=shipping_cost,
    )
    return ctx.score_input