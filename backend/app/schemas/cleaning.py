"""Validated cleaning plans and recommendation payloads."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StrictBool, model_validator

Action = Literal[
    "inspect_duplicates", "remove_duplicates", "mean_imputation", "median_imputation",
    "constant_imputation", "interpolate", "forward_fill", "backward_fill", "mode_imputation",
    "unknown_category", "missing_category", "handle_outliers", "parse_dates", "convert_numeric",
    "convert_boolean", "trim_whitespace", "normalize_categories", "revert_original",
]


class CleaningOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Action
    column: str | None = None
    columns: list[str] | None = Field(default=None, min_length=1)
    value: str | int | FiniteFloat | bool | None = None
    order_by: str | None = None
    method: Literal["iqr", "zscore"] | None = None
    threshold: FiniteFloat | None = Field(default=None, gt=0)
    treatment: Literal["retain", "remove", "clip", "winsorize"] | None = None
    date_format: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_parameters(self):
        optional = {
            "inspect_duplicates": {"columns"},
            "remove_duplicates": {"columns"},
            "constant_imputation": {"value"},
            "interpolate": {"order_by"},
            "forward_fill": {"order_by"},
            "backward_fill": {"order_by"},
            "handle_outliers": {"method", "threshold", "treatment"},
            "parse_dates": {"date_format"},
        }
        global_actions = {"inspect_duplicates", "remove_duplicates", "revert_original"}
        allowed = optional.get(self.action, set())
        if self.action not in global_actions:
            if self.column is None:
                raise ValueError("This operation requires a column.")
            allowed = allowed | {"column"}
        supplied = set(self.model_dump(exclude_none=True)) - {"action"}
        if supplied - allowed:
            raise ValueError(f"Unexpected fields for {self.action}: {', '.join(sorted(supplied - allowed))}.")
        if self.action in {"interpolate", "forward_fill", "backward_fill"} and self.order_by is None:
            raise ValueError("Ordered fills require order_by.")
        if self.action == "constant_imputation" and self.value is None:
            raise ValueError("Constant imputation requires a non-null value.")
        if self.columns and len(set(self.columns)) != len(self.columns):
            raise ValueError("Duplicate key columns must be distinct.")
        return self


class CleaningPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operations: list[CleaningOperation] = Field(min_length=1, max_length=30)
    sample_limit: int = Field(default=10, ge=1, le=50)

    @model_validator(mode="after")
    def validate_revert(self):
        if len(self.operations) > 1 and any(op.action == "revert_original" for op in self.operations):
            raise ValueError("Reverting to the original must be the only operation.")
        return self


class ApprovedCleaningPlan(CleaningPlan):
    approved: StrictBool
    preview_token: str = Field(pattern=r"^[0-9a-f]{64}$")


class Recommendation(BaseModel):
    column: str | None
    issue: str
    affected_records: int
    recommended_action: Action
    reason: str
    risk: Literal["low", "medium", "high"]
    requires_approval: bool = True
    operation: CleaningOperation
