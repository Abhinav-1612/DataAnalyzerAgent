"""Prepare bounded dataset projections and execute approved analytics operations."""

from contextlib import contextmanager
from dataclasses import dataclass, field
from math import isclose, isfinite
import operator as arithmetic
import re
from pathlib import Path
from threading import Event, Timer

import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pyarrow.types as arrow_types

from app.config import settings
from app.schemas.ai import PlanFilter, QueryPlan
from app.schemas.analytics import AnalyticalPlan
from app.schemas.semantic import SemanticProfile
from app.services.analytics_planning import DIMENSIONS, NeedsClarification, public_columns
from app.services.profiling import json_value
from app.tools import visual_statistics as statistics
from app.tools.analytical_execution import (
    AnalysisError, PANDAS_OPERATORS, SQL_OPERATORS, PreparedAnalysis,
    _filter_value, _kind, _normal, execute_aggregation, verify_aggregation,
)

AGGREGATES = {"aggregate", "group_aggregate", "time_series", "period_comparison"}
NUMERIC_AGGREGATES = {"mean", "median", "sum", "min", "max"}
MAX_PROJECTED_BYTES = settings.gallery_projection_mb * 1024 * 1024


@dataclass
class PreparedAnalytics:
    plan: AnalyticalPlan
    data: pd.DataFrame
    aliases: dict[str, str]
    predicates: list[tuple[str, str, object]]
    quality: dict[str, int | str] = field(default_factory=dict)
    quality_rows: int | None = None
    aggregate: PreparedAnalysis | None = None
    assumptions: list[str] = field(default_factory=list)
    formula_checks: list[tuple[str, str]] = field(default_factory=list)


def _groups(plan: AnalyticalPlan, columns: dict) -> None:
    if any(name not in columns or (columns[name].role not in DIMENSIONS and not (
        columns[name].role == "numerical_measure" and columns[name].unique_count == 2
    )) for name in plan.group_by):
        raise NeedsClarification("Which dataset dimension should I group by? Identifiers, free text, and sensitive columns cannot be used.")
    if any(columns[name].unique_count > 500 for name in plan.group_by):
        raise NeedsClarification("Choose a grouping column with at most 500 distinct values, or use a coarser time period.")
    if plan.operation == "aggregate" and plan.group_by:
        raise NeedsClarification("Please specify a grouped aggregation for those dimensions.")
    if plan.operation == "group_aggregate" and not plan.group_by:
        raise NeedsClarification("Which column should the grouped results use?")
    if plan.operation in {"distribution", "welch_test"}:
        if len(plan.group_by) > 1 or (plan.operation == "welch_test" and not plan.group_by):
            raise NeedsClarification("Choose one grouping dimension for a distribution comparison or Welch test.")
    elif plan.operation not in AGGREGATES | {"weighted_mean", "ratio_of_totals"} and plan.group_by:
        raise NeedsClarification("This operation summarizes the selected columns across the filtered rows. Choose an aggregation to group it.")


