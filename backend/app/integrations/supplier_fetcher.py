"""1688 / 阿里国际站供应链采集框架

模块化设计：
- supplier_fetcher.py: 供应商数据获取（真实爬虫 + 模拟数据降级）
- scraper_1688_client.py: 独立爬虫服务 API 客户端
- alibaba_fetcher.py: 阿里国际站数据获取

v2.0: 支持连接独立 1688 Scraper 微服务获取真实数据，
      正式查询返回采集状态，内置样例保留在同步演示入口。
"""
import json
import logging
import math
import unicodedata
from dataclasses import dataclass, field
from typing import List, Optional
from enum import Enum

from app.services.supplier_quote import listing_currency

logger = logging.getLogger(__name__)


class Platform(str, Enum):
    ALIBABA_1688 = "1688"
    ALIBABA_COM = "alibaba"


@dataclass
class SupplierResult:
    """供应商搜索结果"""
    platform: str
    name: str
    price_min: Optional[float]       # 最低批发价 (RMB)
    price_max: Optional[float]       # 最高批发价 (RMB)
    price_unit: str = ""   # 计价单位
    moq: Optional[int] = 0           # 最小起订量
    rating: float = 0.0    # 评分
    monthly_sales: Optional[int] = 0 # 月成交量
    sales_amount: float = 0.0  # v5.2: 30天成交额 (RMB)
    repurchase_rate: float = 0.0  # v5.2: 复购率
    location: str = ""     # 所在地
    years_in_business: Optional[int] = None  # 未取得与明确0分开
    certifications: list = field(default_factory=list)  # v5.2: 认证列表
    supports_oem: bool = False
    supports_sample: bool = False
    is_gold_supplier: bool = False  # v5.2: 实力商家
    is_verified: bool = False  # v5.2: 认证企业
    is_factory: bool = False  # v5.2: 是否工厂
    product_url: str = ""
    image_url: str = ""
    supplier_store_url: str = ""  # v5.4: 供应商店铺直达链接
    description: str = ""
    detail_images: list = field(default_factory=list)
    price_tiers: list = field(default_factory=list)
    quote_evidence: dict = field(default_factory=dict)
    specs: list = field(default_factory=list)
    stock: Optional[int] = None
    detail_enrichment: dict = field(default_factory=dict)
    offer_id: Optional[str] = None
    sales_volume: Optional[int] = None
    years_evidence: Optional[dict] = None


@dataclass
class SupplySearchResult:
    """供应链搜索结果"""
    keyword: str
    platform: str
    total_results: Optional[int]
    suppliers: List[SupplierResult]
    price_range: tuple = (0, 0)  # (min, max) RMB
    avg_price: Optional[float] = 0.0
    avg_moq: Optional[float] = 0.0
    avg_rating: float = 0.0
    data_quality: dict = field(default_factory=dict)
    crawl_status: dict = field(default_factory=dict)
    pages_fetched: int = 1
    snapshot_diff: dict = field(default_factory=dict)


