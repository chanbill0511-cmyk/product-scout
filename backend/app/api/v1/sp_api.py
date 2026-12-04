"""SP-API 状态查询接口"""
import asyncio
import re
import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.schemas.common import APIResponse, now_iso
from app.integrations.sp_api import sp_api as sp_api_client
from app.services.integration_runtime_service import RuntimeDenied

router = APIRouter()
ROLE_DIAGNOSTIC_TIMEOUT_SECONDS = 75.0


def _feedback_failure(exc: Exception) -> dict:
    """Business failures are not evidence that LWA credentials were rejected."""
    data = {
        "configured": True, "authenticated": True,
        "selling_partner_insights_verified": False,
        "outcome": "request_failed", "stage": "customer_feedback",
        "error": "SP_API_REQUEST_FAILED", "request_id": None,
        "message": "LWA 已通过，Customer Feedback 请求未完成",
        "next_action": "先查看本次请求状态，再决定是否显式重试；请求未完成不证明缺少角色权限",
    }
    if isinstance(exc, RuntimeDenied):
        actions = {
            "INTEGRATION_DISABLED": "外部调用已关闭；核对运行设置后再执行诊断",
            "INTEGRATION_BUDGET_EXHAUSTED": "UTC 当日请求额度不足；核对额度后再执行诊断",
            "INTEGRATION_BUSY": "已有外部请求执行中，待其结束后再执行诊断",
        }
        code = exc.code if exc.code in actions else "INTEGRATION_POLICY_BLOCKED"
        data.update(outcome="blocked", error=code,
                    message="LWA 已通过，本地策略阻止了业务验证",
                    next_action=actions.get(code, "核对本地调用策略后再执行诊断"))
    elif isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        # Amazon request IDs are normally UUIDs. Anything else is omitted;
        # response bodies/descriptions and arbitrary headers are never returned.
        request_id = exc.response.headers.get("x-amzn-RequestId", "")
        if re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", request_id):
            data["request_id"] = request_id
        data["http_status"] = status
        data["error"] = f"SP_API_HTTP_{status}"
        if status == 400:
            data.update(error="SP_API_INVALID_REQUEST", message="LWA 已通过，Amazon 未接受业务请求参数",
                        next_action="核对站点、child ASIN 或 Browse Node 及必填查询参数；这不等同于缺少角色")
        elif status == 404:
            data.update(error="SP_API_OBJECT_UNAVAILABLE", message="LWA 已通过，指定对象或反馈数据不可用",
                        next_action="核对该站点的 child ASIN 或 Browse Node；未找到数据不证明缺少角色")
        elif status == 429:
            data.update(error="SP_API_RATE_LIMITED", message="LWA 已通过，业务请求受到限流",
                        next_action="本次未自动重试；等待后再显式验证，限流不代表凭据或角色错误")
        elif status in (401, 403):
            data.update(outcome="rejected", error="SP_API_ACCESS_DENIED",
                        message=f"LWA 已通过，Amazon 拒绝本次业务访问（HTTP {status}）",
                        next_action="核对应用角色、卖家授权及请求站点／对象；仅凭此响应不能确定是哪一项导致拒绝")
        elif status >= 500:
            data.update(error="SP_API_SERVICE_ERROR", message="LWA 已通过，Amazon 业务服务暂时异常",
                        next_action="稍后显式重试；服务异常不证明凭据或角色错误")
    elif isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException)):
        data.update(error="TIMEOUT", next_action="业务请求超时；核对网络与尝试记录后再显式重试")
    elif isinstance(exc, httpx.RequestError):
        data.update(error="SP_API_NETWORK_ERROR", next_action="核对到 Amazon 业务端点的网络连接后再显式重试")
    return data


class SPAPIRoleDiagnosticRequest(BaseModel):
    marketplace: str = Field(default="US", min_length=2, max_length=20)
    asin: str = Field(default="", max_length=20)
    browse_node_id: str = Field(default="", max_length=40)