def _validate(plan: AnalyticalPlan, columns: dict) -> None:
    for name in [plan.metric, plan.comparison_metric, plan.time_column, *plan.group_by, *plan.correlation_columns,
                 *(predicate.column for predicate in plan.filters)]:
        if name and name not in columns:
            raise NeedsClarification("A requested column is unknown or is flagged as sensitive. Which available column should I use?")
    _groups(plan, columns)
    if plan.operation not in AGGREGATES and plan.aggregation != "none":
        raise NeedsClarification("That operation does not take a separate aggregation.")
    if plan.operation not in {"correlation","weighted_mean","ratio_of_totals"} and plan.comparison_metric:
        raise NeedsClarification("Choose one measure for this operation.")
    if plan.operation == "points":
        names = plan.correlation_columns
        if not 2 <= len(names) <= 5 or plan.visualization not in {"map","pairwise","bubble"}:
            raise NeedsClarification("Select two to five measures for the point chart.")
        if plan.visualization == "map":
            if len(names) != 2 or names[0].casefold() not in {"lat","latitude"} or names[1].casefold() not in {"lon","lng","longitude"}:
                raise NeedsClarification("Select latitude and longitude columns in degrees.")
        elif any(columns[n].role != "numerical_measure" for n in names) or (plan.visualization == "bubble" and len(names) != 3):
            raise NeedsClarification("Select one numerical measure for each chart channel.")
    elif plan.operation == "correlation_matrix":
        if plan.metric or not 2 <= len(plan.correlation_columns) <= 8 or any(
            not name or columns[name].role != "numerical_measure" for name in plan.correlation_columns
        ):
            raise NeedsClarification("Choose two to eight distinct numerical measures for a correlation matrix.")
    elif plan.correlation_columns:
        raise NeedsClarification("Multiple correlation columns are only used in a correlation matrix.")
    if plan.significance and plan.operation not in {"correlation", "welch_test"}:
        raise NeedsClarification("A significance test requires one Pearson correlation or a two-group Welch test.")
    if plan.positive_value and plan.aggregation != "percentage":
        raise NeedsClarification("A positive category is only used when calculating a percentage.")
    if plan.operation not in {"time_series", "period_comparison"} and (plan.time_column or plan.time_grain != "none" or plan.split_at):
        raise NeedsClarification("Specify the time range as filters or request a time series or period comparison.")
    if plan.operation == "time_series" and (plan.time_grain == "none" or plan.split_at):
        raise NeedsClarification("Which calendar grain should I use for the trend?")
    if plan.operation == "period_comparison" and (not plan.split_at or plan.time_grain != "none"):
        raise NeedsClarification("What year or date should separate the two periods?")
    if plan.operation in {"time_series", "period_comparison"}:
        if not plan.time_column or columns[plan.time_column].role != "date_time":
            raise NeedsClarification("Choose a recognized date or year column for the time comparison.")
        if plan.time_column in plan.group_by or len(plan.group_by) > 2:
            raise NeedsClarification("Choose up to two additional grouping dimensions besides time.")
    if plan.operation in {"correlation", "weighted_mean", "ratio_of_totals", "outliers", "distribution", "welch_test"}:
        names = [plan.metric, plan.comparison_metric] if plan.operation in {"correlation","weighted_mean","ratio_of_totals"} else [plan.metric]
        if len(names) != len(set(names)) or any(not name or columns[name].role != "numerical_measure" for name in names):
            raise NeedsClarification("This operation requires distinct numerical measures for its inputs.")
    if plan.operation in AGGREGATES:
        if plan.aggregation == "count_rows" and not plan.metric:
            return
        if not plan.metric or plan.aggregation in {"count_rows", "none"}:
            raise NeedsClarification("Which column and aggregation should I use?")
        role = columns[plan.metric].role
        if plan.aggregation in NUMERIC_AGGREGATES and role != "numerical_measure" and not (
            role == "date_time" and plan.aggregation in {"min", "max"}
        ):
            raise NeedsClarification("That aggregation needs a numerical measure or a date range operation.")
        if plan.aggregation == "percentage" and role != "boolean" and not (role in DIMENSIONS - {"date_time"} and plan.positive_value):
            raise NeedsClarification("Which binary indicator or explicit positive category defines the numerator? A continuous measure cannot define a percentage without an event rule.")


def _time_groups(plan: AnalyticalPlan, values: pd.Series, kind: str) -> tuple[pd.Series, str]:
    if plan.operation == "time_series":
        if kind == "year":
            if plan.time_grain != "year":
                raise NeedsClarification("Year values cannot be grouped by month, quarter, or day. Which date column should I use?")
            return values, "Time groups are calendar years."
        if plan.time_grain == "year":
            return values.dt.year.astype("Int64"), "Time groups are calendar years in UTC."
        if plan.time_grain == "quarter":
            result = values.dt.year.astype("Int64").astype("string") + "-Q" + values.dt.quarter.astype("Int64").astype("string")
            return result, "Time groups are calendar quarters in UTC."
        return values.dt.strftime("%Y-%m" if plan.time_grain == "month" else "%Y-%m-%d").astype("string"), (
            f"Time groups are calendar {plan.time_grain}s in UTC."
        )

    split = plan.split_at
    if kind == "year":
        if len(split) != 4 or not split.isascii() or not split.isdecimal() or not 1800 <= int(split) <= 2200:
            raise NeedsClarification("A calendar-year column needs a four-digit split year.")
        lower, upper = int(split), int(split) + 1
    else:
        if len(split) == 4 and split.isascii() and split.isdecimal() and 1800 <= int(split) <= 2200:
            lower, upper = pd.Timestamp(f"{split}-01-01", tz="UTC"), pd.Timestamp(f"{int(split) + 1}-01-01", tz="UTC")
        elif len(split) == 10 and split[4:5] == "-" and split[7:8] == "-":
            lower = pd.to_datetime(split, format="%Y-%m-%d", utc=True, errors="coerce")
            if pd.isna(lower):
                raise NeedsClarification("The split date is not valid.")
            upper = lower + pd.Timedelta(days=1)
        else:
            raise NeedsClarification("Use a four-digit year or ISO date for the period split.")
    before = values.lt(upper if plan.split_inclusive == "before" else lower).fillna(False)
    after = values.ge(lower if plan.split_inclusive == "after" else upper).fillna(False)
    result = pd.Series(pd.NA, index=values.index, dtype="string")
    result.loc[before] = f"Through {split}" if plan.split_inclusive == "before" else f"Before {split}"
    result.loc[after] = f"From {split}" if plan.split_inclusive == "after" else f"After {split}"
    explanation = {
        "neither": f"The split period {split} is excluded from both groups.",
        "before": f"The split period {split} is included in the earlier group.",
        "after": f"The split period {split} is included in the later group.",
    }[plan.split_inclusive]
    return result, explanation


