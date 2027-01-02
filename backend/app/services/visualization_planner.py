"""Rank complementary, executable views of a dataset version."""

from collections import Counter

from app.schemas.analytics import AnalyticalPlan
from app.services.analytics_planning import public_columns


def candidates(profile, column_profiles=()):
    columns = public_columns(profile)
    usable = sorted((col for col in columns.values() if col.nonmissing_count >= 3 and col.unique_count > 1),
                    key=lambda c: (c.missing_percentage, c.analytical_relevance != "high", c.column_name))
    numeric = [c for c in usable if c.role == "numerical_measure"]
    # Repeated two-value measures can be counted by their actual codes without
    # assuming that one of those codes represents a positive outcome.
    codes = [c.column_name for c in numeric if c.unique_count == 2 and c.nonmissing_count >= 4]
    measures = [c.column_name for c in numeric if c.column_name not in codes][:8]
    dimensions = [c.column_name for c in usable if c.role in {"categorical_dimension", "geographic_dimension", "boolean"}
                  and c.unique_count <= min(500, profile.row_count / 2)]
    groups = sorted(dimensions + codes, key=lambda n: columns[n].unique_count)[:4]
    dates = [c.column_name for c in usable if c.role == "date_time"]
    grain = "year" if dates and columns[dates[0]].semantic_meaning == "Calendar year" else "month"
    pool = []
    statistics = {item["column_name"]:item for item in column_profiles}

    def add(section, title, priority, names, **params):
        coverage = min(1 - columns[n].missing_percentage / 100 for n in names)
        plan = AnalyticalPlan(**params)
        pool.append(dict(section=section, title=title, score=priority * coverage, columns=names,
                         plan=plan.model_dump(mode="json", exclude_defaults=True)))

    for metric in measures[:3]:
        bins = min(10, columns[metric].unique_count, max(2, round(columns[metric].nonmissing_count ** 0.5)))
        add("Distributions", f"Distribution of {metric}", 74, [metric], operation="distribution", metric=metric, bins=bins)
        if columns[metric].nonmissing_count >= 8 and columns[metric].unique_count >= 4:
            split = next((g for g in groups if columns[g].unique_count <= 5
                          and columns[g].nonmissing_count >= 4 * columns[g].unique_count
                          and columns[g].missing_percentage == 0), None)
            add("Distributions", f"Spread of {metric}" + (f" by {split}" if split else ""), 90,
                [metric, split] if split else [metric], operation="distribution", metric=metric,
                group_by=[split] if split else [], visualization="box")
        unusual = statistics.get(metric, {}).get("potential_outliers") or {}
        if unusual.get("count", 0):
            add("Data quality", f"Potential outliers in {metric}", 83, [metric], operation="outliers",metric=metric,limit=50)
        if dates:
            add("Time series", f"Mean {metric} by {grain}", 90, [dates[0], metric], operation="time_series",
                metric=metric, time_column=dates[0], time_grain=grain, aggregation="mean", limit=100)
        for group in groups[:2]:
            add("Comparisons", f"Median {metric} by {group}", 83, [group, metric], operation="group_aggregate",
                metric=metric, group_by=[group], aggregation="median", sort={"field": "result", "direction": "desc"},
                visualization="horizontal_bar")
    for index, group in enumerate(groups):
        # Include missing labels and avoid ever drawing a partial pie.
        size = columns[group].unique_count + int(columns[group].missing_percentage > 0)
        composition = size <= 6 and index < 2
        kind = ("pie" if index == 0 else "donut") if composition else "horizontal_bar"
        add("Overview", f"Record share by {group}" if composition else f"Record count by {group}",
            96 if composition else 86, [group], operation="group_aggregate",
            group_by=[group], aggregation="count_rows", sort={"field": "result", "direction": "desc"},
            visualization=kind)
    if len(groups) >= 2:
        a, b = groups[:2]
        if columns[b].unique_count <= 8 and columns[a].unique_count <= 4:
            add("Comparisons", f"Share of each {a} within {b}", 81, [b,a], operation="group_aggregate",
                group_by=[b,a], aggregation="count_rows", limit=100, visualization="percent_stacked_bar")
        elif columns[b].unique_count <= 9:
            add("Relationships", f"Record counts by {a} and {b}", 83, [a,b], operation="group_aggregate",
                group_by=[a,b], aggregation="count_rows", limit=100, visualization="heatmap")
    if dates and groups and measures and columns[groups[0]].unique_count <= 5:
        add("Time series", f"Mean {measures[0]} by {grain} and {groups[0]}", 86, [dates[0],groups[0],measures[0]],
            operation="time_series", time_column=dates[0], time_grain=grain, group_by=[groups[0]],
            metric=measures[0], aggregation="mean", limit=100, visualization="line")
    if any(c.missing_percentage > 0 for c in columns.values()):
        affected = [c.column_name for c in columns.values() if c.missing_percentage > 0]
        add("Data quality", "Columns with missing values", 72, affected[:8], operation="missingness",
            visualization="horizontal_bar", sort={"field":"result","direction":"desc"})
    for rel in profile.relationships:
        if rel.method == "pearson" and all(n in measures for n in rel.columns) and rel.paired_rows >= 5:
            a, b = rel.columns
            add("Relationships", f"{a} versus {b}", 68 + 15 * abs(rel.coefficient), [a, b],
                operation="correlation", metric=a, comparison_metric=b, limit=100)
    complete = [n for n in measures if columns[n].nonmissing_count == profile.row_count]
    matrix = (complete if len(complete) >= 3 else [
        n for n in measures if columns[n].nonmissing_count >= 0.65 * profile.row_count
    ])[:6]
    if len(matrix) >= 3 and profile.row_count >= 10:
        add("Relationships", "Correlation heatmap", 93, matrix, operation="correlation_matrix",
            correlation_columns=matrix, visualization="correlation_heatmap")
    coordinates = {n.casefold():n for n in columns}
    lat = next((coordinates[n] for n in ("latitude","lat") if n in coordinates), None)
    lon = next((coordinates[n] for n in ("longitude","lon","lng") if n in coordinates), None)
    if lat and lon:
        add("Overview", "Recorded locations", 92, [lat,lon], operation="points", correlation_columns=[lat,lon], visualization="map")
    selected, sections, uses, kinds = [], Counter(), Counter(), Counter()

    def family(item):
        plan = item["plan"]
        kind = plan.get("visualization", plan["operation"])
        return {"pie": "composition", "donut": "composition", "line": "time_series",
                "correlation": "scatter", "outliers": "scatter"}.get(kind, kind)

    while pool and len(selected) < 9:
        def rank(item):
            reuse = sum(uses[n] for n in item["columns"]) / len(item["columns"])
            return item["score"] - 8 * sections[item["section"]] - 24 * kinds[family(item)] - 4 * reuse
        best = max(pool, key=rank)
        if rank(best) < 35:
            break
        selected.append(best)
        kinds[family(best)] += 1
        sections[best["section"]] += 1
        uses.update(best["columns"])
        pool.remove(best)
    return selected
