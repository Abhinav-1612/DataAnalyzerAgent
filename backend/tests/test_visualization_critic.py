import plotly.graph_objects as go
import pytest
from scipy.stats import ttest_ind

from tests.test_natural_analytics import ask, upload


@pytest.mark.parametrize(("question", "preference", "kind", "trace_type"), [
    ("Compare temperature across countries", "bar", "bar", "bar"),
    ("Compare temperature across countries", "horizontal_bar", "horizontal_bar", "bar"),
    ("Show yearly average rainfall", "line", "line", "scatter"),
    ("Show yearly average rainfall", "area", "area", "scatter"),
    ("Count records by country", "pie", "pie", "pie"),
    ("Count records by country", "donut", "donut", "pie"),
    ("Is rainfall correlated with crop yield?", "scatter", "scatter", "scatter"),
    ("Is rainfall correlated with crop yield?", "bar", "bar", "bar"),
    ("Show a correlation matrix of rainfall, temperature and crop yield", "bar", "bar", "bar"),
    ("Show average rainfall by country as a bar graph", "pie", "bar", "bar"),
    ("Draw a pie chart of countries", None, "pie", "pie"),
    ("Create a pie chart of counts by country", None, "pie", "pie"),
    ("Show the distribution of crop yield in 4 bins", "bar", "bar", "bar"),
    ("Show the distribution of crop yield in 4 bins", "histogram", "histogram", "bar"),
    ("Show the distribution of crop yield", "box", "box", "box"),
    ("Show average rainfall by country and region", "heatmap", "heatmap", "heatmap"),
    ("Show a correlation matrix of rainfall, temperature and crop yield", None, "correlation_heatmap", "heatmap"),
    ("Show the yearly drought rate trend", None, "time_series", "scatter"),
])
def test_supported_figures_validate_and_use_computed_data(client, question, preference, kind, trace_type):
    result = ask(client, upload(client), question, visualization=preference)
    assert result["status"] == "completed", result
    assert result["validation"]["passed"]
    chart = result["chart"]
    assert chart and chart["kind"] == kind
    assert chart["config"]["responsive"]
    assert chart["data"] == result["chart_data"]
    go.Figure(data=chart["data"], layout=chart["layout"])
    trace = chart["data"][0]
    assert trace["type"] == trace_type
    assert trace["hovertemplate"]
    if kind == "horizontal_bar":
        assert trace["orientation"] == "h"
        assert trace["x"] == [23, 13, 33]
    if kind == "area":
        assert trace["fill"] == "tozeroy"
    if kind in {"pie", "donut"}:
        assert trace["values"] == [4, 4, 4]
        assert bool(trace["hole"]) == (kind == "donut")
    if kind == "histogram":
        assert trace["y"] == [11, 0, 0, 1]
    if kind == "box":
        assert trace["median"] == [3.5]
    if kind == "heatmap":
        assert any(None in row for row in trace["z"])
    if kind == "correlation_heatmap":
        assert len(trace["z"]) == 3
        assert all(trace["z"][i][j] == trace["z"][j][i] for i in range(3) for j in range(3))


def test_part_to_whole_rejects_nonadditive_and_truncated_rankings(client):
    url = upload(client)
    for question in ("Compare average rainfall by country", "Show the top 2 countries by total rainfall"):
        result = ask(client, url, question, visualization="pie")
        assert result["status"] == "completed", result
        assert result["chart"]["kind"] == "bar"
        assert any("part-to-whole" in item for item in result["limitations"])
        assert result["chart_note"] in result["limitations"]


def test_chart_followup_reuses_previous_result_definition(client):
    url = upload(client)
    result = ask(client, url, "Count records by country")
    chart = ask(client, url, "Draw a pie", conversation_id=result["conversation_id"])
    assert chart["status"] == "completed", chart
    assert chart["results"] == result["results"]
    assert chart["chart"]["kind"] == "pie"


def test_distribution_comparisons_significance_and_trend(client):
    url = upload(client)
    split = ask(client, url, "Compare distributions of crop yield across countries")
    assert split["status"] == "completed", split
    assert len(split["chart"]["data"]) == 3
    assert len({tuple(trace["x"]) for trace in split["chart"]["data"]}) == 1
    assert [sum(trace["y"]) for trace in split["chart"]["data"]] == [4, 4, 4]
    assert split["chart"]["layout"]["showlegend"]
    welch = ask(client, url, "Run a Welch t-test for rainfall by region")
    assert welch["status"] == "completed", welch
    assert welch["statistics"]["p_value"] == pytest.approx(ttest_ind(
        [10, 20, 30, 40, 30, 40, 50, 200], [20, 30, 40, 50], equal_var=False,
    ).pvalue)
    pearson = ask(client, url, "Is the correlation of rainfall and crop yield significant?")
    assert pearson["status"] == "completed", pearson
    assert pearson["results"][0]["p_value"] == pytest.approx(0)
    assert any("causation" in line for line in pearson["limitations"])
    trend = ask(client, url, "Show yearly average rainfall", visualization="none")
    assert trend["status"] == "completed", trend
    assert trend["chart"] is None
    assert any("Net change from 2018 to 2021" in line for line in trend["insights"])


@pytest.mark.parametrize("persistent", [False, True])
def test_critic_routes_back_to_visualization_once(client, monkeypatch, persistent):
    from app.agents import natural_analytics

    original = natural_analytics.build_figure
    attempts = []

    def corrupt(*args):
        figure, note = original(*args)
        attempts.append(figure["kind"])
        if len(attempts) == 1 or persistent:
            figure["data"][0]["y"][0] += 1
        return figure, note

    monkeypatch.setattr(natural_analytics, "build_figure", corrupt)
    result = ask(client, upload(client), "Compare temperature across countries")
    assert len(attempts) == 2
    assert result["validation"]["retry_count"] == result["validation"]["retry_limit"] == 1
    if persistent:
        assert result["status"] == "failed"
        assert result["validation"]["failed_stage"] == "visualization"
        assert result["results"] == [] and result["chart"] is None
    else:
        assert result["status"] == "completed", result
        assert result["validation"]["recovered_stages"] == ["visualization"]
        assert result["chart_data"][0]["y"] == [23, 13, 33]


def test_critic_rebuilds_a_written_claim_and_rejects_bad_calculation(client, monkeypatch):
    from app.agents import natural_analytics

    original = natural_analytics.compose
    attempts = []

    def corrupt_answer(*args):
        updates, summaries, errors = original(*args)
        attempts.append(1)
        if len(attempts) == 1:
            updates["analytics_draft"]["answer"] += " This proved causation and the value is 9000."
        return updates, summaries, errors

    monkeypatch.setattr(natural_analytics, "compose", corrupt_answer)
    url = upload(client)
    repaired = ask(client, url, "What is the average rainfall?")
    assert repaired["validation"]["recovered_stages"] == ["explanation"]
    assert repaired["results"][0]["value"] == pytest.approx(560 / 12)
    assert "9000" not in repaired["answer"]

    execute = natural_analytics.tools.execute

    def corrupt_numbers(*args):
        result = execute(*args)
        result["rows"][0]["value"] += 1
        return result

    monkeypatch.setattr(natural_analytics.tools, "execute", corrupt_numbers)
    failed = ask(client, url, "What is the average rainfall?")
    assert failed["status"] == "failed"
    assert failed["validation"]["retry_count"] == 0
    assert failed["validation"]["failed_stage"] == "execution"
    assert failed["results"] == [] and failed["chart"] is None
