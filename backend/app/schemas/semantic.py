"""Public contract for candidate column meanings and analytical suggestions."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

Role = Literal[
    "identifier", "categorical_dimension", "numerical_measure", "date_time",
    "geographic_dimension", "boolean", "free_text", "potential_target_variable",
    "potentially_sensitive_data",
]
Aggregation = Literal["count", "count_distinct", "min", "max", "mean", "median", "sum", "true_rate"]


class Relationship(BaseModel):
    columns: tuple[str, str]
    method: Literal["pearson", "cramers_v"]
    coefficient: float
    paired_rows: int
    interpretation: str


class SemanticColumn(BaseModel):
    column_name: str
    data_type: str
    semantic_meaning: str
    role: Role
    roles: list[Role]
    confidence: float = Field(ge=0, le=1)
    evidence: list[str]
    nonmissing_count: int
    unique_count: int
    missing_percentage: float
    numeric_variance: float | None = None
    possible_aggregations: list[Aggregation] = Field(default_factory=list)
    relationships: list[Relationship] = Field(default_factory=list)
    analytical_relevance: Literal["high", "medium", "low"]
    analytical_recommendations: list[str] = Field(default_factory=list)
    suggested_description: str | None = None


class SuggestedQuestion(BaseModel):
    question: str
    kind: Literal["data_quality", "summary", "distribution", "group_comparison", "time_trend", "association"]
    columns: list[str]
    aggregation: Aggregation | None = None


class SemanticAnalysis(BaseModel):
    row_count: int
    column_count: int
    columns: list[SemanticColumn]
    relationships: list[Relationship]
    relationship_sample_rows: int
    grouping_dimensions: list[str]
    aggregation_columns: list[str]
    time_series_columns: list[str]
    potential_target_variables: list[str]
    suggested_questions: list[SuggestedQuestion]
    limitations: list[str]


class SemanticProfile(SemanticAnalysis):
    dataset_id: UUID
    dataset_version: int
    generated_at: datetime


class SuggestedQuestionsResponse(BaseModel):
    dataset_id: UUID
    dataset_version: int
    suggested_questions: list[SuggestedQuestion]