def _load(path: Path, names: list[str]) -> tuple[pd.DataFrame, int]:
    with pq.ParquetFile(path) as parquet:
        size = parquet.metadata.num_rows
        if size > settings.workflow_max_analysis_rows:
            raise AnalysisError("The dataset exceeds the configured workflow row limit.")
        schema = parquet.schema_arrow.names
        if any(name not in schema for name in names):
            raise NeedsClarification("A selected column is absent from this dataset version.")
        selected = {schema.index(name) for name in names}
        projected_bytes = sum(
            parquet.metadata.row_group(group).column(column).total_uncompressed_size
            for group in range(parquet.num_row_groups) for column in selected
        )
        if projected_bytes > MAX_PROJECTED_BYTES:
            raise AnalysisError("This projection exceeds the analytical memory budget. Select fewer columns.")
        return (parquet.read(columns=names).to_pandas() if names else pd.DataFrame(index=range(size))), size


def numerical_summary(path: Path) -> list[dict]:
    with pq.ParquetFile(path) as parquet:
        names = [
            field.name for field in parquet.schema_arrow
            if arrow_types.is_integer(field.type) or arrow_types.is_floating(field.type)
            or arrow_types.is_decimal(field.type)
        ]
    if not names:
        return []
    frame, _ = _load(path, names)
    summary = []
    for name in names:
        values = pd.to_numeric(frame[name]).replace([np.inf, -np.inf], np.nan)
        stats = values.describe()
        summary.append({
            "column": name,
            "count": int(stats["count"]),
            "missing": int(frame[name].isna().sum()),
            "mean": json_value(stats["mean"]),
            "std_dev": json_value(stats["std"]),
            "min": json_value(stats["min"]),
            "q1": json_value(stats["25%"]),
            "median": json_value(stats["50%"]),
            "q3": json_value(stats["75%"]),
            "max": json_value(stats["max"]),
        })
    return summary


def _label_value(values: pd.Series, candidate: str) -> str:
    if values.eq(candidate).fillna(False).any():
        return candidate
    matches = values[values.str.casefold().eq(candidate.casefold()).fillna(False)].unique()
    if len(matches) > 1:
        raise NeedsClarification("Several labels match that spelling. Which exact category should I use?")
    return str(matches[0]) if len(matches) else candidate


