"""Execute an allowlisted plan and independently verify it with Pandas."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
from pathlib import Path
from threading import Event, Timer
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from app.config import settings
from app.schemas.ai import PlanFilter, QueryPlan
from app.schemas.semantic import SemanticProfile
from app.services.profiling import json_value
from app.services.semantic_columns import BOOLEAN_TOKENS

SQL_OPERATORS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
PANDAS_OPERATORS = {"eq": "eq", "ne": "ne", "gt": "gt", "gte": "ge", "lt": "lt", "lte": "le"}
SQL_AGGREGATIONS = {
    "count_rows": "COUNT(*)", "count": "COUNT({measure})", "count_distinct": "COUNT(DISTINCT {measure})",
    "mean": "AVG({measure})", "median": "MEDIAN({measure})", "sum": "SUM({measure})",
    "min": "MIN({measure})", "max": "MAX({measure})", "true_rate": "AVG(CAST({measure} AS DOUBLE))",
}


class AnalysisError(ValueError):
    """A plan or dataset exceeds the supported analytical contract."""


@dataclass
class PreparedAnalysis:
    data: pd.DataFrame
    aliases: dict[str, str]
    predicate_values: list[Any]
    plan: QueryPlan
    group_descending: bool = False


def _kind(profile: SemanticProfile, name: str) -> str:
    column = next(item for item in profile.columns if item.column_name == name)
    if column.role == "date_time":
        return "year" if column.semantic_meaning == "Calendar year" else "date"
    if column.role == "numerical_measure":
        return "number"
    if column.role == "boolean":
        return "boolean"
    return "label"


def _normal(series: pd.Series, kind: str) -> pd.Series:
    if kind in {"number", "year"}:
        numeric = pd.to_numeric(series, errors="coerce")
        numeric = numeric.where(np.isfinite(numeric))
        if kind == "year":
            return numeric.where(numeric.between(1800, 2200) & numeric.mod(1).eq(0)).astype("Int64")
        return numeric
    if kind == "date":
        return pd.to_datetime(series, format="ISO8601", errors="coerce", utc=True)
    if kind == "boolean":
        return series.astype("string").str.strip().str.lower().map(BOOLEAN_TOKENS).astype("boolean")
    return series.astype("string")


def _filter_value(predicate: PlanFilter, kind: str) -> Any:
    value = predicate.value
    if not 1 <= len(value) <= 120:
        raise AnalysisError("Filter values must contain between 1 and 120 characters.")
    if kind in {"label", "boolean"} and predicate.operator not in {"eq", "ne"}:
        raise AnalysisError("Labels and booleans only support equality and inequality filters.")
    if kind == "boolean":
        token = value.strip().lower()
        if token not in BOOLEAN_TOKENS:
            raise AnalysisError("Boolean filters require a recognized true or false value.")
        return BOOLEAN_TOKENS[token]
    if kind in {"number", "year"}:
        try:
            number = Decimal(value)
            floating = float(number)
            if not number.is_finite() or not math.isfinite(floating) or (kind == "year" and number % 1):
                raise ValueError
            if floating == 0 and number != 0:
                raise ValueError
            if number % 1 == 0 and -(2 ** 63) <= number <= 2 ** 64 - 1:
                return int(number)
            if kind == "year":
                raise ValueError
            return floating
        except (InvalidOperation, ValueError, OverflowError):
            raise AnalysisError("The filter requires a finite number compatible with this column.") from None
    if kind == "date":
        if len(value) < 10 or value[4:5] != "-" or value[7:8] != "-":
            raise AnalysisError("Date filters require an ISO date or timestamp.")
        date = pd.to_datetime(value, format="ISO8601", utc=True, errors="coerce")
        if pd.isna(date):
            raise AnalysisError("Date filters require a valid ISO date or timestamp.")
        return date.to_pydatetime()
    return value


def prepare_analysis(path: Path, profile: SemanticProfile, plan: QueryPlan) -> PreparedAnalysis:
    if plan.intent != "aggregate" or plan.aggregation not in SQL_AGGREGATIONS or plan.clarification:
        raise AnalysisError("Only validated aggregation plans can be executed.")
    if not 1 <= plan.limit <= 100 or len(plan.group_by) > 3 or len(set(plan.group_by)) != len(plan.group_by):
        raise AnalysisError("Plans allow 1–100 result rows and up to three distinct grouping columns.")
    if len(plan.filters) > 5:
        raise AnalysisError("Plans allow up to five filters.")
    allowed = {item.column_name: item for item in profile.columns if "potentially_sensitive_data" not in item.roles}
    groups = set(profile.grouping_dimensions) | set(profile.time_series_columns)
    if any(name not in allowed or name not in groups for name in plan.group_by):
        raise AnalysisError("A grouping column is unknown or is not an approved grouping dimension.")
    if plan.aggregation == "count_rows":
        if plan.measure:
            raise AnalysisError("Counting rows does not take a measure column.")
    elif plan.measure not in allowed or plan.aggregation not in allowed[plan.measure].possible_aggregations:
        raise AnalysisError("The measure does not support the requested aggregation.")
    if any(predicate.column not in allowed for predicate in plan.filters):
        raise AnalysisError("A filter references an unknown or sensitive column.")

    columns = list(dict.fromkeys([*plan.group_by, *([plan.measure] if plan.measure else []),
                                  *(predicate.column for predicate in plan.filters)]))
    aliases = {name: f"c{index}" for index, name in enumerate(columns)}
    parquet = pq.ParquetFile(path)
    if parquet.metadata.num_rows > settings.workflow_max_analysis_rows:
        raise AnalysisError("The dataset exceeds the configured workflow row limit.")
    if any(name not in parquet.schema_arrow.names for name in columns):
        raise AnalysisError("A planned column is absent from this dataset version.")
    source = parquet.read(columns=columns).to_pandas() if columns else None
    kinds = {name: _kind(profile, name) for name in columns}
    data = pd.DataFrame({aliases[name]: _normal(source[name], kinds[name]) for name in columns})
    if not columns:
        data["_row"] = np.ones(parquet.metadata.num_rows, dtype=np.int8)
    predicates = [_filter_value(predicate, kinds[predicate.column]) for predicate in plan.filters]
    return PreparedAnalysis(data=data, aliases=aliases, predicate_values=predicates, plan=plan)


def _row(groups: tuple, value: Any, observations: int) -> dict:
    if isinstance(value, (float, np.floating)) and math.isinf(value):
        raise AnalysisError("An aggregation exceeded the supported numeric range.")
    return {"groups": [json_value(item) for item in groups], "value": json_value(value), "observations": int(observations)}


def _result(plan: QueryPlan, rows: list[dict], matched: int) -> dict:
    return {
        "group_by": plan.group_by, "aggregation": plan.aggregation, "measure": plan.measure or None,
        "matched_rows": matched, "rows": rows,
    }


def execute_aggregation(prepared: PreparedAnalysis) -> dict:
    plan, aliases = prepared.plan, prepared.aliases
    measure = aliases.get(plan.measure)
    groups = [aliases[name] for name in plan.group_by]
    aggregate = SQL_AGGREGATIONS[plan.aggregation].format(measure=measure)
    observations = f"COUNT({measure})" if measure else "COUNT(*)"
    filters = [
        f"{aliases[item.column]} {SQL_OPERATORS[item.operator]} ?"
        for item in plan.filters
    ]
    where = f" WHERE {' AND '.join(filters)}" if filters else ""
    group_by = f" GROUP BY {', '.join(groups)}" if groups else ""
    group_direction = "DESC" if prepared.group_descending else "ASC"
    order = [f"{column} {group_direction} NULLS LAST" for column in groups]
    if plan.order != "none":
        order.insert(0, f"metric {'ASC' if plan.order == 'ascending' else 'DESC'} NULLS LAST")
    order_by = f" ORDER BY {', '.join(order)}" if order else ""
    projection = ", ".join([*groups, f"{aggregate} AS metric", f"{observations} AS observations"])
    with duckdb.connect(config={"threads": 2, "memory_limit": "512MB", "enable_external_access": False}) as db:
        db.register("dataset", prepared.data)
        timed_out = Event()

        def interrupt():
            timed_out.set()
            db.interrupt()

        timer = Timer(settings.workflow_query_timeout_seconds, interrupt)
        timer.daemon = True
        timer.start()
        try:
            matched = db.execute(f"SELECT COUNT(*) FROM dataset{where}", prepared.predicate_values).fetchone()[0]
            records = db.execute(
                f"SELECT {projection} FROM dataset{where}{group_by}{order_by} LIMIT ?",
                [*prepared.predicate_values, plan.limit],
            ).fetchall()
        except duckdb.Error:
            message = "The analytical query exceeded its time limit." if timed_out.is_set() else "The dataset could not be aggregated within the query limits."
            raise AnalysisError(message) from None
        finally:
            timer.cancel()
            timer.join()
    return _result(plan, [_row(record[:-2], record[-2], record[-1]) for record in records], matched)


def _pandas_value(values: pd.Series, aggregation: str) -> Any:
    if aggregation == "count":
        return len(values)
    if aggregation == "count_distinct":
        return values.nunique()
    if values.empty:
        return None
    if aggregation == "sum":
        return sum(values.tolist())  # Python integers avoid int64 overflow.
    if aggregation == "true_rate":
        return int(values.sum()) / len(values)
    return getattr(values, aggregation)()


def verify_aggregation(prepared: PreparedAnalysis, observed: dict) -> bool:
    """Check filters, valid-value denominators, grouping, order, and every reported row."""
    plan, aliases = prepared.plan, prepared.aliases
    frame = prepared.data
    for filter_, value in zip(plan.filters, prepared.predicate_values, strict=True):
        column = frame[aliases[filter_.column]]
        matches = column.notna() & getattr(column, PANDAS_OPERATORS[filter_.operator])(value)
        frame = frame.loc[matches.fillna(False)]
    by = [aliases[name] for name in plan.group_by]
    if by:
        grouped = frame.groupby(by, dropna=False, sort=False, observed=True)
        sizes = grouped.size()
        if plan.measure:
            series = grouped[aliases[plan.measure]]
            counts = series.count()
            if plan.aggregation in {"count", "count_distinct"}:
                values = counts if plan.aggregation == "count" else series.nunique()
            elif plan.aggregation == "sum":
                values = series.agg(lambda data: _pandas_value(data.dropna(), "sum"))
            elif plan.aggregation == "true_rate":
                values = series.mean()
            else:
                values = getattr(series, plan.aggregation)()
        else:
            counts = values = sizes
        table = pd.DataFrame({"metric": values, "observations": counts}).reset_index()
        sort_columns = [*by] if plan.order == "none" else ["metric", *by]
        ascending = [not prepared.group_descending] * len(by)
        if plan.order != "none":
            ascending.insert(0, plan.order == "ascending")
        table = table.sort_values(sort_columns, ascending=ascending, na_position="last", kind="stable").head(plan.limit)
        expected = [_row(record[:-2], record[-2], record[-1]) for record in table.itertuples(index=False, name=None)]
    else:
        if plan.measure:
            values = frame[aliases[plan.measure]].dropna()
            expected = [_row((), _pandas_value(values, plan.aggregation), len(values))]
        else:
            expected = [_row((), len(frame), len(frame))]
    rows = observed.get("rows", [])
    if any(observed.get(key) != val for key, val in _result(plan, expected, len(frame)).items() if key != "rows"):
        return False
    if len(rows) != len(expected):
        return False
    for left, right in zip(rows, expected, strict=True):
        if left["groups"] != right["groups"] or left["observations"] != right["observations"]:
            return False
        a, b = left["value"], right["value"]
        equal = (
            math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-10)
            if isinstance(a, (float, int)) and isinstance(b, (float, int)) and (isinstance(a, float) or isinstance(b, float))
            else a == b
        )
        if not equal:
            return False
    return True
