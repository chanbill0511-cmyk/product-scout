"""关税计算工具

纯工具模块，无外部依赖。
"""
from app.utils.hs_code import get_base_duty


# 301 关税税率 (按品类)
TARIFF_301 = {
    "electronics": 0.25, "kitchen": 0.075, "toys": 0.25,
    "sports": 0.25, "beauty": 0.075, "baby": 0.075,
    "pet_supplies": 0.075, "clothing": 0.25, "home": 0.25,
    "office": 0.25,
}


def calculate_tariff(category: str, product_value_usd: float) -> dict:
    """计算关税

    Returns:
        {base_tariff, tariff_301, total_tariff, total_tariff_amount, effective_rate}
    """
    base = get_base_duty(category)
    tariff_301 = TARIFF_301.get(category.lower(), 0.075)
    total_rate = base + tariff_301

    return {
        "base_tariff_rate": round(base, 4),
        "tariff_301_rate": round(tariff_301, 4),
        "total_tariff_rate": round(total_rate, 4),
        "base_tariff_amount": round(product_value_usd * base, 2),
        "tariff_301_amount": round(product_value_usd * tariff_301, 2),
        "total_tariff_amount": round(product_value_usd * total_rate, 2),
        "effective_rate": f"{total_rate:.1%}",
    }


def get_tariff_summary(category: str, product_value_usd: float) -> str:
    """获取关税摘要"""
    info = calculate_tariff(category, product_value_usd)
    return (
        f"HS 基础关税: {info['base_tariff_rate']:.1%} (${info['base_tariff_amount']}), "
        f"301 附加: {info['tariff_301_rate']:.1%} (${info['tariff_301_amount']}), "
        f"合计: {info['total_tariff_rate']:.1%} (${info['total_tariff_amount']})"
    )