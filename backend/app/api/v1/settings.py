"""API Key 配置管理接口"""
import json
import os
import re
import uuid
from pathlib import Path
from typing import Annotated, Literal, Optional

import httpx
from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.config import settings
from app.core.workspace import workspace_scope
from app.core.selection_db import RevisionConflict, SelectionDatabaseError
from app.integrations.ai_provider import (
    DEEPSEEK_API_BASE, DEEPSEEK_DEFAULT_MODEL, DEEPSEEK_MODEL_DESCRIPTIONS, DeepSeekModelName,
    deepseek_config, deepseek_model_override,
)
from app.integrations.google_patents_fetcher import (
    build_google_bigquery_client,
    google_patents_is_configured,
    resolve_google_credentials_path,
)
from app.schemas.common import APIResponse
from app.services.integration_runtime_service import (
    AMAZON_SP, CANDIDATE_SUMMARY_AI, CANDIDATE_SUMMARY_AI_SCOPE, SCRAPER_1688,
    external_calls_disabled, integration_runtime,
)
from app.services import runtime_health

router = APIRouter()


class RuntimeMonitoringSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    interval_seconds: int

    @field_validator("interval_seconds")
    @classmethod
    def valid_interval(cls, value: int) -> int:
        if value not in runtime_health.INTERVAL_OPTIONS:
            raise ValueError("Unsupported monitoring interval")
        return value


def _monitoring_root():
    folder = os.getenv("SCOUT_CONTROL")
    if folder and workspace_scope() == "test" and not external_calls_disabled():
        root = Path(folder)
        if root.is_absolute() and root.is_dir():
            return root
    return None


@router.get("/runtime-monitoring")
def get_runtime_monitoring():
    root = _monitoring_root()
    if root is None:
        return APIResponse(data={"available": False})
    try:
        config = runtime_health.observer_settings(root)
    except ValueError:
        return APIResponse(data=dict(available=True, invalid=True,
                                     **runtime_health.public_settings(runtime_health.DEFAULT_SETTINGS)))
    except OSError as exc:
        raise HTTPException(503, detail="无法读取本机监控配置") from exc
    return APIResponse(data=dict(available=True, **runtime_health.public_settings(config)))


@router.put("/runtime-monitoring")
def update_runtime_monitoring(body: RuntimeMonitoringSettings):
    root = _monitoring_root()
    if root is None:
        raise HTTPException(503, detail="当前工作区未接入本机监控")
    try:
        config = runtime_health.save_observer_settings(root, body.enabled, body.interval_seconds)
    except OSError as exc:
        raise HTTPException(503, detail="未能保存本机监控配置") from exc
    return APIResponse(data=dict(available=True, **runtime_health.public_settings(config)))


from app.services.credential_store import read_credentials, write_credentials, sp_credentials_status, credential_path, load_sp_account_settings

# Private credential storage; the old tracked file is never read implicitly.
SETTINGS_FILE = credential_path()

# 默认配置模板
DEFAULT_KEYS = {
    "deepseek": {"key": "", "label": "DeepSeek", "models": list(DEEPSEEK_MODEL_DESCRIPTIONS)},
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
    "sellersprite": {"key": "", "label": "卖家精灵 Open API", "models": []},
    "jungle_scout": {"key": "", "label": "Jungle Scout", "models": []},
    "patentsview": {"key": "", "label": "USPTO PatentsView", "models": []},
    "google_patents": {"key": "", "label": "Google Patents BigQuery Project", "models": []},
    "euipo": {"key": "", "label": "EUIPO API", "models": []},
    "wipo": {"key": "", "label": "WIPO PATENTSCOPE Credentials", "models": []},
}
LEGACY_AI_PROVIDERS = {"claude", "openai", "ollama"}


def _load_keys() -> dict:
    saved = read_credentials(SETTINGS_FILE)
    return {provider: {**defaults, **saved.get(provider, {})} for provider, defaults in DEFAULT_KEYS.items()} | {
        provider: data for provider, data in saved.items() if provider not in DEFAULT_KEYS}


