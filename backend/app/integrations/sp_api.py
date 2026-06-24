"""Amazon SP-API 集成客户端

真实 Amazon 数据接入，支持：
- SearchItems / GetItems — 产品搜索与详情
- GetPricing / GetCompetitivePricing — 价格数据
- GetItemSalesRank — BSR 排名
- 未配置时降级为模拟数据
"""
import time
import hmac
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, Any
from urllib.parse import urlencode
import httpx
from app.config import settings


def _load_sp_credentials() -> tuple[str, str, str]:
    """加载 SP-API 凭证，优先从 api_keys.json 读取，fallback 到 .env"""
    try:
        keys_file = Path(__file__).resolve().parent.parent.parent / "api_keys.json"
        if keys_file.exists():
            data = json.loads(keys_file.read_text())
            sp = data.get("amazon_sp", {})
            return (
                sp.get("client_id", "") or settings.SP_API_CLIENT_ID or "",
                sp.get("client_secret", "") or settings.SP_API_CLIENT_SECRET or "",
                sp.get("refresh_token", "") or settings.SP_API_REFRESH_TOKEN or "",
            )
    except Exception:
        pass
    return (
        settings.SP_API_CLIENT_ID or "",
        settings.SP_API_CLIENT_SECRET or "",
        settings.SP_API_REFRESH_TOKEN or "",
    )


