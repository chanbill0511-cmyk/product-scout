"""Read-only Search Terms access probe and safe, stage-specific diagnostics."""
from datetime import datetime, timezone
import re

import httpx

from app.services.amazon_report_parser import SP_TYPE, US
from app.services.integration_runtime_service import RuntimeDenied, external_calls_disabled


_STAGES = {
    "create": "申请创建周报", "list": "查询周报列表", "status": "查询周报进度",
    "document": "获取报表下载地址", "download": "下载报表文件", "lwa": "LWA 认证",
}
_REQUEST_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_REPORT_CODES = frozenset({
    "Unauthorized", "AccessDenied", "InvalidInput", "InvalidParameterValue", "Forbidden",
    "InvalidRequest", "NotFound", "QuotaExceeded", "InternalFailure", "ServiceUnavailable",
})
_LWA_CODES = frozenset({"invalid_client", "invalid_grant", "unauthorized_client", "invalid_scope",
                        "invalid_request", "unsupported_grant_type", "temporarily_unavailable", "server_error"})


def _safe_id(value):
    return value if isinstance(value, str) and _REQUEST_ID.fullmatch(value) else None


def _safe_code(response, stage):
    fallback = f"HTTP_{response.status_code}"
    # A streamed file response may be unread or contain sensitive signed URL details.
    if stage == "download":
        return fallback
    try:
        if len(response.content) > 16384:
            return fallback
        body = response.json()
    except (ValueError, RecursionError, httpx.ResponseNotRead):
        return fallback
    if not isinstance(body, dict):
        return fallback
    if stage == "lwa":
        code = body.get("error")
        return code if isinstance(code, str) and code in _LWA_CODES else fallback
    errors = body.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        code = errors[0].get("code")
        if isinstance(code, str) and code in _REPORT_CODES:
            return code
    return fallback


def describe_error(exc: httpx.HTTPStatusError, stage: str) -> dict:
    """Only fixed text, status numbers, known codes and UUID request IDs may escape."""
    url = exc.request.url
    if url.host == "api.amazon.com" and url.path == "/auth/o2/token":
        stage = "lwa"
    if stage not in _STAGES:
        raise ValueError("未知的报表请求阶段")
    response = exc.response
    status = response.status_code
    if status == 429:
        advice = "Amazon 请求受限，请稍后重试"
    elif status >= 500:
        advice = "Amazon 服务暂时异常，请稍后重试"
    elif stage == "download" and status in (401, 403, 404):
        advice = "文件下载地址可能已过期，请重试以重新获取地址。此响应无法判断报表 API 权限"
    elif stage == "lwa":
        advice = "请在连接与配置中核对 LWA 应用凭据和卖家授权，尚未验证报表权限"
    elif status in (401, 403):
        advice = "Amazon 拒绝访问，请核对应用的品牌分析角色、卖家授权及美国站品牌分析资格。仅凭此响应无法确定具体原因"
    elif status == 400:
        advice = "请核对报表类型、站点和查询参数"
    elif status == 404:
        advice = "报表或文档不存在，可能已过期"
    else:
        advice = "请核对本次请求状态后重试"
    return {"error": f"{_STAGES[stage]}失败（HTTP {status}）。{advice}",
            "error_code": _safe_code(response, stage),
            "request_id": _safe_id(response.headers.get("x-amzn-RequestId")), "failed_stage": stage}


async def check_permission(client) -> dict:
    """One getReports call, with no follow-up requests even for an empty list."""
    def result(status, message, request_id=None):
        return {"status": status, "message": message, "request_id": request_id,
                "checked_at": datetime.now(timezone.utc).isoformat()}

    if external_calls_disabled():
        return result("error", "恢复会话已暂停外部调用，未检查权限")
    if not getattr(client, "is_configured", True):
        return result("error", "请先配置 Amazon SP-API，再检查周报权限")
    try:
        data = await client._official_request(
            "GET", "/reports/2021-06-30/reports", single_attempt=True,
            params={"reportTypes": SP_TYPE, "marketplaceIds": US, "pageSize": 1},
            _business_operation="search_terms_report_list", _marketplace_id=US,
        )
    except httpx.HTTPStatusError as exc:
        detail = describe_error(exc, "list")
        denied = detail["failed_stage"] == "list" and exc.response.status_code in (401, 403)
        return {**result("denied" if denied else "error", detail["error"], detail["request_id"]),
                "error_code": detail["error_code"], "failed_stage": detail["failed_stage"]}
    except RuntimeDenied:
        return result("error", "本地调用策略阻止检查，请核对 SP-API 开关、额度和运行中的请求")
    except httpx.RequestError:
        return result("error", "无法连接 Amazon，请核对网络后重试，尚未确认周报权限")
    except Exception:
        return result("error", "周报权限检查未完成，请核对 SP-API 配置及调用记录")
    if not isinstance(data, dict) or not isinstance(data.get("reports"), list) or data.get("errors"):
        return result("error", "Amazon 未返回有效的周报列表，尚未确认权限")
    metadata = getattr(data, "response_metadata", None)
    request_id = _safe_id(metadata.get("request_id")) if isinstance(metadata, dict) else None
    return result("ok", "美国站 Search Terms 周报列表可读取。此次只读检查未验证创建或下载权限", request_id)