# 增强版模拟数据（覆盖更多品类）
_MOCK_1688_DATA = {
    "portable blender": SupplySearchResult(
        keyword="portable blender", platform="1688", total_results=1250,
        price_range=(35, 85), avg_price=52.0, avg_moq=600, avg_rating=4.5,
        suppliers=[
            SupplierResult("1688", "深圳博创电器有限公司", 42, 55, "个", 500, 4.8, 2500, "深圳", 8, True, True, "", "", "便携榨汁机 OEM/ODM"),
            SupplierResult("1688", "义乌市优品电子厂", 35, 48, "个", 1000, 4.5, 1200, "义乌", 5, False, True, "", "", "USB充电榨汁杯"),
            SupplierResult("1688", "广州恒达电器制造", 48, 65, "个", 300, 4.6, 1800, "广州", 10, True, True, "", "", "高品质便携搅拌机"),
            SupplierResult("1688", "中山市小家电制造", 38, 52, "个", 800, 4.3, 900, "中山", 4, False, True, "", "", "迷你果汁机批发"),
            SupplierResult("1688", "宁波厨电科技", 55, 72, "个", 500, 4.7, 1500, "宁波", 12, True, True, "", "", "出口级便携料理机"),
        ],
    ),
    "led desk lamp": SupplySearchResult(
        keyword="led desk lamp", platform="1688", total_results=2800,
        price_range=(18, 120), avg_price=45.0, avg_moq=300, avg_rating=4.4,
        suppliers=[
            SupplierResult("1688", "中山市灯饰有限公司", 22, 38, "台", 200, 4.6, 3500, "中山", 15, True, True, "", "", "LED护眼台灯"),
            SupplierResult("1688", "佛山照明科技", 18, 28, "台", 500, 4.4, 2200, "佛山", 8, False, True, "", "", "USB充电台灯"),
            SupplierResult("1688", "深圳智能照明", 45, 65, "台", 100, 4.8, 1800, "深圳", 6, True, True, "", "", "智能感应台灯"),
            SupplierResult("1688", "宁波光电制造", 30, 42, "台", 300, 4.5, 1200, "宁波", 10, True, True, "", "", "出口品质LED台灯"),
        ],
    ),
    "yoga mat": SupplySearchResult(
        keyword="yoga mat", platform="1688", total_results=1800,
        price_range=(12, 55), avg_price=28.0, avg_moq=500, avg_rating=4.3,
        suppliers=[
            SupplierResult("1688", "厦门运动器材有限公司", 15, 25, "张", 500, 4.7, 3200, "厦门", 12, True, True, "", "", "TPE瑜伽垫"),
            SupplierResult("1688", "义乌体育用品厂", 12, 18, "张", 1000, 4.2, 1500, "义乌", 5, False, True, "", "", "NBR瑜伽垫"),
            SupplierResult("1688", "宁波健身器材制造", 22, 35, "张", 300, 4.6, 2000, "宁波", 9, True, True, "", "", "天然橡胶瑜伽垫"),
            SupplierResult("1688", "广州运动用品", 18, 28, "张", 800, 4.4, 1100, "广州", 6, False, True, "", "", "加厚防滑瑜伽垫"),
        ],
    ),
    "wireless earbuds": SupplySearchResult(
        keyword="wireless earbuds", platform="1688", total_results=3200,
        price_range=(25, 180), avg_price=65.0, avg_moq=200, avg_rating=4.2,
        suppliers=[
            SupplierResult("1688", "深圳华强电子科技", 35, 55, "副", 300, 4.6, 5000, "深圳", 8, True, True, "", "", "蓝牙5.3无线耳机"),
            SupplierResult("1688", "东莞宇通电子", 28, 42, "副", 500, 4.3, 2800, "东莞", 6, True, True, "", "", "TWS无线耳机"),
            SupplierResult("1688", "广州惠科电子", 45, 68, "副", 200, 4.5, 2200, "广州", 10, True, True, "", "", "ANC降噪耳机"),
        ],
    ),
    "dog toys": SupplySearchResult(
        keyword="dog toys", platform="1688", total_results=950,
        price_range=(3, 25), avg_price=8.0, avg_moq=500, avg_rating=4.1,
        suppliers=[
            SupplierResult("1688", "温州宠物用品有限公司", 3, 8, "个", 500, 4.4, 1800, "温州", 7, True, True, "", "", "硅胶宠物玩具"),
            SupplierResult("1688", "临沂宠物制品厂", 2.5, 5, "个", 1000, 4.0, 1200, "临沂", 4, False, True, "", "", "橡胶狗玩具"),
            SupplierResult("1688", "宁波宠物科技", 6, 12, "个", 300, 4.5, 1500, "宁波", 9, True, True, "", "", "益智宠物玩具"),
        ],
    ),
    "phone case": SupplySearchResult(
        keyword="phone case", platform="1688", total_results=15000,
        price_range=(1.5, 15), avg_price=5.0, avg_moq=200, avg_rating=4.0,
        suppliers=[
            SupplierResult("1688", "深圳华强北手机配件", 1.5, 3.5, "个", 200, 4.1, 8000, "深圳", 5, False, True, "", "", "TPU手机壳"),
            SupplierResult("1688", "广州数码配件厂", 2.5, 5.5, "个", 300, 4.3, 5000, "广州", 6, True, True, "", "", "硅胶防摔手机壳"),
        ],
    ),
    "resistance bands": SupplySearchResult(
        keyword="resistance bands", platform="1688", total_results=600,
        price_range=(5, 30), avg_price=12.0, avg_moq=300, avg_rating=4.4,
        suppliers=[
            SupplierResult("1688", "厦门运动器材", 5, 12, "条", 300, 4.5, 2500, "厦门", 8, True, True, "", "", "乳胶弹力带"),
            SupplierResult("1688", "义乌健身用品", 4, 8, "条", 500, 4.2, 1800, "义乌", 4, False, True, "", "", "TPE弹力带套装"),
        ],
    ),
    "wall art": SupplySearchResult(
        keyword="wall art", platform="1688", total_results=2200,
        price_range=(8, 60), avg_price=22.0, avg_moq=50, avg_rating=4.3,
        suppliers=[
            SupplierResult("1688", "义乌装饰画厂", 8, 18, "幅", 50, 4.4, 3000, "义乌", 6, True, True, "", "", "无框装饰画"),
            SupplierResult("1688", "深圳数字印刷", 15, 35, "幅", 100, 4.6, 2000, "深圳", 7, True, True, "", "", "定制帆布壁画"),
        ],
    ),
    "water bottle": SupplySearchResult(
        keyword="water bottle", platform="1688", total_results=3500,
        price_range=(5, 40), avg_price=15.0, avg_moq=500, avg_rating=4.3,
        suppliers=[
            SupplierResult("1688", "永康市杯业有限公司", 6, 12, "个", 500, 4.6, 4000, "永康", 10, True, True, "", "", "不锈钢保温杯"),
            SupplierResult("1688", "台州塑料制品厂", 3, 7, "个", 1000, 4.1, 2500, "台州", 5, False, True, "", "", "Tritan运动水杯"),
            SupplierResult("1688", "广州创意礼品", 8, 15, "个", 300, 4.5, 1800, "广州", 8, True, True, "", "", "定制玻璃水杯"),
        ],
    ),
    "silicone utensils": SupplySearchResult(
        keyword="silicone utensils", platform="1688", total_results=480,
        price_range=(8, 35), avg_price=18.0, avg_moq=500, avg_rating=4.4,
        suppliers=[
            SupplierResult("1688", "阳江厨房用品有限公司", 10, 18, "套", 300, 4.7, 2200, "阳江", 12, True, True, "", "", "食品级硅胶厨具套装"),
            SupplierResult("1688", "义乌厨具批发", 8, 12, "套", 800, 4.3, 1500, "义乌", 5, False, True, "", "", "硅胶锅铲套装"),
            SupplierResult("1688", "深圳家居用品", 15, 25, "套", 200, 4.6, 1800, "深圳", 9, True, True, "", "", "出口级硅胶餐具"),
        ],
    ),
    "baby bibs": SupplySearchResult(
        keyword="baby bibs", platform="1688", total_results=320,
        price_range=(3, 15), avg_price=6.5, avg_moq=500, avg_rating=4.2,
        suppliers=[
            SupplierResult("1688", "汕头婴童用品有限公司", 3.5, 6, "条", 500, 4.5, 3000, "汕头", 10, True, True, "", "", "硅胶防水围兜"),
            SupplierResult("1688", "义乌母婴用品", 2.5, 4.5, "条", 1000, 4.0, 1800, "义乌", 4, False, True, "", "", "婴儿口水巾围兜"),
            SupplierResult("1688", "广州童装制造", 5, 8, "条", 300, 4.4, 2000, "广州", 8, True, True, "", "", "食品级硅胶婴儿围兜"),
        ],
    ),
    "office chair cushion": SupplySearchResult(
        keyword="office chair cushion", platform="1688", total_results=560,
        price_range=(15, 80), avg_price=35.0, avg_moq=200, avg_rating=4.3,
        suppliers=[
            SupplierResult("1688", "安吉椅业有限公司", 18, 35, "个", 200, 4.6, 2800, "安吉", 12, True, True, "", "", "记忆棉办公坐垫"),
            SupplierResult("1688", "佛山家具制造", 15, 25, "个", 500, 4.2, 1500, "佛山", 6, False, True, "", "", "人体工学坐垫"),
            SupplierResult("1688", "广州办公用品", 28, 45, "个", 100, 4.7, 2000, "广州", 10, True, True, "", "", "凝胶散热办公坐垫"),
        ],
    ),
}


