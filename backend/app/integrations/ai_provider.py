"""多模型 AI 统一接口

支持模型：
- Claude (Anthropic) — Claude Sonnet 4, Claude Opus 4, Claude Haiku 3.5
- OpenAI (GPT-4.1, GPT-4o, GPT-4o-mini, o4-mini, o3-mini)
- DeepSeek (deepseek-v4-pro, deepseek-v4-flash, deepseek-chat, deepseek-reasoner)
- 本地模型 (Ollama 兼容)
- 自定义 API 兼容 (Groq, Together, Fireworks 等)
"""
import os
import json
from pathlib import Path
from abc import ABC, abstractmethod
from typing import AsyncGenerator, Optional
from dataclasses import dataclass, field


@dataclass
class ModelConfig:
    provider: str           # anthropic / openai / deepseek / ollama / custom
    model: str
    api_key: str = ""
    api_base: str = ""      # 自定义 API 地址
    temperature: float = 0.7
    max_tokens: int = 4096


def _load_api_key_from_settings(provider_name: str) -> str:
    """从 api_keys.json 读取已保存的 API Key"""
    try:
        settings_file = Path(__file__).resolve().parent.parent.parent / "api_keys.json"
        if settings_file.exists():
            data = json.loads(settings_file.read_text())
            return data.get(provider_name, {}).get("key", "")
    except Exception:
        pass
    return ""


# 模型预设 — 保持最新
MODEL_PRESETS = {
    # === Anthropic Claude ===
    "claude-sonnet-4": ModelConfig(
        provider="anthropic", model="claude-sonnet-4-20250514",
        temperature=0.7, max_tokens=4096,
    ),
    "claude-opus-4": ModelConfig(
        provider="anthropic", model="claude-opus-4-20250514",
        temperature=0.7, max_tokens=4096,
    ),
    "claude-haiku-3.5": ModelConfig(
        provider="anthropic", model="claude-3-5-haiku-20241022",
        temperature=0.7, max_tokens=4096,
    ),
    "claude-sonnet-4.5": ModelConfig(
        provider="anthropic", model="claude-sonnet-4-5-20250929",
        temperature=0.7, max_tokens=8192,
    ),

    # === OpenAI ===
    "gpt-4.1": ModelConfig(
        provider="openai", model="gpt-4.1",
        temperature=0.7, max_tokens=4096,
    ),
    "gpt-4.1-mini": ModelConfig(
        provider="openai", model="gpt-4.1-mini",
        temperature=0.7, max_tokens=4096,
    ),
    "gpt-4o": ModelConfig(
        provider="openai", model="gpt-4o",
        temperature=0.7, max_tokens=4096,
    ),
    "gpt-4o-mini": ModelConfig(
        provider="openai", model="gpt-4o-mini",
        temperature=0.7, max_tokens=4096,
    ),
    "o4-mini": ModelConfig(
        provider="openai", model="o4-mini",
        temperature=0.7, max_tokens=4096,
    ),
    "o3-mini": ModelConfig(
        provider="openai", model="o3-mini",
        temperature=0.7, max_tokens=4096,
    ),

    # === DeepSeek ===
    "deepseek-v4-pro": ModelConfig(
        provider="deepseek", model="deepseek-v4-pro",
        api_base="https://api.deepseek.com/v1",
        temperature=0.7, max_tokens=8192,
    ),
    "deepseek-v4-flash": ModelConfig(
        provider="deepseek", model="deepseek-v4-flash",
        api_base="https://api.deepseek.com/v1",
        temperature=0.7, max_tokens=4096,
    ),
    "deepseek-chat": ModelConfig(
        provider="deepseek", model="deepseek-chat",
        api_base="https://api.deepseek.com/v1",
        temperature=0.7, max_tokens=4096,
    ),
    "deepseek-reasoner": ModelConfig(
        provider="deepseek", model="deepseek-reasoner",
        api_base="https://api.deepseek.com/v1",
        temperature=0.7, max_tokens=4096,
    ),

    # === Ollama 本地 ===
    "ollama-qwen": ModelConfig(
        provider="ollama", model="qwen2.5:7b",
        api_base="http://localhost:11434/v1",
        temperature=0.7, max_tokens=4096,
    ),
    "ollama-llama": ModelConfig(
        provider="ollama", model="llama3.1:8b",
        api_base="http://localhost:11434/v1",
        temperature=0.7, max_tokens=4096,
    ),
    "ollama-deepseek": ModelConfig(
        provider="ollama", model="deepseek-r1:8b",
        api_base="http://localhost:11434/v1",
        temperature=0.7, max_tokens=4096,
    ),
}

