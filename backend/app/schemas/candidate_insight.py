"""Candidate evidence summaries and the only allowed model response."""
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError


SummaryModel = Literal["ollama-qwen", "gpt-6-luna"]
FactId = Annotated[str, Field(min_length=1, max_length=180)]
Question = Annotated[str, Field(min_length=1, max_length=350)]


class CandidateSummaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    mode: Literal["evidence", "ai"]
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,200}$")
    model: Optional[SummaryModel] = None

    @model_validator(mode="after")
    def validate_model(self):
        if self.mode == "evidence" and self.model is not None:
            raise PydanticCustomError("unexpected_summary_model", "证据摘要不接受模型参数")
        return self


class ModelHypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    text: str = Field(min_length=1, max_length=450)
    cited_fact_ids: list[FactId] = Field(min_length=1, max_length=6)


class ModelSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    hypotheses: list[ModelHypothesis] = Field(max_length=8)
    questions: list[Question] = Field(max_length=8)
    support: list[ModelHypothesis] = Field(default_factory=list, max_length=4)
    concerns: list[ModelHypothesis] = Field(default_factory=list, max_length=4)
    inquiry_draft: list[ModelHypothesis] = Field(default_factory=list, max_length=4)
