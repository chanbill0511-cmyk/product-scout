"""亚马逊多级品类归一化。

用于把前端选择、SP-API 返回类目路径、人工输入的英文/中文品类映射到风险引擎可用
的稳定风险品类。这里不是完整 Browse Node 树，而是覆盖选品阶段常用大类与高风险子类。
"""
from __future__ import annotations

from typing import Optional


AMAZON_CATEGORY_TREE = [
    {
        "id": "electronics",
        "label": "Electronics",
        "label_zh": "电子产品",
        "risk_category": "electronics",
        "selection_tags": ["tech", "certification", "accessory", "fast_iteration"],
        "children": [
            {"id": "wireless", "label": "Wireless & Bluetooth", "label_zh": "无线与蓝牙", "risk_category": "electronics", "selection_tags": ["fcc", "battery", "connectivity"]},
            {"id": "computer_accessories", "label": "Computer Accessories", "label_zh": "电脑配件", "risk_category": "electronics", "selection_tags": ["office", "accessory", "standardized"]},
            {"id": "power_chargers", "label": "Power & Chargers", "label_zh": "电源与充电器", "risk_category": "electronics", "selection_tags": ["fcc", "battery", "safety"]},
            {"id": "lighting", "label": "LED & Lighting", "label_zh": "LED 与照明", "risk_category": "electronics", "selection_tags": ["certification", "home", "energy"]},
        ],
    },
    {
        "id": "home_kitchen",
        "label": "Home & Kitchen",
        "label_zh": "家居与厨房",
        "risk_category": "home",
        "selection_tags": ["daily_use", "design", "supply_rich"],
        "children": [
            {"id": "kitchen_dining", "label": "Kitchen & Dining", "label_zh": "厨房与餐厨", "risk_category": "kitchen", "selection_tags": ["food_contact", "repeat_purchase", "supply_rich"]},
            {"id": "bath", "label": "Bath", "label_zh": "卫浴", "risk_category": "home", "selection_tags": ["home", "material", "daily_use"]},
            {"id": "bedding", "label": "Bedding", "label_zh": "床上用品", "risk_category": "home", "selection_tags": ["textile", "size_variant", "comfort"]},
            {"id": "cleaning_supplies", "label": "Cleaning Supplies", "label_zh": "清洁用品", "risk_category": "home", "selection_tags": ["consumable", "repeat_purchase", "chemical_claims"]},
            {"id": "event_party_supplies", "label": "Event & Party Supplies", "label_zh": "活动与派对用品", "risk_category": "home", "selection_tags": ["seasonal", "gift", "low_price"]},
            {"id": "furniture", "label": "Furniture", "label_zh": "家具", "risk_category": "home", "selection_tags": ["oversize", "logistics", "assembly"]},
            {"id": "heating_cooling_air", "label": "Heating, Cooling & Air Quality", "label_zh": "供暖制冷与空气质量", "risk_category": "electronics", "selection_tags": ["certification", "electronics", "seasonal"]},
            {"id": "home_decor", "label": "Home Decor Products", "label_zh": "家居装饰", "risk_category": "home", "selection_tags": ["design", "style_driven", "gift"]},
            {"id": "irons_steamers", "label": "Irons & Steamers", "label_zh": "熨斗与蒸汽挂烫", "risk_category": "electronics", "selection_tags": ["certification", "safety", "appliance"]},
            {"id": "kids_home_store", "label": "Kids' Home Store", "label_zh": "儿童家居用品", "risk_category": "baby", "selection_tags": ["children", "safety", "home"]},
            {"id": "storage_organization", "label": "Storage & Organization", "label_zh": "收纳与整理", "risk_category": "home", "selection_tags": ["organization", "supply_rich", "low_risk"]},
        ],
    },
    {
        "id": "toys_games",
        "label": "Toys & Games",
        "label_zh": "玩具与游戏",
        "risk_category": "toys",
        "selection_tags": ["children", "certification", "seasonal"],
        "children": [
            {"id": "baby_toddler_toys", "label": "Baby & Toddler Toys", "label_zh": "婴幼儿玩具", "risk_category": "baby", "selection_tags": ["children", "cpsia", "high_safety"]},
            {"id": "learning_toys", "label": "Learning & Education", "label_zh": "益智与教育玩具", "risk_category": "toys", "selection_tags": ["education", "children", "gift"]},
            {"id": "outdoor_play", "label": "Outdoor Play", "label_zh": "户外玩具", "risk_category": "toys", "selection_tags": ["outdoor", "seasonal", "safety"]},
        ],
    },
    {
        "id": "baby",
        "label": "Baby Products",
        "label_zh": "母婴用品",
        "risk_category": "baby",
        "selection_tags": ["high_safety", "certification", "repeat_purchase"],
        "children": [
            {"id": "feeding", "label": "Feeding", "label_zh": "喂养用品", "risk_category": "baby", "selection_tags": ["food_contact", "baby", "repeat_purchase"]},
            {"id": "baby_safety", "label": "Baby Safety", "label_zh": "婴儿安全防护", "risk_category": "baby", "selection_tags": ["high_safety", "liability", "certification"]},
            {"id": "diapering", "label": "Diapering", "label_zh": "尿布与护理", "risk_category": "baby", "selection_tags": ["consumable", "repeat_purchase", "sensitive"]},
        ],
    },
    {
        "id": "beauty_health",
        "label": "Beauty & Health",
        "label_zh": "美妆与健康",
        "risk_category": "beauty",
        "selection_tags": ["claims_sensitive", "repeat_purchase", "compliance"],
        "children": [
            {"id": "skin_care", "label": "Skin Care", "label_zh": "护肤", "risk_category": "beauty", "selection_tags": ["claims_sensitive", "ingredient", "repeat_purchase"]},
            {"id": "hair_care", "label": "Hair Care", "label_zh": "美发护发", "risk_category": "beauty", "selection_tags": ["beauty", "repeat_purchase", "claims_sensitive"]},
            {"id": "personal_care_appliances", "label": "Personal Care Appliances", "label_zh": "个护电器", "risk_category": "electronics", "selection_tags": ["electronics", "beauty", "certification"]},
            {"id": "medical_supplies", "label": "Medical Supplies", "label_zh": "医疗用品", "risk_category": "health", "selection_tags": ["medical", "high_compliance", "restricted"]},
            {"id": "supplements", "label": "Supplements", "label_zh": "膳食补充剂", "risk_category": "health", "selection_tags": ["ingestible", "high_compliance", "claims_sensitive"]},
        ],
    },
    {
        "id": "sports_outdoors",
        "label": "Sports & Outdoors",
        "label_zh": "运动与户外",
        "risk_category": "sports",
        "selection_tags": ["outdoor", "seasonal", "durability"],
        "children": [
            {"id": "fitness", "label": "Exercise & Fitness", "label_zh": "健身训练", "risk_category": "sports", "selection_tags": ["fitness", "durability", "standardized"]},
            {"id": "outdoor_recreation", "label": "Outdoor Recreation", "label_zh": "户外休闲", "risk_category": "sports", "selection_tags": ["outdoor", "seasonal", "logistics"]},
            {"id": "water_sports", "label": "Water Sports", "label_zh": "水上运动", "risk_category": "sports", "selection_tags": ["seasonal", "safety", "outdoor"]},
        ],
    },
    {
        "id": "pet_supplies",
        "label": "Pet Supplies",
        "label_zh": "宠物用品",
        "risk_category": "pet_supplies",
        "selection_tags": ["repeat_purchase", "pet", "emotional_purchase"],
        "children": [
            {"id": "dog_supplies", "label": "Dog Supplies", "label_zh": "狗用品", "risk_category": "pet_supplies", "selection_tags": ["pet", "durability", "repeat_purchase"]},
            {"id": "cat_supplies", "label": "Cat Supplies", "label_zh": "猫用品", "risk_category": "pet_supplies", "selection_tags": ["pet", "home", "repeat_purchase"]},
            {"id": "pet_food", "label": "Pet Food", "label_zh": "宠物食品", "risk_category": "pet_food", "selection_tags": ["ingestible", "high_compliance", "repeat_purchase"]},
        ],
    },
    {
        "id": "office_products",
        "label": "Office Products",
        "label_zh": "办公用品",
        "risk_category": "office",
        "selection_tags": ["b2b", "organization", "low_risk"],
        "children": [
            {"id": "office_supplies", "label": "Office Supplies", "label_zh": "办公耗材", "risk_category": "office", "selection_tags": ["b2b", "consumable", "low_risk"]},
            {"id": "desk_accessories", "label": "Desk Accessories", "label_zh": "桌面配件", "risk_category": "office", "selection_tags": ["organization", "design", "low_risk"]},
        ],
    },
    {
        "id": "clothing",
        "label": "Clothing, Shoes & Jewelry",
        "label_zh": "服装鞋靴与珠宝",
        "risk_category": "clothing",
        "selection_tags": ["size_variant", "fashion", "returns"],
        "children": [
            {"id": "apparel", "label": "Apparel", "label_zh": "服装", "risk_category": "clothing", "selection_tags": ["size_variant", "fashion", "returns"]},
            {"id": "jewelry", "label": "Jewelry", "label_zh": "珠宝首饰", "risk_category": "jewelry", "selection_tags": ["material", "fashion", "claims_sensitive"]},
            {"id": "shoes", "label": "Shoes", "label_zh": "鞋靴", "risk_category": "clothing", "selection_tags": ["size_variant", "returns", "fashion"]},
        ],
    },
    {
        "id": "automotive",
        "label": "Automotive",
        "label_zh": "汽车用品",
        "risk_category": "automotive",
        "selection_tags": ["fitment", "safety", "model_variant"],
        "children": [
            {"id": "car_electronics", "label": "Car Electronics", "label_zh": "车载电子", "risk_category": "electronics", "selection_tags": ["electronics", "fitment", "certification"]},
            {"id": "car_care", "label": "Car Care", "label_zh": "汽车清洁养护", "risk_category": "automotive", "selection_tags": ["chemical_claims", "repeat_purchase", "automotive"]},
            {"id": "replacement_parts", "label": "Replacement Parts", "label_zh": "替换零部件", "risk_category": "automotive", "selection_tags": ["fitment", "liability", "model_variant"]},
        ],
    },
    {
        "id": "tools_home_improvement",
        "label": "Tools & Home Improvement",
        "label_zh": "工具与家装",
        "risk_category": "tools",
        "selection_tags": ["durability", "safety", "b2b"],
        "children": [
            {"id": "power_tools", "label": "Power Tools", "label_zh": "电动工具", "risk_category": "tools", "selection_tags": ["battery", "safety", "certification"]},
            {"id": "hand_tools", "label": "Hand Tools", "label_zh": "手动工具", "risk_category": "tools", "selection_tags": ["durability", "b2b", "low_electronics"]},
            {"id": "safety_security", "label": "Safety & Security", "label_zh": "安全与安防", "risk_category": "home", "selection_tags": ["safety", "liability", "home"]},
        ],
    },
    {
        "id": "grocery_gourmet",
        "label": "Grocery & Gourmet Food",
        "label_zh": "食品杂货",
        "risk_category": "food",
        "selection_tags": ["ingestible", "high_compliance", "repeat_purchase"],
        "children": [
            {"id": "snack_foods", "label": "Snack Foods", "label_zh": "零食", "risk_category": "food", "selection_tags": ["ingestible", "repeat_purchase", "high_compliance"]},
            {"id": "beverages", "label": "Beverages", "label_zh": "饮料", "risk_category": "food", "selection_tags": ["ingestible", "logistics", "high_compliance"]},
        ],
    },
]


