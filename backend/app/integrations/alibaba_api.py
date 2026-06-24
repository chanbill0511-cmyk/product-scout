"""阿里国际站 (Alibaba.com) API 客户端

支持：
- 产品搜索：按关键词搜索阿里国际站供应商产品
- 供应商详情：获取供应商资质、认证、交易记录
- Phase 1: 模拟数据（覆盖 12 个品类）
- Phase 2: 接入阿里国际站 Open API (需要 API Key)
"""
import httpx
from typing import Optional
from datetime import datetime, timedelta


# 阿里国际站 URL
ALIBABA_API_BASE = "https://api.alibaba.com/openapi"
ALIBABA_SEARCH_URL = "https://www.alibaba.com/products"

# 品类映射（中文 → 英文）
CATEGORY_MAP = {
    "kitchen": "Home & Garden > Kitchen & Dining",
    "electronics": "Consumer Electronics",
    "sports": "Sports & Entertainment",
    "home": "Home & Garden",
    "baby": "Mother & Kids > Baby",
    "pet_supplies": "Pet Supplies",
    "office": "Office & School Supplies",
    "garden": "Home & Garden > Garden",
    "beauty": "Beauty & Personal Care",
}

# 模拟阿里国际站供应商数据（USD 价格，FOB 条款）
_ALIBABA_SUPPLIERS = {
    "portable blender": [
        {"name": "Shenzhen BlendTech Co., Ltd", "price_min": 4.5, "price_max": 7.5, "moq": 500, "rating": 4.7, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "95%", "annual_revenue": "$5M-$10M"},
        {"name": "Guangzhou Home Appliance Factory", "price_min": 3.8, "price_max": 6.2, "moq": 1000, "rating": 4.3, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "88%", "annual_revenue": "$2M-$5M"},
    ],
    "led desk lamp": [
        {"name": "Zhongshan Lighting Co., Ltd", "price_min": 2.5, "price_max": 5.5, "moq": 200, "rating": 4.6, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "92%", "annual_revenue": "$10M+"},
        {"name": "Shenzhen Smart Lighting Tech", "price_min": 6.0, "price_max": 9.5, "moq": 100, "rating": 4.8, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "97%", "annual_revenue": "$5M-$10M"},
    ],
    "yoga mat": [
        {"name": "Xiamen Sports Equipment Co.", "price_min": 2.0, "price_max": 4.5, "moq": 500, "rating": 4.5, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "90%", "annual_revenue": "$3M-$5M"},
        {"name": "Ningbo Fitness Gear Ltd", "price_min": 3.5, "price_max": 6.0, "moq": 300, "rating": 4.6, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "93%", "annual_revenue": "$5M-$10M"},
    ],
    "wireless earbuds": [
        {"name": "Shenzhen Huaqiang Electronics", "price_min": 4.0, "price_max": 8.0, "moq": 300, "rating": 4.4, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "91%", "annual_revenue": "$10M+"},
        {"name": "Dongguan Audio Tech Co.", "price_min": 3.5, "price_max": 6.5, "moq": 500, "rating": 4.2, "country": "China", "verified": True, "trade_assurance": False, "response_rate": "85%", "annual_revenue": "$2M-$5M"},
    ],
    "dog toys": [
        {"name": "Wenzhou Pet Products Factory", "price_min": 0.5, "price_max": 1.5, "moq": 500, "rating": 4.3, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "89%", "annual_revenue": "$1M-$2M"},
        {"name": "Ningbo Pet Tech Co.", "price_min": 0.8, "price_max": 2.0, "moq": 300, "rating": 4.5, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "94%", "annual_revenue": "$2M-$5M"},
    ],
    "phone case": [
        {"name": "Shenzhen Huaqiangbei Accessories", "price_min": 0.3, "price_max": 1.2, "moq": 200, "rating": 4.0, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "87%", "annual_revenue": "$10M+"},
        {"name": "Guangzhou Digital Factory", "price_min": 0.4, "price_max": 1.5, "moq": 300, "rating": 4.2, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "90%", "annual_revenue": "$5M-$10M"},
    ],
    "resistance bands": [
        {"name": "Xiamen Sports Factory", "price_min": 0.8, "price_max": 2.5, "moq": 300, "rating": 4.4, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "92%", "annual_revenue": "$2M-$5M"},
    ],
    "water bottle": [
        {"name": "Yongkang Cup Co., Ltd", "price_min": 0.8, "price_max": 2.0, "moq": 500, "rating": 4.5, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "93%", "annual_revenue": "$5M-$10M"},
        {"name": "Taizhou Plastic Factory", "price_min": 0.5, "price_max": 1.2, "moq": 1000, "rating": 4.0, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "84%", "annual_revenue": "$1M-$2M"},
    ],
    "wall art": [
        {"name": "Yiwu Decorative Art Factory", "price_min": 1.5, "price_max": 4.0, "moq": 50, "rating": 4.3, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "88%", "annual_revenue": "$1M-$2M"},
        {"name": "Shenzhen Digital Print Co.", "price_min": 3.0, "price_max": 6.0, "moq": 100, "rating": 4.5, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "91%", "annual_revenue": "$2M-$5M"},
    ],
    "silicone utensils": [
        {"name": "Yangjiang Kitchenware Co.", "price_min": 1.5, "price_max": 3.0, "moq": 300, "rating": 4.6, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "94%", "annual_revenue": "$3M-$5M"},
    ],
    "baby bibs": [
        {"name": "Shantou Baby Products Ltd", "price_min": 0.5, "price_max": 1.0, "moq": 500, "rating": 4.4, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "90%", "annual_revenue": "$2M-$5M"},
    ],
    "office chair cushion": [
        {"name": "Anji Chair Industry Co.", "price_min": 3.0, "price_max": 5.5, "moq": 200, "rating": 4.5, "country": "China", "verified": True, "trade_assurance": True, "response_rate": "92%", "annual_revenue": "$5M-$10M"},
    ],
}


