"""Select factual Plotly encodings and validate their rendered channels."""

from collections import defaultdict
from dataclasses import dataclass
from html import escape
from math import isfinite
import numpy as np
import re

from app.schemas.analytics import AnalyticalPlan
from app.schemas.visualization import ChartKind, PlotlyFigure
from app.services.analytics_results import cohort_breakdown

COLORS = ["#2563eb", "#0f766e", "#c2410c", "#7c3aed", "#be185d", "#0369a1"]


@dataclass
class Encoding:
    kind: ChartKind
    traces: list[dict]
    title: str
    x: str = ""
    y: str = ""
    suffix: str = ""
    note: str | None = None
    stacked: bool = False


def label(value) -> str:
    return "(missing)" if value is None else escape(str(value))


def _group(values) -> str:
    return " | ".join(map(label, values))


def _number(value) -> bool:
    return isinstance(value, (float, int)) and not isinstance(value, bool) and isfinite(value)


def _bar(labels, values, counts, title, x, y, preference, suffix="") -> Encoding:
    if preference == "horizontal_bar" or (preference == "auto" and (
        len(labels) > 7 or any(len(str(name)) > 14 for name in labels)
    )):
        return Encoding("horizontal_bar", [{"type": "bar", "orientation": "h", "x": values, "y": labels, "customdata": counts}],
                        title, y, x, suffix)
    return Encoding("bar", [{"type": "bar", "x": labels, "y": values, "customdata": counts}], title, x, y, suffix)


def _heatmap(x, y, cells, *, correlation=False, title, axes) -> Encoding | None:
    if not 2 <= len(x) <= 12 or not 2 <= len(y) <= 12:
        return None
    z = [[cells.get((a, b), (None, None))[0] for a in x] for b in y]
    if not any(_number(value) for row in z for value in row):
        return None
    counts = [[cells.get((a, b), (None, None))[1] for a in x] for b in y]
    return Encoding("correlation_heatmap" if correlation else "heatmap",
                    [{"type": "heatmap", "x": list(map(label, x)), "y": list(map(label, y)), "z": z, "customdata": counts}],
                    title, *axes)


def _distribution(plan, result, preference):
    if preference in {"density", "violin", "ecdf"} and result.get("sample"):
        groups = defaultdict(list)
        for category, value in result["sample"]:
            groups[label(category) if plan.group_by else label(plan.metric)].append(value)
        traces = []
        for name, values in groups.items():
            vals = np.sort(values)
            if preference == "violin":
                trace = dict(type="violin", y=values, box={"visible": True}, points=False)
            elif preference == "ecdf":
                trace = dict(type="scatter", mode="lines", line={"shape":"hv"}, x=vals.tolist(),
                             y=(np.arange(1, len(vals)+1)/len(vals)).tolist())
            else:
                bandwidth = np.std(vals) * len(vals) ** (-0.2)
                if not bandwidth > 0 or not np.isfinite(bandwidth):
                    return None
                grid = np.linspace(vals[0]-3*bandwidth, vals[-1]+3*bandwidth, 100)
                density = np.exp(-0.5*((grid[:,None]-vals)/bandwidth)**2).mean(axis=1)/(bandwidth*np.sqrt(2*np.pi))
                if not np.isfinite(density).all() or not np.isfinite(grid).all():
                    return None
                trace = dict(type="scatter", mode="lines", x=grid.tolist(), y=density.tolist())
            traces.append({**trace, "name":name})
        metric = label(plan.metric)
        return Encoding(preference, traces, f"{preference.upper()} of {metric}",
                        label(plan.group_by[0]) if preference == "violin" and plan.group_by else metric,
                        {"violin":metric, "density":"Probability density", "ecdf":"Cumulative proportion"}[preference],
                        note=f"Displays {len(result['sample'])} of {result['observations']} finite observations, systematically selected in dataset order (up to 512 per group).")
    series = result["rows"] if plan.group_by else [{
        "group": plan.metric, "bins": result["rows"], "observations": result["observations"], "box": result.get("box"),
    }]
    metric = label(plan.metric)
    if preference == "box" and all(row["box"] for row in series):
        trace = {"type": "box", "x": [label(row["group"]) for row in series],
                 "customdata": [row["observations"] for row in series],
                 **{key: [row["box"][key] for row in series] for key in ("q1", "median", "q3", "lowerfence", "upperfence")}}
        return Encoding("box", [trace], f"Distribution of {metric}", label(plan.group_by[0]) if plan.group_by else "Measure", metric)
    traces = [{"type": "bar", "name": label(row["group"]),
               "x": [f"{item['lower']:.6g} – {item['upper']:.6g}" for item in row["bins"]],
               "y": [item["count"] for item in row["bins"]],
               "customdata": [[item["lower"], item["upper"]] for item in row["bins"]]} for row in series]
    if preference == "horizontal_bar":
        horizontal = [{**trace, "x": trace["y"], "y": trace["x"], "orientation": "h"} for trace in traces]
        return Encoding("horizontal_bar", horizontal, f"Distribution of {metric}", "Count", f"{metric} bin")
    kind = "bar" if preference == "bar" else "histogram"
    return Encoding(kind, traces, f"Distribution of {metric}", f"{metric} range", "Number of records")