def _save_keys(data: dict):
    existing = read_credentials(SETTINGS_FILE)
    # Do not persist untouched empty SP defaults when saving another provider:
    # their presence would wrongly shadow an explicitly configured env group.
    saved = {provider: value for provider, value in data.items()
             if provider in existing or value != DEFAULT_KEYS.get(provider)}
    write_credentials(saved, SETTINGS_FILE)


def _reload_provider(provider: str) -> None:
    if provider == "amazon_sp":
        from app.integrations.sp_api import sp_api
        sp_api.reload_credentials()


class KeyUpdateRequest(BaseModel):
    provider: str = Field(..., description="服务商名称")
    api_key: str = Field("", description="API Key（单字段服务商）")
    model: Optional[DeepSeekModelName] = Field(None, description="DeepSeek 模型名；省略保留，空串恢复默认")
    # SP-API 专用字段
    client_id: str = Field("", description="SP-API 客户端 ID")
    client_secret: str = Field("", description="SP-API 客户端密钥")
    refresh_token: str = Field("", description="SP-API 刷新令牌")
    seller_id: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9]*$", description="卖家ID；省略保留，空串清除")

    @field_validator("seller_id", mode="before")
    @classmethod
    def trim_seller_id(cls, value):
        return value.strip() if isinstance(value, str) else value


class KeyBatchUpdateRequest(BaseModel):
    keys: dict[str, str] = Field(..., description="批量 Key 更新 {provider: api_key}")


RuntimeProvider = Literal["amazon_sp", "scraper_1688", "candidate_summary_ai"]
RuntimeIfMatch = Annotated[Optional[list[str]], Header(alias="If-Match")]
ProjectId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")]


class RuntimePolicyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Optional[bool] = Field(default=None, strict=True)
    daily_limit: Optional[int] = Field(default=None, strict=True, ge=0, le=1000)
    scheduled_enabled: Optional[bool] = Field(default=None, strict=True)
    scheduled_project_ids: Optional[list[ProjectId]] = Field(default=None, max_length=20)


class ScraperRuntimePolicyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Optional[bool] = None
    daily_navigation_limit: Optional[int] = None
    max_listing_pages: Optional[int] = None
    max_navigation_pages_per_task: Optional[int] = None
    max_pending_tasks: Optional[int] = None
    max_task_attempts: Optional[int] = None


def _runtime_revision(if_match: Optional[list[str]]) -> int:
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED"})
    value = if_match[0].strip() if len(if_match) == 1 else ""
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if not re.fullmatch(r"[0-9]{1,19}", value):
        raise HTTPException(status_code=422, detail={"code": "INVALID_REVISION"})
    return int(value)


def _runtime_status() -> dict:
    from app.integrations.scraper_1688_client import scraper_1688
    from app.integrations.sp_api import sp_api

    return integration_runtime.status({
        AMAZON_SP: (sp_api.is_configured, sp_api.credential_scope),
        SCRAPER_1688: (bool(scraper_1688.base_url), scraper_1688.runtime_scope),
        CANDIDATE_SUMMARY_AI: (True, CANDIDATE_SUMMARY_AI_SCOPE),
    })


@router.get("/runtime")
def get_runtime():
    try:
        return APIResponse(data=_runtime_status(), source="real")
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail={"code": "INTEGRATION_RUNTIME_UNAVAILABLE"}) from exc


@router.get("/runtime/attempts")
def get_runtime_attempts(provider: Optional[RuntimeProvider] = None, limit: int = Query(50, ge=1, le=100)):
    try:
        return APIResponse(data={"attempts": integration_runtime.history(provider, limit)}, source="real")
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail={"code": "INTEGRATION_RUNTIME_UNAVAILABLE"}) from exc


