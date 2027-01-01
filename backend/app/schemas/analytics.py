"""Structured analytical plans and results exposed by the natural-language API."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from app.core.llm.schemas import StrictResult
from app.schemas.ai import PlanFilter
from app.schemas.visualization import AnalyticsValidation, ChartPreference, PlotlyFigure

Operation = Literal["derive", "aggregate", "group_aggregate", "correlation", "distribution", "time_series",
                    "period_comparison", "weighted_mean", "ratio_of_totals", "missingness", "outliers", "correlation_matrix", "points", "welch_test", "clarify"]
Aggregation = Literal["none", "mean", "median", "sum", "min", "max", "count", "count_rows",
                      "count_distinct", "percentage"]


class AnalyticsSort(StrictResult):
    field: Literal["result", "group"]
    direction: Literal["asc", "desc", "none"]


class Calculation(StrictResult):
    name: str
    left: str
    operator: Literal["add", "subtract", "multiply", "divide"]
    right: str


class AnalyticalPlan(StrictResult):
    operation: Operation
    calculations: list[Calculation] = Field(default_factory=list)
    metric: str = ""
    comparison_metric: str = ""
    correlation_columns: list[str] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)
    aggregation: Aggregation = "none"
    filters: list[PlanFilter] = Field(default_factory=list)
    sort: AnalyticsSort = Field(default_factory=lambda: AnalyticsSort(field="group", direction="none"))
    limit: int = 10
    visualization: ChartPreference = "auto"
    output: Literal["auto", "scalar", "table", "summary"] = "auto"
    time_column: str = ""
    time_grain: Literal["none", "year", "quarter", "month", "day"] = "none"
    split_at: str = ""
    split_inclusive: Literal["neither", "before", "after"] = "neither"
    positive_value: str = ""
    use_previous_selection: bool = False
    cohort_values: list[str] = Field(default_factory=list)
    bins: int = 10
    outlier_method: Literal["iqr", "zscore"] = "iqr"
    threshold: float = 1.5
    significance: bool = False
    clarification: str = ""

    @model_validator(mode="after")
    def check_bounds(self):
        if self.cohort_values and (
            self.operation != "group_aggregate" or self.aggregation != "count_rows"
            or not 1 <= len(self.group_by) <= 2 or self.use_previous_selection or self.limit != 100
            or not 2 <= len(self.cohort_values) <= 8 or len(set(self.cohort_values)) != len(self.cohort_values)
            or any(not value or len(value) > 255 for value in self.cohort_values)
        ):
            raise ValueError("A cohort comparison requires two to eight distinct labels and a grouped row count.")
        if len(self.calculations) > 8 or any(not s.strip() or len(s) > 255 for step in self.calculations
                                             for s in (step.name, step.left, step.right)):
            raise ValueError("Use up to eight named arithmetic steps with bounded operands.")
        if self.operation == "derive" and not self.calculations:
            raise ValueError("A derived column requires a calculation.")
        if not 1 <= self.limit <= 100 or not 2 <= self.bins <= 30 or not 0 < self.threshold <= 20:
            raise ValueError("Result limits, bin counts or outlier thresholds are out of range.")
        if len(self.group_by) > 3 or len(set(self.group_by)) != len(self.group_by) or len(self.filters) > 5:
            raise ValueError("Use up to three distinct group dimensions and five filters.")
        if len(self.correlation_columns) > 8 or len(set(self.correlation_columns)) != len(self.correlation_columns):
            raise ValueError("A correlation matrix supports up to eight distinct measures.")
        if any(len(value) > 255 for value in [
            self.metric, self.comparison_metric, self.time_column, self.positive_value, self.split_at,
            *self.group_by, *self.correlation_columns,
        ]):
            raise ValueError("A column or analytical parameter is too long.")
        if self.operation == "clarify" and not self.clarification.strip():
            raise ValueError("A clarification plan requires a question.")
        if self.operation != "clarify" and self.clarification:
            raise ValueError("Only a clarification plan can carry a clarification question.")
        if len(self.clarification) > 500:
            raise ValueError("Clarification exceeds 500 characters.")
        if self.output == "auto":
            self.output = "scalar" if self.operation == "aggregate" else (
                "summary" if self.operation in {"clarify", "correlation", "outliers", "welch_test"} else "table"
            )
        if self.output == "scalar" and self.operation not in {"aggregate", "correlation"}:
            raise ValueError("A scalar output requires an ungrouped metric or correlation.")
        return self


# Groq strict schemas require the model to produce every property explicitly.
# Keep defaults for local planning without sending defaulted fields to Groq.
GroqAnalyticalPlan = create_model(
    "GroqAnalyticalPlan", __base__=AnalyticalPlan,
    **{name: (field.annotation, ...) for name, field in AnalyticalPlan.model_fields.items()},
)


class GroqRatioPlan(StrictResult):
    operation: Literal["weighted_mean", "ratio_of_totals", "clarify"]
    metric: str
    comparison_metric: str
    group_by: list[str]
    filters: list[PlanFilter]
    order: Literal["asc", "desc", "none"]
    limit: int
    clarification: str

    def analytical_plan(self):
        return AnalyticalPlan(**self.model_dump(exclude={"order"}), sort=AnalyticsSort(field="result", direction=self.order))


class GroqCalculationPlan(StrictResult):
    """Compact wire format for arithmetic, ranking and grouped summaries."""

    operation: Literal["derive", "aggregate", "group_aggregate", "distribution", "clarify"]
    calculations: list[Calculation]
    metric: str
    aggregation: Aggregation
    group_by: list[str]
    filters: list[PlanFilter]
    order: Literal["asc", "desc", "none"]
    limit: int
    clarification: str

    def analytical_plan(self):
        fields = self.model_dump(exclude={"order"})
        if self.calculations and self.operation != "clarify":
            fields["metric"] = self.calculations[-1].name
        return AnalyticalPlan(**fields,
                              sort=AnalyticsSort(field="result", direction=self.order))


class AnalyticsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=1000)
    conversation_id: int | None = Field(default=None, gt=0)
    background: bool = False
    use_ai: bool = True
    visualization: ChartPreference | None = None
    review_interpretation: bool = False


class AnalyticsResponse(BaseModel):
    result_kind: Literal["analysis", "column_list", "column_count", "numeric_summary"] = "analysis"
    execution_id: UUID
    dataset_id: UUID
    dataset_version: int
    conversation_id: int | None
    status: Literal["queued", "running", "completed", "needs_clarification", "failed"]
    answer: str
    metric_definition: str = ""
    results: list[dict] = Field(default_factory=list)
    chart_data: list[dict] = Field(default_factory=list)
    chart: PlotlyFigure | None = None
    chart_note: str | None = None
    validation: AnalyticsValidation | None = None
    statistics: dict | None = None
    insights: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    plan: AnalyticalPlan | None = None