def prepare(path: Path, profile: SemanticProfile, plan: AnalyticalPlan, selection: dict | None) -> PreparedAnalytics:
    columns = public_columns(profile)
    inputs = []
    reserved = {col.column_name.casefold() for col in profile.columns} | {"row_number"}
    operations = {"add": (arithmetic.add, "+"), "subtract": (arithmetic.sub, "-"),
                  "multiply": (arithmetic.mul, "*"), "divide": (arithmetic.truediv, "/")}
    for step in plan.calculations:
        if step.name.casefold() in reserved:
            raise NeedsClarification("Choose a new, distinct name for each calculated column.")
        template = None
        for operand in (step.left, step.right):
            if operand in columns and columns[operand].role == "numerical_measure":
                template = columns[operand]
                inputs.append(operand)
            elif operand in columns or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", operand) or not isfinite(float(operand)):
                raise NeedsClarification("Each calculation must use available numerical columns, earlier steps, or finite constants.")
        if template is None:
            raise NeedsClarification("Each calculated column must depend on a dataset measure.")
        columns[step.name] = template.model_copy(update={"column_name": step.name})
        reserved.add(step.name.casefold())
    derived = {step.name for step in plan.calculations}
    if derived and (plan.metric not in derived or plan.operation in {"missingness", "clarify"}):
        raise NeedsClarification("Choose the calculated measure to analyze.")
    _validate(plan, columns)
    cohort = selection if plan.use_previous_selection else None
    if plan.cohort_values:
        if len(plan.group_by) == 2 and columns[plan.group_by[1]].unique_count > 8:
            raise NeedsClarification("Choose an outcome with no more than eight distinct values for this comparison.")
        cohort = {"column": plan.group_by[0], "values": plan.cohort_values}
    if plan.use_previous_selection and (
        not cohort or not cohort.get("values") or cohort.get("column") not in columns
    ):
        raise NeedsClarification("There is no verified group selection for this dataset version. Run a grouped comparison first.")
    if plan.operation == "missingness" and not plan.filters and not cohort:
        names = [plan.metric] if plan.metric else list(columns)
        # The versioned semantic profile already stores these exact counts.
        return PreparedAnalytics(
            plan, pd.DataFrame(), {}, [], quality={name: profile.row_count - columns[name].nonmissing_count for name in names},
            quality_rows=profile.row_count,
        )
    quality_names = ([plan.metric] if plan.metric else list(columns)) if plan.operation == "missingness" else []
    names = list(dict.fromkeys([
        *plan.group_by, *plan.correlation_columns,
        *(name for name in [plan.metric, plan.comparison_metric, plan.time_column] if name),
        *(predicate.column for predicate in plan.filters), *quality_names, *([cohort["column"]] if cohort else []),
    ]))
    names = list(dict.fromkeys(name for name in [*names, *inputs] if name not in derived))
    raw, size = _load(path, names)
    if derived and (raw.memory_usage(deep=True).sum() + 8 * size * (len(derived) + 4)) > MAX_PROJECTED_BYTES:
        raise NeedsClarification("The calculated columns exceed the analysis memory budget. Use a smaller dataset.")
    union = {name: f"c{i}" for i, name in enumerate(names)}
    kinds = {name: _kind(profile, name) for name in names}
    data = pd.DataFrame(index=raw.index)
    data["_row"] = np.arange(size, dtype=np.int64)
    for name in names:
        data[union[name]] = _normal(raw[name], kinds[name])
    checks = []
    for index, step in enumerate(plan.calculations):
        def operand(name):
            if name in union:
                alias = union[name]
                return data[alias].astype("float64"), f"CAST({alias} AS DOUBLE)"
            return float(name), repr(float(name))

        lhs, left_sql = operand(step.left)
        rhs, right_sql = operand(step.right)
        calculate, symbol = operations[step.operator]
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            values = calculate(lhs, rhs)
        alias = f"derived_{index}"
        data[alias] = values.where(np.isfinite(values))
        union[step.name], kinds[step.name] = alias, "number"
        checks.append((alias, f"({left_sql} {symbol} {right_sql})"))
    try:
        predicates = []
        for predicate in plan.filters:
            alias, kind = union[predicate.column], kinds[predicate.column]
            value = _filter_value(predicate, kind)
            if kind == "label":
                value = _label_value(data[alias], value)
            predicates.append((alias, predicate.operator, value))
    except AnalysisError as error:
        raise NeedsClarification(str(error)) from None
    assumptions = []
    if predicates:
        assumptions.append("All requested filters are combined with AND. Rows with missing filter values are excluded.")
    if cohort:
        values = cohort["values"][:100]
        data["_cohort"] = data[union[cohort["column"]]].isin(values)
        predicates.append(("_cohort", "eq", True))
        if plan.cohort_values:
            assumptions.append(f"Only the requested {cohort['column']} groups were included.")
        else:
            assumptions.append(f"Only the groups shown in the previous verified {cohort['column']} result were included.")
    quality = {}
    for index, name in enumerate(quality_names):
        alias = f"missing_{index}"
        data[alias] = raw[name].isna()
        quality[name] = alias
    prepared = PreparedAnalytics(plan, data, union, predicates, quality=quality, assumptions=assumptions)
    prepared.formula_checks = checks
    if plan.operation not in AGGREGATES:
        return prepared

    groups = list(plan.group_by)
    aliases = dict(union)
    if plan.operation in {"time_series", "period_comparison"}:
        time = plan.time_column
        values, note = _time_groups(plan, data[union[time]], kinds[time])
        data["_period"] = values
        data["_valid_period"] = values.notna()
        predicates.append(("_valid_period", "eq", True))
        name = time if plan.operation == "time_series" else "Period"
        if name in groups:
            raise NeedsClarification("Choose grouping dimensions with names distinct from the time period.")
        aliases[name] = "_period"
        groups.insert(0, name)
        assumptions.extend([note, "Rows without a usable time value are excluded."])
    measure = plan.metric
    if plan.aggregation == "percentage":
        if kinds[measure] == "boolean":
            indicator = data[union[measure]]
            if (raw[measure].notna() & indicator.isna()).any():
                raise NeedsClarification("The indicator contains labels beyond recognized true/false values. Clean it or specify a suitable binary column.")
            if plan.positive_value:
                positive = _filter_value(PlanFilter(column=measure, operator="eq", value=plan.positive_value), "boolean")
                indicator = indicator.eq(positive)
        else:
            original = data[union[measure]]
            positive = _label_value(original, plan.positive_value)
            if not original.eq(positive).fillna(False).any():
                raise NeedsClarification("The requested positive category was not observed. Which exact category should count as the event?")
            if positive != plan.positive_value:
                assumptions.append(f"The positive label matched the observed spelling {positive!r}.")
            indicator = original.eq(positive)
        data["_event"] = indicator
        # Keep the metric alias separate from the grouping alias for the same source column.
    if measure:
        alias = "_event" if plan.aggregation == "percentage" else union[measure]
        measure = "_metric"
        while measure in aliases:
            measure += "_"
        aliases[measure] = alias
    converted_filters = []
    for index, (alias, operator, _) in enumerate(predicates):
        name = f"_filter_{index}"
        while name in aliases:
            name += "_"
        aliases[name] = alias
        converted_filters.append(PlanFilter(column=name, operator=operator, value="bound"))
    sort = plan.sort.direction
    order = {"asc": "ascending", "desc": "descending", "none": "none"}[sort] if plan.sort.field == "result" else "none"
    query = QueryPlan(
        intent="aggregate", aggregation="true_rate" if plan.aggregation == "percentage" else plan.aggregation,
        measure=measure, group_by=groups, filters=converted_filters, order=order, limit=plan.limit, clarification="",
    )
    prepared.aggregate = PreparedAnalysis(
        data, aliases, [value for _, _, value in predicates], query,
        group_descending=plan.sort.field == "group" and sort == "desc",
    )
    return prepared