@router.get("/runtime/results")
def get_runtime_results(limit: int = Query(50, ge=1, le=100)):
    try:
        return APIResponse(data={"results": integration_runtime.detached_results(limit)}, source="real")
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail={"code": "INTEGRATION_RUNTIME_UNAVAILABLE"}) from exc


@router.get("/runtime/results/{result_id}")
def get_runtime_result(result_id: uuid.UUID):
    try:
        result = integration_runtime.detached_result(str(result_id))
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail={"code": "INTEGRATION_RUNTIME_UNAVAILABLE"}) from exc
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "INTEGRATION_RESULT_NOT_FOUND"})
    return APIResponse(data=result, source="real")


async def _scraper_control(method: str, path: str, **kwargs):
    from app.integrations.scraper_1688_client import scraper_1688

    try:
        result = await scraper_1688.runtime_request(method, path, **kwargs)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in {409, 422, 428}:
            try:
                detail = exc.response.json().get("detail")
            except (ValueError, AttributeError):
                detail = None
            raise HTTPException(status_code=exc.response.status_code, detail=detail or {"code": "SCRAPER_POLICY_REJECTED"}) from exc
        raise HTTPException(status_code=503, detail={"code": "SCRAPER_CONTROL_UNAVAILABLE"}) from exc
    except (httpx.RequestError, ValueError):
        raise HTTPException(status_code=503, detail={"code": "SCRAPER_CONTROL_UNAVAILABLE"})
    return APIResponse(data=result, source="real")


@router.get("/runtime/scraper-control")
async def get_scraper_control():
    return await _scraper_control("GET", "/runtime")


@router.get("/runtime/scraper-control/attempts")
async def get_scraper_attempts(limit: int = Query(50, ge=1, le=100)):
    return await _scraper_control("GET", "/runtime/attempts", params={"limit": limit})


@router.patch("/runtime/scraper-control")
async def patch_scraper_control(payload: ScraperRuntimePolicyPatch, if_match: RuntimeIfMatch = None):
    revision = _runtime_revision(if_match)
    return await _scraper_control("PATCH", "/runtime", headers={"If-Match": str(revision)}, json=payload.model_dump(exclude_unset=True))


@router.patch("/runtime/{provider}")
def patch_runtime_policy(provider: RuntimeProvider, payload: RuntimePolicyPatch, if_match: RuntimeIfMatch = None):
    revision = _runtime_revision(if_match)
    changes = payload.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()) or (provider == SCRAPER_1688 and set(changes) - {"enabled"}):
        raise HTTPException(status_code=422, detail={"code": "INVALID_RUNTIME_POLICY"})
    if provider == CANDIDATE_SUMMARY_AI and (
        set(changes) - {"enabled", "daily_limit"} or changes.get("daily_limit", 0) > 20
    ):
        raise HTTPException(status_code=422, detail={"code": "INVALID_RUNTIME_POLICY", "message": "候选 AI 摘要仅支持手动调用和每日 0–20 次额度"})
    if "scheduled_project_ids" in changes:
        changes["scheduled_project_ids"] = list(dict.fromkeys(changes["scheduled_project_ids"]))
    try:
        integration_runtime.update_policy(provider, changes, expected_revision=revision)
        status = next(item for item in _runtime_status()["providers"] if item["provider"] == provider)
    except RevisionConflict as exc:
        raise HTTPException(status_code=409, detail={
            "code": "REVISION_CONFLICT", "expected_revision": exc.expected_revision, "current_revision": exc.current_revision,
        }) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_RUNTIME_POLICY", "message": str(exc)}) from exc
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail={"code": "INTEGRATION_RUNTIME_UNAVAILABLE"}) from exc
    return APIResponse(data=status, source="real")


