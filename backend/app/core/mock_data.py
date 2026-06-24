"""统一模拟数据模块 — 所有 API 共享同一份产品数据，避免重复定义"""
import logging
from typing import Optional

logger = logging.getLogger("productscout.mock_data")

MOCK_PRODUCTS = {
    "B0ABC123": {"asin": "B0ABC123", "title": "Portable Blender USB Rechargeable", "brand": "BlendPro", "category": "kitchen", "price": 29.99, "rating": 4.3, "review_count": 1245, "bsr_rank": 450, "image_url": ""},
    "B0DEF456": {"asin": "B0DEF456", "title": "LED Desk Lamp with Wireless Charger", "brand": "BrightHome", "category": "home", "price": 39.99, "rating": 4.5, "review_count": 876, "bsr_rank": 820, "image_url": ""},
    "B0GHI789": {"asin": "B0GHI789", "title": "Wireless Earbuds Bluetooth 5.3", "brand": "SoundWave", "category": "electronics", "price": 24.99, "rating": 4.1, "review_count": 3420, "bsr_rank": 120, "image_url": ""},
    "B0JKL012": {"asin": "B0JKL012", "title": "Yoga Mat Non-Slip 6mm", "brand": "FlexFit", "category": "sports", "price": 19.99, "rating": 4.6, "review_count": 2100, "bsr_rank": 350, "image_url": ""},
    "B0MNO345": {"asin": "B0MNO345", "title": "Silicone Kitchen Utensils Set", "brand": "CookMaster", "category": "kitchen", "price": 15.99, "rating": 4.4, "review_count": 567, "bsr_rank": 980, "image_url": ""},
    "B0PQR678": {"asin": "B0PQR678", "title": "Dog Toys Interactive Puzzle", "brand": "PetJoy", "category": "pet_supplies", "price": 12.99, "rating": 4.2, "review_count": 1980, "bsr_rank": 280, "image_url": ""},
    "B0STU901": {"asin": "B0STU901", "title": "Phone Case Magnetic for iPhone", "brand": "CasePro", "category": "electronics", "price": 9.99, "rating": 4.0, "review_count": 5600, "bsr_rank": 65, "image_url": ""},
    "B0VWX234": {"asin": "B0VWX234", "title": "Resistance Bands Set with Handles", "brand": "PowerFit", "category": "sports", "price": 22.99, "rating": 4.5, "review_count": 890, "bsr_rank": 520, "image_url": ""},
    "B0YZA567": {"asin": "B0YZA567", "title": "Water Bottle 32oz Insulated", "brand": "HydroMax", "category": "sports", "price": 18.99, "rating": 4.7, "review_count": 4500, "bsr_rank": 180, "image_url": ""},
    "B0BCD890": {"asin": "B0BCD890", "title": "Wall Art Canvas Prints Set of 3", "brand": "ArtVibe", "category": "home", "price": 34.99, "rating": 4.3, "review_count": 320, "bsr_rank": 1500, "image_url": ""},
    "B0EFG123": {"asin": "B0EFG123", "title": "Baby Bibs Silicone Waterproof", "brand": "TinyCare", "category": "baby", "price": 8.99, "rating": 4.4, "review_count": 670, "bsr_rank": 1100, "image_url": ""},
    "B0HIJ456": {"asin": "B0HIJ456", "title": "Office Chair Cushion Memory Foam", "brand": "DeskComfort", "category": "office", "price": 25.99, "rating": 4.1, "review_count": 430, "bsr_rank": 2100, "image_url": ""},
}


def get_mock_product(asin: str) -> Optional[dict]:
    """通过 ASIN 精确匹配"""
    return MOCK_PRODUCTS.get(asin)


def get_mock_product_fuzzy(query: str) -> Optional[dict]:
    """模糊匹配 — 按 ASIN、标题、品类搜索"""
    # 精确匹配
    if query in MOCK_PRODUCTS:
        return MOCK_PRODUCTS[query]
    # 模糊匹配
    q_lower = query.lower()
    for product in MOCK_PRODUCTS.values():
        if q_lower in product["title"].lower() or q_lower in product["category"].lower():
            return product
    return None


def get_mock_products_by_category(category: str) -> list:
    """按品类筛选"""
    if category == "all":
        return list(MOCK_PRODUCTS.values())
    return [p for p in MOCK_PRODUCTS.values() if p["category"] == category]


def get_mock_search_results(keyword: str, limit: int = 12) -> list:
    """按关键词搜索"""
    kw_lower = keyword.lower()
    results = []
    for product in MOCK_PRODUCTS.values():
        if kw_lower in product["title"].lower() or kw_lower in product["category"].lower():
            results.append(dict(product))
    if not results:
        # 无匹配时返回全部作为兜底
        results = [dict(p) for p in list(MOCK_PRODUCTS.values())[:limit]]
    return results[:limit]