# 模型分组
MODEL_GROUPS = {
    "premium": [
        "claude-sonnet-4", "claude-opus-4", "claude-sonnet-4.5",
        "gpt-4.1", "gpt-4o", "o4-mini",
        "deepseek-v4-pro", "deepseek-reasoner",
    ],
    "fast": [
        "claude-haiku-3.5", "gpt-4.1-mini", "gpt-4o-mini", "o3-mini",
        "deepseek-v4-flash", "deepseek-chat",
    ],
    "local": ["ollama-qwen", "ollama-llama", "ollama-deepseek"],
}

# 模型描述
MODEL_DESCRIPTIONS = {
    "claude-sonnet-4": "Anthropic Claude Sonnet 4 — 最佳中文理解，性价比高",
    "claude-opus-4": "Anthropic Claude Opus 4 — 最强推理能力，复杂分析",
    "claude-haiku-3.5": "Anthropic Claude Haiku 3.5 — 极速响应，轻量任务",
    "claude-sonnet-4.5": "Anthropic Claude Sonnet 4.5 — 最新模型，增强推理",
    "gpt-4.1": "OpenAI GPT-4.1 — 最新旗舰，指令遵循最佳",
    "gpt-4.1-mini": "OpenAI GPT-4.1 Mini — 最新轻量，性价比之选",
    "gpt-4o": "OpenAI GPT-4o — 多模态全能",
    "gpt-4o-mini": "OpenAI GPT-4o Mini — 经济实惠",
    "o4-mini": "OpenAI o4-mini — 推理增强，复杂逻辑",
    "o3-mini": "OpenAI o3-mini — 快速推理，STEM 优化",
    "deepseek-v4-pro": "DeepSeek V4 Pro — 最新旗舰，全能推理",
    "deepseek-v4-flash": "DeepSeek V4 Flash — 极速响应，高性价比",
    "deepseek-chat": "DeepSeek V3 — 国产标杆，超长上下文",
    "deepseek-reasoner": "DeepSeek R1 — 深度推理，思维链",
    "ollama-qwen": "本地 Qwen 2.5 7B — 免费本地运行",
    "ollama-llama": "本地 Llama 3.1 8B — 免费本地运行",
    "ollama-deepseek": "本地 DeepSeek R1 8B — 免费本地推理",
}


class BaseProvider(ABC):
    """AI Provider 基类"""

    def __init__(self, config: ModelConfig):
        self.config = config

    @abstractmethod
    async def chat(self, messages: list, system_prompt: str = "") -> str:
        ...

    @abstractmethod
    async def stream_chat(self, messages: list, system_prompt: str = "") -> AsyncGenerator[str, None]:
        ...


class AnthropicProvider(BaseProvider):
    """Claude API"""

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        import anthropic
        self.client = anthropic.AsyncAnthropic(api_key=config.api_key)

    async def chat(self, messages: list, system_prompt: str = "") -> str:
        formatted = []
        for m in messages:
            formatted.append({"role": m["role"], "content": m["content"]})

        response = await self.client.messages.create(
            model=self.config.model,
            max_tokens=self.config.max_tokens,
            system=system_prompt,
            messages=formatted,
        )
        return response.content[0].text

    async def stream_chat(self, messages: list, system_prompt: str = "") -> AsyncGenerator[str, None]:
        formatted = []
        for m in messages:
            formatted.append({"role": m["role"], "content": m["content"]})

        async with self.client.messages.stream(
            model=self.config.model,
            max_tokens=self.config.max_tokens,
            system=system_prompt,
            messages=formatted,
        ) as stream:
            async for text in stream.text_stream:
                yield text