def _correlation(plan, result, preference):
    rows = result["rows"]
    if plan.operation == "correlation_matrix" and preference in {"bar", "horizontal_bar"}:
        pairs = {tuple(sorted((row["metric"], row["comparison_metric"]))): row for row in rows
                 if row["metric"] != row["comparison_metric"] and _number(row["correlation"])}.values()
        if pairs:
            return _bar([f"{label(row['metric'])} vs {label(row['comparison_metric'])}" for row in pairs],
                        [row["correlation"] for row in pairs], [row["paired_rows"] for row in pairs],
                        "Pearson correlations", "Measure pair", "Pearson r", preference)
    if plan.operation == "correlation_matrix" or preference in {"heatmap", "correlation_heatmap"}:
        names = result.get("matrix_columns", [plan.metric, plan.comparison_metric])
        cells = {}
        for row in rows:
            a, b = row["metric"], row["comparison_metric"]
            cells[a, b] = cells[b, a] = (row["correlation"], row["paired_rows"])
            if plan.operation == "correlation" and row["correlation"] is not None:
                cells[a, a] = cells[b, b] = (1.0, row["paired_rows"])
        return _heatmap(names, names, cells, correlation=True, title="Pearson correlations", axes=("Measure", "Measure"))
    points = result.get("points", [])
    x, y = label(plan.metric), label(plan.comparison_metric)
    if points and preference in {"auto", "scatter"}:
        return Encoding("scatter", [{"type": "scatter", "mode": "markers", "x": [p[0] for p in points],
                                     "y": [p[1] for p in points]}], f"{x} vs {y}", x, y)
    row = rows[0]
    return _bar([f"{x} vs {y}"], [row["correlation"]], [row["paired_rows"]], "Pearson correlation",
                "Measure pair", "Pearson r", preference) if row["correlation"] is not None else None


