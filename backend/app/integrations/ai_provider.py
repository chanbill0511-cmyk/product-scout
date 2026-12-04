"""通用 AI 调用使用 DeepSeek。"""
import json
import os
import re
from dataclasses import dataclass
from typing import Annotated, AsyncGenerator, Optional

from pydantic import StringConstraints

from app.config import settings
from app.services.credential_store import read_credentials


DEEPSEEK_DEFAULT_MODEL = "deepseek-flash"
DEEPSEEK_PRO_MODEL = "deepseek-v4-pro"
DEEPSEEK_API_BASE = "https://api.deepseek.com/v1"
DEEPSEEK_MODEL_GROUPS = {
    "fast": [DEEPSEEK_DEFAULT_MODEL],
    "premium": [DEEPSEEK_PRO_MODEL],
}
DEEPSEEK_MODEL_DESCRIPTIONS = {
    DEEPSEEK_DEFAULT_MODEL: "快速响应",
    DEEPSEEK_PRO_MODEL: "高性能",
}
DEEPSEEK_MODEL_PATTERN = r"^(?:[A-Za-z0-9][A-Za-z0-9._:-]{0,127})?$"
DeepSeekModelName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=DEEPSEEK_MODEL_PATTERN)]


@dataclass
class ModelConfig:
    model: str
    api_key: str = ""
    api_base: str = DEEPSEEK_API_BASE
    temperature: float = 0.7
    max_tokens: int = 4096


@dataclass(frozen=True)
class LocalOllamaConfig:
    model: str = "qwen3.5:9b"
    api_base: str = "http://localhost:11434/v1"


LOCAL_OLLAMA = LocalOllamaConfig()


def _load_api_key_from_settings(provider_name: str) -> str:
    """从私有配置文件读取 API Key。"""
    return read_credentials().get(provider_name, {}).get("key", "") or ""


def deepseek_model_override(record: dict) -> str:
    value = record.get("model")
    if not isinstance(value, str) or not re.fullmatch(DEEPSEEK_MODEL_PATTERN, value.strip()):
        return ""
    name = value.strip()
    return {
        "deepseek-chat": DEEPSEEK_DEFAULT_MODEL,
        "deepseek-v4-flash": DEEPSEEK_DEFAULT_MODEL,
        "deepseek-reasoner": DEEPSEEK_PRO_MODEL,
    }.get(name, name)


def deepseek_config(record: Optional[dict] = None) -> ModelConfig:
    if record is None:
        record = read_credentials().get("deepseek", {})
    key = (record.get("key") or "").strip() or os.getenv("DEEPSEEK_API_KEY") or settings.DEEPSEEK_API_KEY or ""
    return ModelConfig(model=deepseek_model_override(record) or DEEPSEEK_DEFAULT_MODEL, api_key=key)


class DeepSeekProvider:
    def __init__(self, config: ModelConfig):
        self.config = config

    async def chat(self, messages: list, system_prompt: str = "", *, json_output: bool = False,
                   raise_http_errors: bool = False) -> str:
        import httpx

        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        for m in messages:
            formatted.append({"role": m["role"], "content": m["content"]})

        base_url = self.config.api_base
        api_key = self.config.api_key or ""

        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": self.config.model,
                    "messages": formatted,
                    "temperature": self.config.temperature,
                    "max_tokens": self.config.max_tokens,
                    "thinking": {"type": "disabled"},
                    **({"response_format": {"type": "json_object"}} if json_output else {}),
                },
            )
            if response.status_code != 200:
                if raise_http_errors:
                    response.raise_for_status()
                return f"API 请求失败 (HTTP {response.status_code})：{response.text[:300]}"
            data = response.json()
            return data["choices"][0]["message"]["content"] or ""

    async def stream_chat(self, messages: list, system_prompt: str = "") -> AsyncGenerator[str, None]:
        import httpx

        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        for m in messages:
            formatted.append({"role": m["role"], "content": m["content"]})

        base_url = self.config.api_base
        api_key = self.config.api_key or ""

        async with httpx.AsyncClient(timeout=120) as client:
            async with client.stream(
                "POST",
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": self.config.model,
                    "messages": formatted,
                    "temperature": self.config.temperature,
                    "max_tokens": self.config.max_tokens,
                    "thinking": {"type": "disabled"},
                    "stream": True,
                },
            ) as response:
                if response.status_code != 200:
                    body = await response.aread()
                    yield f"API 请求失败 (HTTP {response.status_code})：{body.decode()[:300]}"
                    return

                async for line in response.aiter_lines():
                    if line.startswith("data: "):
                        data_str = line[6:]
                        if data_str == "[DONE]":
                            break
                        try:
                            data = json.loads(data_str)
                            delta = data["choices"][0].get("delta", {})
                            content = delta.get("content", "")
                            if content:
                                yield content
                        except (json.JSONDecodeError, KeyError, IndexError):
                            continue


class AIProvider:
    """统一的 AI 调用入口"""

    SYSTEM_PROMPT = """你是一位资深的跨境电商选品专家，专注于亚马逊平台，拥有 10 年运营经验。

你的核心能力：
1. 市场分析：评估品类市场规模、增长趋势、季节性、利润空间
2. 竞争分析：评估竞品数量、质量、定价策略、差异化机会
3. 风险识别：识别专利、商标、合规、平台政策风险
4. 供应链建议：评估成本结构、推荐供应商策略

分析原则：
- 基于数据，不做主观臆断
- 明确标注每个结论的置信度
- 对风险项给出明确的等级和规避建议
- 给出可执行的具体操作建议
- 使用中文回复，保持专业但易懂
- 使用 Markdown 格式输出"""

    def __init__(self):
        config = deepseek_config()
        self.model_name = config.model
        self._provider = DeepSeekProvider(config) if config.api_key else None

    @property
    def is_configured(self) -> bool:
        return self._provider is not None

    async def chat(self, messages: list, system_prompt: str = "") -> str:
        """单次对话"""
        if not self._provider:
            return "未配置 DeepSeek API Key。请在「连接与数据源」中保存 API Key 后重试。"
        try:
            return await self._provider.chat(messages, system_prompt or self.SYSTEM_PROMPT)
        except Exception as e:
            return f"AI 服务暂时不可用：{str(e)}。请检查 API Key 和网络连接。"

    async def stream_chat(self, messages: list, system_prompt: str = "") -> AsyncGenerator[str, None]:
        """流式对话"""
        if not self._provider:
            yield "未配置 DeepSeek API Key。请在「连接与数据源」中保存 API Key 后重试。"
            return
        try:
            async for chunk in self._provider.stream_chat(messages, system_prompt or self.SYSTEM_PROMPT):
                yield chunk
        except Exception as e:
            yield f"\n\n> ❌ AI 服务出错：{str(e)}"

    @staticmethod
    def get_available_models() -> dict:
        """获取预设模型和已保存的自定义模型。"""
        groups = dict(DEEPSEEK_MODEL_GROUPS)
        descriptions = dict(DEEPSEEK_MODEL_DESCRIPTIONS)
        current = deepseek_config().model
        if current not in descriptions:
            groups["custom"] = [current]
            descriptions[current] = "设置中保存的模型"
        return {
            "current_model": current,
            "groups": groups,
            "models": {
                name: {
                    "provider": "deepseek",
                    "model": name,
                    "description": description,
                    "requires_api_key": True,
                }
                for name, description in descriptions.items()
            },
        }