class SupplierFetcher:
    """1688 供应商数据获取器

    v2.0: 优先使用独立爬虫服务获取真实数据，不可用时降级到模拟数据。
    """

    async def search_async(self, keyword: str, platform: str = "1688", filters: dict = None, force_refresh: bool = False) -> SupplySearchResult:
        """正式搜索，保留真实采集状态及空结果。"""
        from app.integrations.scraper_1688_client import scraper_1688
        from app.services.integration_runtime_service import SCRAPER_1688, RuntimeDenied, integration_runtime

        try:
            integration_runtime.check_enabled(SCRAPER_1688)
            if not await scraper_1688.is_available():
                reason = "SCRAPER_UNAVAILABLE"
            else:
                data = await scraper_1688.search(keyword, filters=filters or {}, force_refresh=force_refresh)
                if data and data.get("products"):
                    return self._convert_scraper_result(keyword, data)
                reason = "SCRAPER_EMPTY_RESULT" if data else "SCRAPER_ERROR"
        except RuntimeDenied as exc:
            reason = exc.code
        except Exception:
            logger.warning("1688 scraper search failed")
            reason = "SCRAPER_ERROR"

        return SupplySearchResult(
            keyword=keyword, platform=platform, total_results=None, suppliers=[],
            price_range=(None, None), avg_price=None, avg_moq=None,
            data_quality={"warnings": [reason], "usable_for_recommendation": False},
            crawl_status={"status": "empty" if reason == "SCRAPER_EMPTY_RESULT" else "failed",
                          "source": "missing", "error": reason},
        )

    def search(self, keyword: str, platform: str = "1688") -> SupplySearchResult:
        """同步搜索供应商（模拟数据降级）

        当异步爬虫不可用时的兜底方案。
        """
        # 精确匹配
        if keyword.lower() in _MOCK_1688_DATA:
            return self._with_mock_quality(_MOCK_1688_DATA[keyword.lower()])

        # 模糊匹配
        for k, v in _MOCK_1688_DATA.items():
            if k in keyword.lower() or keyword.lower() in k:
                return self._with_mock_quality(v)

        # 生成默认结果
        return self._generate_mock(keyword)

    def _convert_scraper_result(self, keyword: str, data: dict) -> SupplySearchResult:
        """将爬虫服务返回的 JSON 转换为 SupplierResult 列表"""
        products = data.get("products", [])
        suppliers = []
        prices = []

        for p in products:
            currency = listing_currency(p)
            price_range = (p.get("price_range") or {}) if currency == "CNY" else {}
            price_min = _optional_number(price_range.get("min"), positive=True)
            price_max = _optional_number(price_range.get("max"), positive=True)
            moq = _optional_number(p.get("moq"), positive=True)
            sales_volume = _optional_number(p.get("sales_volume"))
            if price_min:
                prices.append(price_min)

            supplier = p.get("supplier", {})
            suppliers.append(SupplierResult(
                platform="1688",
                name=supplier.get("name", ""),
                price_min=price_min,
                price_max=price_max,
                price_unit=currency or "",
                moq=int(moq) if moq is not None else None,
                rating=supplier.get("rating") or 0,
                monthly_sales=None,
                sales_volume=int(sales_volume) if sales_volume is not None else None,
                offer_id=str(p["offer_id"]) if p.get("offer_id") is not None else None,
                sales_amount=p.get("sales_amount") or 0.0,
                repurchase_rate=p.get("repurchase_rate") or 0.0,
                location=p.get("location") or supplier.get("location", ""),
                years_in_business=_supplier_years(supplier),
                years_evidence=supplier.get("years_evidence"),
                certifications=supplier.get("certifications") or [],
                supports_oem=False,
                supports_sample=False,
                is_gold_supplier=p.get("is_gold_supplier") or False,
                is_verified=p.get("is_verified") or supplier.get("is_verified") or False,
                is_factory=p.get("is_factory") or supplier.get("is_factory") or False,
                product_url=p.get("product_url", ""),
                image_url=p.get("image_url", ""),
                detail_images=p.get("detail_images") or [],
                price_tiers=p.get("price_tiers") or [],
                quote_evidence=p.get("quote_evidence") or {},
                specs=_product_specs(p.get("specs")),
                stock=p.get("stock"),
                detail_enrichment=p.get("detail_enrichment") or {},
                supplier_store_url=p.get("supplier_store_url", ""),
                description=p.get("title", ""),
            ))

        quality = data.get("quality") or {}
        total = _optional_number(data.get("total_results")) if quality.get("total_source") in {"offer", "dom"} else None
        moqs = [s.moq for s in suppliers if s.moq is not None]
        raw_source = data.get("source")
        status = build_crawl_status(keyword, data, source=raw_source if raw_source in (
            "mock", "mock_fallback", "simulated", "missing") else "1688_scraper")
        status["total_results"] = int(total) if total is not None else None
        return SupplySearchResult(
            keyword=keyword,
            platform="1688",
            total_results=status["total_results"],
            suppliers=suppliers,
            price_range=(min(prices), max(prices)) if prices else (None, None),
            avg_price=round(sum(prices) / len(prices), 2) if prices else None,
            avg_moq=sum(moqs) / len(moqs) if moqs else None,
            avg_rating=sum(s.rating for s in suppliers) / len(suppliers) if suppliers else 0,
            data_quality=quality,
            crawl_status=status,
            pages_fetched=data.get("pages_fetched") or 1,
            snapshot_diff=data.get("snapshot_diff") or {},
        )

    def _generate_mock(self, keyword: str) -> SupplySearchResult:
        """生成默认模拟数据"""
        import hashlib
        seed = int(hashlib.md5(keyword.encode()).hexdigest()[:8], 16) % 100

        total = 500 + seed * 20
        avg_price = 10 + seed * 0.5
        search_url = f"https://s.1688.com/selloffer/offer_search.htm?keywords={keyword}"
        suppliers = [
            SupplierResult(
                "1688", f"{keyword}供应商A", avg_price * 0.9, avg_price * 1.1,
                "个", 300 + seed * 10, 4.0 + seed / 100, 1000 + seed * 50,
                location="深圳" if seed % 2 == 0 else "义乌",
                years_in_business=5 + seed % 10,
                supports_oem=seed % 3 == 0,
                supports_sample=True,
                is_gold_supplier=seed % 3 == 0,
                is_verified=True,
                is_factory=seed % 2 == 0,
                certifications=["ISO9001"] if seed % 3 == 0 else [],
                product_url=search_url,
                image_url="",
                supplier_store_url=search_url,
                description=f"优质{keyword}批发"
            ),
            SupplierResult(
                "1688", f"{keyword}供应商B", avg_price * 0.8, avg_price * 1.0,
                "个", 500 + seed * 10, 3.8 + seed / 120, 800 + seed * 30,
                location="广州" if seed % 2 == 0 else "宁波",
                years_in_business=3 + seed % 8,
                supports_oem=seed % 2 == 0,
                supports_sample=True,
                is_gold_supplier=seed % 2 == 0,
                is_verified=True,
                is_factory=True,
                certifications=["CE"] if seed % 2 == 0 else [],
                product_url=search_url,
                image_url="",
                supplier_store_url=search_url,
                description=f"厂家直销{keyword}"
            ),
        ]

        return SupplySearchResult(
            keyword=keyword, platform="1688", total_results=total,
            suppliers=suppliers, price_range=(avg_price * 0.7, avg_price * 1.5),
            avg_price=avg_price, avg_moq=400 + seed * 10, avg_rating=4.0 + seed / 200,
            data_quality=_mock_data_quality(),
            crawl_status=mock_crawl_status(keyword),
        )

    def _with_mock_quality(
        self,
        result: SupplySearchResult,
        reason: str = "MOCK_DATA",
        error: str = "使用内置模拟供应商数据",
    ) -> SupplySearchResult:
        """给静态 mock 结果补低置信数据质量，避免进入生产推荐。"""
        for supplier in result.suppliers:
            repair_legacy_mock_supplier(supplier)
        result.data_quality = _mock_data_quality()
        result.crawl_status = mock_crawl_status(result.keyword, reason=reason, error=error)
        result.crawl_status["result_count"] = len(result.suppliers)
        result.crawl_status["total_results"] = result.total_results
        return result


