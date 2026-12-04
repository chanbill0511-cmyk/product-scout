"""统一 AI 任务服务。

把 prompt、JSON 解析、数据来源、置信度和降级逻辑集中起来，避免各业务模块
各自散落一套“像 AI 但不可追踪”的实现。
"""
import json
import logging
import re
from typing import Any, Optional

from app.integrations.ai_provider import AIProvider
from app.schemas.common import now_iso

logger = logging.getLogger(__name__)


class AITaskService:
    def __init__(self, model_name: str = "deepseek-chat"):
        self.model_name = model_name
        self._provider: Optional[AIProvider] = None

    def _get_provider(self) -> Optional[AIProvider]:
        if self._provider is None:
            self._provider = AIProvider(model_name=self.model_name)
        if not self._provider._provider:
            return None
        return self._provider

    async def run_json_task(
        self,
        task_type: str,
        system_prompt: str,
        user_prompt: str,
        fallback_data: dict,
        required_keys: Optional[list[str]] = None,
    ) -> dict:
        """执行 JSON 型 AI 任务，失败时返回带元信息的 fallback。"""
        provider = self._get_provider()
        if not provider:
            return self._wrap_result(
                task_type=task_type,
                data=fallback_data,
                source="fallback",
                confidence=0.35,
                warnings=["AI_PROVIDER_NOT_CONFIGURED"],
            )

        try:
            text = await provider.chat(
                [{"role": "user", "content": user_prompt}],
                system_prompt=system_prompt,
            )
            parsed = parse_ai_json(text)
            missing = [key for key in required_keys or [] if key not in parsed]
            if not parsed or missing:
                warnings = ["AI_JSON_PARSE_FAILED"] if not parsed else [f"AI_JSON_MISSING_KEYS:{','.join(missing)}"]
                return self._wrap_result(
                    task_type=task_type,
                    data=fallback_data,
                    source="fallback",
                    confidence=0.35,
                    warnings=warnings,
                    raw_text=text[:500] if text else "",
                )

            confidence = confidence_to_score(parsed.get("data_confidence"))
            return self._wrap_result(
                task_type=task_type,
                data=parsed,
                source="ai",
                confidence=confidence,
                warnings=[] if confidence >= 0.5 else ["LOW_AI_CONFIDENCE"],
            )
        except Exception as exc:
            logger.warning("AI task failed: task_type=%s error=%s", task_type, exc)
            return self._wrap_result(
                task_type=task_type,
                data=fallback_data,
                source="fallback",
                confidence=0.3,
                warnings=["AI_TASK_EXCEPTION"],
            )

    def _wrap_result(
        self,
        task_type: str,
        data: dict,
        source: str,
        confidence: float,
        warnings: list[str],
        raw_text: str = "",
    ) -> dict:
        return {
            "task_type": task_type,
            "source": source,
            "model": self.model_name if source == "ai" else None,
            "confidence": round(max(0.0, min(1.0, confidence)), 2),
            "generated_at": now_iso(),
            "warnings": warnings,
            "data": data,
            "raw_text": raw_text,
        }


def parse_ai_json(text: str) -> dict:
    if not text:
        return {}

    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        pass

    block = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if block:
        try:
            data = json.loads(block.group(1))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            pass

    obj = re.search(r"\{.*\}", text, re.DOTALL)
    if obj:
        try:
            data = json.loads(obj.group(0))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            pass

    return {}


def confidence_to_score(value: Any) -> float:
    if isinstance(value, (int, float)):
        return max(0.0, min(1.0, float(value)))
    text = str(value or "").strip().lower()
    if text in {"高", "high", "strong"}:
        return 0.75
    if text in {"中", "medium", "moderate"}:
        return 0.55
    if text in {"低", "low", "weak"}:
        return 0.35
    return 0.5


ai_task_service = AITaskService()
