"""Plotly figure and deterministic validation contracts."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ChartPreference = Literal[
    "bubble", "pairwise", "map", "funnel",
    "auto", "bar", "horizontal_bar", "line", "area", "pie", "donut", "scatter",
    "histogram", "box", "heatmap", "correlation_heatmap", "table", "none",
    "violin", "density", "ecdf", "treemap", "grouped_bar", "stacked_bar", "percent_stacked_bar", "waterfall", "stacked_area",
]
ChartKind = Literal[
    "bubble", "pairwise", "map", "funnel",
    "bar", "horizontal_bar", "line", "area", "pie", "donut", "scatter",
    "histogram", "box", "heatmap", "correlation_heatmap", "time_series", "indicator",
    "violin", "density", "ecdf", "treemap", "grouped_bar", "stacked_bar", "percent_stacked_bar", "waterfall", "stacked_area",
]
ValidationStage = Literal["plan", "execution", "visualization", "explanation"]


class PlotlyFigure(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    kind: ChartKind
    data: list[dict] = Field(min_length=1, max_length=12)
    layout: dict
    config: dict


class AnalyticsValidation(BaseModel):
    passed: bool
    checks: dict[str, Literal["passed", "failed", "not_run"]]
    retry_count: int
    retry_limit: int
    failed_stage: ValidationStage | None = None
    recovered_stages: list[ValidationStage] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
