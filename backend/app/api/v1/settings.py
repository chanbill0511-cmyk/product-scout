"""API Key 配置管理接口"""
import json
import os
from pathlib import Path
from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.schemas.common import APIResponse

router = APIRouter()

# API Key 持久化文件路径
SETTINGS_FILE = Path(__file__).resolve().parent.parent.parent.parent / "api_keys.json"

# 默认配置模板
DEFAULT_KEYS = {
    "claude": {"key": "", "label": "Anthropic Claude", "models": ["claude-sonnet-4", "claude-opus-4", "claude-sonnet-4.5", "claude-haiku-3.5"]},
    "openai": {"key": "", "label": "OpenAI", "models": ["gpt-4.1", "gpt-4.1-mini", "gpt-4o", "gpt-4o-mini", "o4-mini", "o3-mini"]},
    "deepseek": {"key": "", "label": "DeepSeek", "models": ["deepseek-v4-pro", "deepseek-v4-flash", "deepseek-chat", "deepseek-reasoner"]},
    "ollama": {"key": "", "label": "Ollama (本地)", "models": ["qwen2.5:7b", "llama3.1:8b", "deepseek-r1:8b"]},
    "1688": {"key": "", "label": "1688 API", "models": []},
    "alibaba": {"key": "", "label": "阿里国际站", "models": []},
    "google_trends": {"key": "", "label": "Google Trends", "models": []},
    "amazon_sp": {
        "client_id": "",
        "client_secret": "",
        "refresh_token": "",
        "label": "Amazon SP-API",
        "models": [],
        "fields": [
            {"name": "client_id", "label": "客户端 ID", "placeholder": "amzn1.application-oa2-client.xxx", "type": "text"},
            {"name": "client_secret", "label": "客户端密钥", "placeholder": "输入你的 Client Secret", "type": "password"},
            {"name": "refresh_token", "label": "刷新令牌", "placeholder": "通过 LWA 授权获取的 Refresh Token", "type": "password"},
        ],
    },
    "keepa": {"key": "", "label": "Keepa", "models": []},
    "jungle_scout": {"key": "", "label": "Jungle Scout", "models": []},
}


def _load_keys() -> dict:
    """加载配置，自动合并默认模板（新增字段不丢失）"""
    if SETTINGS_FILE.exists():
        try:
            saved = json.loads(SETTINGS_FILE.read_text())
            # 合并：确保默认模板中的字段都存在
            merged = {}
            for provider, defaults in DEFAULT_KEYS.items():
                provider_data = dict(defaults)
                if provider in saved:
                    provider_data.update(saved[provider])
                merged[provider] = provider_data
            return merged
        except Exception:
            pass
    return {k: dict(v) for k, v in DEFAULT_KEYS.items()}


def _save_keys(data: dict):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False))


class KeyUpdateRequest(BaseModel):
    provider: str = Field(..., description="服务商名称")
    api_key: str = Field("", description="API Key（单字段服务商）")
    # SP-API 专用字段
    client_id: str = Field("", description="SP-API 客户端 ID")
    client_secret: str = Field("", description="SP-API 客户端密钥")
    refresh_token: str = Field("", description="SP-API 刷新令牌")


class KeyBatchUpdateRequest(BaseModel):
    keys: dict = Field(..., description="批量 Key 更新 {provider: api_key}")


@router.get("")
async def get_settings():
    """获取所有 API Key 配置（敏感信息脱敏）"""
    keys = _load_keys()
    safe = {}
    for provider, data in keys.items():
        # SP-API 特殊处理：显示三个字段的配置状态
        if provider == "amazon_sp":
            client_id = data.get("client_id", "")
            client_secret = data.get("client_secret", "")
            refresh_token = data.get("refresh_token", "")
            safe[provider] = {
                "label": data.get("label", provider),
                "models": data.get("models", []),
                "configured": bool(client_id and client_secret and refresh_token),
                "masked": None,
                "fields": data.get("fields", []),
                # 各字段脱敏
                "client_id_masked": mask_string(client_id),
                "client_secret_masked": mask_string(client_secret),
                "refresh_token_masked": mask_string(refresh_token),
            }
        else:
            key = data.get("key", "")
            safe[provider] = {
                "label": data.get("label", provider),
                "models": data.get("models", []),
                "configured": bool(key),
                "masked": mask_string(key),
            }
    return APIResponse(data=safe)


def mask_string(s: str) -> str:
    """脱敏：保留前 4 后 4 位"""
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return s[:4] + "****" + s[-4:]