def _aggregate(plan, result, preference):
    groups, rows = result["group_by"], result["rows"]
    numeric = [row for row in rows if _number(row["value"])]
    if not numeric:
        return None
    if plan.cohort_values and len(groups) == 2:
        partitions = defaultdict(list)
        for row in cohort_breakdown(result):
            partitions[row["groups"][1]].append(row)
        horizontal = preference == "horizontal_bar"
        traces = []
        for category, items in partitions.items():
            labels = [label(row["groups"][0]) for row in items]
            shares = [row["share_percent"] for row in items]
            trace = {"type": "bar", "name": label(category), "customdata": [row["value"] for row in items]}
            if horizontal:
                trace.update(x=shares, y=labels, orientation="h")
            else:
                trace.update(x=labels, y=shares)
            traces.append(trace)
        axes = (label(groups[0]), "Share within group")
        return Encoding("horizontal_bar" if horizontal else "bar", traces,
                        f"{label(groups[1])} by {label(groups[0])}", *(axes[::-1] if horizontal else axes), "%", stacked=True)
    scale = 100 if plan.aggregation == "percentage" else 1
    suffix = "%" if scale == 100 else ""
    statistic = {"count_rows": "Number of records", "count_distinct": "Distinct values",
                 "mean": "Average", "min": "Minimum", "max": "Maximum"}.get(
                     plan.aggregation, plan.aggregation.capitalize())
    title = statistic + (f" of {label(plan.metric)}" if plan.metric else "")
    if plan.aggregation == "percentage":
        title = f"Share where {label(plan.metric)} is {label(plan.positive_value or 'true')}"
    if plan.operation in {"weighted_mean","ratio_of_totals"}:
        title = (f"Weighted mean of {label(plan.metric)} by {label(plan.comparison_metric)}" if plan.operation == "weighted_mean"
                 else f"Total {label(plan.metric)} / total {label(plan.comparison_metric)}")
    if not groups:
        if preference in {"bar", "horizontal_bar"}:
            return _bar([title], [numeric[0]["value"] * scale], [numeric[0]["observations"]],
                        title, "Measure", title, preference, suffix)
        return None
    if preference == "heatmap" and len(groups) == 2:
        x = list(dict.fromkeys(row["groups"][0] for row in rows))
        y = list(dict.fromkeys(row["groups"][1] for row in rows))
        cells = {tuple(r["groups"]): (r["value"] * scale if _number(r["value"]) else None, r["observations"]) for r in rows}
        heatmap = _heatmap(x, y, cells, title=title + (f" ({suffix})" if suffix else ""), axes=tuple(map(label, groups)))
        if heatmap:
            return heatmap
    complete = sum(r["observations"] for r in numeric) == result["matched_rows"]
    if preference == "funnel" and len(groups) == 1 and plan.aggregation == "count_rows" and complete:
        stages = [(re.match(r"^(\d+)\b",str(r["groups"][0])),r) for r in rows]
        if all(m for m,_ in stages) and len({int(m[1]) for m,_ in stages}) == len(stages):
            ordered = [r for _,r in sorted(stages,key=lambda pair:int(pair[0][1]))]
            return Encoding("funnel",[dict(type="funnel",y=[_group(r["groups"]) for r in ordered],x=[r["value"] for r in ordered])],
                            "Records by numbered stage","Records",label(groups[0]),note="Stage counts describe recorded observations. Measuring conversion requires linked events.")
    if preference == "treemap" and len(groups) == 1 and complete and plan.aggregation in {"sum","count_rows"} and all(r["value"] >= 0 for r in numeric) and any(r["value"] for r in numeric):
        return Encoding("treemap", [dict(type="treemap", labels=[_group(r["groups"]) for r in numeric],
                         parents=[""]*len(numeric), values=[r["value"] for r in numeric])], title)
    if preference == "waterfall" and len(groups) == 1 and plan.aggregation == "sum" and complete:
        return Encoding("waterfall", [dict(type="waterfall", x=[_group(r["groups"]) for r in numeric],
                        y=[r["value"] for r in numeric], measure=["relative"]*len(numeric))],title,label(groups[0]),title)
    if len(groups) == 2 and preference in {"grouped_bar","stacked_bar","percent_stacked_bar","stacked_area"} and complete:
        xs = list(dict.fromkeys(r["groups"][0] for r in numeric))
        ys = list(dict.fromkeys(r["groups"][1] for r in numeric))
        if len(ys) <= 12 and (preference == "grouped_bar" or plan.aggregation in {"sum","count_rows"} and all(r["value"] >= 0 for r in numeric)):
            cells = {tuple(r["groups"]):r["value"] for r in numeric}
            traces = []
            for y in ys:
                values = [cells.get((x,y), 0 if plan.aggregation == "count_rows" else None) for x in xs]
                if preference == "percent_stacked_bar":
                    totals = [sum(cells.get((x,c),0) for c in ys) for x in xs]
                    values = [100*v/t if t and v is not None else None for v,t in zip(values,totals)]
                trace = dict(type="bar",name=label(y),x=list(map(label,xs)),y=values)
                if preference == "stacked_area":
                    if plan.operation != "time_series" or any(v is None for v in values):
                        return None
                    trace.update(type="scatter",mode="lines",stackgroup="total")
                traces.append(trace)
            return Encoding(preference,traces,title,label(groups[0]),"Group share" if preference == "percent_stacked_bar" else title,
                            "%" if preference == "percent_stacked_bar" else "")
    timeline = plan.operation == "time_series"
    ordered = timeline or (len(groups) == 1 and all(_number(r["groups"][0]) for r in numeric))
    if ordered and (preference in {"line", "area", "scatter"} or (timeline and preference == "auto")):
        partitions = defaultdict(list)
        for row in rows if timeline else numeric:
            if row["groups"][0] is not None:
                partitions[tuple(row["groups"][1:])].append(row)
        if 0 < len(partitions) <= 12:
            traces = []
            for group, items in partitions.items():
                items.sort(key=lambda item: item["groups"][0])
                trace = {"type": "scatter", "name": _group(group) if group else title,
                         "mode": "markers" if preference == "scatter" else "lines+markers",
                         "x": [row["groups"][0] for row in items],
                         "y": [row["value"] * scale if _number(row["value"]) else None for row in items],
                         "customdata": [row["observations"] for row in items]}
                if preference == "area":
                    trace["fill"] = "tozeroy"
                traces.append(trace)
            return Encoding("time_series" if preference == "auto" else preference, traces, title, label(groups[0]), title, suffix)
    labels = [_group(row["groups"]) for row in numeric]
    if len(set(labels)) != len(labels):
        labels = [f"{text} (group {i})" for i, text in enumerate(labels, 1)]
    values = [row["value"] * scale for row in numeric]
    counts = [row["observations"] for row in numeric]
    if preference in {"pie", "donut"} and (
        len(groups) == 1 and 2 <= len(values) <= 8 and len(rows) == len(numeric)
        and plan.aggregation in {"count_rows", "count", "sum"} and sum(counts) == result["matched_rows"]
        and min(values) >= 0 and any(values)
    ):
        return Encoding(preference, [{"type": "pie", "labels": labels, "values": values,
                                      "customdata": counts, "hole": .48 if preference == "donut" else 0}], title)
    encoding = _bar(labels, values, counts, title, ", ".join(map(label, groups)), title, preference, suffix)
    if preference not in {"auto", "bar", "horizontal_bar"}:
        encoding.note = ("A part-to-whole chart requires a complete, non-negative additive measure."
                         if preference in {"pie", "donut"} else "The requested chart does not fit the result dimensions.")
    return encoding


