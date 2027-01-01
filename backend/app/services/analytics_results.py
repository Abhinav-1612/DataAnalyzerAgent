"""Convert verified results into direct answers and Plotly data."""

from collections import Counter
from math import isfinite

from app.schemas.analytics import AnalyticalPlan


def _format(value) -> str:
    if value is None:
        return "unavailable"
    return f"{value:.8g}" if isinstance(value, float) else str(value)


def _label(groups: list) -> str:
    return " | ".join("(missing)" if value is None else str(value) for value in groups)


def _comparison(plan, rows, total):
    """Compare displayed groups only. A ranking may omit the rest of the dataset."""
    metric = plan.metric.replace("_", " ")
    measure = {"count_rows": "Record count", "count": f"Non-missing {metric} count",
               "count_distinct": f"Distinct {metric} count", "percentage": f"Share where {metric} is {plan.positive_value or 'true'}",
               "mean": f"Average {metric}", "min": f"Minimum {metric}", "max": f"Maximum {metric}"}.get(
                   plan.aggregation, f"{plan.aggregation.capitalize()} {metric}")

    def value(row):
        if plan.aggregation == "count_rows" and total:
            return f"{_format(row['value'])} ({100 * row['value'] / total:.1f}% of matching records)"
        return _format(row["value"]) + ("%" if plan.aggregation == "percentage" else "")

    high = max(rows, key=lambda row: row["value"])
    low = min(rows, key=lambda row: row["value"])
    if len(rows) == 1:
        return f"{measure} for {_label(high['groups'])} is {value(high)}."
    if high["value"] == low["value"]:
        return f"{measure} is the same across all {len(rows)} groups shown at {value(high)} each."
    return (f"Among the groups shown, {measure[0].lower() + measure[1:]} ranges from {value(low)} "
            f"in {_label(low['groups'])} to {value(high)} in {_label(high['groups'])}.")


def cohort_breakdown(result: dict) -> list[dict]:
    counts = {tuple(row["groups"]): row["value"] for row in result["rows"]}
    totals = Counter()
    for (group, _), count in counts.items():
        totals[group] += count
    categories = list(dict.fromkeys(category for _, category in counts))
    return [
        {"groups": [group, category], "value": count, "cohort_size": total, "share_percent": 100 * count / total}
        for group, total in totals.items()
        for category in categories
        for count in [counts.get((group, category), 0)]
    ]