class AlibabaFetcher:
    """阿里国际站数据获取器"""

    def search(self, keyword: str) -> SupplySearchResult:
        """搜索阿里国际站供应商

        Phase 2: 接入阿里国际站 API
        """
        # 当前返回模拟数据，标价 USD
        fetcher = SupplierFetcher()
        result = fetcher.search(keyword)
        result.platform = "alibaba"
        # 转换价格标记
        for s in result.suppliers:
            s.platform = "alibaba"
        return result


# 全局实例
supplier_fetcher = SupplierFetcher()
alibaba_fetcher = AlibabaFetcher()


def _product_specs(specs) -> list:
    """Hide known platform boilerplate in legacy snapshots without rewriting them.

    Keep this predicate aligned with scraper.product._product_spec; actual long
    specifications and merchant '同款' attributes remain available.
    """
    if isinstance(specs, dict):
        specs = [{"name": name, "value": value} for name, value in specs.items()]
    if not isinstance(specs, list):
        return []
    clean = []
    for spec in specs:
        if not isinstance(spec, dict):
            continue
        name, value = spec.get("name"), spec.get("value")
        if not isinstance(name, str) or not isinstance(value, str) or not name.strip() or not value.strip():
            continue
        key = "".join(unicodedata.normalize("NFKC", name).split()).strip(":")
        text = "".join(unicodedata.normalize("NFKC", value).split())
        if key in {"划线价格", "未划线价格", "划线价", "未划线价"}:
            continue
        if key == "同款" and "具有高度的相似性" in text and "不视为" in text:
            continue
        clean.append({**spec, "name": name.strip(), "value": value.strip()})
    return clean


