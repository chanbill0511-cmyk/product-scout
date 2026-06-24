"""SP-API 状态查询接口"""
from fastapi import APIRouter
from app.schemas.common import APIResponse, now_iso
from app.integrations.sp_api import sp_api as sp_api_client

router = APIRouter()


@router.get("/status")
async def sp_api_status():
    """查询 SP-API 连接状态"""
    status = sp_api_client.get_status()

    return APIResponse(
        data={
            "configured": status["configured"],
            "authenticated": status["authenticated"],
            "last_error": status.get("last_error"),
            "message": "SP-API 已连接" if status["authenticated"] else (
                "SP-API 已配置但未认证" if status["configured"] else "SP-API 未配置"
            ),
        },
        source="real",
        data_timestamp=now_iso(),
    )