def _select_encoding(plan: AnalyticalPlan, result: dict, preference: str) -> Encoding | None:
    rows = result["rows"]
    if preference in {"none", "table"} or not rows:
        return None
    if plan.operation == "points":
        names = plan.correlation_columns
        values = [[row[n] for row in rows] for n in names]
        if plan.visualization == "map":
            return Encoding("map",[dict(type="scattergeo",lat=values[0],lon=values[1],mode="markers")],"Recorded locations")
        if plan.visualization == "bubble":
            trace = dict(type="scatter",mode="markers",x=values[0],y=values[1],customdata=values[2],
                         marker=dict(size=values[2],sizemode="area",sizeref=max(max(values[2]),1)/600,color=COLORS[0]))
            return Encoding("bubble",[trace],f"{label(names[0])} versus {label(names[1])} by {label(names[2])}",label(names[0]),label(names[1]))
        dims = [dict(label=label(n),values=v) for n,v in zip(names,values)]
        return Encoding("pairwise",[dict(type="splom",dimensions=dims,showupperhalf=False)],"Pairwise measure relationships")
    if plan.operation == "derive":
        if preference in {"bar", "horizontal_bar"}:
            return _bar([str(row["row_number"]) for row in rows], [row[plan.metric] for row in rows],
                        [1 for _ in rows], label(plan.metric), "Dataset row", label(plan.metric), preference)
        return None
    if plan.operation == "distribution":
        return _distribution(plan, result, preference)
    if plan.operation in {"correlation", "correlation_matrix"}:
        return _correlation(plan, result, preference)
    if plan.operation == "missingness":
        if not any(_number(row["missing_percentage"]) for row in rows):
            return None
        return _bar([label(r["column"]) for r in rows], [r["missing_percentage"] for r in rows], [r["rows"] for r in rows],
                    "Missing values by column", "Column", "Missing", preference, "%")
    if plan.operation == "welch_test":
        return _bar([label(r["group"]) for r in rows], [r["mean"] for r in rows], [r["observations"] for r in rows],
                    f"Group means of {label(plan.metric)}", label(plan.group_by[0]), "Mean", preference)
    if plan.operation == "outliers":
        if preference in {"bar", "horizontal_bar"}:
            return _bar([str(row["row_index"]) for row in rows], [row["value"] for row in rows],
                        [1 for _ in rows], f"Potential outliers in {label(plan.metric)}",
                        "Dataset row index", label(plan.metric), preference)
        return Encoding("scatter", [{"type": "scatter", "mode": "markers", "x": [r["row_index"] for r in rows],
                                     "y": [r["value"] for r in rows]}], f"Potential outliers in {label(plan.metric)}",
                        "Dataset row index", label(plan.metric))
    return _aggregate(plan, result, preference)


