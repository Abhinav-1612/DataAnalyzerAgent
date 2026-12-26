"""Compute chart-ready summaries and verify them from Pandas observations."""

from itertools import combinations_with_replacement
from math import isfinite, sqrt

import numpy as np
import pandas as pd
from scipy import stats

from app.services.analytics_planning import NeedsClarification
from app.services.profiling import json_value


def bounded_correlation(value, size: int):
    if value is None or size < 2 or not isfinite(value):
        return None
    return max(-1.0, min(1.0, float(value)))


def correlation_p_value(coefficient: float | None, size: int) -> float | None:
    if coefficient is None or size < 3:
        return None
    absolute = abs(coefficient)
    if absolute == 1:
        return 0.0
    statistic = absolute * sqrt((size - 2) / (1 - absolute * absolute))
    return float(2 * stats.t.sf(statistic, size - 2))


def verify_pearson(left: pd.Series, right: pd.Series, significance: bool) -> tuple[float | None, float | None]:
    if len(left) < 2 or left.nunique() < 2 or right.nunique() < 2:
        return None, None
    coefficient = bounded_correlation(left.corr(right), len(left))
    if not significance or len(left) < 3 or coefficient is None:
        return coefficient, None
    # Verify the t-distribution calculation against SciPy's Pearson test on the pairs.
    p_value = float(stats.pearsonr(left.to_numpy(dtype=float), right.to_numpy(dtype=float)).pvalue)
    return coefficient, json_value(p_value)


def _pair_row(left, right, count, coefficient):
    return {"metric": left, "comparison_metric": right, "paired_rows": int(count),
            "correlation": bounded_correlation(coefficient, count)}


def sql_matrix(db, names: list[str], aliases: dict[str, str], where: str, args: list) -> list[dict]:
    pairs = list(combinations_with_replacement(names, 2))
    expressions = []
    for left, right in pairs:
        a, b = aliases[left], aliases[right]
        expressions.extend([f"count(*) FILTER (WHERE {a} IS NOT NULL AND {b} IS NOT NULL)", f"corr({a}, {b})"])
    cells = db.execute(f"SELECT {', '.join(expressions)} FROM dataset WHERE {where}", args).fetchone()
    return [_pair_row(left, right, cells[2 * i], cells[2 * i + 1]) for i, (left, right) in enumerate(pairs)]


def pandas_matrix(frame: pd.DataFrame, names: list[str], aliases: dict[str, str]) -> list[dict]:
    rows = []
    for left, right in combinations_with_replacement(names, 2):
        a, b = frame[aliases[left]], frame[aliases[right]]
        valid = a.notna() & b.notna()
        value, _ = verify_pearson(a[valid], b[valid], False)
        rows.append(_pair_row(left, right, int(valid.sum()), value))
    return rows


def _group_row(label, size, mean, variance):
    return {"group": json_value(label), "observations": int(size), "mean": json_value(mean), "variance": json_value(variance)}


def _validate_welch(rows: list[dict]) -> None:
    if len(rows) != 2:
        raise NeedsClarification("Welch's test requires exactly two observed groups after filtering. Choose a two-level dimension or filter the groups.")
    if any(row["observations"] < 2 for row in rows):
        raise NeedsClarification("Welch's test requires at least two finite observations in each of the two groups.")


def _welch_numbers(rows: list[dict]) -> tuple:
    a, b = rows
    difference = a["mean"] - b["mean"]
    if any(row["variance"] is None for row in rows):
        return difference, None, None
    terms = [row["variance"] / row["observations"] for row in rows]
    variance_of_difference = sum(terms)
    if not isfinite(variance_of_difference) or variance_of_difference <= 0:
        return difference, None, None
    # Scale the squared terms before computing the degrees of freedom.
    denominator = sum((term / variance_of_difference) ** 2 / (row["observations"] - 1)
                      for row, term in zip(rows, terms, strict=True))
    return difference, difference / sqrt(variance_of_difference), 1 / denominator


def _test(difference, statistic, degrees, p_value):
    return {"mean_difference": json_value(difference), "t_statistic": json_value(statistic),
            "degrees_of_freedom": json_value(degrees), "p_value": json_value(p_value), "alpha": 0.05}


