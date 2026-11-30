"""Generate optional validation plans without loading any Amazon research records."""

from dataclasses import replace
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.integrations.ai_provider import DeepSeekProvider, deepseek_config
from app.services.integration_runtime_service import external_calls_disabled

Scenario = Literal["general", "organizer", "dispenser", "appliance"]
Dimension = Literal["usability", "durability", "dispensing", "cleaning", "fit", "packaging"]

SCENARIOS = {
    "general": "通用消费品", "organizer": "家居收纳用品",
    "dispenser": "带出液机构的用品", "appliance": "小型电器",
}
DIMENSIONS = {
    "usability": "使用便利性", "durability": "结构与耐用性", "dispensing": "出液与防漏",
    "cleaning": "清洁与维护", "fit": "尺寸与适配", "packaging": "包装与运输",
}


class CloudAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: Scenario
    dimensions: list[Dimension] = Field(min_length=1, max_length=3)
    confirmed: bool = Field(strict=True)
    expected_model: str = Field(min_length=1, max_length=128)

    @field_validator("dimensions")
    @classmethod
    def unique_dimensions(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("验证维度不能重复")
        return value


class ValidationItem(BaseModel):
    dimension: Dimension
    hypothesis: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
    test_method: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
    pass_signal: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]


class CloudValidationPlan(BaseModel):
    items: list[ValidationItem] = Field(min_length=1, max_length=3)


def cloud_options():
    config = deepseek_config()
    return {
        "model": config.model, "configured": bool(config.api_key), "enabled": not external_calls_disabled(),
        "scenarios": [{"id": key, "label": label} for key, label in SCENARIOS.items()],
        "dimensions": [{"id": key, "label": label} for key, label in DIMENSIONS.items()],
    }


async def build_cloud_validation_plan(request, config):
    # Build the entire external input from server-side constants and the user's enum choices.
    # The prompt has no access to the report, ASIN, opportunity, metrics or local interpretations.
    prompt = {
        "scenario": SCENARIOS[request.scenario],
        "dimensions": [{"id": key, "label": DIMENSIONS[key]} for key in request.dimensions],
    }
    system = (
        "你为跨境电商样品验证设计实验。用户只提供了通用场景和验证维度。"
        "输出简明中文，逐个维度提出可证伪的假设、可现场执行的测试方法、可观察的合格条件。"
        "写清工况和观察点；没有产品规格时，避免编造合格数值、行业标准或评论事实。"
        "只返回 JSON 对象，例如 "
        '{"items":[{"dimension":"usability","hypothesis":"单手使用时容易误触",'
        '"test_method":"请不同操作者戴手套重复操作，记录误触和卡顿",'
        '"pass_signal":"操作者无需换手或重新定位即可完成操作"}]}。'
        "每个输入 dimension 的 id 恰好出现一次。"
    )
    provider = DeepSeekProvider(replace(config, max_tokens=1600, temperature=0.2))
    raw = await provider.chat([{"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}],
                              system, json_output=True)
    plan = CloudValidationPlan.model_validate_json(raw)
    items = {item.dimension: item for item in plan.items}
    if len(items) != len(plan.items) or set(items) != set(request.dimensions):
        raise ValueError("Cloud analysis dimensions differ from the request")
    return {"provider": "DeepSeek", "model": config.model, "scenario": SCENARIOS[request.scenario],
            "items": [{**items[key].model_dump(), "label": DIMENSIONS[key]} for key in request.dimensions]}