@router.get("")
async def get_settings():
    """获取所有 API Key 配置（敏感信息脱敏）"""
    keys = _load_keys()
    safe = {}
    for provider, data in keys.items():
        if provider in LEGACY_AI_PROVIDERS:
            continue
        if provider == "deepseek":
            config = deepseek_config(data)
            safe[provider] = {
                "label": DEFAULT_KEYS[provider]["label"],
                "models": DEFAULT_KEYS[provider]["models"],
                "model": deepseek_model_override(data),
                "default_model": DEEPSEEK_DEFAULT_MODEL,
                "effective_model": config.model,
                "configured": bool(config.api_key),
                "key_saved": bool(data.get("key")),
                "masked": mask_string(config.api_key),
            }
            continue
        # SP-API 特殊处理：显示三个字段的配置状态
        if provider == "amazon_sp":
            state = sp_credentials_status(SETTINGS_FILE)
            client_id, client_secret, refresh_token = state["credentials"]
            safe[provider] = {
                "label": data.get("label", provider),
                "models": data.get("models", []),
                "configured": state["configured"],
                "source": state["source"],
                "credential_source": state["source"],
                "seller_id": load_sp_account_settings(SETTINGS_FILE)["seller_id"],
                "masked": None,
                "fields": data.get("fields", []),
                # 各字段脱敏
                "client_id_masked": mask_string(client_id),
                "client_secret_masked": "****" if client_secret else "",
                "refresh_token_masked": "****" if refresh_token else "",
            }
        else:
            key = data.get("key", "")
            if provider == "keepa":
                key = read_credentials(SETTINGS_FILE).get(provider, {}).get("key", settings.KEEPA_API_KEY) or ""
            # 特殊：Google Patents BigQuery 可从环境变量配置
            if provider == "google_patents":
                configured = google_patents_is_configured()
                masked = mask_string(key) if key else mask_string(settings.GOOGLE_CLOUD_PROJECT) if settings.GOOGLE_CLOUD_PROJECT else ""
            else:
                configured = bool(key)
                masked = mask_string(key)
            safe[provider] = {
                "label": data.get("label", provider),
                "models": data.get("models", []),
                "configured": configured,
                "masked": masked,
            }
    return APIResponse(data=safe)