ALIASES = {
    "electronics": ["electronics", "electronic", "wireless", "bluetooth", "charger", "usb", "led", "phone", "earbuds", "电子"],
    "kitchen": ["kitchen", "kitchen & dining", "cook", "food contact", "blender", "bottle", "utensil", "厨房"],
    "home": ["home", "decor", "storage", "bedding", "furniture", "household", "家居"],
    "toys": ["toy", "toys", "games", "玩具"],
    "baby": ["baby", "toddler", "infant", "kids feeding", "婴儿", "母婴"],
    "beauty": ["beauty", "cosmetic", "skin care", "hair", "makeup", "美容"],
    "health": ["health", "medical", "supplement", "personal care", "wellness"],
    "sports": ["sports", "outdoor", "fitness", "yoga", "camping", "运动"],
    "pet_supplies": ["pet", "dog", "cat", "pet supplies", "宠物"],
    "pet_food": ["pet food", "dog food", "cat food", "treat"],
    "office": ["office", "desk", "stationery", "办公"],
    "clothing": ["clothing", "apparel", "shoes", "fashion", "服装"],
    "jewelry": ["jewelry", "necklace", "ring", "earring"],
    "automotive": ["automotive", "car", "vehicle", "auto"],
    "tools": ["tool", "tools", "home improvement", "power tool"],
    "food": ["grocery", "food", "snack", "beverage", "食品", "零食"],
}