def summarize(plan: AnalyticalPlan, result: dict, chart_data: list[dict], assumptions: list[str]) -> dict:
    rows = result["rows"]
    insights = []
    limitations = []
    if plan.operation in {"weighted_mean","ratio_of_totals"}:
        a,b = plan.metric,plan.comparison_metric
        weighted = plan.operation == "weighted_mean"
        title = f"Weighted mean of {a}" if weighted else f"Ratio of total {a} to total {b}"
        definition = (f"Sum of {a} × {b}" if weighted else f"Sum of {a}") + f" divided by sum of {b}, using only records with both values present and finite."
        details = [f"{_label(r['groups']) + ': ' if r['groups'] else ''}{_format(r['value'])}" for r in rows[:4]]
        answer = title + (": " + ", ".join(details) + "." if details else ": no matching records.")
        limitations.append("A zero denominator or no eligible pairs yields an undefined result.")
        if plan.group_by:
            limitations.append(f"Showing up to {plan.limit} groups.")
    elif plan.operation == "points":
        answer = f"Showing {len(rows)} of {result['usable']} usable observations for {', '.join(plan.correlation_columns)}."
        definition = "Complete finite observations sampled systematically in dataset order."
        limitations.append(f"{result['matched_rows'] - result['usable']} records excluded for missing or invalid channel values.")
        if plan.visualization == "bubble":
            definition += " Marker area represents the third measure. Negative sizes are excluded."
        if plan.visualization == "map":
            definition += " Coordinates outside valid latitude and longitude ranges are excluded."
    elif plan.cohort_values:
        limitation = (
            "This dataset can describe the selected groups. Determining eligibility, individual need, or what action "
            "to take requires decision criteria and evidence relevant to that decision."
        )
        totals = Counter()
        for row in rows:
            totals[row["groups"][0]] += row["value"]
        counts = ", ".join(f"{group} ({count} {'record' if count == 1 else 'records'})" for group, count in totals.items())
        answer = limitation + (f" The dataset includes {counts}." if counts else " No matching records were found.")
        definition = "Count of records within the requested groups."
        limitations.append(limitation)
        if len(plan.group_by) == 2 and rows:
            rows = cohort_breakdown(result)
            outcome = plan.group_by[1].replace("_", " ")
            answer += f" The recorded {outcome} breakdown shows:"
            for group in totals:
                values = ", ".join(f"{_label([row['groups'][1]])} {row['value']}/{row['cohort_size']} ({row['share_percent']:.1f}%)"
                                   for row in rows if row["groups"][0] == group)
                answer += f" {group}: {values}."
            definition = "Each category count divided by all matching records in the same group. Missing outcomes are shown separately when present."
        elif rows:
            limitations.append("Specify a recorded outcome column to compare more than group sizes.")
    elif plan.operation == "derive":
        answer = f"Calculated {plan.metric} for {result['matched_rows']} matching rows. Showing {len(rows)} rows in dataset order."
        definition = "One calculated value per matching record."
    elif plan.operation == "missingness":
        observable = [row for row in rows if row["missing_percentage"] is not None]
        top = max(observable, key=lambda row: row["missing_percentage"]) if observable else None
        answer = (
            f"{top['column']} has {_format(top['missing_percentage'])}% missing values "
            f"({top['missing_count']} of {top['rows']} rows)."
            if top else "There are no matching rows or eligible columns to measure for missing values."
        )
        definition = "Missing cells divided by all matching rows for each column, multiplied by 100."
    elif plan.operation == "correlation":
        row = rows[0]
        answer = (
            f"The Pearson correlation between {plan.metric} and {plan.comparison_metric} is "
            f"{_format(row['correlation'])} across {row['paired_rows']} paired rows."
            if row["correlation"] is not None else
            "The correlation is undefined because fewer than two paired values remain or one measure does not vary."
        )
        definition = "Pearson correlation on rows with finite values for both measures."
        limitations.append("Correlation does not establish causation.")
        if result.get("points") and len(result["points"]) < row["paired_rows"]:
            limitations.append(f"The scatter chart shows {len(result['points'])} of {row['paired_rows']} finite pairs, sampled systematically in dataset order. The coefficient uses all finite pairs.")
        if plan.significance:
            if row["p_value"] is None:
                limitations.append("A significance test requires at least three paired observations and variation in both measures.")
            else:
                insights.append(f"Two-sided Pearson p-value: {_format(row['p_value'])}.")
                assumptions = [*assumptions, "The Pearson test assumes independent pairs and a suitable distribution under the null."]
    elif plan.operation == "correlation_matrix":
        pairs = [row for row in rows if row["metric"] != row["comparison_metric"] and row["correlation"] is not None]
        strongest = max(pairs, key=lambda row: abs(row["correlation"])) if pairs else None
        answer = (
            f"The strongest observed pair was {strongest['metric']} and {strongest['comparison_metric']} "
            f"(r = {_format(strongest['correlation'])}, {strongest['paired_rows']} paired observations)."
            if strongest else "The selected measures did not support a defined pairwise correlation."
        )
        definition = "Pairwise Pearson correlations using finite values for the two measures in each cell."
        limitations.extend(["Pair counts can differ across cells.", "Correlation does not establish causation."])
    elif plan.operation == "welch_test":
        test = result["test"]
        left, right = rows
        answer = (f"Mean {plan.metric} was {_format(left['mean'])} in {_label([left['group']])} and "
                  f"{_format(right['mean'])} in {_label([right['group']])}.")
        if test["p_value"] is not None:
            answer += f" The two-sided Welch p-value was {_format(test['p_value'])}."
            insights.append("The difference meets the 0.05 significance threshold." if test["p_value"] < test["alpha"]
                            else "The difference does not meet the 0.05 significance threshold.")
        else:
            limitations.append("The test statistic is undefined because the difference has no estimated variance.")
        definition = (f"Two-sided Welch test of mean {plan.metric} between two independent groups, using finite values "
                      "with known groups. The groups may have unequal variances.")
        assumptions = [*assumptions, "Observations should be independent, with approximately normal group means."]
        limitations.append("This comparison cannot establish causation.")
    elif plan.operation == "distribution":
        peak = max(rows, key=lambda row: row["count"]) if rows and not plan.group_by else None
        answer = (
            f"One of the most common ranges for {plan.metric} is {_format(peak['lower'])} to {_format(peak['upper'])}. "
            f"It contains {peak['count']} of {result['observations']} values ({100 * peak['count'] / result['observations']:.1f}%)."
            if peak and result["observations"] else f"No finite {plan.metric} values remain after filtering."
        )
        definition = "Equal-width bins over the observed range. Bins include the lower edge, and the final bin also includes the upper edge."
        if plan.group_by and rows:
            answer = f"Compared the distribution of {plan.metric} across {len(rows)} groups using {result['observations']} finite values."
            assumptions = [*assumptions, "All groups use the same histogram bin edges."]
        if plan.visualization == "box":
            definition = "Boxes show the 25th, 50th and 75th percentiles. Whiskers span the observed minimum and maximum."
            if not plan.group_by and result.get("box"):
                box = result["box"]
                answer = (f"The median {plan.metric} is {_format(box['median'])}. "
                          f"The middle 50% of values fall between {_format(box['q1'])} and {_format(box['q3'])}.")
    elif plan.operation == "outliers":
        answer = f"Found {result['outlier_count']} potential outliers in {plan.metric} among {result['observations']} finite values."
        definition = (
            f"Values outside Q1 − {plan.threshold:g} × IQR and Q3 + {plan.threshold:g} × IQR."
            if plan.outlier_method == "iqr" else f"Values more than {plan.threshold:g} population standard deviations from the mean."
        )
        if result["lower_bound"] is None:
            limitations.append("At least three observed values are needed to estimate the outlier bounds.")
        else:
            insights.append(f"Calculated bounds: {_format(result['lower_bound'])} to {_format(result['upper_bound'])}.")
        limitations.append("Potential outliers can be valid observations.")
    else:
        if plan.aggregation == "percentage":
            event = f"{plan.metric} equals {plan.positive_value!r}" if plan.positive_value else f"{plan.metric} is true"
            definition = f"Rows where {event}, divided by rows with a valid non-missing {plan.metric} in the group, multiplied by 100."
            rows = [{
                **row, "value": row["value"] * 100 if row["value"] is not None else None,
                "numerator": round(row["value"] * row["observations"]) if row["value"] is not None else 0,
                "denominator": row["observations"],
            } for row in rows]
        elif plan.aggregation == "count_rows":
            definition = "Count of all rows that meet the filters, including rows with missing measure values."
        else:
            definition = f"{plan.aggregation.replace('_', ' ').capitalize()} of non-missing {plan.metric} values after filtering."
            if plan.aggregation in {"mean", "median", "sum"}:
                definition = definition.replace("non-missing", "finite")
        usable = [row for row in rows if row["value"] is not None]
        if not usable:
            answer = "No matching observations support the requested metric."
        elif not result["group_by"]:
            value = _format(usable[0]["value"]) + ("%" if plan.aggregation == "percentage" else "")
            if plan.aggregation == "count_rows":
                noun = "record" if usable[0]["value"] == 1 else "records"
                answer = f"Counted {value} {noun}."
            else:
                answer = f"The {plan.aggregation.replace('_', ' ')}{f' for {plan.metric}' if plan.metric else ''} is {value}."
        else:
            first = usable[0]
            suffix = "%" if plan.aggregation == "percentage" else ""
            name = _label(first["groups"])
            if plan.operation == "group_aggregate" and all(isinstance(r["value"], (int, float)) for r in usable):
                answer = _comparison(plan, usable, result["matched_rows"])
                if plan.aggregation == "count_rows":
                    definition += " Each share uses all matching rows as the denominator."
            elif plan.sort.field == "result" and plan.sort.direction != "none":
                rank = "highest" if plan.sort.direction == "desc" else "lowest"
                answer = f"{name} has the {rank} returned result at {_format(first['value'])}{suffix}."
            else:
                preview = "; ".join(f"{_label(row['groups'])}: {_format(row['value'])}{suffix}" for row in usable[:3])
                if plan.aggregation == "count_rows" and result["matched_rows"]:
                    preview = "; ".join(
                        f"{_label(row['groups'])}: {_format(row['value'])} ({100 * row['value'] / result['matched_rows']:.1f}%)"
                        for row in usable[:3]
                    )
                    definition += " Each share uses all matching rows as the denominator."
                answer = f"Compared {len(usable)} returned groups. {preview}."
        if result["group_by"]:
            assumptions = [*assumptions, f"Results are grouped by {', '.join(result['group_by'])}."]
            limitations.append(f"At most {plan.limit} groups are returned.")
        if plan.operation == "time_series" and len(result["group_by"]) == 1:
            periods = sorted((row for row in usable if isinstance(row["value"], (int, float))), key=lambda row: row["groups"][0])
            if len(periods) >= 2:
                start, end = periods[0], periods[-1]
                change = end["value"] - start["value"]
                if isfinite(change):
                    unit = " percentage points" if plan.aggregation == "percentage" else ""
                    movement = "rose" if change > 0 else "fell" if change < 0 else "was unchanged"
                    answer = (f"Between the first and last periods shown, the value {movement} "
                              f"from {_format(start['value'])}{suffix} in {start['groups'][0]} "
                              f"to {_format(end['value'])}{suffix} in {end['groups'][0]}.")
                    insights.append(f"Net change from {start['groups'][0]} to {end['groups'][0]}: {_format(change)}{unit}.")
                    limitations.append("The trend describes the earliest and latest returned periods.")
    if plan.calculations:
        symbols = {"add": "+", "subtract": "−", "multiply": "×", "divide": "÷"}
        definition += " " + ". ".join(
            f"{s.name} = {s.left} {symbols[s.operator]} {s.right}" for s in plan.calculations
        ) + "."
        assumptions = [*assumptions, "Formulas are applied per row before aggregation. Missing inputs, division by zero and non-finite results yield missing values."]
    if not insights:
        insights.append(f"{result['matched_rows']} rows matched the analysis scope.")
    return {"answer": answer, "metric_definition": definition, "results": rows,
            "statistics": result.get("test"), "chart_data": chart_data,
            "insights": insights, "assumptions": assumptions, "limitations": limitations}