@router.post("/update")
async def update_key(req: KeyUpdateRequest):
    """更新单个服务商配置（支持 SP-API 多字段）"""
    keys = _load_keys()
    if req.provider not in keys:
        keys[req.provider] = {"key": "", "label": req.provider, "models": []}

    if req.provider == "amazon_sp":
        # SP-API：更新三个独立字段
        if req.client_id:
            keys[req.provider]["client_id"] = req.client_id
        if req.client_secret:
            keys[req.provider]["client_secret"] = req.client_secret
        if req.refresh_token:
            keys[req.provider]["refresh_token"] = req.refresh_token
        configured = bool(
            keys[req.provider].get("client_id") and
            keys[req.provider].get("client_secret") and
            keys[req.provider].get("refresh_token")
        )
    else:
        # 其他服务商：单个 key
        keys[req.provider]["key"] = req.api_key
        configured = bool(req.api_key)

    _save_keys(keys)
    return APIResponse(data={"provider": req.provider, "configured": configured}, message="已保存")


@router.post("/batch-update")
async def batch_update_keys(req: KeyBatchUpdateRequest):
    """批量更新 API Key"""
    keys = _load_keys()
    updated = []
    for provider, api_key in req.keys.items():
        if provider not in keys:
            keys[provider] = {"key": "", "label": provider, "models": []}
        keys[provider]["key"] = api_key
        updated.append(provider)
    _save_keys(keys)
    return APIResponse(data={"updated": updated}, message=f"已更新 {len(updated)} 个配置")


@router.delete("/{provider}")
async def delete_key(provider: str):
    """删除/清除 API Key"""
    keys = _load_keys()
    if provider in keys:
        if provider == "amazon_sp":
            keys[provider]["client_id"] = ""
            keys[provider]["client_secret"] = ""
            keys[provider]["refresh_token"] = ""
        else:
            keys[provider]["key"] = ""
        _save_keys(keys)
    return APIResponse(data={"provider": provider}, message="已清除")


@router.post("/test/{provider}")
async def test_key(provider: str):
    """测试 API Key 是否有效"""
    keys = _load_keys()

    if provider == "amazon_sp":
        client_id = keys.get("amazon_sp", {}).get("client_id", "")
        client_secret = keys.get("amazon_sp", {}).get("client_secret", "")
        refresh_token = keys.get("amazon_sp", {}).get("refresh_token", "")

        if not all([client_id, client_secret, refresh_token]):
            return APIResponse(data={"valid": False, "message": "SP-API 凭证未配置完整，需要客户端 ID、客户端密钥和刷新令牌"})

        # 测试 SP-API 连通性
        import httpx
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    "https://api.amazon.com/auth/o2/token",
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token,
                        "client_id": client_id,
                        "client_secret": client_secret,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    return APIResponse(data={
                        "valid": True,
                        "message": "SP-API 认证成功",
                        "token_type": data.get("token_type", ""),
                    })
                else:
                    # 解析 Amazon 错误响应
                    detail = f"HTTP {resp.status_code}"
                    try:
                        err_data = resp.json()
                        err_type = err_data.get("error", "")
                        err_desc = err_data.get("error_description", "")
                        if err_type == "unauthorized_client":
                            detail = (
                                f"未授权客户端 (unauthorized_client) — {err_desc}\n\n"
                                f"可能原因：\n"
                                f"1) SP-API 应用尚未发布（Developer Console → 找到应用 → 点击 Publish）\n"
                                f"2) 应用未分配 Role 权限（必须添加 Product Listing / Pricing 等角色）\n"
                                f"3) Refresh Token 已过期，需重新走 LWA 授权流程\n"
                                f"4) Client ID/Secret 与生成 Refresh Token 的应用不匹配"
                            )
                        elif err_desc:
                            detail = f"{err_type}: {err_desc}" if err_type else err_desc
                        elif err_type:
                            detail = f"错误类型: {err_type}"
                        else:
                            detail = f"HTTP {resp.status_code}: {resp.text[:200]}"
                    except Exception:
                        detail = f"HTTP {resp.status_code}: {resp.text[:200]}"
                    return APIResponse(data={
                        "valid": False,
                        "message": f"认证失败 — {detail}",
                    })
        except Exception as e:
            return APIResponse(data={"valid": False, "message": f"连接失败: {str(e)}"})

    key = keys.get(provider, {}).get("key", "")
    if not key:
        return APIResponse(data={"valid": False, "message": "未配置 API Key"})

    # 简单连通性测试
    import httpx
    test_urls = {
        "openai": ("https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"}),
        "claude": ("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}),
        "deepseek": ("https://api.deepseek.com/v1/models", {"Authorization": f"Bearer {key}"}),
    }

    if provider in test_urls:
        try:
            url, headers = test_urls[provider]
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url, headers=headers)
                valid = resp.status_code < 500
                return APIResponse(data={"valid": valid, "status": resp.status_code, "message": "连接成功" if valid else f"返回 {resp.status_code}"})
        except Exception as e:
            return APIResponse(data={"valid": False, "message": str(e)})

    return APIResponse(data={"valid": True, "message": "已配置（连通性测试未实现）"})