def resolve_amazon_category(category: str, title: str = "") -> dict:
    raw = str(category or "").strip()
    haystack = f"{raw} {title or ''}".lower()

    exact = _find_node(raw)
    if exact:
        return _context(raw, exact, "exact")

    for risk_category, aliases in ALIASES.items():
        if any(alias in haystack for alias in aliases):
            node = _find_node_by_risk_category(risk_category)
            return _context(raw, node, "alias", risk_category)

    return {
        "input_category": raw,
        "amazon_category_id": "general",
        "amazon_category_label": "General Merchandise",
        "amazon_category_label_zh": "通用商品",
        "amazon_category_path": ["General Merchandise"],
        "amazon_category_path_zh": ["通用商品"],
        "risk_category": "general",
        "selection_tags": ["general"],
        "match_type": "fallback",
    }


def flatten_category_options() -> list[dict]:
    options = []
    for parent in AMAZON_CATEGORY_TREE:
        options.append({
            "id": parent["id"],
            "label": parent["label"],
            "label_zh": parent.get("label_zh", parent["label"]),
            "path": [parent["label"]],
            "path_zh": [parent.get("label_zh", parent["label"])],
            "risk_category": parent["risk_category"],
            "level": 1,
            "parent_id": None,
            "selection_tags": parent.get("selection_tags", []),
        })
        for child in parent.get("children", []):
            options.append({
                "id": child["id"],
                "label": child["label"],
                "label_zh": child.get("label_zh", child["label"]),
                "path": [parent["label"], child["label"]],
                "path_zh": [parent.get("label_zh", parent["label"]), child.get("label_zh", child["label"])],
                "risk_category": child["risk_category"],
                "level": 2,
                "parent_id": parent["id"],
                "selection_tags": sorted(set(parent.get("selection_tags", []) + child.get("selection_tags", []))),
            })
    return options


