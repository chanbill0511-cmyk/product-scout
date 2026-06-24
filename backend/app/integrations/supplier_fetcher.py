"""1688 / 阿里国际站供应链采集框架

模块化设计：
- supplier_fetcher.py: 供应商数据获取（模拟 + Bright Data 真实接口）
- alibaba_fetcher.py: 阿里国际站数据获取
"""
import json
from dataclasses import dataclass, field
from typing import List, Optional
from enum import Enum


class Platform(str, Enum):
    ALIBABA_1688 = "1688"
    ALIBABA_COM = "alibaba"


@dataclass
class SupplierResult:
    """供应商搜索结果"""
    platform: str
    name: str
    price_min: float       # 最低批发价 (RMB)
    price_max: float       # 最高批发价 (RMB)
    price_unit: str = ""   # 计价单位
    moq: int = 0           # 最小起订量
    rating: float = 0.0    # 评分
    monthly_sales: int = 0 # 月成交量
    location: str = ""     # 所在地
    years_in_business: int = 0  # 经营年限
    supports_oem: bool = False
    supports_sample: bool = False
    product_url: str = ""
    image_url: str = ""
    description: str = ""


@dataclass
class SupplySearchResult:
    """供应链搜索结果"""
    keyword: str
    platform: str
    total_results: int
    suppliers: List[SupplierResult]
    price_range: tuple = (0, 0)  # (min, max) RMB
    avg_price: float = 0.0
    avg_moq: float = 0.0
    avg_rating: float = 0.0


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
    """1688 供应商数据获取器"""

    def search(self, keyword: str, platform: str = "1688") -> SupplySearchResult:
        """搜索供应商

        Phase 1: 模拟数据（覆盖 10+ 品类）
        Phase 2: 接入 Bright Data 爬虫获取真实数据
        """
        # 精确匹配
        if keyword.lower() in _MOCK_1688_DATA:
            return _MOCK_1688_DATA[keyword.lower()]

        # 模糊匹配
        for k, v in _MOCK_1688_DATA.items():
            if k in keyword.lower() or keyword.lower() in k:
                return v

        # 生成默认结果
        return self._generate_mock(keyword)

    def _generate_mock(self, keyword: str) -> SupplySearchResult:
        """生成默认模拟数据"""
        import hashlib
        seed = int(hashlib.md5(keyword.encode()).hexdigest()[:8], 16) % 100

        total = 500 + seed * 20
        avg_price = 10 + seed * 0.5
        suppliers = [
            SupplierResult(
                "1688", f"{keyword}供应商A", avg_price * 0.9, avg_price * 1.1,
                "个", 300 + seed * 10, 4.0 + seed / 100, 1000 + seed * 50,
                "深圳" if seed % 2 == 0 else "义乌", 5 + seed % 10,
                seed % 3 == 0, True, "", "", f"优质{keyword}批发"
            ),
            SupplierResult(
                "1688", f"{keyword}供应商B", avg_price * 0.8, avg_price * 1.0,
                "个", 500 + seed * 10, 3.8 + seed / 120, 800 + seed * 30,
                "广州" if seed % 2 == 0 else "宁波", 3 + seed % 8,
                seed % 2 == 0, True, "", "", f"厂家直销{keyword}"
            ),
        ]

        return SupplySearchResult(
            keyword=keyword, platform="1688", total_results=total,
            suppliers=suppliers, price_range=(avg_price * 0.7, avg_price * 1.5),
            avg_price=avg_price, avg_moq=400 + seed * 10, avg_rating=4.0 + seed / 200,
        )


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