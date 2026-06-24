"""HS 编码工具

纯工具模块，无外部依赖。
"""
from typing import Optional


# HS 编码 → 描述映射 (常见跨境电商品类)
HS_CODE_MAP = {
    "electronics": {
        "primary": "8509.40.0040",
        "alternatives": ["8509.40.0000", "8479.89.9499"],
        "description": "Electromechanical domestic appliances",
        "base_duty": 0.042,
    },
    "kitchen": {
        "primary": "3924.10.4000",
        "alternatives": ["7323.93.0080", "8215.99.5000"],
        "description": "Tableware and kitchenware of plastics",
        "base_duty": 0.033,
    },
    "toys": {
        "primary": "9503.00.0073",
        "alternatives": ["9503.00.0090"],
        "description": "Toys representing animals or non-human creatures",
        "base_duty": 0.0,
    },
    "beauty": {
        "primary": "3304.99.5000",
        "alternatives": ["3304.20.0000", "9616.20.0000"],
        "description": "Beauty or make-up preparations",
        "base_duty": 0.0,
    },
    "sports": {
        "primary": "9506.91.0030",
        "alternatives": ["9506.99.6080"],
        "description": "Articles for physical exercise",
        "base_duty": 0.045,
    },
    "home": {
        "primary": "9405.40.6000",
        "alternatives": ["9403.89.6015", "9405.20.6010"],
        "description": "Electric lamps and lighting fittings",
        "base_duty": 0.036,
    },
    "office": {
        "primary": "9403.30.8000",
        "alternatives": ["9403.10.0040", "9401.71.0031"],
        "description": "Wooden office furniture",
        "base_duty": 0.0,
    },
    "baby": {
        "primary": "9401.79.0035",
        "alternatives": ["9503.00.0071", "3924.10.2000"],
        "description": "Baby products",
        "base_duty": 0.0,
    },
    "pet_supplies": {
        "primary": "4201.00.3000",
        "alternatives": ["3924.90.5650", "6307.90.9889"],
        "description": "Pet supplies",
        "base_duty": 0.036,
    },
    "clothing": {
        "primary": "6110.30.3059",
        "alternatives": ["6104.63.2011", "6204.63.3510"],
        "description": "Apparel and clothing accessories",
        "base_duty": 0.282,
    },
}


def get_hs_code(category: str) -> Optional[dict]:
    """根据品类获取 HS 编码建议"""
    return HS_CODE_MAP.get(category.lower())


def get_base_duty(category: str) -> float:
    """获取基础关税税率"""
    info = HS_CODE_MAP.get(category.lower(), {})
    return info.get("base_duty", 0.042)


def describe_hs(category: str) -> str:
    """获取 HS 编码描述"""
    info = get_hs_code(category)
    if not info:
        return f"Unknown category: {category}"
    return f"{info['primary']} — {info['description']} (基础关税: {info['base_duty']:.1%})"