@contextmanager
def _database(data: pd.DataFrame):
    with duckdb.connect(config={"threads": 2, "memory_limit": f"{settings.gallery_projection_mb}MB", "enable_external_access": False}) as db:
        db.register("dataset", data)
        expired = Event()

        def timeout():
            expired.set()
            db.interrupt()

        timer = Timer(settings.workflow_query_timeout_seconds, timeout)
        timer.daemon = True
        timer.start()
        try:
            yield db
        except duckdb.Error:
            raise AnalysisError("The query exceeded its time limit." if expired.is_set() else "The query could not run within the available resources.") from None
        finally:
            timer.cancel()
            timer.join()


def _pandas_filtered(prepared: PreparedAnalytics) -> pd.DataFrame:
    frame = prepared.data
    for alias, operator, value in prepared.predicates:
        column = frame[alias]
        frame = frame.loc[(column.notna() & getattr(column, PANDAS_OPERATORS[operator])(value)).fillna(False)]
    return frame


def _rank_missing(counts: dict, count: int, plan: AnalyticalPlan) -> list[dict]:
    rows = [{"column": name, "missing_count": value, "rows": count,
             "missing_percentage": value * 100 / count if count else None} for name, value in counts.items()]
    if plan.sort.field == "result":
        direction = 1 if plan.sort.direction == "asc" else -1
        rows.sort(key=lambda row: (direction * row["missing_count"], row["column"]))
    else:
        rows.sort(key=lambda row: row["column"], reverse=plan.sort.direction == "desc")
    return rows[:plan.limit]


def _basic_result(rows: list[dict], matched: int, **extras) -> dict:
    return {"rows": rows, "matched_rows": matched, **extras}


def _outlier_bounds(threshold: float, center: float, spread: float, q3: float | None) -> tuple:
    lower = center - spread * threshold
    upper = (q3 if q3 is not None else center) + spread * threshold
    if not isfinite(lower) or not isfinite(upper):
        raise AnalysisError("Outlier bounds exceed the supported numeric range.")
    return lower, upper