class SPAPIClient:
    """Amazon Selling Partner API 客户端"""

    BASE_URL = "https://sellingpartnerapi-na.amazon.com"
    AUTH_URL = "https://api.amazon.com/auth/o2/token"

    def __init__(self):
        self._access_token: Optional[str] = None
        self._token_expiry: float = 0
        self._client = httpx.AsyncClient(timeout=30)
        self._client_id, self._client_secret, self._refresh_token = _load_sp_credentials()
        self._configured = bool(self._client_id and self._client_secret and self._refresh_token)
        self._last_error: Optional[str] = None

    @property
    def is_configured(self) -> bool:
        return self._configured

    def get_status(self) -> dict:
        """获取 SP-API 连接状态"""
        return {
            "configured": self._configured,
            "authenticated": self._access_token is not None and time.time() < self._token_expiry - 60,
            "last_error": self._last_error,
        }

    def reload_credentials(self):
        """重新加载凭证（配置更新后调用）"""
        self._client_id, self._client_secret, self._refresh_token = _load_sp_credentials()
        self._configured = bool(self._client_id and self._client_secret and self._refresh_token)
        self._access_token = None
        self._token_expiry = 0

    async def _authenticate(self) -> str:
        """LWA 认证，获取 access token"""
        if self._access_token and time.time() < self._token_expiry - 60:
            return self._access_token

        try:
            resp = await self._client.post(
                self.AUTH_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self._refresh_token,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            resp.raise_for_status()
            data = resp.json()
            self._access_token = data["access_token"]
            self._token_expiry = time.time() + data.get("expires_in", 3600)
            self._last_error = None
            return self._access_token
        except Exception as e:
            self._last_error = str(e)
            raise

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        """发送 SP-API 请求"""
        token = await self._authenticate()
        headers = {
            "x-amz-access-token": token,
            "Content-Type": "application/json",
            **kwargs.pop("headers", {}),
        }
        url = f"{self.BASE_URL}{path}"
        resp = await self._client.request(method, url, headers=headers, **kwargs)
        resp.raise_for_status()
        return resp.json()

    # ========================================================================
    # 产品搜索
    # ========================================================================

    async def search_items(
        self,
        keyword: str,
        marketplace_id: str = "ATVPDKIKX0DER",
        page_size: int = 20,
    ) -> tuple[list[dict], bool]:
        """SearchItems — 搜索 Amazon 产品，返回 (数据, 是否真实)"""
        if not self._configured:
            return self._mock_search(keyword, page_size), False

        try:
            data = await self._request(
                "GET",
                f"/catalog/2022-04-01/items",
                params={
                    "marketplaceIds": marketplace_id,
                    "keywords": keyword,
                    "pageSize": min(page_size, 20),
                    "includedData": "summaries,images,salesRanks",
                },
            )
            return self._parse_search_results(data), True
        except Exception as e:
            self._last_error = str(e)
            return self._mock_search(keyword, page_size), False

    async def get_items(
        self,
        asins: list[str],
        marketplace_id: str = "ATVPDKIKX0DER",
    ) -> tuple[list[dict], bool]:
        """GetItems — 获取产品详情，返回 (数据, 是否真实)"""
        if not self._configured:
            return self._mock_items(asins), False

        try:
            data = await self._request(
                "GET",
                f"/catalog/2022-04-01/items",
                params={
                    "marketplaceIds": marketplace_id,
                    "asin": ",".join(asins[:20]),
                    "includedData": "summaries,images,salesRanks,attributes",
                },
            )
            return self._parse_item_details(data), True
        except Exception as e:
            self._last_error = str(e)
            return self._mock_items(asins), False

    # ========================================================================
    # 价格数据
    # ========================================================================

    async def get_pricing(
        self,
        asins: list[str],
        marketplace_id: str = "ATVPDKIKX0DER",
    ) -> dict[str, dict]:
        """GetPricing — 获取产品定价"""
        if not self._configured:
            return self._mock_pricing(asins)

        try:
            data = await self._request(
                "GET",
                "/products/pricing/v0/price",
                params={
                    "MarketplaceId": marketplace_id,
                    "Asins": ",".join(asins[:20]),
                    "ItemType": "Asin",
                },
            )
            return self._parse_pricing(data)
        except Exception:
            return self._mock_pricing(asins)

    async def get_competitive_pricing(
        self,
        asins: list[str],
        marketplace_id: str = "ATVPDKIKX0DER",
    ) -> dict[str, dict]:
        """GetCompetitivePricing — 竞争价格"""
        if not self._configured:
            return self._mock_competitive_pricing(asins)

        try:
            data = await self._request(
                "GET",
                "/products/pricing/v0/competitivePrice",
                params={
                    "MarketplaceId": marketplace_id,
                    "Asins": ",".join(asins[:20]),
                    "ItemType": "Asin",
                },
            )
            return self._parse_competitive_pricing(data)
        except Exception:
            return self._mock_competitive_pricing(asins)

    # ========================================================================
    # BSR 排名
    # ========================================================================

    async def get_sales_rank(
        self,
        asin: str,
        marketplace_id: str = "ATVPDKIKX0DER",
    ) -> dict:
        """GetItemSalesRank — 获取 BSR"""
        if not self._configured:
            return self._mock_sales_rank(asin)

        try:
            items = await self.get_items([asin], marketplace_id)
            if items and items[0].get("salesRanks"):
                return {
                    "asin": asin,
                    "bsr": items[0]["salesRanks"][0].get("rank", 0),
                    "category": items[0]["salesRanks"][0].get("category", ""),
                    "source": "sp-api",
                }
        except Exception:
            pass
        return self._mock_sales_rank(asin)

    # ========================================================================
    # 解析方法
    # ========================================================================

    def _parse_search_results(self, data: dict) -> list[dict]:
        results = []
        for item in data.get("items", []):
            summary = (item.get("summaries") or [{}])[0]
            results.append({
                "asin": item.get("asin", ""),
                "title": summary.get("itemName", ""),
                "brand": (item.get("attributes") or {}).get("brand", ""),
                "category": summary.get("classification", ""),
                "price": 0,  # 价格需要单独请求
                "rating": 0,
                "review_count": 0,
                "bsr_rank": 0,
                "image_url": (item.get("images") or {}).get("primary", {}).get("link", ""),
                "source": "sp-api",
            })
        return results

    def _parse_item_details(self, data: dict) -> list[dict]:
        results = []
        for item in data.get("items", []):
            summary = (item.get("summaries") or [{}])[0]
            sales_ranks = item.get("salesRanks") or []
            bsr = sales_ranks[0].get("displayString", "0") if sales_ranks else "0"
            results.append({
                "asin": item.get("asin", ""),
                "title": summary.get("itemName", ""),
                "brand": (item.get("attributes") or {}).get("brand", ""),
                "category": summary.get("classification", ""),
                "bsr_rank": int(bsr.replace("#", "").replace(",", "")) if bsr else 0,
                "image_url": (item.get("images") or {}).get("primary", {}).get("link", ""),
                "source": "sp-api",
            })
        return results

    def _parse_pricing(self, data: dict) -> dict[str, dict]:
        result = {}
        for payload in data.get("payload", []):
            asin = payload.get("ASIN", "")
            price = payload.get("Product", {}).get("CompetitivePricing", {}).get("CompetitivePrices", [{}])[0].get("Price", {})
            result[asin] = {
                "listing_price": float(price.get("ListingPrice", {}).get("Amount", 0)),
                "landed_price": float(price.get("LandedPrice", {}).get("Amount", 0)),
                "source": "sp-api",
            }
        return result

    def _parse_competitive_pricing(self, data: dict) -> dict[str, dict]:
        result = {}
        for payload in data.get("payload", []):
            asin = payload.get("ASIN", "")
            prices = payload.get("Product", {}).get("CompetitivePricing", {}).get("CompetitivePrices", [])
            competitors = []
            for p in prices:
                competitors.append({
                    "condition": p.get("condition", "New"),
                    "price": float(p.get("Price", {}).get("ListingPrice", {}).get("Amount", 0)),
                    "seller_count": p.get("belongsToRequester", False),
                })
            result[asin] = {"competitors": competitors, "source": "sp-api"}
        return result

    # ========================================================================
    # 模拟数据降级
    # ========================================================================

    def _mock_search(self, keyword: str, page_size: int) -> list[dict]:
        return self._mock_items([f"B0{keyword[:3].upper()}123"])[:page_size]

    def _mock_items(self, asins: list[str]) -> list[dict]:
        mock = {
            "B0ABC123": {"title": "Portable Blender USB Rechargeable", "brand": "BlendPro", "category": "kitchen", "bsr_rank": 450, "price": 29.99, "rating": 4.3, "review_count": 1245},
            "B0DEF456": {"title": "LED Desk Lamp with Wireless Charger", "brand": "BrightHome", "category": "home", "bsr_rank": 820, "price": 39.99, "rating": 4.5, "review_count": 876},
            "B0GHI789": {"title": "Wireless Earbuds Bluetooth 5.3", "brand": "SoundWave", "category": "electronics", "bsr_rank": 120, "price": 24.99, "rating": 4.1, "review_count": 3420},
            "B0JKL012": {"title": "Yoga Mat Non-Slip 6mm", "brand": "FlexFit", "category": "sports", "bsr_rank": 350, "price": 19.99, "rating": 4.6, "review_count": 2100},
            "B0YZA567": {"title": "Water Bottle 32oz Insulated", "brand": "HydroMax", "category": "sports", "bsr_rank": 180, "price": 18.99, "rating": 4.7, "review_count": 4500},
        }
        results = []
        for asin in asins:
            if asin in mock:
                results.append({"asin": asin, "source": "mock", "image_url": "", **mock[asin]})
            else:
                results.append({
                    "asin": asin, "title": f"Product {asin}", "brand": "Unknown",
                    "category": "general", "bsr_rank": 5000, "price": 24.99,
                    "rating": 4.0, "review_count": 500, "image_url": "", "source": "mock",
                })
        return results

    def _mock_pricing(self, asins: list[str]) -> dict[str, dict]:
        base = {"B0ABC123": 29.99, "B0GHI789": 24.99, "B0JKL012": 19.99, "B0YZA567": 18.99}
        return {a: {"listing_price": base.get(a, 24.99), "landed_price": base.get(a, 24.99) * 0.85, "source": "mock"} for a in asins}

    def _mock_competitive_pricing(self, asins: list[str]) -> dict[str, dict]:
        return {a: {"competitors": [{"condition": "New", "price": 24.99, "seller_count": 5}], "source": "mock"} for a in asins}

    def _mock_sales_rank(self, asin: str) -> dict:
        ranks = {"B0ABC123": 450, "B0GHI789": 120, "B0JKL012": 350, "B0YZA567": 180}
        return {"asin": asin, "bsr": ranks.get(asin, 5000), "category": "General", "source": "mock"}


# 全局单例
sp_api = SPAPIClient()