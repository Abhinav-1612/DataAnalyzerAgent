"""Deterministic dataset and column profiling."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_datetime64_any_dtype, is_numeric_dtype, is_string_dtype


def json_value(value: Any) -> Any:
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _finite(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _add_numeric_statistics(profile: dict[str, Any], numeric: pd.Series) -> None:
    if numeric.empty:
        return
    profile.update(
        mean=_finite(numeric.mean()),
        median=_finite(numeric.median()),
        standard_deviation=_finite(numeric.std()),
        minimum=json_value(numeric.min()),
        maximum=json_value(numeric.max()),
        skewness=_finite(numeric.skew()) if len(numeric) >= 3 else None,
    )
    q1, q3 = numeric.quantile([0.25, 0.75]).tolist()
    iqr = q3 - q1
    lower = float(q1 - 1.5 * iqr)
    upper = float(q3 + 1.5 * iqr)
    outlier_count = int(((numeric < lower) | (numeric > upper)).sum())
    profile["potential_outliers"] = {
        "count": outlier_count,
        "percentage": round(outlier_count / len(numeric) * 100, 4),
        "lower_bound": _finite(lower),
        "upper_bound": _finite(upper),
    }


def _column_profile(name: str, original_name: str, series: pd.Series) -> dict[str, Any]:
    row_count = len(series)
    missing_count = int(series.isna().sum())
    unique_count = int(series.nunique(dropna=True))
    if unique_count <= 10:
        cardinality = "low"
    elif unique_count <= 50:
        cardinality = "medium"
    else:
        cardinality = "high"

    profile: dict[str, Any] = {
        "column_name": name,
        "original_column_name": original_name,
        "data_type": str(series.dtype),
        "missing_count": missing_count,
        "missing_percentage": round(missing_count / row_count * 100, 4) if row_count else 0.0,
        "unique_count": unique_count,
        "cardinality": cardinality,
        "sample_values": [json_value(value) for value in series.dropna().head(5).tolist()],
        "mean": None,
        "median": None,
        "standard_deviation": None,
        "minimum": None,
        "maximum": None,
        "skewness": None,
        "category_frequencies": [],
        "potential_outliers": {"count": 0, "percentage": 0.0, "lower_bound": None, "upper_bound": None},
    }

    if is_numeric_dtype(series.dtype) and not is_bool_dtype(series.dtype):
        numeric = pd.to_numeric(series, errors="coerce").dropna()
        numeric = numeric[np.isfinite(numeric)]
        _add_numeric_statistics(profile, numeric)
    elif is_datetime64_any_dtype(series.dtype):
        values = series.dropna()
        if not values.empty:
            profile["minimum"] = json_value(values.min())
            profile["maximum"] = json_value(values.max())
    else:
        if not is_bool_dtype(series.dtype):
            numeric_candidate = pd.to_numeric(series, errors="coerce").dropna()
            numeric_candidate = numeric_candidate[np.isfinite(numeric_candidate)]
            nonmissing_count = int(series.notna().sum())
            if not numeric_candidate.empty:
                _add_numeric_statistics(profile, numeric_candidate)
                if len(numeric_candidate) < nonmissing_count:
                    profile["numeric_value_count"] = int(len(numeric_candidate))

    if not is_numeric_dtype(series.dtype) and (
        is_string_dtype(series.dtype) or str(series.dtype) in {"category", "bool", "boolean", "object"}
    ):
        frequencies = series.dropna().value_counts().head(20)
        profile["category_frequencies"] = [
            {"value": json_value(value), "count": int(count)} for value, count in frequencies.items()
        ]

    return profile


def profile_dataset(
    dataframe: pd.DataFrame,
    original_column_names: list[str] | None = None,
) -> dict[str, Any]:
    """Return a JSON-safe profile without enumerating high-cardinality values."""
    row_count, column_count = dataframe.shape
    total_cells = row_count * column_count
    missing_cells = int(dataframe.isna().sum().sum())
    missing_percentage = missing_cells / total_cells * 100 if total_cells else 0.0
    original_column_names = original_column_names or [str(column) for column in dataframe.columns]

    return {
        "row_count": int(row_count),
        "column_count": int(column_count),
        "memory_usage_bytes": int(dataframe.memory_usage(index=True, deep=True).sum()),
        "duplicate_row_count": int(dataframe.duplicated().sum()),
        "missing_value_count": missing_cells,
        "missing_value_percentage": round(missing_percentage, 4),
        "data_completeness_percentage": round(100 - missing_percentage, 4),
        "columns": [
            _column_profile(str(column), original_column_names[index], dataframe[column])
            for index, column in enumerate(dataframe.columns)
        ],
    }