def _run_statistics(prepared: PreparedAnalytics) -> dict:
    plan = prepared.plan
    if prepared.quality_rows is not None:
        return _basic_result(_rank_missing(prepared.quality, prepared.quality_rows, plan), prepared.quality_rows)
    where = " AND ".join(f"{alias} {SQL_OPERATORS[operator]} ?" for alias, operator, _ in prepared.predicates) or "TRUE"
    args = [value for _, _, value in prepared.predicates]
    with _database(prepared.data) as db:
        matched = db.execute(f"SELECT count(*) FROM dataset WHERE {where}", args).fetchone()[0]
        if plan.operation in {"weighted_mean","ratio_of_totals"}:
            groups = [prepared.aliases[n] for n in plan.group_by]
            a, b = prepared.aliases[plan.metric], prepared.aliases[plan.comparison_metric]
            weighted = plan.operation == "weighted_mean"
            valid = f"{a} IS NOT NULL AND {b} IS NOT NULL"
            if weighted and db.execute(f"SELECT count(*) FROM dataset WHERE ({where}) AND {valid} AND {b}<0",args).fetchone()[0]:
                raise NeedsClarification("Negative weights occur in the matching records. Specify a filter or a different weight column.")
            operand = f"CAST({a} AS DOUBLE)*{b}" if weighted else a
            sums = [f"sum({operand}) FILTER (WHERE {valid})",f"sum({b}) FILTER (WHERE {valid})",f"count(*) FILTER (WHERE {valid})"]
            sql = f"SELECT {', '.join(groups + sums)} FROM dataset WHERE {where}"
            if groups:
                sql += " GROUP BY " + ", ".join(groups)
            return _ratio_result(plan, db.execute(sql,args).fetchall(), matched)
        if plan.operation == "derive":
            alias = prepared.aliases[plan.metric]
            rows = db.execute(f"SELECT _row + 1, {alias} FROM dataset WHERE {where} ORDER BY _row LIMIT ?", [*args, plan.limit]).fetchall()
            return _basic_result([{"row_number": i, plan.metric: json_value(v)} for i, v in rows], matched)
        if plan.operation == "missingness":
            names = list(prepared.quality)
            if not names:
                return _basic_result([], matched)
            expressions = ", ".join(f"count(*) FILTER (WHERE {prepared.quality[name]})" for name in names)
            counts = db.execute(f"SELECT {expressions} FROM dataset WHERE {where}", args).fetchone()
            return _basic_result(_rank_missing(dict(zip(names, counts, strict=True)), matched, plan), matched)
        if plan.operation == "points":
            names = plan.correlation_columns
            expressions = [f"TRY_CAST({prepared.aliases[n]} AS DOUBLE) AS p{i}" for i,n in enumerate(names)]
            channels = [f"p{i}" for i in range(len(names))]
            valid = " AND ".join(f"isfinite({col})" for col in channels)
            if plan.visualization == "map":
                valid += " AND p0 BETWEEN -90 AND 90 AND p1 BETWEEN -180 AND 180"
            if plan.visualization == "bubble":
                valid += " AND p2 >= 0"
            points = db.execute(
                f"WITH p AS (SELECT _row, {', '.join(expressions)} FROM dataset WHERE {where}), "
                f"v AS (SELECT *, row_number() OVER (ORDER BY _row)-1 AS i, count(*) OVER () AS n FROM p WHERE {valid}) "
                f"SELECT {', '.join(channels)}, n FROM v WHERE i % CAST(ceil(n/512.0) AS BIGINT)=0 ORDER BY _row", args
            ).fetchall()
            return _basic_result([dict(zip(names,row[:-1])) for row in points], matched, usable=points[0][-1] if points else 0)
        if plan.operation == "correlation_matrix":
            rows = statistics.sql_matrix(db, plan.correlation_columns, prepared.aliases, where, args)
            return _basic_result(rows, matched, matrix_columns=plan.correlation_columns)
        metric = prepared.aliases[plan.metric]
        base = f"dataset WHERE ({where}) AND {metric} IS NOT NULL"
        category = prepared.aliases[plan.group_by[0]] if plan.group_by else None
        if plan.operation == "welch_test":
            rows, test = statistics.sql_welch(db, category, metric, where, args)
            return _basic_result(rows, matched, test=test)
        if plan.operation == "correlation":
            other = prepared.aliases[plan.comparison_metric]
            joint = f"{base} AND {other} IS NOT NULL"
            size, coefficient = db.execute(f"SELECT count(*), corr({metric}, {other}) FROM {joint}", args).fetchone()
            value = statistics.bounded_correlation(coefficient, size)
            points = db.execute(
                f"SELECT {metric}, {other} FROM (SELECT *, row_number() OVER (ORDER BY _row)-1 AS sample_index FROM {joint}) "
                "WHERE sample_index % ? = 0 ORDER BY _row", [*args, max(1,(size+plan.limit-1)//plan.limit)],
            ).fetchall() if plan.visualization in {"scatter", "auto"} else []
            row = {"metric": plan.metric, "comparison_metric": plan.comparison_metric,
                   "correlation": value, "paired_rows": size}
            if plan.significance:
                row["p_value"] = statistics.correlation_p_value(value, size)
            return _basic_result([row], matched,
                                 points=[[json_value(a), json_value(b)] for a, b in points])
        if plan.operation == "distribution":
            result = statistics.sql_distribution(db, base, metric, category, args, plan.bins)
            if plan.visualization in {"violin", "density", "ecdf"}:
                group = category or "NULL"
                points = db.execute(
                    f"SELECT g, v FROM (SELECT {group} AS g, {metric} AS v, _row, "
                    f"row_number() OVER (PARTITION BY {group} ORDER BY _row)-1 AS i, "
                    f"count(*) OVER (PARTITION BY {group}) AS n FROM {base}) "
                    "WHERE i % CAST(ceil(n/512.0) AS BIGINT) = 0 ORDER BY _row", args,
                ).fetchall()
                result["sample"] = [[json_value(g), json_value(v)] for g, v in points]
            return {**result, "matched_rows": matched}
        size = db.execute(f"SELECT count(*) FROM {base}", args).fetchone()[0]
        if size < 3:
            return _basic_result([], matched, observations=size, outlier_count=0, lower_bound=None, upper_bound=None)
        if plan.outlier_method == "iqr":
            first, third = db.execute(f"SELECT quantile_cont({metric}, 0.25), quantile_cont({metric}, 0.75) FROM {base}", args).fetchone()
            lower, upper = _outlier_bounds(plan.threshold, first, third - first, third)
        else:
            mean, deviation = db.execute(f"SELECT avg({metric}), stddev_pop({metric}) FROM {base}", args).fetchone()
            lower, upper = _outlier_bounds(plan.threshold, mean, deviation, None)
        statement = f"{base} AND ({metric} < ? OR {metric} > ?)"
        total = db.execute(f"SELECT count(*) FROM {statement}", [*args, lower, upper]).fetchone()[0]
        rows = [{"row_index": index, "value": json_value(value)} for index, value in db.execute(
            f"SELECT _row, {metric} FROM {statement} ORDER BY _row LIMIT ?", [*args, lower, upper, plan.limit],
        ).fetchall()]
        return _basic_result(rows, matched, observations=size, outlier_count=total, lower_bound=lower, upper_bound=upper)


def _ratio_result(plan, records, matched):
    rows = []
    for record in records:
        *groups, numerator, denominator, observations = record
        value = numerator / denominator if observations and denominator else None
        if any(n is not None and not isfinite(n) for n in (numerator, denominator, value)):
            raise NeedsClarification("The requested metric exceeds the supported numeric range.")
        rows.append(dict(groups=[json_value(g) for g in groups], numerator=json_value(numerator),
                         denominator=json_value(denominator), observations=observations, value=json_value(value)))
    rows.sort(key=lambda r: tuple((g is None,str(g)) for g in r["groups"]),
              reverse=plan.sort.field == "group" and plan.sort.direction == "desc")
    if plan.sort.field == "result" and plan.sort.direction != "none":
        sign = -1 if plan.sort.direction == "desc" else 1
        rows.sort(key=lambda r: (r["value"] is None, sign * (r["value"] or 0)))
    return _basic_result(rows[:plan.limit],matched,group_by=plan.group_by)


def execute(prepared: PreparedAnalytics) -> dict:
    return execute_aggregation(prepared.aggregate) if prepared.aggregate is not None else _run_statistics(prepared)


def _independent(prepared: PreparedAnalytics) -> dict:
    plan = prepared.plan
    if prepared.quality_rows is not None:
        counts = {name: max(0, count) for name, count in prepared.quality.items()}
        return _basic_result(_rank_missing(counts, prepared.quality_rows, plan), prepared.quality_rows)
    frame = _pandas_filtered(prepared)
    if plan.operation in {"weighted_mean","ratio_of_totals"}:
        names = [prepared.aliases[n] for n in plan.group_by]
        partitions = frame.groupby(names,dropna=False,observed=True) if names else [((),frame)]
        records = []
        for key, part in partitions:
            pairs = part[[prepared.aliases[plan.metric],prepared.aliases[plan.comparison_metric]]].dropna().astype(float)
            a,b = pairs.iloc[:,0],pairs.iloc[:,1]
            total = (a*b if plan.operation == "weighted_mean" else a).sum() if len(pairs) else None
            labels = key if isinstance(key,tuple) else (key,)
            records.append((*labels,total,b.sum() if len(pairs) else None,len(pairs)))
        return _ratio_result(plan, records, len(frame))
    if plan.operation == "points":
        names = plan.correlation_columns
        pts = frame[[prepared.aliases[n] for n in names]].apply(pd.to_numeric,errors="coerce").replace([np.inf,-np.inf],np.nan).dropna()
        pts.columns = names
        if plan.visualization == "map":
            pts = pts[pts.iloc[:,0].between(-90,90) & pts.iloc[:,1].between(-180,180)]
        if plan.visualization == "bubble":
            pts = pts[pts.iloc[:,2] >= 0]
        sample = pts.iloc[::max(1,(len(pts)+511)//512)]
        return _basic_result(sample.to_dict("records"),len(frame),usable=len(pts))
    if plan.operation == "derive":
        alias = prepared.aliases[plan.metric]
        rows = [{"row_number": int(i) + 1, plan.metric: json_value(v)}
                for i, v in frame[alias].head(plan.limit).items()]
        return _basic_result(rows, len(frame))
    if plan.operation == "missingness":
        counts = {name: int(frame[alias].sum()) for name, alias in prepared.quality.items()}
        return _basic_result(_rank_missing(counts, len(frame), plan), len(frame))
    if plan.operation == "correlation_matrix":
        rows = statistics.pandas_matrix(frame, plan.correlation_columns, prepared.aliases)
        return _basic_result(rows, len(frame), matrix_columns=plan.correlation_columns)
    metric = prepared.aliases[plan.metric]
    series = frame[metric].dropna()
    category = prepared.aliases[plan.group_by[0]] if plan.group_by else None
    if plan.operation == "welch_test":
        records, result = statistics.pandas_welch(frame, category, metric)
        return _basic_result(records, len(frame), test=result)
    if plan.operation == "correlation":
        other = prepared.aliases[plan.comparison_metric]
        pairs = frame[[metric, other]].dropna()
        coefficient, p_value = statistics.verify_pearson(pairs[metric], pairs[other], plan.significance)
        stride = max(1,(len(pairs)+plan.limit-1)//plan.limit)
        points = [[json_value(a), json_value(b)] for a, b in pairs.iloc[::stride].itertuples(index=False, name=None)
                  ] if plan.visualization in {"scatter", "auto"} else []
        row = {"metric": plan.metric, "comparison_metric": plan.comparison_metric,
               "correlation": coefficient, "paired_rows": len(pairs)}
        if plan.significance:
            row["p_value"] = p_value
        return _basic_result([row], len(frame), points=points)
    size = len(series)
    if plan.operation == "distribution":
        result = statistics.pandas_distribution(frame, metric, category, plan.bins)
        if plan.visualization in {"violin", "density", "ecdf"}:
            valid = frame[frame[metric].notna()]
            groups = valid.groupby(category, dropna=False, observed=True) if category else [(None, valid)]
            points = [(idx, json_value(g), json_value(v)) for g, part in groups
                      for idx, v in part[metric].iloc[::max(1, (len(part)+511)//512)].items()]
            result["sample"] = [[g, v] for _, g, v in sorted(points)]
        return {**result, "matched_rows": len(frame)}
    if size < 3:
        return _basic_result([], len(frame), observations=size, outlier_count=0, lower_bound=None, upper_bound=None)
    if plan.outlier_method == "iqr":
        first, third = series.quantile([0.25, 0.75])
        lower, upper = _outlier_bounds(plan.threshold, first, third - first, third)
    else:
        lower, upper = _outlier_bounds(plan.threshold, series.mean(), series.std(ddof=0), None)
    extremes = series[series.lt(lower) | series.gt(upper)]
    rows = [{"row_index": int(index), "value": json_value(value)} for index, value in extremes.head(plan.limit).items()]
    return _basic_result(rows, len(frame), observations=size, outlier_count=len(extremes), lower_bound=lower, upper_bound=upper)


def _equivalent(left, right) -> bool:
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_equivalent(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_equivalent(a, b) for a, b in zip(left, right))
    if (isinstance(left, (int, float)) and isinstance(right, (int, float))
            and (isinstance(left, float) or isinstance(right, float))):
        return isclose(left, right, rel_tol=1e-9, abs_tol=1e-10)
    return left == right


def verify(prepared: PreparedAnalytics, observed: dict) -> bool:
    if prepared.formula_checks:
        with _database(prepared.data) as db:
            for alias, expression in prepared.formula_checks:
                mismatch = db.execute(
                    f"SELECT count(*) FROM (SELECT {alias} AS actual, {expression} AS expected FROM dataset) "
                    "WHERE CASE WHEN expected IS NULL OR NOT isfinite(expected) THEN actual IS NOT NULL "
                    "ELSE actual IS NULL OR abs(actual - expected) > 1e-10 + 1e-9 * abs(expected) END"
                ).fetchone()[0]
                if mismatch:
                    return False
    return (verify_aggregation(prepared.aggregate, observed) if prepared.aggregate is not None
            else _equivalent(_independent(prepared), observed))