def select_encoding(plan: AnalyticalPlan, result: dict, preference=None) -> Encoding | None:
    preference = preference or plan.visualization
    encoding = _select_encoding(plan, result, preference)
    if (encoding and preference not in {"auto", encoding.kind} and not encoding.note
            and (preference, encoding.kind) != ("heatmap", "correlation_heatmap")):
        requested = preference.replace("_", " ")
        alternative = encoding.kind.replace("_", " ")
        if preference in {"pie", "donut"}:
            encoding.note = f"A {requested} chart needs a complete set of parts of a whole. Showing the {alternative} view for this result."
        else:
            encoding.note = f"The {requested} view needs different data. Showing the {alternative} view for this result."
    return encoding


def _hover(encoding: Encoding, trace: dict) -> str:
    if encoding.kind == "map":
        return "Latitude %{lat:.5f}<br>Longitude %{lon:.5f}<extra></extra>"
    if encoding.kind == "bubble":
        return "%{x}, %{y}<br>Size: %{customdata}<extra></extra>"
    if encoding.kind == "funnel":
        return "%{y}<br>Records: %{x}<extra></extra>"
    if trace["type"] == "treemap":
        return "%{label}<br>%{value}<extra></extra>"
    if trace["type"] == "pie":
        return "%{label}<br>Value: %{value:.5g}<br>Share: %{percent}<br>Observations: %{customdata}<extra></extra>"
    if trace["type"] == "heatmap":
        return "%{y} × %{x}<br>Value: %{z:.5g}<br>Observations: %{customdata}<extra></extra>"
    if trace["type"] == "box":
        return "%{x}<br>Median: %{median:.5g}<br>Observations: %{customdata}<extra></extra>"
    if encoding.kind == "histogram" or isinstance((trace.get("customdata") or [None])[0], list):
        channel = "x" if encoding.kind == "horizontal_bar" else "y"
        return f"%{{customdata[0]:.5g}} – %{{customdata[1]:.5g}}<br>Count: %{{{channel}}}<extra></extra>"
    value = "%{y:.5g}" if encoding.kind != "horizontal_bar" else "%{x:.5g}"
    category = "%{x}" if encoding.kind != "horizontal_bar" else "%{y}"
    counts = "<br>Observations: %{customdata}" if "customdata" in trace else ""
    return f"{category}<br>{value}{encoding.suffix}{counts}<extra></extra>"