def sql_welch(db, category: str, metric: str, where: str, args: list) -> tuple[list[dict], dict]:
    records = db.execute(
        f"SELECT {category}, count(*), avg({metric}), var_samp({metric}) "
        f"FROM dataset WHERE ({where}) AND {metric} IS NOT NULL AND {category} IS NOT NULL "
        f"GROUP BY {category} ORDER BY {category} LIMIT 3", args,
    ).fetchall()
    rows = [_group_row(*row) for row in records]
    _validate_welch(rows)
    difference, statistic, degrees = _welch_numbers(rows)
    p_value = 2 * stats.t.sf(abs(statistic), degrees) if statistic is not None else None
    return rows, _test(difference, statistic, degrees, p_value)


def pandas_welch(frame: pd.DataFrame, category: str, metric: str) -> tuple[list[dict], dict]:
    groups = list(frame[[category, metric]].dropna().groupby(category, sort=True, observed=True)[metric])
    rows = [_group_row(label, len(values), values.mean(), values.var()) for label, values in groups]
    _validate_welch(rows)
    difference, statistic, degrees = _welch_numbers(rows)
    if statistic is None:
        return rows, _test(difference, None, None, None)
    test = stats.ttest_ind(*(values.to_numpy(dtype=float) for _, values in groups), equal_var=False)
    return rows, _test(difference, test.statistic, test.df, test.pvalue)


def _edges(lower: float, upper: float, number: int) -> list[float]:
    if lower == upper:
        return [lower, upper]
    # Convex combinations avoid overflow for an unusually large observed range.
    return sorted({float(lower * (1 - part) + upper * part) for part in np.linspace(0, 1, number + 1)})


def _bins(edges: list[float], counts: dict[int, int]) -> list[dict]:
    return [{"lower": a, "upper": b, "count": int(counts.get(i, 0))}
            for i, (a, b) in enumerate(zip(edges, edges[1:]))]


def _population(label, n, lo, hi, q1, median, q3):
    return {"group": json_value(label), "observations": int(n), "box": {
        "lowerfence": json_value(lo), "q1": json_value(q1), "median": json_value(median),
        "q3": json_value(q3), "upperfence": json_value(hi),
    }}


def _distributions(populations: list[dict], edges: list[float], counts: dict, grouped: bool) -> dict:
    if not populations:
        return {"rows": [], "observations": 0}
    series = [{**item, "bins": _bins(edges, counts.get(item["group"], {}))} for item in populations]
    if grouped:
        return {"rows": series, "observations": sum(item["observations"] for item in series)}
    return {"rows": series[0]["bins"], "box": series[0]["box"], "observations": series[0]["observations"]}


def sql_distribution(db, base: str, metric: str, category: str | None, args: list, bins: int) -> dict:
    group = f" GROUP BY {category} ORDER BY {category} ASC NULLS LAST LIMIT 13" if category else ""
    label = category or "NULL"
    rows = db.execute(
        f"SELECT {label}, count(*), min({metric}), max({metric}), quantile_cont({metric}, 0.25), "
        f"median({metric}), quantile_cont({metric}, 0.75) FROM {base}{group}", args,
    ).fetchall()
    populations = [_population(*row) for row in rows if row[1]]
    if not populations:
        return {"rows": [], "observations": 0}
    if len(populations) > 12:
        raise NeedsClarification("Filter the distribution comparison to 12 or fewer groups.")
    edges = _edges(float(min(row[2] for row in rows)), float(max(row[3] for row in rows)), bins)
    conditions = " ".join(f"WHEN {metric} < ? THEN {i}" for i in range(len(edges) - 2))
    bucket = f"CASE {conditions} ELSE {len(edges) - 2} END" if conditions else "0"
    by = f", {category}" if category else ""
    counts: dict = {}
    for name, index, count in db.execute(
        f"SELECT {label}, {bucket} AS bucket, count(*) FROM {base} GROUP BY bucket{by}", [*edges[1:-1], *args],
    ).fetchall():
        counts.setdefault(json_value(name), {})[index] = count
    return _distributions(populations, edges, counts, category is not None)


def pandas_distribution(frame: pd.DataFrame, metric: str, category: str | None, bins: int) -> dict:
    frame = frame[frame[metric].notna()]
    if frame.empty:
        return {"rows": [], "observations": 0}
    groups = list(frame.groupby(category, dropna=False, sort=True, observed=True)[metric]) if category else [(None, frame[metric])]
    edges = _edges(float(frame[metric].min()), float(frame[metric].max()), bins)
    populations, counts = [], {}
    for label, values in groups:
        q1, median, q3 = values.quantile([0.25, 0.5, 0.75])
        populations.append(_population(label, len(values), values.min(), values.max(), q1, median, q3))
        counts[json_value(label)] = dict(enumerate(np.histogram(values.to_numpy(dtype=float), bins=edges)[0]))
    return _distributions(populations, edges, counts, category is not None)