def _supplier_years(supplier: dict) -> Optional[int]:
    value = supplier.get("years")
    proof = supplier.get("years_evidence") or {}
    if type(value) is not int or value < 0:
        return None
    if value == 0 and not proof:
        return None  # Legacy parser default, not an observed zero.
    if proof.get("source_type") == "OBSERVED" and proof.get("basis") == "reported_years":
        return value
    established, as_of = proof.get("established_year"), proof.get("as_of_year")
    if (proof.get("source_type") == "DERIVED" and proof.get("basis") == "established_year"
            and type(established) is int and type(as_of) is int and 1800 <= established <= as_of <= 9999
            and value == as_of - established):
        return value
    return value if value > 0 and not proof else None  # Retain legacy positive text as unqualified research.


def _optional_number(value, *, positive: bool = False) -> Optional[float]:
    try:
        number = float(value)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        return None
    return number


def _mock_data_quality() -> dict:
    return {
        "score": 35,
        "total_products": 0,
        "required_coverage": {},
        "useful_coverage": {},
        "warnings": ["MOCK_DATA"],
        "usable_for_recommendation": False,
    }


def _first_present(*values):
    for value in values:
        if value is not None:
            return value
    return None


def repair_legacy_mock_supplier(supplier: SupplierResult) -> SupplierResult:
    """修复静态 mock 使用旧位置参数导致的新字段错位。"""
    if not isinstance(supplier.sales_amount, str) or not isinstance(supplier.location, bool):
        return supplier

    intended_location = supplier.sales_amount
    intended_years = int(supplier.repurchase_rate) if isinstance(supplier.repurchase_rate, (int, float)) else 0
    intended_oem = bool(supplier.location)
    intended_sample = bool(supplier.years_in_business)
    intended_product_url = supplier.certifications if isinstance(supplier.certifications, str) else ""
    intended_image_url = supplier.supports_oem if isinstance(supplier.supports_oem, str) else ""
    intended_description = supplier.supports_sample if isinstance(supplier.supports_sample, str) else supplier.description

    supplier.sales_amount = 0.0
    supplier.repurchase_rate = 0.0
    supplier.location = intended_location
    supplier.years_in_business = intended_years
    supplier.certifications = []
    supplier.supports_oem = intended_oem
    supplier.supports_sample = intended_sample
    supplier.product_url = intended_product_url
    supplier.image_url = intended_image_url
    supplier.description = intended_description
    return supplier