@router.get("/status")
async def sp_api_status():
    """查询 SP-API 连接状态"""
    status = sp_api_client.get_status()

    return APIResponse(
        data={
            "configured": status["configured"],
            "authenticated": status["authenticated"],
            "last_error": status.get("last_error"),
            "message": "已有有效 LWA 令牌；业务权限以已验证操作为准" if status["authenticated"] else (
                "SP-API 已配置但未认证" if status["configured"] else "SP-API 未配置"
            ),
            "customer_feedback_cache": {
                "refresh_interval_days": 7,
                "keying": [
                    "seller_account+marketplace+asin",
                    "seller_account+marketplace+browse_node",
                ],
                "scheduler_check_interval_hours": 6,
                "page_open_triggers_request": False,
            },
            "required_roles": {
                "seller": "Selling Partner Insights",
                "vendor": "Brand Analytics",
                "verified": status.get("insights_verified", False),
                "verified_at": status.get("insights_verified_at"),
                "verification_scope": status.get("insights_verification_scope"),
            },
        },
        source="real",
        data_timestamp=now_iso(),
    )


@router.post("/diagnose-insights")
async def diagnose_selling_partner_insights(payload: SPAPIRoleDiagnosticRequest):
    """分别验证 LWA 身份和 Selling Partner Insights 只读端点权限。"""
    progress = {"authenticated": False}
    try:
        return await asyncio.wait_for(
            _diagnose_insights_once(payload, progress),
            timeout=ROLE_DIAGNOSTIC_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        data = {
            "configured": bool(sp_api_client.get_status().get("configured")),
            "authenticated": progress["authenticated"],
            "selling_partner_insights_verified": False,
            "outcome": "request_failed",
            "stage": "customer_feedback" if progress["authenticated"] else "lwa",
            "error": "DIAGNOSTIC_TIMEOUT",
            "message": "本次诊断达到总等待时限，已停止后续请求",
            "next_action": "核对本次尝试记录及网络后再显式重试；超时不证明凭据或角色错误",
        }
        return APIResponse(data=data, message=data["message"], source="real")


async def _diagnose_insights_once(payload: SPAPIRoleDiagnosticRequest, progress: dict):
    from app.services.amazon_official_evidence_service import MARKETPLACE_IDS

    status = sp_api_client.get_status()
    if not status["configured"]:
        diagnostic = await sp_api_client.diagnose_authentication()
        return APIResponse(
            data={
                **diagnostic,
                "configured": False,
                "selling_partner_insights_verified": False,
            },
            message=diagnostic["message"],
            source="real",
        )
    if not (payload.asin.strip() or payload.browse_node_id.strip()):
        return APIResponse(data={
            "configured": True, "authenticated": bool(status.get("authenticated")),
            "selling_partner_insights_verified": False, "next_action": "提供 ASIN 或 Browse Node",
        }, message="请输入诊断对象", source="real")
    diagnostic = await sp_api_client.diagnose_authentication()
    if not diagnostic["valid"]:
        return APIResponse(
            data={
                **diagnostic,
                "configured": True,
                "selling_partner_insights_verified": False,
            },
            message=diagnostic["message"],
            source="real",
        )
    progress["authenticated"] = True

    marketplace = payload.marketplace.strip().upper()
    marketplace_id = MARKETPLACE_IDS.get(marketplace, marketplace)
    try:
        verification = await sp_api_client.verify_customer_feedback_access(
            marketplace_id=marketplace_id,
            asin=payload.asin,
            browse_node_id=payload.browse_node_id,
        )
    except Exception as exc:
        data = _feedback_failure(exc)
        return APIResponse(data=data, message=data["message"], source="real")
    return APIResponse(
        data={
            "configured": True,
            "authenticated": True,
            "selling_partner_insights_verified": True,
            "outcome": "success",
            "stage": "customer_feedback",
            "verification": verification,
            "next_action": "权限已就绪，可在候选项目执行首次官方查询",
        },
        message="Selling Partner Insights 权限验证成功",
        source="real",
        data_timestamp=verification.get("checked_at"),
    )