def category_tree_options() -> list[dict]:
    tree = []
    for parent in AMAZON_CATEGORY_TREE:
        tree.append({
            "id": parent["id"],
            "label": parent["label"],
            "label_zh": parent.get("label_zh", parent["label"]),
            "path": [parent["label"]],
            "path_zh": [parent.get("label_zh", parent["label"])],
            "risk_category": parent["risk_category"],
            "selection_tags": parent.get("selection_tags", []),
            "children": [
                {
                    "id": child["id"],
                    "label": child["label"],
                    "label_zh": child.get("label_zh", child["label"]),
                    "path": [parent["label"], child["label"]],
                    "path_zh": [parent.get("label_zh", parent["label"]), child.get("label_zh", child["label"])],
                    "risk_category": child["risk_category"],
                    "selection_tags": sorted(set(parent.get("selection_tags", []) + child.get("selection_tags", []))),
                }
                for child in parent.get("children", [])
            ],
        })
    return tree


def normalize_cost_category(category: str, title: str = "") -> str:
    """把 Amazon 多级类目 ID 映射到成本/佣金引擎的稳定品类。"""
    ctx = resolve_amazon_category(category, title)
    category_id = ctx.get("amazon_category_id") or ""
    risk_category = ctx.get("risk_category") or "general"
    if category_id == "shoes":
        return "shoes"
    if risk_category in {"pet_supplies", "pet_food"}:
        return "pet"
    if risk_category == "food":
        return "food"
    if risk_category in {
        "electronics", "beauty", "clothing", "home", "sports", "baby",
        "health", "kitchen", "office", "tools", "jewelry", "automotive",
        "toys",
    }:
        return risk_category
    return "general"


def _find_node(value: str) -> Optional[dict]:
    text = str(value or "").strip().lower()
    if not text:
        return None
    for parent in AMAZON_CATEGORY_TREE:
        parent_terms = {parent["id"].lower(), parent["label"].lower(), parent.get("label_zh", "").lower(), parent["risk_category"].lower()}
        if text in parent_terms:
            return {**parent, "path": [parent["label"]]}
        for child in parent.get("children", []):
            child_terms = {child["id"].lower(), child["label"].lower(), child.get("label_zh", "").lower(), child["risk_category"].lower()}
            if text in child_terms:
                return {
                    **child,
                    "path": [parent["label"], child["label"]],
                    "path_zh": [parent.get("label_zh", parent["label"]), child.get("label_zh", child["label"])],
                    "selection_tags": sorted(set(parent.get("selection_tags", []) + child.get("selection_tags", []))),
                }
    return None


def _find_node_by_risk_category(risk_category: str) -> dict:
    for parent in AMAZON_CATEGORY_TREE:
        if parent["risk_category"] == risk_category:
            return {**parent, "path": [parent["label"]]}
        for child in parent.get("children", []):
            if child["risk_category"] == risk_category:
                return {**child, "path": [parent["label"], child["label"]]}
    return {"id": risk_category, "label": risk_category, "risk_category": risk_category, "path": [risk_category]}


def _context(raw: str, node: dict, match_type: str, risk_category: Optional[str] = None) -> dict:
    return {
        "input_category": raw,
        "amazon_category_id": node.get("id"),
        "amazon_category_label": node.get("label"),
        "amazon_category_label_zh": node.get("label_zh", node.get("label")),
        "amazon_category_path": node.get("path") or [node.get("label")],
        "amazon_category_path_zh": node.get("path_zh") or [node.get("label_zh", node.get("label"))],
        "risk_category": risk_category or node.get("risk_category", "general"),
        "selection_tags": node.get("selection_tags", []),
        "match_type": match_type,
    }