def build_crawl_status(keyword: str, data: dict, source: str = "1688_scraper") -> dict:
    """构造统一采集状态，供算法审计、前端展示和失败排查使用。"""
    data = data or {}
    run = data.get("run") or data.get("crawl") or {}
    task = data.get("task") or {}
    quality = data.get("quality") or task.get("quality") or {}
    products = data.get("products") or []
    task_request = task.get("request") if isinstance(task.get("request"), dict) else {}
    status = _first_present(
        data.get("status"),
        run.get("status"),
        task.get("status"),
        "success" if products else "empty",
    )

    return {
        "status": status,
        "source": source,
        "mode": "realtime",
        "keyword": _first_present(data.get("keyword"), run.get("keyword"), task_request.get("keyword"), keyword),
        "task_id": _first_present(data.get("task_id"), run.get("task_id"), task.get("task_id"), task.get("id")),
        "attempts": _first_present(data.get("attempts"), run.get("attempts"), run.get("attempt_count"), task.get("attempts")),
        "max_attempts": _first_present(data.get("max_attempts"), run.get("max_attempts"), task.get("max_attempts")),
        "started_at": _first_present(data.get("started_at"), run.get("started_at"), task.get("started_at"), task.get("created_at")),
        "finished_at": _first_present(data.get("finished_at"), run.get("finished_at"), run.get("updated_at"), task.get("finished_at"), task.get("updated_at")),
        "captured_at": data.get("captured_at"),
        "error": _first_present(data.get("error"), run.get("error"), task.get("error")),
        "quality_score": quality.get("score") if isinstance(quality, dict) else None,
        "result_count": len(products),
        "total_results": data.get("total_results"),
        "pages_fetched": data.get("pages_fetched") or 1,
        "warnings": quality.get("warnings", []) if isinstance(quality, dict) else [],
        "field_coverage": {
            "required": quality.get("required_coverage", {}) if isinstance(quality, dict) else {},
            "useful": quality.get("useful_coverage", {}) if isinstance(quality, dict) else {},
        },
        "usable_for_recommendation": quality.get("usable_for_recommendation") if isinstance(quality, dict) else None,
        "recoverable": status not in {"failed", "error"},
        "cache_hit": data.get("source") == "cache" or bool(data.get("cache_hit", False)),
        "snapshot": bool(data.get("snapshot", False)),
        "stale": bool(data.get("stale", False)),
    }


def mock_crawl_status(keyword: str, reason: str = "MOCK_DATA", error: str = "使用内置模拟供应商数据") -> dict:
    return {
        "status": "mock_fallback",
        "source": "mock",
        "mode": "mock_fallback",
        "keyword": keyword,
        "task_id": None,
        "attempts": None,
        "max_attempts": None,
        "started_at": None,
        "finished_at": None,
        "error": error,
        "quality_score": 35,
        "result_count": 0,
        "total_results": 0,
        "warnings": [reason],
        "field_coverage": {"required": {}, "useful": {}},
        "usable_for_recommendation": False,
        "recoverable": True,
        "cache_hit": False,
        "snapshot": False,
        "stale": False,
    }
