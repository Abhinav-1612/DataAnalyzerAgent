"""Rank complementary, executable views of a dataset version."""

from collections import Counter

from app.schemas.analytics import AnalyticalPlan
from app.services.analytics_planning import public_columns


def candidates(profile, column_profiles=()):
    columns = public_columns(profile)
    usable = sorted((col for col in columns.values() if col.nonmissing_count >= 3 and col.unique_count > 1),
                    key=lambda c: (c.missing_percentage, c.analytical_relevance != "high", c.column_name))
    measures = [c.column_name for c in usable if c.role == "numerical_measure"][:8]
    groups = [c.column_name for c in usable if c.role in {"categorical_dimension", "geographic_dimension", "boolean"}
              and c.unique_count <= min(500, profile.row_count / 2)][:4]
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
        add("Distributions", f"Distribution of {metric}", 74, [metric], operation="distribution", metric=metric)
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
            if columns[group].unique_count <= 6 and columns[group].nonmissing_count >= 4 * columns[group].unique_count:
                add("Distributions", f"{metric} spread by {group}", 78, [group, metric],
                    operation="distribution", metric=metric, group_by=[group], visualization="box")
    for group in groups:
        add("Overview", f"Record count by {group}", 68, [group], operation="group_aggregate",
            group_by=[group], aggregation="count_rows", sort={"field": "result", "direction": "desc"},
            visualization="horizontal_bar")
    if len(groups) >= 2:
        a, b = groups[:2]
        if columns[a].unique_count * columns[b].unique_count <= 70 and columns[b].unique_count <= 8:
            add("Comparisons", f"{b} composition within {a}", 87, [a,b], operation="group_aggregate",
                group_by=[a,b], aggregation="count_rows", limit=100, visualization="percent_stacked_bar")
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
                operation="correlation", metric=a, comparison_metric=b)
    if len(measures) >= 3:
        add("Relationships", "Correlations between measures", 82, measures, operation="correlation_matrix",
            correlation_columns=measures)
        add("Relationships", "Pairwise measure relationships", 69, measures[:4], operation="points",
            correlation_columns=measures[:4], visualization="pairwise")
    coordinates = {n.casefold():n for n in columns}
    lat = next((coordinates[n] for n in ("latitude","lat") if n in coordinates), None)
    lon = next((coordinates[n] for n in ("longitude","lon","lng") if n in coordinates), None)
    if lat and lon:
        add("Overview", "Recorded locations", 92, [lat,lon], operation="points", correlation_columns=[lat,lon], visualization="map")
    selected, sections, uses = [], Counter(), Counter()
    while pool and len(selected) < 9:
        def rank(item):
            return item["score"] - 17 * sections[item["section"]] - 4 * sum(uses[n] for n in item["columns"])
        best = max(pool, key=rank)
        if rank(best) < 35:
            break
        selected.append(best)
        sections[best["section"]] += 1
        uses.update(best["columns"])
        pool.remove(best)
    return selected