@router.get("/patent-sources")
async def get_patent_source_settings():
    """获取外观专利数据源配置状态（不返回任何密钥明文）。"""
    local_keys = _load_keys()
    patentsview_key = settings.PATENTSVIEW_API_KEY or local_keys.get("patentsview", {}).get("key", "")
    google_project = settings.GOOGLE_CLOUD_PROJECT or local_keys.get("google_patents", {}).get("key", "")
    google_ready = google_patents_is_configured()
    euipo_key = settings.EUIPO_API_KEY or local_keys.get("euipo", {}).get("key", "")
    wipo_credentials = "configured" if (settings.WIPO_API_USERNAME and settings.WIPO_API_PASSWORD) else local_keys.get("wipo", {}).get("key", "")
    sources = {
        "uspto": {
            "label": "USPTO / PatentsView",
            "configured": bool(patentsview_key),
            "status": "ready" if patentsview_key else "needs_key",
            "mode": "search_api" if patentsview_key else "manual_review_only",
            "env_vars": ["PATENTSVIEW_API_KEY"],
            "role": "美国外观专利主检索源",
            "next_action": "配置 PATENTSVIEW_API_KEY 或在本页保存 USPTO PatentsView Key 后可执行官方 Search API 检索" if not patentsview_key else "已配置，可进行官方 API 检索",
        },
        "google_patents": {
            "label": "Google Patents",
            "configured": google_ready,
            "status": "bigquery_ready" if google_ready else "manual_link_only",
            "mode": "bigquery" if google_ready else "manual_review_link",
            "env_vars": ["GOOGLE_PATENTS_BIGQUERY_ENABLED", "GOOGLE_CLOUD_PROJECT", "GOOGLE_APPLICATION_CREDENTIALS"],
            "role": "辅助复核同族、引用和图片线索",
            "next_action": "配置 Google BigQuery 项目和 GOOGLE_APPLICATION_CREDENTIALS；不建议抓取 Google Patents 页面" if not google_ready else "已配置 BigQuery，可执行公共专利数据查询",
        },
        "euipo": {
            "label": "EUIPO / DesignView",
            "configured": bool(euipo_key),
            "status": "api_key_configured" if euipo_key else "manual_link_only",
            "mode": "api_reserved" if euipo_key else "manual_review_link",
            "env_vars": ["EUIPO_API_KEY"],
            "role": "欧盟/欧洲外观设计复核",
            "next_action": "申请 EUIPO API Portal 权限并确认 DesignView/Design endpoint 后再启用自动查询",
        },
        "wipo": {
            "label": "WIPO PATENTSCOPE",
            "configured": bool(wipo_credentials),
            "status": "credentials_configured" if wipo_credentials else "manual_link_only",
            "mode": "soap_reserved" if wipo_credentials else "manual_review_link",
            "env_vars": ["WIPO_API_USERNAME", "WIPO_API_PASSWORD"],
            "role": "国际专利文献补充复核",
            "next_action": "确认 PATENTSCOPE Web Services 授权/费用/调用协议后再启用自动查询",
        },
    }
    configured = sum(1 for item in sources.values() if item["configured"])
    return APIResponse(data={
        "sources": sources,
        "configured_count": configured,
        "total": len(sources),
        "summary": f"已配置 {configured}/{len(sources)} 个外观专利数据源；未配置源仅展示人工复核入口。",
    }, source="real")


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
    if req.model is not None and req.provider != "deepseek":
        raise HTTPException(422, detail={"code": "INVALID_MODEL_PROVIDER", "message": "模型名仅适用于 DeepSeek"})
    keys = _load_keys()
    if req.provider not in keys:
        keys[req.provider] = {"key": "", "label": req.provider, "models": []}

    if req.provider == "amazon_sp":
        supplied = {field: getattr(req, field).strip() for field in ("client_id", "client_secret", "refresh_token")}
        existing = read_credentials(SETTINGS_FILE).get("amazon_sp")
        if req.seller_id is not None and existing is None and not all(supplied.values()):
            raise HTTPException(422, detail={"code": "SP_ACCOUNT_ENV_MANAGED", "message": "环境凭据请通过 SP_API_SELLER_ID 配置卖家ID；切换本地来源须提供完整凭据"})
        if any(supplied.values()) and existing is None and not all(supplied.values()):
            raise HTTPException(422, detail={"code": "SP_CREDENTIAL_GROUP_REQUIRED", "message": "首次文件配置需完整填写三个字段，不能与环境变量混配"})
        for field, value in supplied.items():
            if value:
                keys[req.provider][field] = value
        if any(supplied.values()):
            keys[req.provider].pop("disabled", None)
        if req.seller_id is not None:
            keys[req.provider]["seller_id"] = req.seller_id
        configured = bool(all(keys[req.provider].get(field) for field in supplied) and not keys[req.provider].get("disabled"))
    elif req.provider == "deepseek":
        record = keys["deepseek"]
        if req.api_key.strip():
            record["key"] = req.api_key.strip()
        if req.model:
            record["model"] = deepseek_model_override({"model": req.model})
        elif req.model == "":
            record.pop("model", None)
        configured = bool(deepseek_config(record).api_key)
    else:
        # 其他服务商：单个 key
        keys[req.provider]["key"] = req.api_key
        configured = bool(req.api_key)

    _save_keys(keys)
    _reload_provider(req.provider)
    state = sp_credentials_status(SETTINGS_FILE) if req.provider == "amazon_sp" else None
    return APIResponse(data={"provider": req.provider, "configured": state["configured"] if state else configured, **({"source": state["source"]} if state else {})}, message="已保存")


@router.post("/batch-update")
async def batch_update_keys(req: KeyBatchUpdateRequest):
    """批量更新 API Key"""
    keys = _load_keys()
    updated = []
    for provider, api_key in req.keys.items():
        if provider == "amazon_sp":
            raise HTTPException(422, detail={"code": "SP_CREDENTIAL_GROUP_REQUIRED"})
        if provider not in keys:
            keys[provider] = {"key": "", "label": provider, "models": []}
        keys[provider]["key"] = api_key
        updated.append(provider)
    _save_keys(keys)
    if "amazon_sp" in updated:
        _reload_provider("amazon_sp")
    return APIResponse(data={"updated": updated}, message=f"已更新 {len(updated)} 个配置")


