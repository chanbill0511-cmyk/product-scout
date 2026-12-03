"""Amazon SP-API 集成客户端

真实 Amazon 数据接入，支持：
- SearchItems / GetItems — 产品搜索与详情
- GetPricing / GetCompetitivePricing — 价格数据
- GetItemSalesRank — BSR 排名
- 未配置时降级为模拟数据
"""
import asyncio
import sys
from contextlib import asynccontextmanager
import base64
import re
from urllib.parse import urlsplit
import hashlib
import time
import json
import math
import platform
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, Any
import httpx
from app.services.product_presentation import catalog_product_image
from app.config import settings
from app.services.integration_runtime_service import AMAZON_SP, RuntimeDenied, integration_runtime
from app.services.amazon_official_normalizer import MAX_SCHEMA_NODES, MAX_SCHEMA_DEPTH


SP_QUEUE_WAIT_SECONDS = 40.0


class SPAPIError(RuntimeError):
    """Controlled business error, safe to propagate without response bodies."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ObservedSPAPIResponse(dict):
    """Business JSON plus safe local transport metadata (never request headers)."""


class ObservedSPAPIList(list):
    """Explicitly permitted batch API array, with safe transport metadata."""


class EmptySPAPIResponse(ObservedSPAPIResponse):
    """A successful HTTP 204; proves access, supplies no business observations."""


def sp_api_error_code(exc: Exception) -> str:
    if isinstance(exc, (RuntimeDenied, SPAPIError)):
        return exc.code
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP_{exc.response.status_code}"
    if isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException)):
        return "TIMEOUT"
    return "SP_API_REQUEST_FAILED"


_LWA_ERRORS = {
    "invalid_client": ("rejected", "核对 LWA 客户端 ID 与客户端密钥是否属于同一应用"),
    "invalid_grant": ("rejected", "核对刷新令牌是否属于此应用及卖家授权是否仍有效"),
    "unauthorized_client": ("rejected", "核对该 LWA 应用是否获准使用此授权方式"),
    "unsupported_grant_type": ("rejected", "检查应用的 LWA 授权请求方式"),
    "invalid_request": ("rejected", "核对三项凭据是否完整，并检查 LWA 请求格式"),
    "invalid_scope": ("rejected", "核对应用授权范围"),
    "server_error": ("request_failed", "Amazon 认证服务暂时异常，请稍后显式重试"),
    "temporarily_unavailable": ("request_failed", "Amazon 认证服务暂时不可用，请稍后显式重试"),
}
_POLICY_ACTIONS = {
    "INTEGRATION_DISABLED": "在连接与配置中确认启用 Amazon SP-API 外部调用，并设置正数每日额度后再测试",
    "INTEGRATION_BUDGET_EXHAUSTED": "核对 UTC 当日 HTTP 额度；明确调整额度或等待下一 UTC 日后再测试",
    "INTEGRATION_BUSY": "已有 Amazon 请求执行中，待其结束后再测试",
}


class LWAInvalidResponse(ValueError):
    """Malformed authentication response; contains no upstream response text."""


def lwa_failure_diagnostic(exc: Exception, *, tested: bool) -> dict:
    """仅返回固定文案与允许的错误枚举，绝不回传响应正文或异常字符串。"""
    result = {
        "valid": False, "authenticated": False, "insights_role_verified": False,
        "outcome": "request_failed", "stage": "lwa", "tested": tested,
        "cache_hit": False, "error": "LWA_REQUEST_FAILED",
        "message": "LWA 认证请求未完成，尚不能判断凭据是否有效",
        "next_action": "核对网络连接及本地请求状态后显式重试",
    }
    if isinstance(exc, RuntimeDenied):
        code = exc.code if exc.code in _POLICY_ACTIONS else "INTEGRATION_POLICY_BLOCKED"
        result.update(outcome="blocked", stage="local_policy", error=code,
                      message="本地调用策略阻止了测试，未执行 LWA 认证",
                      next_action=_POLICY_ACTIONS.get(code, "核对本地外部调用策略后再测试"))
    elif isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        result["error"] = f"LWA_HTTP_{status}"
        # Only an exact known OAuth error is safe to disclose. Descriptions may
        # echo submitted credentials; neither they nor arbitrary errors escape.
        try:
            payload = exc.response.json() if len(exc.response.content) <= 16384 else None
            error = payload.get("error") if isinstance(payload, dict) else None
        except (ValueError, UnicodeError):
            error = None
        if isinstance(error, str) and error in _LWA_ERRORS:
            outcome, action = _LWA_ERRORS[error]
            result.update(outcome=outcome if status < 500 else "request_failed",
                          error=f"LWA_{error.upper()}", next_action=action)
            if result["outcome"] == "rejected":
                result["message"] = "Amazon LWA 拒绝了本次认证请求"
        elif status >= 500:
            result["next_action"] = "Amazon 认证服务暂时异常，请稍后显式重试"
    elif isinstance(exc, LWAInvalidResponse):
        result.update(error="LWA_INVALID_RESPONSE", next_action="认证服务返回了无法使用的响应，核对连接后显式重试")
    elif isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException)):
        result.update(error="TIMEOUT", next_action="认证请求超时；核对网络后显式重试，超时不代表凭据错误")
    elif isinstance(exc, httpx.RequestError):
        result.update(error="LWA_NETWORK_ERROR")
    return result


def _load_sp_credentials() -> tuple[str, str, str]:
    """One authoritative group; never mix file fields with environment values."""
    from app.services.credential_store import load_sp_credentials
    return load_sp_credentials()


class SPAPIClient:
    """Amazon Selling Partner API 客户端"""

    BASE_URL = "https://sellingpartnerapi-na.amazon.com"
    AUTH_URL = "https://api.amazon.com/auth/o2/token"
    EU_MARKETPLACE_IDS = {
        "A1F83G8C2ARO7P", "A1PA6795UKMFR9", "A13V1IB3VIYZZH",
        "APJ6JRA9NG5V4", "A1RKKUPIHCS9HS",
    }
    FE_MARKETPLACE_IDS = {"A1VC38T7YXB528"}
    MARKETPLACE_LOCALES = {
        "ATVPDKIKX0DER": "en_US",
        "A2EUQ1WTGCTBG2": "en_CA",
        "A1AM78C64UM0Y8": "es_MX",
        "A1F83G8C2ARO7P": "en_GB",
        "A1PA6795UKMFR9": "de_DE",
        "A13V1IB3VIYZZH": "fr_FR",
        "APJ6JRA9NG5V4": "it_IT",
        "A1RKKUPIHCS9HS": "es_ES",
        "A1VC38T7YXB528": "ja_JP",
    }

    def __init__(self):
        self._access_token: Optional[str] = None
        self._token_expiry: float = 0
        self._client = httpx.AsyncClient(timeout=30)
        self._client_id, self._client_secret, self._refresh_token = _load_sp_credentials()
        self._configured = bool(self._client_id and self._client_secret and self._refresh_token)
        self._last_error: Optional[str] = None
        self._insights_verified_at: Optional[str] = None
        self._insights_verification_scope: Optional[str] = None
        self._feedback_lock = asyncio.Lock()
        self._feedback_last_request_at = 0.0

    @property
    def is_configured(self) -> bool:
        return self._configured

    @property
    def credential_scope(self) -> Optional[str]:
        if not self._configured:
            return None
        encoded = json.dumps([self._client_id, self._client_secret, self._refresh_token]).encode()
        return hashlib.sha256(encoded).hexdigest()

    def get_status(self) -> dict:
        """获取 SP-API 连接状态"""
        return {
            "configured": self._configured,
            "authenticated": self._access_token is not None and time.time() < self._token_expiry - 60,
            "last_error": self._last_error,
            "insights_verified": bool(self._insights_verified_at),
            "insights_verified_at": self._insights_verified_at,
            "insights_verification_scope": self._insights_verification_scope,
        }

    def reload_credentials(self):
        """重新加载凭证（配置更新后调用）"""
        credentials = _load_sp_credentials()
        if credentials == (self._client_id, self._client_secret, self._refresh_token):
            return
        self._client_id, self._client_secret, self._refresh_token = credentials
        self._configured = bool(self._client_id and self._client_secret and self._refresh_token)
        self._access_token = None
        self._token_expiry = 0
        self._insights_verified_at = None
        self._insights_verification_scope = None
        self._last_error = None

    @asynccontextmanager
    async def _sp_attempt(self, operation, *, marketplace=None, generation=None):
        deadline = time.monotonic() + SP_QUEUE_WAIT_SECONDS
        while True:
            if generation is not None and self.credential_scope != generation:
                raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
            context = integration_runtime.attempt(AMAZON_SP, operation, marketplace=marketplace)
            try:
                attempt = await context.__aenter__()
                break
            except RuntimeDenied as exc:
                if exc.code != 'INTEGRATION_BUSY': raise
                if time.monotonic() >= deadline:
                    raise SPAPIError('SP_QUEUE_WAIT_TIMEOUT') from exc
                await asyncio.sleep(0.1)
        try:
            yield attempt
        except BaseException:
            if not await context.__aexit__(*sys.exc_info()): raise
        else:
            await context.__aexit__(None, None, None)

    async def _authenticate(self, *, _diagnostic=None):
        if not hasattr(self, '_auth_lock'): self._auth_lock = asyncio.Lock()
        async with self._auth_lock:
            return await self._authenticate_unlocked(_diagnostic=_diagnostic)

    async def _authenticate_unlocked(self, *, _diagnostic: Optional[dict] = None) -> str:
        """LWA 认证，获取 access token"""
        if not self._configured:
            raise RuntimeError("SP-API 未配置")
        scope = self.credential_scope
        try:
            integration_runtime.check_enabled(AMAZON_SP)
            if self._access_token and time.time() < self._token_expiry - 60:
                if _diagnostic is not None:
                    _diagnostic["cache_hit"] = True
                self._last_error = None
                return self._access_token
            async with self._sp_attempt("lwa_auth", generation=scope) as attempt:
                if self.credential_scope != scope: raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
                if _diagnostic is not None:
                    _diagnostic["tested"] = True
                resp = await attempt.send(self._client.post(
                    self.AUTH_URL,
                    data={
                        "grant_type": "refresh_token", "refresh_token": self._refresh_token,
                        "client_id": self._client_id, "client_secret": self._client_secret,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                ))
                try:
                    data = resp.json()
                except (ValueError, UnicodeError) as exc:
                    raise LWAInvalidResponse("LWA 返回了无效令牌响应") from exc
                if self.credential_scope != scope:
                    raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
                token = data.get("access_token") if isinstance(data, dict) else None
                expires = data.get("expires_in", 3600) if isinstance(data, dict) else None
                if (not isinstance(token, str) or not token.strip()
                        or isinstance(expires, bool) or not isinstance(expires, (int, float))
                        or not math.isfinite(expires) or expires <= 60):
                    raise LWAInvalidResponse("LWA 返回了无效令牌响应")
                self._access_token = token
                self._token_expiry = time.time() + expires
            self._last_error = None
            return self._access_token
        except Exception as e:
            if self.credential_scope == scope:
                self._last_error = lwa_failure_diagnostic(e, tested=False)["error"]
            raise

    async def diagnose_authentication(self) -> dict:
        """显式测试的安全结果；缓存命中不冒充本次已向 Amazon 验证。"""
        if not self._configured:
            return {
                "valid": False, "authenticated": False, "insights_role_verified": False,
                "outcome": "blocked", "stage": "local_policy", "tested": False,
                "cache_hit": False, "error": "SP_API_NOT_CONFIGURED",
                "message": "SP-API 凭据未配置完整，未执行 LWA 认证",
                "next_action": "填写客户端 ID、客户端密钥和刷新令牌后保存，再执行测试",
            }
        trace = {"tested": False, "cache_hit": False}
        try:
            await self._authenticate(_diagnostic=trace)
        except Exception as exc:
            return lwa_failure_diagnostic(exc, tested=trace["tested"])
        return {
            "valid": True, "authenticated": True, "insights_role_verified": False,
            "outcome": "success", "stage": "lwa", **trace, "error": None,
            "message": ("已有有效缓存令牌，本次未发送新的 LWA 认证请求" if trace["cache_hit"]
                        else "本次 LWA 认证成功"),
            "next_action": "业务权限尚未由此测试证明；可使用具体 ASIN 或 Browse Node 执行权限诊断",
        }

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        """发送 SP-API 请求"""
        scope = self.credential_scope
        allow_list = kwargs.pop("_allow_list", False)
        verify_business = kwargs.pop("_verify_business", None)
        business_operation = kwargs.pop("_business_operation", None)
        entity_type_override = kwargs.pop("_entity_type", None)
        entity_id_override = kwargs.pop("_entity_id", None)
        marketplace_override = kwargs.pop("_marketplace_id", None)
        token = await self._authenticate()
        if self.credential_scope != scope:
            raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
        headers = httpx.Headers({
            "x-amz-access-token": token,
            "Content-Type": "application/json",
            "User-Agent": f"ProductScout/{settings.APP_VERSION} (Language=Python/{platform.python_version()})",
            "x-amz-date": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        })
        # Case-insensitive overrides preserve existing callers without emitting
        # duplicate headers. Metadata contains no credential or account values.
        headers.update(kwargs.pop("headers", {}))
        base_url = kwargs.pop("base_url", self.BASE_URL)
        url = f"{base_url}{path}"
        operation = {
            "catalog": "catalog", "definitions": "product_type", "customerFeedback": "customer_feedback",
            "products": "pricing",
        }.get(path.split("/", 2)[1], "sp_api_request")
        params = kwargs.get("params") or {}
        marketplace = marketplace_override or params.get("marketplaceId") or params.get("marketplaceIds") or params.get("MarketplaceId")
        marketplace = marketplace if isinstance(marketplace, str) and marketplace in self.MARKETPLACE_LOCALES else None
        operation = business_operation or operation
        async with self._sp_attempt(operation, marketplace=marketplace, generation=scope) as attempt:
            if self.credential_scope != scope: raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
            resp = await attempt.send(self._client.request(method, url, headers=headers, **kwargs))
            payload = EmptySPAPIResponse() if resp.status_code == 204 else resp.json()
            if self.credential_scope != scope:
                raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
            if (not isinstance(payload, dict) and not (allow_list and isinstance(payload, list))) or (isinstance(payload, dict) and payload.get("errors")):
                raise RuntimeError("SP-API 未返回可用业务响应")
            if not isinstance(payload, EmptySPAPIResponse):
                payload = ObservedSPAPIList(payload) if isinstance(payload, list) else ObservedSPAPIResponse(payload)
            request_id = resp.headers.get("x-amzn-RequestId")
            payload.response_metadata = dict(http_status=resp.status_code,
                request_id=request_id if request_id and re.fullmatch(r"[A-Za-z0-9-]{1,100}", request_id) else None)
            validation = verify_business(payload) if verify_business else True
            business_ok = bool(validation)
            if isinstance(validation, list):
                payload.response_metadata["valid_result_indices"] = validation
                if entity_type_override == 'asin_batch':
                    verified_ids = []
                    for index in validation:
                        entry = payload[index] if isinstance(payload, list) else payload['responses'][index]
                        if isinstance(payload, list):
                            identifier = ((entry.get('FeesEstimateResult') or entry).get('FeesEstimateIdentifier') or {}).get('IdValue')
                        else:
                            identifier = (entry.get('body') or {}).get('asin') or (entry.get('request') or {}).get('asin')
                        if identifier and identifier not in verified_ids: verified_ids.append(identifier)
                    entity_id_override = ','.join(verified_ids)
            if business_ok:
                attempt.verification_scope = scope
                attempt.verification_marketplace = marketplace
            else:
                attempt.error_code = "BATCH_NO_USABLE_RESULTS"
            parts = path.strip("/").split("/")
            entity_type, entity_id, endpoint_operation = None, None, operation
            if len(parts) == 4 and parts[0] == "catalog" and parts[2] == "items":
                entity_type, entity_id, endpoint_operation = "asin", parts[3], "catalog"
            elif len(parts) == 4 and parts[0] == "definitions" and parts[2] == "productTypes":
                entity_type, entity_id, endpoint_operation = "product_type", parts[3], "product_type_definition"
            elif len(parts) == 6 and parts[0] == "customerFeedback" and parts[2] in {"items", "browseNodes"} and parts[4] in {"reviews", "returns"} and parts[5] in {"topics", "trends"}:
                entity_type, entity_id = ("asin" if parts[2] == "items" else "browse_node"), parts[3]
                endpoint_operation = ("item" if parts[2] == "items" else "browse_node") + "_" + ("review" if parts[4] == "reviews" else "return") + "_" + parts[5]
            attempt.verification_operation = business_operation or endpoint_operation
            attempt.verification_entity_type = entity_type_override or entity_type
            attempt.verification_entity_id = entity_id_override or entity_id
            return payload

    async def _official_request(self, method: str, path: str, *, single_attempt=False, **kwargs) -> dict:
        """只返回真实 SP-API 数据；未配置或请求失败时不生成模拟证据。"""
        if not self._configured:
            raise RuntimeError("SP-API 未配置")
        scope = self.credential_scope
        for attempt in range(3):
            if self.credential_scope != scope:
                raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
            try:
                payload = await self._request(method, path, **kwargs)
                if self.credential_scope != scope:
                    raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
                self._last_error = None
                return payload
            except httpx.HTTPStatusError as exc:
                if self.credential_scope == scope:
                    self._last_error = f"HTTP_{exc.response.status_code}"
                if single_attempt or exc.response.status_code != 429 or attempt == 2:
                    raise
                retry_after = exc.response.headers.get("Retry-After")
                try:
                    delay = min(60.0, max(0.1, float(retry_after)))
                except (TypeError, ValueError):
                    delay = min(8.0, 2.0 ** attempt)
                await asyncio.sleep(delay)
            except Exception as exc:
                if self.credential_scope == scope:
                    self._last_error = sp_api_error_code(exc)
                raise
        raise RuntimeError("SP-API 请求重试耗尽")

    async def _feedback_request(self, path: str, *, single_attempt: bool = False, **kwargs) -> dict:
        """Customer Feedback API 默认限速 1 req/s，串行执行并保留 burst 余量。"""
        async with self._feedback_lock:
            wait_seconds = 1.0 - (time.monotonic() - self._feedback_last_request_at)
            if wait_seconds > 0:
                await asyncio.sleep(wait_seconds)
            try:
                if single_attempt:
                    # Explicit diagnostics spend at most one business attempt.
                    # Cancellation propagates through the runtime ledger and
                    # the lock; no retry task is created in the background.
                    scope = self.credential_scope
                    try:
                        payload = await self._request("GET", path, **kwargs)
                    except Exception as exc:
                        if self.credential_scope == scope:
                            self._last_error = sp_api_error_code(exc)
                        raise
                    if self.credential_scope == scope:
                        self._last_error = None
                    return payload
                return await self._official_request("GET", path, **kwargs)
            finally:
                self._feedback_last_request_at = time.monotonic()

    @classmethod
    def _endpoint_for_marketplace(cls, marketplace_id: str) -> str:
        if marketplace_id in cls.EU_MARKETPLACE_IDS:
            return "https://sellingpartnerapi-eu.amazon.com"
        if marketplace_id in cls.FE_MARKETPLACE_IDS:
            return "https://sellingpartnerapi-fe.amazon.com"
        return cls.BASE_URL

    async def get_catalog_item_official(
        self,
        asin: str,
        marketplace_id: str = "ATVPDKIKX0DER",
    ) -> dict:
        """Catalog Items API 原始官方证据，不允许 mock fallback。"""
        asin = str(asin or "").strip().upper()
        if not asin:
            raise ValueError("ASIN 不能为空")
        data = await self._official_request(
            "GET",
            f"/catalog/2022-04-01/items/{asin}",
            base_url=self._endpoint_for_marketplace(marketplace_id),
            params={
                "marketplaceIds": marketplace_id,
                "includedData": "summaries,attributes,classifications,productTypes,salesRanks,images,relationships,dimensions",
            },
        )
        return {
            "asin": asin,
            "marketplace_id": marketplace_id,
            "source": "AMAZON_CATALOG_ITEMS_API",
            "payload": data,
        }

    async def get_product_type_definition_official(
        self,
        product_type: str,
        marketplace_id: str = "ATVPDKIKX0DER",
    ) -> dict:
        """Product Type Definitions API 上架约束，不允许 mock fallback。"""
        product_type = str(product_type or "").strip()
        if not product_type:
            raise ValueError("product_type 不能为空")
        data = await self._official_request(
            "GET",
            f"/definitions/2020-09-01/productTypes/{product_type}",
            base_url=self._endpoint_for_marketplace(marketplace_id),
            params={
                "marketplaceIds": marketplace_id,
                "requirements": "LISTING",
                "requirementsEnforced": "ENFORCED",
                "locale": self.MARKETPLACE_LOCALES.get(marketplace_id, "en_US"),
            },
        )
        return {
            "product_type": product_type,
            "marketplace_id": marketplace_id,
            "locale": self.MARKETPLACE_LOCALES.get(marketplace_id, "en_US"),
            "source": "AMAZON_PRODUCT_TYPE_DEFINITIONS_API",
            "payload": data,
        }

    async def download_product_type_schema(self, descriptor: dict, *, marketplace_id: str) -> dict:
        """Download only Amazon's presigned schema resource, never send LWA to S3."""
        generation = self.credential_scope
        link = descriptor.get("link") or {}
        resource = link.get("resource") if isinstance(link, dict) else None
        checksum = descriptor.get("checksum")
        parsed = urlsplit(resource) if isinstance(resource, str) else None
        host = parsed.hostname if parsed else ""
        if (not parsed or parsed.scheme != "https" or parsed.username or parsed.password
                or parsed.port not in (None, 443) or not host
                or not re.fullmatch(r"selling-partner-definitions-prod-(?:iad|dub|pdx)\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com", host)
                or (link.get("verb") not in (None, "GET"))
                or not isinstance(checksum, str) or not checksum):
            raise SPAPIError("SCHEMA_RESOURCE_INVALID")
        async def download():
            async with self._client.stream("GET", resource, follow_redirects=False,
                    headers={"Accept": "application/json"}) as response:
                if response.is_redirect:
                    raise SPAPIError("SCHEMA_REDIRECT_REJECTED")
                response.raise_for_status()
                chunks, count = [], 0
                async for chunk in response.aiter_bytes():
                    count += len(chunk)
                    if count > 1024 * 1024:
                        raise SPAPIError("SCHEMA_TOO_LARGE")
                    chunks.append(chunk)
                return httpx.Response(response.status_code, content=b"".join(chunks), request=response.request)
        async with self._sp_attempt("product_type_schema", marketplace=marketplace_id, generation=generation) as attempt:
            if self.credential_scope != generation: raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
            response = await attempt.send(download())
            if self.credential_scope != generation:
                raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
            body = response.content
            if base64.b64encode(hashlib.md5(body).digest()).decode() != checksum:
                raise SPAPIError("SCHEMA_CHECKSUM_MISMATCH")
            document = response.json()
            if not isinstance(document, dict):
                raise SPAPIError("SCHEMA_INVALID_DOCUMENT")
            stack, nodes = [(document, 0)], 0
            while stack:
                value, depth = stack.pop()
                nodes += 1
                if depth > MAX_SCHEMA_DEPTH or nodes > MAX_SCHEMA_NODES:
                    raise SPAPIError("SCHEMA_COMPLEXITY_LIMIT")
                if isinstance(value, dict):
                    stack.extend((item, depth+1) for item in value.values())
                elif isinstance(value, list):
                    stack.extend((item, depth+1) for item in value)
            return document

    async def get_customer_feedback_official(
        self,
        *,
        marketplace_id: str,
        asin: str = "",
        browse_node_id: str = "",
    ) -> dict:
        """Customer Feedback API 评价/退货主题与趋势的完整官方快照。"""
        asin = str(asin or "").strip().upper()
        browse_node_id = str(browse_node_id or "").strip()
        if not asin and not browse_node_id:
            raise ValueError("ASIN 或 browse_node_id 至少提供一项")

        endpoints: list[tuple[str, str, dict]] = []
        if asin:
            endpoints.extend([
                (
                    "item_review_topics",
                    f"/customerFeedback/2024-06-01/items/{asin}/reviews/topics",
                    {"marketplaceId": marketplace_id, "sortBy": "MENTIONS"},
                ),
                (
                    "item_review_trends",
                    f"/customerFeedback/2024-06-01/items/{asin}/reviews/trends",
                    {"marketplaceId": marketplace_id},
                ),
            ])
        if browse_node_id:
            endpoints.extend([
                (
                    "browse_node_review_topics",
                    f"/customerFeedback/2024-06-01/browseNodes/{browse_node_id}/reviews/topics",
                    {"marketplaceId": marketplace_id, "sortBy": "MENTIONS"},
                ),
                (
                    "browse_node_review_trends",
                    f"/customerFeedback/2024-06-01/browseNodes/{browse_node_id}/reviews/trends",
                    {"marketplaceId": marketplace_id},
                ),
                (
                    "browse_node_return_topics",
                    f"/customerFeedback/2024-06-01/browseNodes/{browse_node_id}/returns/topics",
                    {"marketplaceId": marketplace_id},
                ),
                (
                    "browse_node_return_trends",
                    f"/customerFeedback/2024-06-01/browseNodes/{browse_node_id}/returns/trends",
                    {"marketplaceId": marketplace_id},
                ),
            ])

        generation = self.credential_scope
        results, errors = {}, {}
        base_url = self._endpoint_for_marketplace(marketplace_id)
        stopped = None
        for name, path, params in endpoints:
            if self.credential_scope != generation:
                raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
            if stopped:
                errors[name] = stopped
                continue
            try:
                results[name] = await self._feedback_request(path, params=params, base_url=base_url)
            except Exception as exc:
                if self.credential_scope != generation:
                    raise SPAPIError("CREDENTIAL_SCOPE_CHANGED") from exc
                errors[name] = sp_api_error_code(exc)
                if isinstance(exc, RuntimeDenied):
                    if not results:
                        raise
                    stopped = errors[name]
        if self.credential_scope != generation:
            raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
        if not results:
            raise SPAPIError(next(iter(errors.values()), "FEEDBACK_UNAVAILABLE"))
        self._insights_verified_at = datetime.now(timezone.utc).isoformat()
        self._insights_verification_scope = f"ASIN {asin}" if asin else f"Browse Node {browse_node_id}"
        return {"asin": asin, "browse_node_id": browse_node_id, "marketplace_id": marketplace_id,
                "source": "AMAZON_CUSTOMER_FEEDBACK_API", "results": results,
                "errors": errors, "complete": not errors}

    async def get_customer_feedback_component_official(self, operation: str, *, marketplace_id: str, entity_id: str):
        paths = {
            "item_review_topics": ("items", "reviews/topics"),
            "item_review_topics_impact": ("items", "reviews/topics"),
            "item_review_trends": ("items", "reviews/trends"),
            "browse_node_review_topics": ("browseNodes", "reviews/topics"),
            "browse_node_review_trends": ("browseNodes", "reviews/trends"),
            "browse_node_return_topics": ("browseNodes", "returns/topics"),
            "browse_node_return_trends": ("browseNodes", "returns/trends"),
        }
        if operation not in paths or not entity_id or "/" in entity_id:
            raise ValueError("Invalid feedback component identity")
        generation = self.credential_scope
        prefix, suffix = paths[operation]
        params = {"marketplaceId": marketplace_id}
        if operation in {"item_review_topics", "browse_node_review_topics"}:
            params["sortBy"] = "MENTIONS"
        elif operation == "item_review_topics_impact":
            params["sortBy"] = "STAR_RATING_IMPACT"
        result = await self._feedback_request(
            f"/customerFeedback/2024-06-01/{prefix}/{entity_id}/{suffix}",
            params=params, base_url=self._endpoint_for_marketplace(marketplace_id))
        if self.credential_scope != generation:
            raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")
        self._insights_verified_at = datetime.now(timezone.utc).isoformat()
        self._insights_verification_scope = f"{prefix} {entity_id} ({marketplace_id}, {operation})"
        return result

    async def verify_customer_feedback_access(
        self,
        *,
        marketplace_id: str,
        asin: str = "",
        browse_node_id: str = "",
    ) -> dict:
        """用单个只读端点验证 Selling Partner Insights 角色，不批量拉取。"""
        asin = str(asin or "").strip().upper()
        browse_node_id = str(browse_node_id or "").strip()
        if asin:
            path = f"/customerFeedback/2024-06-01/items/{asin}/reviews/topics"
            scope = f"ASIN {asin}"
            params = {"marketplaceId": marketplace_id, "sortBy": "MENTIONS"}
        elif browse_node_id:
            path = f"/customerFeedback/2024-06-01/browseNodes/{browse_node_id}/reviews/topics"
            scope = f"Browse Node {browse_node_id}"
            params = {"marketplaceId": marketplace_id, "sortBy": "MENTIONS"}
        else:
            raise ValueError("验证 Selling Partner Insights 权限需要 ASIN 或 Browse Node")
        payload = await self._feedback_request(
            path,
            single_attempt=True,
            params=params,
            base_url=self._endpoint_for_marketplace(marketplace_id),
        )
        checked_at = datetime.now(timezone.utc).isoformat()
        self._insights_verified_at = checked_at
        self._insights_verification_scope = scope
        return {
            "verified": True,
            "scope": scope,
            "marketplace_id": marketplace_id,
            "endpoint": path,
            "response_keys": sorted(payload) if isinstance(payload, dict) else [],
            "checked_at": checked_at,
        }

    @staticmethod
    def _research_asins(asins):
        if not isinstance(asins, list) or not 1 <= len(asins) <= 20:
            raise ValueError("ASIN batch must contain 1–20 items")
        normalized = list(dict.fromkeys(str(value).strip().upper() for value in asins))
        if any(not re.fullmatch(r"[A-Z0-9]{10}", value) for value in normalized):
            raise ValueError("Invalid ASIN")
        return normalized

    async def search_catalog_official(self, *, keyword=None, identifiers=None, page_token=None, page_size=20, include_attributes=False):
        if bool(keyword) == bool(identifiers):
            raise ValueError("Choose keyword or ASIN identifiers")
        if type(page_size) is not int or not 1 <= page_size <= 20:
            raise ValueError("Invalid Catalog page size")
        params = {"marketplaceIds": "ATVPDKIKX0DER", "pageSize": page_size,
            "includedData": "summaries,images,relationships,productTypes,classifications,salesRanks,dimensions", "locale": "en_US"}
        if include_attributes:
            params["includedData"] += ",attributes"
        if keyword:
            if not isinstance(keyword, str) or not keyword.strip() or len(keyword) > 200:
                raise ValueError("Invalid keyword")
            params.update(keywords=keyword.strip(), keywordsLocale="en_US")
        else:
            params.update(identifiers=",".join(self._research_asins(identifiers)), identifiersType="ASIN")
        if page_token:
            if not isinstance(page_token, str) or len(page_token) > 4000: raise ValueError("Invalid page token")
            params['pageToken'] = page_token
        return await self._official_request("GET", "/catalog/2022-04-01/items", params=params,
            _business_operation="catalog_search", _entity_type="keyword" if keyword else "asin_batch",
            _entity_id=keyword.strip() if keyword else params['identifiers'])

    @staticmethod
    def _valid_pricing_indices(value, asins):
        indices, seen = [], set()
        for index, response in enumerate(value.get('responses') or []):
            request, body = response.get('request') or {}, response.get('body') or {}
            asin = body.get('asin') or request.get('asin')
            market = body.get('marketplaceId') or request.get('marketplaceId')
            if ((response.get('status') or {}).get('statusCode') == 200 and asin in asins and asin not in seen
                    and market == 'ATVPDKIKX0DER' and request.get('asin', asin) == asin):
                indices.append(index); seen.add(asin)
        return indices

    @staticmethod
    def _valid_fee_indices(value, quotes):
        if not isinstance(value, list): return []
        expected = {quote['quote_id']: quote for quote in quotes}
        indices, seen = [], set()
        for index, response in enumerate(value):
            result = response.get('FeesEstimateResult') or response
            identity = result.get('FeesEstimateIdentifier') or {}
            identifier = identity.get('SellerInputIdentifier')
            quote = expected.get(identifier)
            if (not quote or identifier in seen or result.get('Status') != 'Success'
                    or identity.get('IdType') != 'ASIN' or identity.get('IdValue') != quote['asin']
                    or identity.get('MarketplaceId') != 'ATVPDKIKX0DER'):
                continue
            if 'IsAmazonFulfilled' in identity and identity['IsAmazonFulfilled'] != (quote['fulfillment'] == 'FBA'): continue
            price = identity.get('PriceToEstimateFees')
            if price:
                if any(key in price and ((price.get(key) or {}).get('CurrencyCode') != 'USD' or (price.get(key) or {}).get('Amount') != quote[field])
                       for key, field in (('ListingPrice', 'selling_price'), ('Shipping', 'shipping_price'))): continue
            total = (result.get('FeesEstimate') or {}).get('TotalFeesEstimate') or {}
            amount = total.get('Amount')
            if total.get('CurrencyCode') != 'USD' or type(amount) not in (int,float) or not math.isfinite(amount): continue
            indices.append(index); seen.add(identifier)
        return indices

    async def get_competitive_summary_official(self, asins, *, single_attempt=False):
        asins = self._research_asins(asins)
        return await self._official_request("POST", "/batches/products/pricing/2022-05-01/items/competitiveSummary",
            single_attempt=single_attempt, json={"requests": [{"asin": asin, "marketplaceId": "ATVPDKIKX0DER", "method": "GET",
                "uri": "/products/pricing/2022-05-01/items/competitiveSummary",
                "includedData": ["featuredBuyingOptions", "referencePrices", "lowestPricedOffers"],
                "lowestPricedOffersInputs": [{"itemCondition": "New", "offerType": "Consumer"}]} for asin in asins]},
            _business_operation="competitive_summary", _entity_type="asin_batch", _entity_id=",".join(asins), _marketplace_id="ATVPDKIKX0DER",
            _verify_business=lambda value: self._valid_pricing_indices(value, asins))

    async def get_product_fees_official(self, quotes):
        if not isinstance(quotes, list) or not 1 <= len(quotes) <= 20: raise ValueError("Fees supports 1–20 quotes")
        requests = []
        for quote in quotes:
            asin = self._research_asins([quote['asin']])[0]
            price, shipping = quote.get('selling_price'), quote.get('shipping_price')
            if any(isinstance(v, bool) or not isinstance(v, (int,float)) or not math.isfinite(v) for v in (price,shipping)) or price <= 0 or shipping < 0:
                raise ValueError("Explicit finite USD price and shipping required")
            if quote.get('currency') != 'USD' or quote.get('fulfillment') not in {'FBA','FBM'}: raise ValueError("USD and fulfillment required")
            requests.append(dict(IdType='ASIN',IdValue=asin,FeesEstimateRequest=dict(MarketplaceId='ATVPDKIKX0DER',
                Identifier=quote['quote_id'],IsAmazonFulfilled=quote['fulfillment']=='FBA',
                PriceToEstimateFees=dict(ListingPrice=dict(CurrencyCode='USD',Amount=price),Shipping=dict(CurrencyCode='USD',Amount=shipping)))))
        return await self._official_request('POST','/products/fees/v0/feesEstimate',json=requests,
            _allow_list=True,_business_operation='product_fees',_entity_type='asin_batch',_entity_id=','.join(x['IdValue'] for x in requests),_marketplace_id='ATVPDKIKX0DER',
            _verify_business=lambda value:self._valid_fee_indices(value, quotes))

    async def get_listings_restrictions_official(self, asin, *, seller_id):
        asin = self._research_asins([asin])[0]
        if not isinstance(seller_id,str) or not re.fullmatch(r'[A-Za-z0-9]{1,64}',seller_id):
            raise SPAPIError('SELLER_ID_REQUIRED')
        return await self._official_request('GET','/listings/2021-08-01/restrictions',params=dict(
            asin=asin,sellerId=seller_id,marketplaceIds='ATVPDKIKX0DER',conditionType='new_new',reasonLocale='en_US'),
            _business_operation='listings_restrictions',_entity_type='asin',_entity_id=asin)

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
            return self._parse_search_results(data, marketplace_id), True
        except Exception as e:
            self._last_error = sp_api_error_code(e)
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
                    "identifiers": ",".join(asins[:20]),
                    "identifiersType": "ASIN",
                    "includedData": "summaries,images,salesRanks,attributes",
                },
            )
            return self._parse_item_details(data, marketplace_id), True
        except Exception as e:
            self._last_error = sp_api_error_code(e)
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

    def _parse_search_results(self, data: dict, marketplace_id="ATVPDKIKX0DER") -> list[dict]:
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
                "image_url": catalog_product_image(item, marketplace_id) or "",
                "source": "sp-api",
            })
        return results

    def _parse_item_details(self, data: dict, marketplace_id="ATVPDKIKX0DER") -> list[dict]:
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
                "image_url": catalog_product_image(item, marketplace_id) or "",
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