class AlibabaAPIClient:
    """阿里国际站 API 客户端"""

    def __init__(self, api_key: Optional[str] = None, api_secret: Optional[str] = None):
        self.api_key = api_key
        self.api_secret = api_secret
        self._client: Optional[httpx.AsyncClient] = None
        self._cache: dict = {}
        self._cache_ttl = timedelta(hours=24)

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=15.0)
        return self._client

    async def search_products(
        self,
        keyword: str,
        category: str = "",
        page_size: int = 10,
    ) -> list[dict]:
        """搜索阿里国际站产品"""
        # 尝试模糊匹配
        suppliers = self._match_suppliers(keyword)

        if not suppliers:
            suppliers = self._generate_mock(keyword)

        results = []
        for s in suppliers[:page_size]:
            results.append({
                "supplier_name": s["name"],
                "price_min_usd": s["price_min"],
                "price_max_usd": s["price_max"],
                "moq": s["moq"],
                "rating": s["rating"],
                "country": s["country"],
                "verified": s["verified"],
                "trade_assurance": s["trade_assurance"],
                "response_rate": s["response_rate"],
                "annual_revenue": s["annual_revenue"],
                "source": "alibaba.com",
                "category": CATEGORY_MAP.get(category, "General"),
            })

        return results

    async def get_supplier_detail(self, supplier_name: str) -> Optional[dict]:
        """获取供应商详情"""
        for keyword, suppliers in _ALIBABA_SUPPLIERS.items():
            for s in suppliers:
                if s["name"] == supplier_name:
                    return {
                        **s,
                        "established_year": 2010 + (hash(supplier_name) % 13),
                        "employees": 50 + (hash(supplier_name) % 200),
                        "certifications": ["ISO 9001", "BSCI", "CE", "FDA"],
                        "export_markets": ["North America", "Europe", "Southeast Asia"],
                        "production_capacity": "50,000 units/month",
                        "oem_capability": True,
                        "sample_available": True,
                        "lead_time": "15-25 days",
                    }
        return None

    def _match_suppliers(self, keyword: str) -> list[dict]:
        """关键词匹配供应商"""
        kw = keyword.lower()

        # 精确匹配
        if kw in _ALIBABA_SUPPLIERS:
            return _ALIBABA_SUPPLIERS[kw]

        # 模糊匹配
        for k, v in _ALIBABA_SUPPLIERS.items():
            if k in kw or kw in k:
                return v

        return []

    def _generate_mock(self, keyword: str) -> list[dict]:
        """生成模拟供应商"""
        import hashlib
        seed = int(hashlib.md5(keyword.encode()).hexdigest()[:8], 16) % 100

        return [
            {
                "name": f"{keyword.title()} Supplier A",
                "price_min": round(2.0 + seed * 0.05, 2),
                "price_max": round(4.0 + seed * 0.08, 2),
                "moq": 200 + seed * 10,
                "rating": round(4.0 + seed / 100, 1),
                "country": "China",
                "verified": seed % 3 != 0,
                "trade_assurance": seed % 2 == 0,
                "response_rate": f"{80 + seed % 20}%",
                "annual_revenue": "$1M-$5M" if seed < 50 else "$5M-$10M",
            },
            {
                "name": f"{keyword.title()} Supplier B",
                "price_min": round(1.5 + seed * 0.04, 2),
                "price_max": round(3.5 + seed * 0.06, 2),
                "moq": 300 + seed * 10,
                "rating": round(3.8 + seed / 120, 1),
                "country": "China",
                "verified": True,
                "trade_assurance": True,
                "response_rate": f"{85 + seed % 15}%",
                "annual_revenue": "$2M-$5M",
            },
        ]


# 全局单例
alibaba_api = AlibabaAPIClient()