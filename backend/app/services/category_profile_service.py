"""类目经营画像服务 v1.0

为每个类目提供 8 维经营画像 + 选品维度参与评分的修正层。

类目画像维度:
  - entry_difficulty: 准入难度 (0-100)
  - return_risk: 退货风险 (0-100)
  - variant_complexity: 变体复杂度 (0-100)
  - certification_intensity: 认证强度 (0-100)
  - logistics_complexity: 物流复杂度 (0-100)
  - ip_sensitivity: 侵权敏感度 (0-100)
  - supply_maturity: 供应链成熟度 (0-100)
  - long_term_value: 长期价值 (0-100)

选品维度评分修正:
  - high_compliance: 降低置信度, 增加 NEEDS_REVIEW 概率
  - oversize: 提高供应链/物流验证权重
  - repeat_purchase: 提高长期价值分
  - size_variant: 提高退货和变体复杂度惩罚
  - design: 提高外观专利/差异化验证权重
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

from app.services.amazon_category_taxonomy import resolve_amazon_category


# ── 类目 ID → 7 维画像 ──────────────────────────────────────────
CATEGORY_PROFILES: dict[str, dict] = {
    # ── Electronics ──
    "electronics": {
        "entry_difficulty": 55,
        "return_risk": 25,
        "variant_complexity": 40,
        "certification_intensity": 70,
        "logistics_complexity": 30,
        "ip_sensitivity": 65,
        "supply_maturity": 75,
        "long_term_value": 40,
    },
    "wireless": {
        "entry_difficulty": 60,
        "return_risk": 30,
        "variant_complexity": 35,
        "certification_intensity": 80,
        "logistics_complexity": 30,
        "ip_sensitivity": 70,
        "supply_maturity": 80,
        "long_term_value": 35,
    },
    "computer_accessories": {
        "entry_difficulty": 35,
        "return_risk": 20,
        "variant_complexity": 25,
        "certification_intensity": 45,
        "logistics_complexity": 20,
        "ip_sensitivity": 40,
        "supply_maturity": 85,
        "long_term_value": 30,
    },
    "power_chargers": {
        "entry_difficulty": 65,
        "return_risk": 25,
        "variant_complexity": 30,
        "certification_intensity": 90,
        "logistics_complexity": 35,
        "ip_sensitivity": 60,
        "supply_maturity": 70,
        "long_term_value": 35,
    },
    "lighting": {
        "entry_difficulty": 40,
        "return_risk": 20,
        "variant_complexity": 45,
        "certification_intensity": 60,
        "logistics_complexity": 30,
        "ip_sensitivity": 55,
        "supply_maturity": 80,
        "long_term_value": 45,
    },

    # ── Home & Kitchen ──
    "home_kitchen": {
        "entry_difficulty": 30,
        "return_risk": 25,
        "variant_complexity": 40,
        "certification_intensity": 35,
        "logistics_complexity": 30,
        "ip_sensitivity": 30,
        "supply_maturity": 85,
        "long_term_value": 55,
    },
    "kitchen_dining": {
        "entry_difficulty": 35,
        "return_risk": 20,
        "variant_complexity": 30,
        "certification_intensity": 55,
        "logistics_complexity": 25,
        "ip_sensitivity": 30,
        "supply_maturity": 85,
        "long_term_value": 65,
    },
    "bath": {
        "entry_difficulty": 30,
        "return_risk": 20,
        "variant_complexity": 25,
        "certification_intensity": 30,
        "logistics_complexity": 25,
        "ip_sensitivity": 20,
        "supply_maturity": 80,
        "long_term_value": 50,
    },
    "bedding": {
        "entry_difficulty": 20,
        "return_risk": 35,
        "variant_complexity": 70,
        "certification_intensity": 35,
        "logistics_complexity": 35,
        "ip_sensitivity": 25,
        "supply_maturity": 75,
        "long_term_value": 55,
    },
    "cleaning_supplies": {
        "entry_difficulty": 35,
        "return_risk": 30,
        "variant_complexity": 20,
        "certification_intensity": 40,
        "logistics_complexity": 30,
        "ip_sensitivity": 20,
        "supply_maturity": 80,
        "long_term_value": 75,
    },
    "event_party_supplies": {
        "entry_difficulty": 15,
        "return_risk": 35,
        "variant_complexity": 55,
        "certification_intensity": 20,
        "logistics_complexity": 25,
        "ip_sensitivity": 30,
        "supply_maturity": 70,
        "long_term_value": 20,
    },
    "furniture": {
        "entry_difficulty": 60,
        "return_risk": 60,
        "variant_complexity": 50,
        "certification_intensity": 35,
        "logistics_complexity": 85,
        "ip_sensitivity": 40,
        "supply_maturity": 60,
        "long_term_value": 40,
    },
    "heating_cooling_air": {
        "entry_difficulty": 55,
        "return_risk": 30,
        "variant_complexity": 30,
        "certification_intensity": 70,
        "logistics_complexity": 40,
        "ip_sensitivity": 45,
        "supply_maturity": 65,
        "long_term_value": 40,
    },
    "home_decor": {
        "entry_difficulty": 20,
        "return_risk": 25,
        "variant_complexity": 45,
        "certification_intensity": 20,
        "logistics_complexity": 35,
        "ip_sensitivity": 50,
        "supply_maturity": 75,
        "long_term_value": 45,
    },
    "irons_steamers": {
        "entry_difficulty": 50,
        "return_risk": 25,
        "variant_complexity": 25,
        "certification_intensity": 65,
        "logistics_complexity": 30,
        "ip_sensitivity": 45,
        "supply_maturity": 70,
        "long_term_value": 40,
    },
    "kids_home_store": {
        "entry_difficulty": 55,
        "return_risk": 40,
        "variant_complexity": 35,
        "certification_intensity": 75,
        "logistics_complexity": 35,
        "ip_sensitivity": 45,
        "supply_maturity": 65,
        "long_term_value": 50,
    },
    "storage_organization": {
        "entry_difficulty": 15,
        "return_risk": 15,
        "variant_complexity": 35,
        "certification_intensity": 15,
        "logistics_complexity": 25,
        "ip_sensitivity": 15,
        "supply_maturity": 90,
        "long_term_value": 50,
    },

    # ── Toys & Games ──
    "toys_games": {
        "entry_difficulty": 50,
        "return_risk": 30,
        "variant_complexity": 40,
        "certification_intensity": 80,
        "logistics_complexity": 30,
        "ip_sensitivity": 65,
        "supply_maturity": 70,
        "long_term_value": 40,
    },
    "baby_toddler_toys": {
        "entry_difficulty": 65,
        "return_risk": 35,
        "variant_complexity": 35,
        "certification_intensity": 95,
        "logistics_complexity": 30,
        "ip_sensitivity": 60,
        "supply_maturity": 65,
        "long_term_value": 45,
    },
    "learning_toys": {
        "entry_difficulty": 45,
        "return_risk": 25,
        "variant_complexity": 30,
        "certification_intensity": 75,
        "logistics_complexity": 25,
        "ip_sensitivity": 60,
        "supply_maturity": 70,
        "long_term_value": 50,
    },
    "outdoor_play": {
        "entry_difficulty": 50,
        "return_risk": 35,
        "variant_complexity": 40,
        "certification_intensity": 80,
        "logistics_complexity": 50,
        "ip_sensitivity": 50,
        "supply_maturity": 65,
        "long_term_value": 35,
    },

    # ── Baby ──
    "baby": {
        "entry_difficulty": 65,
        "return_risk": 35,
        "variant_complexity": 30,
        "certification_intensity": 90,
        "logistics_complexity": 25,
        "ip_sensitivity": 40,
        "supply_maturity": 65,
        "long_term_value": 70,
    },
    "feeding": {
        "entry_difficulty": 70,
        "return_risk": 25,
        "variant_complexity": 25,
        "certification_intensity": 95,
        "logistics_complexity": 25,
        "ip_sensitivity": 35,
        "supply_maturity": 60,
        "long_term_value": 85,
    },
    "baby_safety": {
        "entry_difficulty": 80,
        "return_risk": 30,
        "variant_complexity": 25,
        "certification_intensity": 100,
        "logistics_complexity": 25,
        "ip_sensitivity": 35,
        "supply_maturity": 50,
        "long_term_value": 70,
    },
    "diapering": {
        "entry_difficulty": 55,
        "return_risk": 20,
        "variant_complexity": 20,
        "certification_intensity": 70,
        "logistics_complexity": 25,
        "ip_sensitivity": 30,
        "supply_maturity": 75,
        "long_term_value": 90,
    },

    # ── Beauty & Health ──
    "beauty_health": {
        "entry_difficulty": 45,
        "return_risk": 35,
        "variant_complexity": 30,
        "certification_intensity": 60,
        "logistics_complexity": 25,
        "ip_sensitivity": 40,
        "supply_maturity": 75,
        "long_term_value": 60,
    },
    "skin_care": {
        "entry_difficulty": 50,
        "return_risk": 30,
        "variant_complexity": 25,
        "certification_intensity": 65,
        "logistics_complexity": 25,
        "ip_sensitivity": 45,
        "supply_maturity": 70,
        "long_term_value": 70,
    },
    "hair_care": {
        "entry_difficulty": 45,
        "return_risk": 25,
        "variant_complexity": 25,
        "certification_intensity": 55,
        "logistics_complexity": 25,
        "ip_sensitivity": 35,
        "supply_maturity": 75,
        "long_term_value": 65,
    },
    "personal_care_appliances": {
        "entry_difficulty": 55,
        "return_risk": 30,
        "variant_complexity": 30,
        "certification_intensity": 75,
        "logistics_complexity": 25,
        "ip_sensitivity": 60,
        "supply_maturity": 70,
        "long_term_value": 45,
    },
    "medical_supplies": {
        "entry_difficulty": 85,
        "return_risk": 30,
        "variant_complexity": 25,
        "certification_intensity": 100,
        "logistics_complexity": 30,
        "ip_sensitivity": 55,
        "supply_maturity": 45,
        "long_term_value": 55,
    },
    "supplements": {
        "entry_difficulty": 90,
        "return_risk": 20,
        "variant_complexity": 20,
        "certification_intensity": 100,
        "logistics_complexity": 30,
        "ip_sensitivity": 40,
        "supply_maturity": 50,
        "long_term_value": 75,
    },

    # ── Sports & Outdoors ──
    "sports_outdoors": {
        "entry_difficulty": 35,
        "return_risk": 30,
        "variant_complexity": 45,
        "certification_intensity": 40,
        "logistics_complexity": 45,
        "ip_sensitivity": 40,
        "supply_maturity": 75,
        "long_term_value": 45,
    },
    "fitness": {
        "entry_difficulty": 35,
        "return_risk": 25,
        "variant_complexity": 30,
        "certification_intensity": 35,
        "logistics_complexity": 40,
        "ip_sensitivity": 35,
        "supply_maturity": 80,
        "long_term_value": 50,
    },
    "outdoor_recreation": {
        "entry_difficulty": 40,
        "return_risk": 30,
        "variant_complexity": 45,
        "certification_intensity": 35,
        "logistics_complexity": 55,
        "ip_sensitivity": 40,
        "supply_maturity": 70,
        "long_term_value": 40,
    },
    "water_sports": {
        "entry_difficulty": 50,
        "return_risk": 40,
        "variant_complexity": 45,
        "certification_intensity": 45,
        "logistics_complexity": 50,
        "ip_sensitivity": 40,
        "supply_maturity": 60,
        "long_term_value": 35,
    },

    # ── Pet Supplies ──
    "pet_supplies": {
        "entry_difficulty": 25,
        "return_risk": 25,
        "variant_complexity": 35,
        "certification_intensity": 35,
        "logistics_complexity": 30,
        "ip_sensitivity": 30,
        "supply_maturity": 80,
        "long_term_value": 65,
    },
    "dog_supplies": {
        "entry_difficulty": 25,
        "return_risk": 25,
        "variant_complexity": 30,
        "certification_intensity": 35,
        "logistics_complexity": 30,
        "ip_sensitivity": 30,
        "supply_maturity": 80,
        "long_term_value": 65,
    },
    "cat_supplies": {
        "entry_difficulty": 25,
        "return_risk": 25,
        "variant_complexity": 30,
        "certification_intensity": 35,
        "logistics_complexity": 30,
        "ip_sensitivity": 30,
        "supply_maturity": 80,
        "long_term_value": 60,
    },
    "pet_food": {
        "entry_difficulty": 80,
        "return_risk": 25,
        "variant_complexity": 25,
        "certification_intensity": 95,
        "logistics_complexity": 35,
        "ip_sensitivity": 25,
        "supply_maturity": 55,
        "long_term_value": 80,
    },

    # ── Office Products ──
    "office_products": {
        "entry_difficulty": 20,
        "return_risk": 15,
        "variant_complexity": 20,
        "certification_intensity": 20,
        "logistics_complexity": 20,
        "ip_sensitivity": 20,
        "supply_maturity": 90,
        "long_term_value": 45,
    },
    "office_supplies": {
        "entry_difficulty": 15,
        "return_risk": 10,
        "variant_complexity": 15,
        "certification_intensity": 15,
        "logistics_complexity": 15,
        "ip_sensitivity": 15,
        "supply_maturity": 90,
        "long_term_value": 55,
    },
    "desk_accessories": {
        "entry_difficulty": 20,
        "return_risk": 15,
        "variant_complexity": 25,
        "certification_intensity": 20,
        "logistics_complexity": 20,
        "ip_sensitivity": 25,
        "supply_maturity": 85,
        "long_term_value": 40,
    },

    # ── Clothing, Shoes & Jewelry ──
    "clothing": {
        "entry_difficulty": 25,
        "return_risk": 55,
        "variant_complexity": 85,
        "certification_intensity": 35,
        "logistics_complexity": 30,
        "ip_sensitivity": 50,
        "supply_maturity": 75,
        "long_term_value": 55,
    },
    "apparel": {
        "entry_difficulty": 25,
        "return_risk": 55,
        "variant_complexity": 90,
        "certification_intensity": 35,
        "logistics_complexity": 30,
        "ip_sensitivity": 55,
        "supply_maturity": 75,
        "long_term_value": 50,
    },
    "jewelry": {
        "entry_difficulty": 35,
        "return_risk": 35,
        "variant_complexity": 60,
        "certification_intensity": 40,
        "logistics_complexity": 20,
        "ip_sensitivity": 65,
        "supply_maturity": 65,
        "long_term_value": 45,
    },
    "shoes": {
        "entry_difficulty": 30,
        "return_risk": 55,
        "variant_complexity": 90,
        "certification_intensity": 30,
        "logistics_complexity": 35,
        "ip_sensitivity": 45,
        "supply_maturity": 70,
        "long_term_value": 45,
    },

    # ── Automotive ──
    "automotive": {
        "entry_difficulty": 45,
        "return_risk": 30,
        "variant_complexity": 55,
        "certification_intensity": 45,
        "logistics_complexity": 35,
        "ip_sensitivity": 35,
        "supply_maturity": 65,
        "long_term_value": 40,
    },
    "car_electronics": {
        "entry_difficulty": 55,
        "return_risk": 30,
        "variant_complexity": 45,
        "certification_intensity": 70,
        "logistics_complexity": 30,
        "ip_sensitivity": 45,
        "supply_maturity": 65,
        "long_term_value": 35,
    },
    "car_care": {
        "entry_difficulty": 30,
        "return_risk": 25,
        "variant_complexity": 30,
        "certification_intensity": 30,
        "logistics_complexity": 30,
        "ip_sensitivity": 20,
        "supply_maturity": 75,
        "long_term_value": 60,
    },
    "replacement_parts": {
        "entry_difficulty": 55,
        "return_risk": 35,
        "variant_complexity": 70,
        "certification_intensity": 40,
        "logistics_complexity": 35,
        "ip_sensitivity": 35,
        "supply_maturity": 60,
        "long_term_value": 45,
    },

    # ── Tools & Home Improvement ──
    "tools_home_improvement": {
        "entry_difficulty": 40,
        "return_risk": 25,
        "variant_complexity": 30,
        "certification_intensity": 45,
        "logistics_complexity": 35,
        "ip_sensitivity": 40,
        "supply_maturity": 70,
        "long_term_value": 45,
    },
    "power_tools": {
        "entry_difficulty": 55,
        "return_risk": 25,
        "variant_complexity": 25,
        "certification_intensity": 75,
        "logistics_complexity": 40,
        "ip_sensitivity": 50,
        "supply_maturity": 65,
        "long_term_value": 40,
    },
    "hand_tools": {
        "entry_difficulty": 30,
        "return_risk": 20,
        "variant_complexity": 20,
        "certification_intensity": 25,
        "logistics_complexity": 30,
        "ip_sensitivity": 30,
        "supply_maturity": 80,
        "long_term_value": 50,
    },
    "safety_security": {
        "entry_difficulty": 50,
        "return_risk": 20,
        "variant_complexity": 25,
        "certification_intensity": 60,
        "logistics_complexity": 30,
        "ip_sensitivity": 40,
        "supply_maturity": 65,
        "long_term_value": 45,
    },

    # ── Grocery & Gourmet Food ──
    "grocery_gourmet": {
        "entry_difficulty": 80,
        "return_risk": 30,
        "variant_complexity": 25,
        "certification_intensity": 95,
        "logistics_complexity": 40,
        "ip_sensitivity": 30,
        "supply_maturity": 50,
        "long_term_value": 80,
    },
    "snack_foods": {
        "entry_difficulty": 85,
        "return_risk": 35,
        "variant_complexity": 30,
        "certification_intensity": 95,
        "logistics_complexity": 35,
        "ip_sensitivity": 35,
        "supply_maturity": 50,
        "long_term_value": 80,
    },
    "beverages": {
        "entry_difficulty": 85,
        "return_risk": 30,
        "variant_complexity": 25,
        "certification_intensity": 95,
        "logistics_complexity": 55,
        "ip_sensitivity": 35,
        "supply_maturity": 50,
        "long_term_value": 75,
    },

    # ── fallback ──
    "general": {
        "entry_difficulty": 40,
        "return_risk": 30,
        "variant_complexity": 30,
        "certification_intensity": 30,
        "logistics_complexity": 30,
        "ip_sensitivity": 30,
        "supply_maturity": 70,
        "long_term_value": 45,
    },
}

PROFILE_LABELS = {
    "entry_difficulty": "准入难度",
    "return_risk": "退货风险",
    "variant_complexity": "变体复杂度",
    "certification_intensity": "认证强度",
    "logistics_complexity": "物流复杂度",
    "ip_sensitivity": "侵权敏感度",
    "supply_maturity": "供应链成熟度",
    "long_term_value": "长期价值",
}

PROFILE_DESCRIPTIONS = {
    "entry_difficulty": "包括资金门槛、资质要求、平台审核难度",
    "return_risk": "消费者退货率及退货成本影响",
    "variant_complexity": "颜色/尺码/规格等 SKU 变体管理难度",
    "certification_intensity": "所需安全/质量认证的数量和获取难度",
    "logistics_complexity": "仓储、运输、包装的特殊要求",
    "ip_sensitivity": "外观专利、商标、版权侵权风险",
    "supply_maturity": "供应链的成熟度和可选供应商数量",
    "long_term_value": "复购率和客户生命周期价值的预估",
}

# ── 风险画像 label ──
RISK_LABELS = {
    "entry_difficulty": {
        "low": (0, 30, "低准入门槛，适合新手进入"),
        "medium": (31, 60, "中等准入难度，建议有供应链基础"),
        "high": (61, 100, "高准入壁垒，需专业资质和充足资金"),
    },
    "return_risk": {
        "low": (0, 25, "退货风险低"),
        "medium": (26, 50, "退货风险中等，需预留退货缓冲利润"),
        "high": (51, 100, "退货风险高，必须纳入成本模型"),
    },
    "certification_intensity": {
        "low": (0, 30, "认证要求少，可快速上线"),
        "medium": (31, 65, "需要常规认证"),
        "high": (66, 100, "强制认证多，需提前 4-8 周申请"),
    },
    "ip_sensitivity": {
        "low": (0, 30, "侵权风险低"),
        "medium": (31, 55, "需做基础专利检索"),
        "high": (56, 100, "外观/商标侵权高风险，必须 FTO 分析"),
    },
    "logistics_complexity": {
        "low": (0, 30, "标准 FBA 物流，成本可控"),
        "medium": (31, 55, "需特殊包装或仓储方案"),
        "high": (56, 100, "大件/危险品/液体物流，成本显著增加"),
    },
}


def _level(value: float, scale: dict) -> str:
    for level_name, (lo, hi, _desc) in scale.items():
        if lo <= value <= hi:
            return level_name
    return "medium"


def _level_desc(value: float, scale: dict) -> str:
    for _level_name, (lo, hi, desc) in scale.items():
        if lo <= value <= hi:
            return desc
    return ""


# ── 公开 API ────────────────────────────────────────────────────


def get_category_profile(category: str, title: str = "") -> dict:
    """获取类目经营画像。

    Args:
        category: 品类名或 ID
        title: 产品标题（辅助匹配）

    Returns:
        {
            category_id, category_label, category_path,
            profile: {entry_difficulty, return_risk, ...} (每个含 level + description),
            profile_raw: 原始 0-100 值,
            cost_profile, supply_chain_profile, risk_profile,
            operation_complexity, default_validation_checks,
            tags: 选品维度标签列表,
        }
    """
    from app.services.category_validation_rules import get_validation_rules

    ctx = resolve_amazon_category(category, title)
    category_id = ctx.get("amazon_category_id", "general")
    tags = ctx.get("selection_tags", [])

    # 用 ID 精确匹配，fallback 到 risk_category，再 fallback general
    raw = CATEGORY_PROFILES.get(category_id) or CATEGORY_PROFILES.get(
        ctx.get("risk_category", "")
    ) or CATEGORY_PROFILES["general"]

    profile = {}
    for key, value in raw.items():
        label = PROFILE_LABELS.get(key, key)
        desc = PROFILE_DESCRIPTIONS.get(key, "")
        level_str = "medium"
        level_desc = ""
        if key in RISK_LABELS:
            level_str = _level(value, RISK_LABELS[key])
            level_desc = _level_desc(value, RISK_LABELS[key])
        profile[key] = {
            "value": value,
            "label": label,
            "label_zh": label,
            "level": level_str,
            "level_description": level_desc,
            "description": desc,
        }

    # 成本画像
    cost_profile = _build_cost_profile(raw)
    supply_profile = _build_supply_profile(raw, tags)
    risk_profile_items = _build_risk_profile(raw, tags)
    operation = _build_operation_complexity(raw)

    return {
        "category_id": category_id,
        "category_label": ctx.get("amazon_category_label", "General"),
        "category_label_zh": ctx.get("amazon_category_label_zh", "通用"),
        "category_path": ctx.get("amazon_category_path", ["General"]),
        "category_path_zh": ctx.get("amazon_category_path_zh", ["通用"]),
        "risk_category": ctx.get("risk_category", "general"),
        "selection_tags": tags,
        "profile": profile,
        "profile_raw": raw,
        "cost_profile": cost_profile,
        "supply_chain_profile": supply_profile,
        "risk_profile": risk_profile_items,
        "operation_complexity": operation,
        "default_validation_checks": get_validation_rules(category_id, tags),
    }


def _build_cost_profile(raw: dict) -> dict:
    entry = raw.get("entry_difficulty", 40)
    logistics = raw.get("logistics_complexity", 30)
    returns = raw.get("return_risk", 30)

    if entry <= 30 and returns <= 25 and logistics <= 30:
        level, zh, en = "low", "低成本结构", "low-cost"
    elif entry >= 60 or logistics >= 60 or returns >= 50:
        level, zh, en = "high", "高成本结构，需充分预算", "high-cost"
    else:
        level, zh, en = "medium", "中等成本结构", "medium-cost"

    return {
        "level": level,
        "label_zh": zh,
        "label_en": en,
        "factors": {
            "entry_cost": entry,
            "logistics_cost": logistics,
            "return_cost": returns,
        },
        "summary": f"准入 {entry}/100 · 物流 {logistics}/100 · 退货 {returns}/100 → {zh}",
    }


def _build_supply_profile(raw: dict, tags: list[str]) -> dict:
    maturity = raw.get("supply_maturity", 70)
    has_rich = "supply_rich" in (tags or [])
    cert_intensity = raw.get("certification_intensity", 30)

    if maturity >= 80 and has_rich:
        level, zh, en = "mature", "供应成熟，选择丰富", "mature supply"
    elif maturity >= 60 or has_rich:
        level, zh, en = "moderate", "供应适中", "moderate supply"
    else:
        level, zh, en = "constrained", "供应受限，需拓展渠道", "constrained supply"

    return {
        "level": level,
        "label_zh": zh,
        "label_en": en,
        "maturity": maturity,
        "supply_rich": has_rich,
        "certification_barrier": cert_intensity,
        "summary": f"成熟度 {maturity}/100 · 供应{('丰富' if has_rich else '一般')} · 认证门槛 {cert_intensity}/100",
    }


def _build_risk_profile(raw: dict, tags: list[str]) -> list[dict]:
    items = []

    safety = raw.get("certification_intensity", 40)
    if safety >= 65:
        items.append({
            "type": "safety_certification",
            "label": "安全认证风险",
            "level": "high",
            "description": f"强制认证强度 {safety}/100，需提前规划认证周期",
        })
    elif safety >= 40:
        items.append({
            "type": "safety_certification",
            "label": "安全认证风险",
            "level": "medium",
            "description": "需要常规认证，建议提前准备",
        })

    ip = raw.get("ip_sensitivity", 40)
    if ip >= 55:
        items.append({
            "type": "ip_infringement",
            "label": "IP 侵权风险",
            "level": "high",
            "description": f"侵权敏感度 {ip}/100，强烈建议 FTO 搜索",
        })
    elif ip >= 35:
        items.append({
            "type": "ip_infringement",
            "label": "IP 侵权风险",
            "level": "medium",
            "description": "建议基础外观专利检索",
        })

    returns_r = raw.get("return_risk", 30)
    if returns_r >= 50:
        items.append({
            "type": "return_risk",
            "label": "退货风险",
            "level": "high",
            "description": f"退货风险 {returns_r}/100，需预留退货缓冲利润",
        })

    logistics = raw.get("logistics_complexity", 30)
    if logistics >= 55:
        items.append({
            "type": "logistics_risk",
            "label": "物流风险",
            "level": "high",
            "description": f"物流复杂度 {logistics}/100，注意 FBA 尺寸和仓储费",
        })

    return items


def _build_operation_complexity(raw: dict) -> dict:
    variant = raw.get("variant_complexity", 30)
    cert = raw.get("certification_intensity", 30)
    logistics = raw.get("logistics_complexity", 30)
    avg = (variant + cert + logistics) / 3

    if avg >= 60:
        level, zh = "high", "高运营复杂度"
    elif avg >= 40:
        level, zh = "medium", "中等运营复杂度"
    else:
        level, zh = "low", "低运营复杂度"

    return {
        "level": level,
        "label_zh": zh,
        "overall_score": round(avg),
        "factors": {
            "variant_management": variant,
            "certification_preparation": cert,
            "logistics_management": logistics,
        },
    }


# ── 选品维度 → 评分修正 ──────────────────────────────────────────


@dataclass
class CategoryScoreModifier:
    """选品维度对评分的修正量"""

    confidence_adjustment: float = 0.0
    supply_weight_boost: float = 0.0
    long_term_value_boost: float = 0.0
    return_penalty: float = 0.0
    ip_scrutiny_boost: float = 0.0
    decision_cap: Optional[str] = None  # None = no cap, "BUY", "WATCH"
    reason_codes: list[str] = field(default_factory=list)
    extra_validation_actions: list[str] = field(default_factory=list)


def compute_category_score_modifiers(
    category: str,
    title: str = "",
    tags: Optional[list[str]] = None,
) -> CategoryScoreModifier:
    """根据类目选品标签计算评分修正量。

    AI 只能解释这些修正量，不允许覆盖规则分。

    Args:
        category: 类目名或 ID
        title: 产品标题（辅助匹配）
        tags: 如果已解析，可直接传入选品标签列表
    """

    if tags is not None:
        resolved_tags = list(tags)
    else:
        resolved_tags = _get_tags(category, title)
    modifier = CategoryScoreModifier()

    # ── high_compliance: 降低置信度，增加 NEEDS_REVIEW ──
    if "high_compliance" in resolved_tags:
        modifier.confidence_adjustment -= 0.10
        modifier.decision_cap = "BUY"
        modifier.reason_codes.append("HIGH_COMPLIANCE::置信度-0.10 (高合规类目)")
        modifier.extra_validation_actions.append("确认 FDA/CPSC/CE 等合规认证文件")

    # ── oversize: 提高供应链/物流验证权重 ──
    if "oversize" in resolved_tags:
        modifier.supply_weight_boost += 0.10
        modifier.confidence_adjustment -= 0.05
        modifier.reason_codes.append("OVERSIZE::供应链权重+0.10 (大件物流)")
        modifier.extra_validation_actions.append("核实 FBA 大件尺寸费、仓储费、退货成本")

    # ── repeat_purchase: 提高长期价值分 ──
    if "repeat_purchase" in resolved_tags:
        modifier.long_term_value_boost += 8.0
        modifier.reason_codes.append("REPEAT_PURCHASE::长期价值+8 (复购属性)")

    # ── size_variant: 提高退货和变体复杂度惩罚 ──
    if "size_variant" in resolved_tags:
        modifier.return_penalty -= 3.0
        modifier.reason_codes.append("SIZE_VARIANT::退货风险惩罚-3 (尺码变体)")

    # ── design: 提高外观专利/差异化验证权重 ──
    if "design" in resolved_tags:
        modifier.ip_scrutiny_boost += 5.0
        modifier.reason_codes.append("DESIGN::IP审查权重+5 (设计差异化)")
        modifier.extra_validation_actions.append("执行外观专利检索并记录相关性，必要时交由专业人员进一步核验")

    # ── certification / high_safety: 认证加权 ──
    if "certification" in resolved_tags or "high_safety" in resolved_tags:
        modifier.confidence_adjustment -= 0.05
        modifier.reason_codes.append("CERTIFICATION::置信度-0.05 (认证要求类目)")
        modifier.extra_validation_actions.append("确认产品已取得类目要求的强制认证")

    # ── consumable / repeat_purchase 组合: 额外长期价值 ──
    if "consumable" in resolved_tags and "repeat_purchase" in resolved_tags:
        modifier.long_term_value_boost += 2.0
        modifier.reason_codes.append("CONSUMABLE::长期价值额外+2 (消耗品属性)")

    # ── ingestible: 最高合规 ──
    if "ingestible" in resolved_tags:
        modifier.confidence_adjustment -= 0.10
        modifier.decision_cap = "BUY"
        modifier.reason_codes.append("INGESTIBLE::置信度-0.10 (入口品类)")
        modifier.extra_validation_actions.append("确认 FDA 注册、成分审查、标签合规")

    # ── low_risk: 小幅奖励 ──
    if "low_risk" in resolved_tags:
        modifier.confidence_adjustment += 0.05
        modifier.reason_codes.append("LOW_RISK::置信度+0.05 (低风险类目)")

    return modifier


def apply_category_modifiers_to_score(
    result: dict,
    category: str,
    title: str = "",
) -> dict:
    """对评分结果应用类目修正层。

    注意: 修正只通过 score_breakdown 可解释输出，不直接硬加总分。
    AI 只能解释，不允许覆盖规则分。
    低证据时只能提升 WATCH，不允许提升 BUY。
    """
    import copy

    result = copy.deepcopy(result)
    modifier = compute_category_score_modifiers(category, title)

    # ── 确保 score_breakdown 结构 ──
    breakdown = dict(result.get("score_breakdown") or {})
    breakdown.setdefault("demand", 0)
    breakdown.setdefault("competition", 0)
    breakdown.setdefault("profit", 0)
    breakdown.setdefault("supply_chain", 0)

    # ── confidence adjustments ──
    if modifier.confidence_adjustment != 0:
        current_conf = result.get("confidence", 1.0)
        new_conf = max(0.0, min(1.0, current_conf + modifier.confidence_adjustment))
        result["confidence"] = round(new_conf, 2)
        modifier.reason_codes.append(
            f"类目修正::置信度 {current_conf:.2f} → {new_conf:.2f}"
        )

    # ── supply chain weight boost ──
    if modifier.supply_weight_boost != 0:
        sc_current = breakdown.get("supply_chain", 0)
        sc_boost = round(min(5.0, sc_current * modifier.supply_weight_boost), 1)
        breakdown["supply_chain_boost"] = sc_boost
        modifier.reason_codes.append(f"供应链权重修正 +{modifier.supply_weight_boost:.0%}")

    # ── long term value boost ──
    if modifier.long_term_value_boost != 0:
        breakdown["long_term_value_boost"] = modifier.long_term_value_boost

    # ── return penalty ──
    if modifier.return_penalty != 0:
        breakdown["return_penalty"] = modifier.return_penalty

    # ── IP scrutiny boost ──
    if modifier.ip_scrutiny_boost != 0:
        breakdown["ip_scrutiny_boost"] = modifier.ip_scrutiny_boost

    # ── 记录 category_modifiers 到 breakdown ──
    breakdown["category_modifiers"] = {
        "confidence_adjustment": modifier.confidence_adjustment,
        "supply_weight_boost": modifier.supply_weight_boost,
        "long_term_value_boost": modifier.long_term_value_boost,
        "return_penalty": modifier.return_penalty,
        "ip_scrutiny_boost": modifier.ip_scrutiny_boost,
        "reason_codes": list(modifier.reason_codes),
    }

    result["score_breakdown"] = breakdown

    # ── decision cap (不提升，只降级) ──
    from app.services.opportunity_scoring import Decision

    DECISION_ORDER = {Decision.REJECT: 0, Decision.WATCH: 1, Decision.BUY: 2, Decision.STRONG_BUY: 3}

    if modifier.decision_cap:
        cap_order = DECISION_ORDER.get(modifier.decision_cap, 3)
        current_order = DECISION_ORDER.get(result.get("decision", Decision.WATCH), 1)

        if current_order > cap_order:
            evidence_confidence = result.get("evidence_confidence", 0)
            # v1.2: 低证据时只能提升 WATCH，不允许提升 BUY
            if evidence_confidence < 0.5 and modifier.decision_cap == "BUY":
                result["decision"] = Decision.WATCH
                result.setdefault("decision_caps", []).append(
                    f"证据可信度低 ({evidence_confidence:.0%})→类目修正 cap 降级为 WATCH"
                )
            else:
                result["decision"] = modifier.decision_cap
                result.setdefault("decision_caps", []).append(
                    f"类目修正: 决策上限 {modifier.decision_cap}"
                )

    # ── reason codes ──
    rc = result.get("reason_codes") or []
    for code in modifier.reason_codes:
        if code not in rc:
            rc.append(code)
    result["reason_codes"] = rc

    # ── extra validation actions ──
    if modifier.extra_validation_actions:
        result.setdefault("category_validation_actions", [])
        for action in modifier.extra_validation_actions:
            if action not in result["category_validation_actions"]:
                result["category_validation_actions"].append(action)

    return result


def _get_tags(category: str, title: str = "") -> list[str]:
    ctx = resolve_amazon_category(category, title)
    return ctx.get("selection_tags", [])


def get_category_profile_summary(category: str, title: str = "") -> dict:
    """生成类目画像的简要摘要，供前端卡片使用。"""
    profile = get_category_profile(category, title)
    modifier = compute_category_score_modifiers(category, title)

    return {
        "category_id": profile["category_id"],
        "category_label_zh": profile["category_label_zh"],
        "risk_level": _overall_risk_level(profile),
        "cost_level": profile["cost_profile"]["level"],
        "supply_level": profile["supply_chain_profile"]["level"],
        "operation_level": profile["operation_complexity"]["level"],
        "top_alerts": _top_alerts(profile, modifier),
        "profile_summary": {
            "entry_difficulty": profile["profile"].get("entry_difficulty", {}).get("level_description", ""),
            "return_risk": profile["profile"].get("return_risk", {}).get("level_description", ""),
            "certification_needed": profile["profile"].get("certification_intensity", {}).get("level_description", ""),
        },
    }


def _overall_risk_level(profile: dict) -> str:
    risk_items = profile.get("risk_profile", [])
    if any(r.get("level") == "high" for r in risk_items):
        return "high"
    if any(r.get("level") == "medium" for r in risk_items):
        return "medium"
    return "low"


def _top_alerts(profile: dict, modifier: CategoryScoreModifier) -> list[str]:
    alerts = []
    risk_items = profile.get("risk_profile", [])
    for r in risk_items:
        if r.get("level") == "high":
            alerts.append(f"⚠️ {r['label']}: {r['description']}")
    for code in modifier.reason_codes[:3]:
        if code not in alerts:
            alerts.append(code)
    return alerts
