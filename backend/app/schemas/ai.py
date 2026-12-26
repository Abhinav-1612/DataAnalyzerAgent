"""Structured outputs for the Groq tasks and their API envelopes."""

from typing import Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, model_validator

from app.core.llm.exceptions import ErrorCode
from app.core.llm.schemas import StrictResult, TokenUsage
from app.schemas.cleaning import Recommendation


class ColumnDescription(StrictResult):
    column_id: str
    description: str


class SemanticDescriptions(StrictResult):
    columns: list[ColumnDescription]


class CleaningChoice(StrictResult):
    recommendation_id: str
    rationale: str


class CleaningChoices(StrictResult):
    choices: list[CleaningChoice]


class Clarification(StrictResult):
    needed: bool
    question: str

    @model_validator(mode="after")
    def check_question(self):
        if bool(self.question.strip()) != self.needed or len(self.question) > 280:
            raise ValueError("Supply a short question only when clarification is needed.")
        return self


class PlanFilter(StrictResult):
    column: str
    operator: Literal["eq", "ne", "gt", "gte", "lt", "lte"]
    value: str


class QueryPlan(StrictResult):
    intent: Literal["aggregate", "clarify"]
    aggregation: Literal["count_rows", "count", "count_distinct", "mean", "median", "min", "max", "sum", "true_rate", "none"]
    measure: str
    group_by: list[str]
    filters: list[PlanFilter]
    order: Literal["ascending", "descending", "none"]
    limit: int
    clarification: str


class ResultExplanation(StrictResult):
    explanation: str
    evidence_ids: list[str]


class AgentDecision(StrictResult):
    next_step: Literal["plan", "clarify", "inspect_profile"]


class SemanticDescriptionItem(BaseModel):
    column_name: str
    description: str


class AICleaningRecommendation(BaseModel):
    recommendation: Recommendation
    rationale: str


Item = TypeVar("Item", bound=BaseModel)


class DatasetAIResponse(BaseModel, Generic[Item]):
    dataset_id: UUID
    dataset_version: int
    items: list[Item]
    provider: str | None
    model: str | None
    usage: TokenUsage
    fallback_reason: ErrorCode | None = None
    cached: bool = False