class OpenAICompatibleProvider(BaseProvider):
    """OpenAI / DeepSeek / Ollama 兼容接口"""

    async def chat(self, messages: list, system_prompt: str = "") -> str:
        import httpx

        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        for m in messages:
            formatted.append({"role": m["role"], "content": m["content"]})

        base_url = self.config.api_base or "https://api.openai.com/v1"
        api_key = self.config.api_key or ""

        if not api_key:
            return "未配置 API Key，请在设置页中配置对应的 API Key。"

        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": self.config.model,
                    "messages": formatted,
                    "temperature": self.config.temperature,
                    "max_tokens": self.config.max_tokens,
                },
            )
            if response.status_code != 200:
                return f"API 请求失败 (HTTP {response.status_code})：{response.text[:300]}"
            data = response.json()
            return data["choices"][0]["message"]["content"]

    async def stream_chat(self, messages: list, system_prompt: str = "") -> AsyncGenerator[str, None]:
        import httpx

        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        for m in messages:
            formatted.append({"role": m["role"], "content": m["content"]})

        base_url = self.config.api_base or "https://api.openai.com/v1"
        api_key = self.config.api_key or ""

        if not api_key:
            yield "未配置 API Key，请在设置页中配置 DeepSeek / OpenAI 的 API Key。"
            return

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
                        except (json.JSONDecodeError, KeyError):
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

    def __init__(self, model_name: str = "claude-sonnet-4", api_key: str = ""):
        self.model_name = model_name
        self.api_key = api_key
        self._provider: Optional[BaseProvider] = None
        self._init_provider()

    def _init_provider(self):
        preset = MODEL_PRESETS.get(self.model_name)
        if not preset:
            preset = ModelConfig(provider="openai", model=self.model_name)

        # 确定 API Key 来源：显式传入 > 环境变量 > api_keys.json 保存的 Key
        if self.api_key:
            api_key = self.api_key
        elif preset.provider == "anthropic":
            api_key = os.getenv("CLAUDE_API_KEY") or _load_api_key_from_settings("claude")
        elif preset.provider == "deepseek":
            api_key = os.getenv("DEEPSEEK_API_KEY") or _load_api_key_from_settings("deepseek")
        elif preset.provider == "openai":
            api_key = os.getenv("OPENAI_API_KEY") or _load_api_key_from_settings("openai")
        elif preset.provider == "ollama":
            api_key = "ollama"  # Ollama 不需要 API Key
        else:
            api_key = ""

        config = ModelConfig(
            provider=preset.provider,
            model=preset.model,
            api_key=api_key,
            api_base=preset.api_base,
            temperature=preset.temperature,
            max_tokens=preset.max_tokens,
        )

        if config.provider == "anthropic":
            if config.api_key:
                self._provider = AnthropicProvider(config)
        elif config.provider in ("openai", "deepseek", "ollama"):
            self._provider = OpenAICompatibleProvider(config)

    def switch_model(self, model_name: str, api_key: str = ""):
        """切换模型"""
        self.model_name = model_name
        if api_key:
            self.api_key = api_key
        self._init_provider()

    async def chat(self, messages: list, system_prompt: str = "") -> str:
        """单次对话"""
        if not self._provider:
            return self._mock_response(messages)
        try:
            return await self._provider.chat(messages, system_prompt or self.SYSTEM_PROMPT)
        except Exception as e:
            return f"AI 服务暂时不可用：{str(e)}。请检查 API Key 和网络连接。"

    async def stream_chat(self, messages: list, system_prompt: str = "") -> AsyncGenerator[str, None]:
        """流式对话"""
        if not self._provider:
            yield self._mock_response(messages)
            return
        try:
            async for chunk in self._provider.stream_chat(messages, system_prompt or self.SYSTEM_PROMPT):
                yield chunk
        except Exception as e:
            yield f"\n\n> ❌ AI 服务出错：{str(e)}"

    @staticmethod
    def get_available_models() -> dict:
        """获取可用模型列表"""
        return {
            "groups": MODEL_GROUPS,
            "models": {
                name: {
                    "provider": cfg.provider,
                    "model": cfg.model,
                    "description": MODEL_DESCRIPTIONS.get(name, ""),
                    "requires_api_key": cfg.provider != "ollama",
                }
                for name, cfg in MODEL_PRESETS.items()
            },
        }

    def _mock_response(self, messages: list) -> str:
        """离线模式响应"""
        last_msg = messages[-1]["content"] if messages else ""
        return f"""## 离线模式

> 当前为离线分析模式，未配置 AI API Key。

### 如何在设置中配置 API Key

1. **Claude API**：注册 Anthropic 获取 `CLAUDE_API_KEY`，填入设置页
2. **OpenAI API**：注册 OpenAI 获取 `OPENAI_API_KEY`，填入设置页
3. **DeepSeek API**：注册 DeepSeek 获取 API Key，填入设置页
4. **本地 Ollama**：安装 Ollama 后运行 `ollama pull qwen2.5:7b`，无需 API Key

### 你的问题

> {last_msg[:200]}{"..." if len(last_msg) > 200 else ""}

建议配置 API Key 后重新提问，获得实时 AI 分析。"""


# 全局实例
ai = AIProvider()