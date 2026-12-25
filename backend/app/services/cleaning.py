"""Deterministic inspection and execution of dataset cleaning plans."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_datetime64_any_dtype, is_numeric_dtype

from app.schemas.cleaning import CleaningOperation, CleaningPlan, Recommendation
from app.services.profiling import json_value

BOOLEAN_VALUES = {
    "true": True, "yes": True, "y": True, "t": True, "1": True, "1.0": True,
    "false": False, "no": False, "n": False, "f": False, "0": False, "0.0": False,
}
ISO_DATE = r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"


class CleaningError(ValueError):
    """An operation is incompatible with the dataset."""


def _numeric(series: pd.Series) -> bool:
    return is_numeric_dtype(series.dtype) and not is_bool_dtype(series.dtype)


def _parse_numbers(series: pd.Series) -> pd.Series:
    parsed = pd.to_numeric(series, errors="coerce")
    return parsed.where(np.isfinite(parsed))


def _parse_dates(series: pd.Series, date_format: str | None = None) -> pd.Series:
    values = series.astype("string").str.strip()
    if date_format is None:
        values = values.where(values.str.fullmatch(ISO_DATE, na=False))
    return pd.to_datetime(values, format=date_format or "ISO8601", errors="coerce", utc=True)


def _trim(series: pd.Series) -> pd.Series:
    return series.map(lambda value: value.strip() if isinstance(value, str) else value)


def _normalize_categories(series: pd.Series) -> pd.Series:
    text = _trim(series)
    strings = text[text.map(lambda value: isinstance(value, str))]
    canonical: dict[str, str] = {}
    for value in strings.value_counts(sort=False).sort_values(ascending=False, kind="stable").index:
        canonical.setdefault(value.casefold(), value)
    return text.map(lambda value: canonical[value.casefold()] if isinstance(value, str) else value)


def _different(before: pd.Series, after: pd.Series) -> pd.Series:
    before_missing, after_missing = before.isna(), after.isna()
    comparable = ~(before_missing | after_missing)
    changed = before_missing ^ after_missing
    changed.loc[comparable] = before[comparable].astype(object).ne(after[comparable].astype(object))
    return changed


def _samples(frame: pd.DataFrame, indices: pd.Index, limit: int) -> list[dict]:
    sample = frame.loc[indices[:limit]]
    return [
        {"row_index": int(index), "values": {key: json_value(value) for key, value in row.items()}}
        for index, row in zip(sample.index, sample.to_dict(orient="records"))
    ]


def _outlier_report(series: pd.Series, method: str, threshold: float) -> tuple[pd.Series, dict]:
    if not _numeric(series):
        raise CleaningError("Outlier detection requires a numeric column.")
    values = series[np.isfinite(series).fillna(False)]
    lower = upper = None
    outliers = pd.Series(False, index=series.index)
    if len(values) >= 3:
        if method == "iqr":
            q1, q3 = values.quantile([0.25, 0.75])
            spread = (q3 - q1) * threshold
            lower, upper = float(q1 - spread), float(q3 + spread)
        else:
            center, deviation = values.mean(), values.std(ddof=0)
            lower, upper = float(center - threshold * deviation), float(center + threshold * deviation)
        if np.isfinite([lower, upper]).all():
            outliers.loc[values.index] = ((values < lower) | (values > upper)).to_numpy()
        else:
            lower = upper = None
    return outliers, {
        "method": method, "threshold": threshold, "count": int(outliers.sum()),
        "lower_bound": lower, "upper_bound": upper, "finite_values": len(values),
    }


def recommend_cleaning(frame: pd.DataFrame, limit: int = 10) -> dict[str, Any]:
    frame = frame.reset_index(drop=True)
    missing = frame.isna()
    missing_rows = missing.any(axis=1)
    duplicates = frame.duplicated()
    recommendations: list[Recommendation] = []
    column_reports = []
    missing_by_type: dict[str, dict[str, int | float]] = {}

    def add(column, issue, count, action, reason, risk="medium", **params):
        if count:
            operation = CleaningOperation(action=action, column=column, **params)
            recommendations.append(Recommendation(
                column=column, issue=issue, affected_records=int(count),
                recommended_action=action, reason=reason, risk=risk, operation=operation,
            ))

    add(None, "duplicate_rows", duplicates.sum(), "remove_duplicates",
        "These rows match earlier records across all columns. Confirm that repeated records are unintended.", "high")
    for column in frame.columns:
        series = frame[column]
        nonmissing = series.dropna()
        count = int(missing[column].sum())
        report: dict[str, Any] = {
            "column": column, "data_type": str(series.dtype), "missing_count": count,
            "missing_percentage": round(100 * count / max(len(frame), 1), 4),
            "outliers": [], "invalid_date_count": 0, "invalid_numeric_count": 0,
        }
        column_reports.append(report)
        dtype_totals = missing_by_type.setdefault(str(series.dtype), {"missing_count": 0, "total_cells": 0})
        dtype_totals["missing_count"] += count
        dtype_totals["total_cells"] += len(frame)
        if _numeric(series):
            finite = nonmissing[np.isfinite(nonmissing)]
            report["invalid_numeric_count"] = len(nonmissing) - len(finite)
            add(column, "invalid_numeric_values", report["invalid_numeric_count"], "convert_numeric",
                "Non-finite numbers should be treated as missing before statistical queries.", "high")
            for method, threshold in (("iqr", 1.5), ("zscore", 3.0)):
                mask, stats = _outlier_report(series, method, threshold)
                report["outliers"].append({
                    **stats, "preview": _samples(frame[[column]], frame.index[mask], limit),
                })
                if method == "iqr":
                    add(column, "potential_outliers", stats["count"], "handle_outliers",
                        "Values outside the IQR bounds may be valid. Review them before clipping or removing.", "low",
                        method=method, threshold=threshold, treatment="retain")
            if len(finite):
                skew = finite.skew() if len(finite) >= 3 else np.nan
                use_mean = len(finite) >= 5 and abs(skew) <= 0.5 and report["outliers"][0]["count"] == 0
                add(column, "missing_values", count, "mean_imputation" if use_mean else "median_imputation",
                    "The observed distribution is approximately symmetric without IQR outliers." if use_mean
                    else "The median limits the influence of skew and extreme values, including in small samples.")
        elif is_datetime64_any_dtype(series.dtype):
            report["missing_value_guidance"] = "Leave missing dates null unless a known date or justified order is available."
        elif len(nonmissing) and not is_bool_dtype(series.dtype):
            trimmed = _trim(series)
            add(column, "whitespace", _different(series, trimmed).sum(), "trim_whitespace",
                "Some text values have leading or trailing whitespace.", "low")
            strings = nonmissing.astype("string").str.strip()
            date_like = strings.str.match(r"^\d{4}-\d{2}-\d{2}", na=False)
            numbers = _parse_numbers(strings)
            bools = strings.str.lower().map(BOOLEAN_VALUES)
            if date_like.mean() >= 0.5:
                invalid_mask = _parse_dates(nonmissing).isna()
                invalid = int(invalid_mask.sum())
                report["invalid_date_count"] = invalid
                report["invalid_date_preview"] = _samples(frame[[column]], nonmissing.index[invalid_mask], limit)
                report["missing_value_guidance"] = "Review invalid dates and leave unknown dates null."
                add(column, "dates_stored_as_text", len(nonmissing), "parse_dates",
                    "Values resemble ISO dates. Invalid dates become null for review.", "high" if invalid else "medium")
            elif bools.notna().mean() >= 0.8 and strings.str.fullmatch(r"[A-Za-z]+").any():
                add(column, "inconsistent_booleans", len(nonmissing), "convert_boolean",
                    "Most values match known boolean tokens. Unrecognized values become null.")
            elif numbers.notna().mean() >= 0.8:
                report["invalid_numeric_count"] = int(numbers.isna().sum())
                report["invalid_numeric_preview"] = _samples(frame[[column]], numbers.index[numbers.isna()], limit)
                add(column, "numbers_stored_as_text", len(nonmissing), "convert_numeric",
                    "Most entries parse as numbers. Review identifiers and values that would become null.", "high")
            else:
                add(column, "inconsistent_categories", _different(trimmed, _normalize_categories(trimmed)).sum(),
                    "normalize_categories", "Some labels differ only by letter case after trimming.")
                modes = nonmissing.value_counts()
                use_mode = len(modes) > 0 and modes.iloc[0] / len(nonmissing) > 0.5
                add(column, "missing_values", count, "mode_imputation" if use_mode else "missing_category",
                    "One category accounts for a majority of observed values." if use_mode
                    else "An explicit missing category preserves uncertainty in the absence of a dominant category.")
        elif is_bool_dtype(series.dtype) and len(nonmissing):
            if len(nonmissing.mode()) == 1:
                add(column, "missing_values", count, "mode_imputation",
                    "One boolean value is more common. Confirm that imputing it is appropriate.")
        if count and not any(item.column == column and item.issue == "missing_values" for item in recommendations):
            report.setdefault("missing_value_guidance", "Keep missing values null until a suitable value or strategy is known.")

    for totals in missing_by_type.values():
        totals["missing_percentage"] = round(100 * totals["missing_count"] / max(totals["total_cells"], 1), 4)
    return {
        "row_count": len(frame),
        "missing_by_data_type": missing_by_type,
        "missing_rows": {
            "count": int(missing_rows.sum()), "percentage": round(100 * missing_rows.mean(), 4) if len(frame) else 0.0,
            "preview": [
                {"row_index": int(index), "missing_columns": missing.columns[missing.loc[index]].tolist()}
                for index in frame.index[missing_rows][:limit]
            ],
        },
        "duplicates": {"count": int(duplicates.sum()), "preview": _samples(frame, frame.index[duplicates], limit)},
        "columns": column_reports,
        "recommendations": [item.model_dump(exclude_none=False) for item in recommendations],
    }


def _fill(series: pd.Series, value: Any) -> pd.Series:
    if not series.hasnans:
        return series
    if is_datetime64_any_dtype(series.dtype):
        if not isinstance(value, str):
            raise CleaningError("Date fill values must be ISO date strings.")
        parsed = _parse_dates(pd.Series([value])).iloc[0]
        if pd.isna(parsed):
            raise CleaningError("Date fill values must be valid ISO dates.")
        value = parsed.tz_localize(None) if series.dt.tz is None else parsed.tz_convert(series.dt.tz)
    elif _numeric(series):
        if isinstance(value, bool) or not isinstance(value, (int, float, np.number)):
            raise CleaningError("Numeric fill values must be numbers.")
        if not float(value).is_integer():
            series = series.astype("Float64")
    elif is_bool_dtype(series.dtype) and not isinstance(value, (bool, np.bool_)):
        raise CleaningError("Boolean fill values must be true or false.")
    elif isinstance(series.dtype, pd.CategoricalDtype) and value not in series.cat.categories:
        series = series.cat.add_categories([value])
    try:
        return series.fillna(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise CleaningError("Fill value is incompatible with the column type.") from error


def _impute(frame: pd.DataFrame, series: pd.Series, operation: CleaningOperation) -> pd.Series:
    action = operation.action
    if action in {"mean_imputation", "median_imputation", "interpolate"} and not _numeric(series):
        raise CleaningError(f"{action} requires a numeric column.")
    if action in {"mean_imputation", "median_imputation"}:
        finite = series[np.isfinite(series).fillna(False)]
        if finite.empty:
            raise CleaningError("Imputation requires at least one finite number.")
        return _fill(series, finite.mean() if action == "mean_imputation" else finite.median())
    if action == "constant_imputation":
        return _fill(series, operation.value)
    if action in {"unknown_category", "missing_category"}:
        if _numeric(series) or is_bool_dtype(series.dtype) or is_datetime64_any_dtype(series.dtype):
            raise CleaningError("Category labels require a text or categorical column.")
        return _fill(series, "Unknown" if action == "unknown_category" else "Missing")
    if action == "mode_imputation":
        mode = series.value_counts()
        if mode.empty:
            raise CleaningError("Mode imputation requires at least one observed value.")
        return _fill(series, mode.index[0])

    order = frame[operation.order_by]
    if order.isna().any() or order.duplicated().any() or not (_numeric(order) or is_datetime64_any_dtype(order.dtype)):
        raise CleaningError("Ordering requires a numeric or datetime column with unique, non-missing values.")
    if _numeric(order) and not np.isfinite(order).all():
        raise CleaningError("Numeric ordering values must be finite.")
    sorted_order = order.sort_values(kind="stable")
    index = sorted_order.index
    values = series.loc[index]
    if action == "interpolate":
        values = pd.Series(values.to_numpy(dtype=float, na_value=np.nan), index=pd.Index(sorted_order))
        values = values.interpolate(method="time" if is_datetime64_any_dtype(order.dtype) else "index", limit_area="inside")
        values.index = index
    elif action == "forward_fill":
        values = values.ffill()
    else:
        values = values.bfill()
    return values.reindex(series.index)


@dataclass
class CleaningResult:
    frame: pd.DataFrame
    comparison: dict
    operations: list[dict]


def execute_cleaning(
    source: pd.DataFrame, plan: CleaningPlan, original: pd.DataFrame | None = None,
) -> CleaningResult:
    frame = source.reset_index(drop=True).copy()
    logs = []
    for operation in plan.operations:
        executed = operation.model_dump(exclude_none=True)
        for column in [operation.column, operation.order_by, *(operation.columns or [])]:
            if column is not None and column not in frame.columns:
                raise CleaningError(f"Unknown column: {column}")
        action = operation.action
        mask = pd.Series(False, index=frame.index)
        removed = False
        matched = None
        before_dtype = after_dtype = None
        if action == "revert_original":
            if original is None:
                raise CleaningError("The original dataset version is unavailable.")
            logs.append({
                **executed, "affected_records": None, "before": _samples(frame, frame.index, plan.sample_limit),
                "after": _samples(original, original.index, plan.sample_limit),
            })
            frame = original.copy()
            continue
        if action in {"inspect_duplicates", "remove_duplicates"}:
            mask = frame.duplicated(subset=operation.columns)
            matched = int(mask.sum())
            removed = action == "remove_duplicates"
        else:
            series = frame[operation.column]
            before_dtype = str(series.dtype)
            updated = series
            if action == "handle_outliers":
                method = operation.method or "iqr"
                threshold = operation.threshold or (1.5 if method == "iqr" else 3.0)
                treatment = operation.treatment or "retain"
                mask, report = _outlier_report(series, method, threshold)
                executed.update(outliers=report, treatment=treatment)
                matched = report["count"]
                removed = treatment == "remove"
                if treatment in {"clip", "winsorize"} and matched:
                    lower, upper = report["lower_bound"], report["upper_bound"]
                    if not lower.is_integer() or not upper.is_integer():
                        updated = series.astype("Float64")
                    updated = updated.where(~mask, updated.clip(lower, upper))
            elif action == "convert_numeric":
                updated = _parse_numbers(series)
            elif action == "parse_dates":
                updated = _parse_dates(series, operation.date_format)
            elif action == "convert_boolean":
                updated = series.astype("string").str.strip().str.lower().map(BOOLEAN_VALUES).astype("boolean")
            elif action == "trim_whitespace":
                updated = _trim(series)
            elif action == "normalize_categories":
                updated = _normalize_categories(series)
            else:
                updated = _impute(frame, series, operation)
            after_dtype = str(updated.dtype)
            if action != "handle_outliers":
                mask = _different(series, updated)
                if action in {"convert_numeric", "parse_dates", "convert_boolean"}:
                    executed["invalid_values"] = int((series.notna() & updated.isna()).sum())
                if before_dtype != after_dtype and action in {"convert_numeric", "parse_dates", "convert_boolean"}:
                    mask |= series.notna()

        affected = frame.index[mask]
        view = [operation.column] if operation.column is not None and not removed else frame.columns.tolist()
        before = _samples(frame[view], affected, plan.sample_limit)
        if removed:
            frame = frame.loc[~mask]
        elif operation.column is not None:
            frame[operation.column] = updated
        after = [] if removed else _samples(frame[view], affected, plan.sample_limit)
        count = len(affected)
        if action == "inspect_duplicates" or (action == "handle_outliers" and treatment == "retain"):
            count = 0
        logs.append({
            **executed, "affected_records": count, "matched_records": matched,
            "before_dtype": before_dtype, "after_dtype": after_dtype, "before": before, "after": after,
        })

    def summary(data: pd.DataFrame) -> dict:
        return {"rows": len(data), "columns": len(data.columns), "missing_cells": int(data.isna().sum().sum()),
                "duplicate_rows": int(data.duplicated().sum())}

    return CleaningResult(frame.reset_index(drop=True), {"before": summary(source), "after": summary(frame)}, logs)