def _layout(encoding: Encoding) -> dict:
    layout = {"title": {"text": encoding.title}, "autosize": True, "margin": {"l": 55, "r": 32, "t": 52, "b": 52},
              "showlegend": len(encoding.traces) > 1 or encoding.kind in {"pie", "donut"}, "legend": {"orientation": "h"}}
    for axis, title in (("xaxis", encoding.x), ("yaxis", encoding.y)):
        if title:
            layout[axis] = {"title": {"text": title}, "automargin": True}
    value_axis = "xaxis" if encoding.kind == "horizontal_bar" else "yaxis"
    if encoding.suffix and value_axis in layout:
        layout[value_axis]["ticksuffix"] = encoding.suffix
    if encoding.kind == "horizontal_bar":
        layout["yaxis"]["autorange"] = "reversed"
    if encoding.kind in {"grouped_bar","stacked_bar","percent_stacked_bar"}:
        layout["barmode"] = "group" if encoding.kind == "grouped_bar" else "stack"
    if encoding.stacked:
        layout["barmode"] = "stack"
        layout[value_axis]["range"] = [0, 100]
    elif encoding.kind == "histogram" and len(encoding.traces) > 1:
        layout["barmode"] = "group"
    return layout


def _trace_layout(encoding: Encoding, trace: dict, index: int) -> dict:
    kind = trace["type"]
    if kind == "indicator":
        return {"number": {"suffix": encoding.suffix, "valueformat": ".5g"}}
    style = {"hovertemplate": _hover(encoding, trace)}
    if kind == "heatmap":
        style.update(colorscale="RdBu" if encoding.kind == "correlation_heatmap" else "Blues", hoverongaps=False)
        if encoding.kind == "correlation_heatmap":
            style.update(zmin=-1, zmax=1)
    elif kind == "pie":
        style.update(marker={"colors": COLORS}, sort=False)
    elif kind != "waterfall" and "marker" not in trace:
        style["marker"] = {"color": COLORS[index % len(COLORS)]}
        if kind == "treemap":
            style["marker"] = {"colors": COLORS}
    if kind == "scatter":
        style["connectgaps"] = False
    if kind == "box":
        style["boxpoints"] = False
    return style


def build_figure(plan: AnalyticalPlan, result: dict, preference=None) -> tuple[dict | None, str | None]:
    encoding = select_encoding(plan, result, preference)
    if encoding is None:
        return None, None
    traces = [{**base, **_trace_layout(encoding, base, i)} for i, base in enumerate(encoding.traces)]
    return PlotlyFigure(kind=encoding.kind, data=traces, layout=_layout(encoding),
                        config={"responsive": True, "displaylogo": False}).model_dump(mode="json"), encoding.note


def verify_figure(plan: AnalyticalPlan, result: dict, figure: dict | None, preference=None) -> bool:
    """Check the exact channels expected from the already verified analytical data."""
    expected = select_encoding(plan, result, preference)
    if expected is None:
        return figure is None
    if figure is None:
        return False
    try:
        candidate = PlotlyFigure.model_validate(figure)
    except ValueError:
        return False
    if (candidate.kind != expected.kind or candidate.layout != _layout(expected)
            or candidate.config != {"responsive": True, "displaylogo": False}
            or len(candidate.data) != len(expected.traces)):
        return False
    for i, (trace, source) in enumerate(zip(candidate.data, expected.traces, strict=True)):
        style = _trace_layout(expected, source, i)
        if {key: value for key, value in trace.items() if key not in style} != source:
            return False
        if any(trace.get(key) != value for key, value in style.items()):
            return False
    return True