@router.get("/app-health")
async def app_health():
    return APIResponse(data={
        "status": "ok",
        "version": settings.APP_VERSION,
        "app_name": settings.APP_NAME,
    }, source="real")


@router.delete("/{provider}")
async def delete_key(provider: str):
    """删除/清除 API Key"""
    keys = _load_keys()
    if provider in keys:
        if provider == "amazon_sp":
            keys[provider]["client_id"] = ""
            keys[provider]["client_secret"] = ""
            keys[provider]["refresh_token"] = ""
            keys[provider]["disabled"] = True
        else:
            keys[provider]["key"] = ""
        _save_keys(keys)
        _reload_provider(provider)
    return APIResponse(data={"provider": provider}, message="已清除")


@router.post("/test/{provider}")
async def test_key(provider: str):
    """测试 API Key 是否有效"""
    if provider == "amazon_sp":
        from app.integrations.sp_api import sp_api

        # 仅 LWA；本地拒绝、缓存令牌与实际认证分别报告，不绕过策略。
        diagnostic = await sp_api.diagnose_authentication()
        return APIResponse(data=diagnostic, message=diagnostic["message"], source="real")

    keys = _load_keys()
    if provider == "google_patents":
        # 测试 BigQuery 连接
        project = settings.GOOGLE_CLOUD_PROJECT or keys.get("google_patents", {}).get("key", "")
        if not settings.GOOGLE_PATENTS_BIGQUERY_ENABLED or not project:
            return APIResponse(data={"valid": False, "message": "BigQuery 未配置或已禁用"})

        creds_path = resolve_google_credentials_path()
        if not creds_path or not creds_path.exists():
            return APIResponse(data={"valid": False, "message": f"Service account 凭证不存在: {creds_path}"})

        try:
            from google.cloud import bigquery
            client = build_google_bigquery_client(project)
            # 轻量查询：仅验证项目连通性
            query = """
            SELECT 1 AS ok
            """
            job_config = bigquery.QueryJobConfig(
                maximum_bytes_billed=max(1, int(settings.GOOGLE_BIGQUERY_MAX_BYTES_BILLED)),
                use_query_cache=True,
            )
            rows = list(client.query(query, job_config=job_config).result())
            if not rows:
                return APIResponse(data={"valid": False, "message": "BigQuery 连接成功，但验证查询未返回数据"})
            return APIResponse(data={"valid": True, "message": f"BigQuery 连接正常 (project: {project})"})
        except Exception as e:
            return APIResponse(data={"valid": False, "message": f"BigQuery 连接失败: {str(e)}"})

    key = deepseek_config(keys["deepseek"]).api_key if provider == "deepseek" else keys.get(provider, {}).get("key", "")
    if not key:
        return APIResponse(data={"valid": False, "message": "未配置 API Key"})

    # 简单连通性测试
    import httpx
    test_urls = {
        "openai": ("https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"}),
        "claude": ("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}),
        "deepseek": (f"{DEEPSEEK_API_BASE}/models", {"Authorization": f"Bearer {key}"}),
    }

    if provider in test_urls:
        try:
            url, headers = test_urls[provider]
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url, headers=headers)
                valid = resp.is_success if provider == "deepseek" else resp.status_code < 500
                message = "DeepSeek API Key 验证通过" if provider == "deepseek" else "连接成功"
                return APIResponse(data={"valid": valid, "status": resp.status_code, "message": message if valid else f"返回 {resp.status_code}"})
        except Exception as e:
            return APIResponse(data={"valid": False, "message": str(e)})

    return APIResponse(data={"valid": True, "message": "已配置（连通性测试未实现）"})
