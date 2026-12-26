"""Convert verified results into direct answers and Plotly data."""

from html import escape

from app.schemas.analytics import AnalyticalPlan


def _format(value) -> str:
    if value is None:
        return "unavailable"
    return f"{value:.8g}" if isinstance(value, float) else str(value)


def _label(groups: list) -> str:
    return " | ".join("(missing)" if value is None else str(value) for value in groups)


def charts(plan: AnalyticalPlan, result: dict) -> list[dict]:
    rows = result["rows"]
    if plan.visualization in {"none", "table"} or not rows:
        return []
    if plan.operation == "correlation":
        points = result.get("points", [])
        if plan.visualization == "scatter" and points:
            return [{"type": "scatter", "mode": "markers", "name": escape(f"{plan.metric} vs {plan.comparison_metric}"),
                     "x": [point[0] for point in points], "y": [point[1] for point in points]}]
        row = rows[0]
        return [{"type": "bar", "x": [escape(f"{plan.metric} vs {plan.comparison_metric}")],
                 "y": [row["correlation"]]}] if row["correlation"] is not None else []
    if plan.operation == "missingness":
        return [{"type": "bar", "x": [escape(row["column"]) for row in rows],
                 "y": [row["missing_percentage"] for row in rows], "name": "Missing (%)"}]
    if plan.operation == "distribution":
        return [{"type": "bar", "x": [f"{_format(row['lower'])} – {_format(row['upper'])}" for row in rows],
                 "y": [row["count"] for row in rows], "name": "Bin count"}]
    if plan.operation == "outliers":
        return [{"type": "scatter", "mode": "markers", "x": [row["row_index"] for row in rows],
                 "y": [row["value"] for row in rows], "name": "Potential outliers"}]
    numeric = [row for row in rows if isinstance(row["value"], (float, int))]
    if not numeric:
        return []
    scale = 100 if plan.aggregation == "percentage" else 1
    if not result["group_by"]:
        return [{"type": "indicator", "mode": "number", "value": numeric[0]["value"] * scale,
                 "number": {"suffix": "%" if scale == 100 else ""}}]
    time_line = plan.operation == "time_series" and len(result["group_by"]) == 1 and plan.visualization in {"auto", "line"}
    if time_line:
        numeric = sorted(numeric, key=lambda row: row["groups"][0])
    labels = [row["groups"][0] if time_line else escape(_label(row["groups"])) for row in numeric]
    values = [row["value"] * scale for row in numeric]
    if time_line or plan.visualization in {"line", "scatter"}:
        return [{"type": "scatter", "mode": "lines+markers" if time_line or plan.visualization == "line" else "markers",
                 "x": labels, "y": values}]
    return [{"type": "bar", "x": labels, "y": values}]


def summarize(plan: AnalyticalPlan, result: dict, chart_data: list[dict], assumptions: list[str]) -> dict:
    rows = result["rows"]
    insights = []
    limitations = []
    if plan.operation == "missingness":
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
            limitations.append("The scatter chart shows only the returned subset of paired rows.")
    elif plan.operation == "distribution":
        peak = max(rows, key=lambda row: row["count"]) if rows else None
        answer = (
            f"The distribution of {plan.metric} uses {result['observations']} values. "
            f"The busiest bin spans {_format(peak['lower'])} to {_format(peak['upper'])} and contains {peak['count']} values."
            if peak else f"No finite {plan.metric} values remain after filtering."
        )
        definition = "Equal-width bins over the observed range. Bins include the lower edge, and the final bin also includes the upper edge."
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
            answer = f"The {plan.aggregation.replace('_', ' ')}{f' for {plan.metric}' if plan.metric else ''} is {value}."
        else:
            first = usable[0]
            suffix = "%" if plan.aggregation == "percentage" else ""
            name = _label(first["groups"])
            if plan.sort.field == "result" and plan.sort.direction != "none":
                rank = "highest" if plan.sort.direction == "desc" else "lowest"
                answer = f"{name} has the {rank} returned result at {_format(first['value'])}{suffix}."
            else:
                preview = "; ".join(f"{_label(row['groups'])}: {_format(row['value'])}{suffix}" for row in usable[:3])
                answer = f"Compared {len(usable)} returned groups. {preview}."
        if result["group_by"]:
            assumptions = [*assumptions, f"Results are grouped by {', '.join(result['group_by'])}."]
            limitations.append(f"At most {plan.limit} groups are returned.")
    if not insights:
        insights.append(f"{result['matched_rows']} rows matched the analysis scope.")
    return {"answer": answer, "metric_definition": definition, "results": rows, "chart_data": chart_data,
            "insights": insights, "assumptions": assumptions, "limitations": limitations}
