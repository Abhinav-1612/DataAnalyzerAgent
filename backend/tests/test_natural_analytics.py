import json

import httpx
import pytest

from app.api.ai import get_ai_tasks
from app.config import Settings
from app.core.llm.groq_provider import GroqProvider
from app.main import app
from app.schemas.analytics import AnalyticalPlan
from app.services.ai_tasks import AITasks
from tests.test_datasets_api import FIXTURES
from tests.test_groq_provider import completion


def upload(client, contents=None):
    if contents is None:
        contents = (FIXTURES / "analytics_climate.csv").read_bytes()
    response = client.post("/api/datasets/upload", files={"file": ("evaluation.csv", contents)})
    assert response.status_code == 201, response.text
    return f"/api/datasets/{response.json()['dataset_id']}/analytics"


def ask(client, url, question, **kwargs):
    response = client.post(url, json={"question": question, **({"use_ai": False} | kwargs)})
    assert response.status_code in {200, 202}, response.text
    return response.json()


CASES = [
    ("Which country has the highest drought rate?", "group_aggregate", "Drought_Status", [75], ["Aster"], [4]),
    ("Show the top 10 countries by average rainfall", "group_aggregate", "Rainfall_mm", [80, 35, 25], ["Cedar", "Boreal", "Aster"], []),
    ("Show the bottom 2 countries by median rainfall", "group_aggregate", "Rainfall_mm", [25, 35], ["Aster", "Boreal"], []),
    ("Compare average rainfall by country in ascending order", "group_aggregate", "Rainfall_mm", [25, 35, 80], ["Aster", "Boreal", "Cedar"], []),
    ("Compare average rainfall by country in reverse alphabetical order", "group_aggregate", "Rainfall_mm", [80, 35, 25], ["Cedar", "Boreal", "Aster"], []),
    ("What is the yearly drought rate trend?", "time_series", "Drought_Status", [200/3, 100/3, 100, 100/3], [2018, 2019, 2020, 2021], [3, 3, 2, 3]),
    ("What is the average rainfall?", "aggregate", "Rainfall_mm", [560/12], [], [12]),
    ("What is the median rainfall?", "aggregate", "Rainfall_mm", [35], [], [12]),
    ("What is the sum of rainfall?", "aggregate", "Rainfall_mm", [560], [], [12]),
    ("What is the minimum rainfall?", "aggregate", "Rainfall_mm", [10], [], []),
    ("What is the maximum rainfall?", "aggregate", "Rainfall_mm", [200], [], []),
    ("What is the highest rainfall?", "aggregate", "Rainfall_mm", [200], [], []),
    ("Count records by country", "group_aggregate", "", [4, 4, 4], ["Aster", "Boreal", "Cedar"], []),
    ("How many distinct countries?", "aggregate", "Country", [3], [], []),
    ("How many records where rainfall >= 40?", "aggregate", "", [6], [], []),
    ("What is average rainfall where country equals Aster?", "aggregate", "Rainfall_mm", [25], [], []),
    ("What is average rainfall where country equals aster?", "aggregate", "Rainfall_mm", [25], [], []),
    ("What is average rainfall where country is not Cedar?", "aggregate", "Rainfall_mm", [30], [], []),
    ("What is average rainfall where rainfall > 20 and rainfall <= 40?", "aggregate", "Rainfall_mm", [35], [], [6]),
    ("What is average rainfall in 2019?", "aggregate", "Rainfall_mm", [30], [], []),
    ("What is average rainfall before 2020?", "aggregate", "Rainfall_mm", [25], [], []),
    ("What is average rainfall after 2020?", "aggregate", "Rainfall_mm", [290/3], [], []),
    ("What is average rainfall since 2020?", "aggregate", "Rainfall_mm", [410/6], [], []),
    ("What is average rainfall between 2018 and 2019?", "aggregate", "Rainfall_mm", [25], [], []),
    ("Compare temperature across countries", "group_aggregate", "Temperature_C", [23, 13, 33], ["Aster", "Boreal", "Cedar"], []),
    ("Which region has the highest average crop yield?", "group_aggregate", "Crop_Yield", [5.25], ["East"], [8]),
    ("Compare drought rates before and after 2020", "period_comparison", "Drought_Status", [100/3, 50], ["After 2020", "Before 2020"], [3, 6]),
    ("What is the overall drought rate?", "aggregate", "Drought_Status", [600/11], [], [11]),
    ("Is rainfall correlated with crop yield?", "correlation", "Rainfall_mm", [1], [], [12]),
    ("Show a scatter correlation of crop yield and rainfall", "correlation", "Crop_Yield", [1], [], [12]),
    ("Show the distribution of crop yield in 4 bins", "distribution", "Crop_Yield", [11, 0, 0, 1], [], []),
    ("Identify unusual values in the rainfall column", "outliers", "Rainfall_mm", [200], [], []),
    ("Find outliers in rainfall using z-score threshold 2", "outliers", "Rainfall_mm", [200], [], []),
    ("Which columns have the highest missing-value percentage?", "missingness", "", [200/12], ["Sensor_Reading"], []),
    ("What percentage of Drought_Status is missing?", "missingness", "Drought_Status", [100/12], ["Drought_Status"], []),
    ("Show the top 2 columns by missing percentage", "missingness", "", [200/12, 100/12], ["Sensor_Reading", "Drought_Status"], []),
]


@pytest.mark.parametrize(("question", "operation", "metric", "values", "labels", "observations"), CASES)
def test_evaluation_questions(client, question, operation, metric, values, labels, observations):
    result = ask(client, upload(client), question)
    assert result["status"] == "completed", result
    assert result["plan"]["operation"] == operation
    assert result["plan"]["metric"] == metric
    rows = result["results"]
    field = {"missingness": "missing_percentage", "distribution": "count", "correlation": "correlation"}.get(operation, "value")
    assert [row[field] for row in rows] == pytest.approx(values)
    if labels:
        assert [row["column"] if operation == "missingness" else row["groups"][0] for row in rows] == labels
    if observations:
        field = "paired_rows" if operation == "correlation" else "observations"
        assert [row[field] for row in rows] == observations
    assert result["answer"] and result["metric_definition"] and result["execution_id"]


def test_followups_rank_previous_metric_and_limit_to_previously_returned_groups(client):
    url = upload(client)
    first = ask(client, url, "Which country has the highest drought rate?")
    assert first["status"] == "completed", first
    conversation = first["conversation_id"]
    top = ask(client, url, "Show the top 2", conversation_id=conversation)
    assert top["status"] == "completed", top
    assert [row["groups"][0] for row in top["results"]] == ["Aster", "Cedar"]
    comparison = ask(client, url, "Now compare their rainfall", conversation_id=conversation)
    assert comparison["status"] == "completed", comparison
    assert [(row["groups"][0], row["value"]) for row in comparison["results"]] == [("Aster", 25), ("Cedar", 80)]
    assert comparison["plan"]["use_previous_selection"]
    history = client.get("/api/analytics/history", params={
        "dataset_id": first["dataset_id"], "conversation_id": conversation, "limit": 2,
    })
    assert history.status_code == 200
    records = history.json()
    assert [entry["execution_id"] for entry in records] == [comparison["execution_id"], top["execution_id"]]
    assert records[0]["question"] == "Now compare their rainfall"
    assert records[0]["status"] == "completed"
    assert client.get("/api/analytics/history", params={"conversation_id": conversation + 1000}).json() == []


def test_metric_ambiguity_and_unsupported_questions(client):
    url = upload(client, b"Country,Year,Drought_Index\nA,2019,2.1\nA,2020,3.0\nB,2019,1.2\nB,2020,4.0\n")
    for question in ("Which country has the highest drought rate?", "Forecast drought in 2030", "Compare their drought index"):
        response = ask(client, url, question)
        assert response["status"] == "needs_clarification", response
        assert response["answer"] and response["results"] == []
        assert response["validation"] is None
    assert "continuous severity" in ask(client, url, "What is the drought rate?")["answer"]
    assert ask(client, url, "What is the average drought index?")["results"][0]["value"] == pytest.approx(2.575)
    broader = upload(client)
    assert ask(client, broader, "What is the yearly drought trend?")["status"] == "needs_clarification"
    assert ask(client, broader, "What is average rainfall for the West region?")["status"] == "needs_clarification"
    assert ask(client, broader, "Show the top 10")["status"] == "needs_clarification"
    assert ask(client, broader, "Show the top 10 rainfall values")["status"] == "needs_clarification"


def test_column_list_uses_the_uploaded_schema_without_groq(client):
    url = upload(client, b"age,sex,bmi,children,smoker,region,charges\n19,female,27.9,0,yes,southwest,16884.92\n")
    question = "provide me all categories or columns names of this dataset"
    result = ask(client, url, question, use_ai=True)
    assert result["status"] == "completed", result
    assert result["result_kind"] == "column_list"
    assert [row["column"] for row in result["results"]] == ["age", "sex", "bmi", "children", "smoker", "region", "charges"]
    assert result["chart"] is None and result["validation"] is None
    assert client.get(f"{url}/{result['execution_id']}").json() == result
    singular = ask(client, url, "what are the columns name", use_ai=True)
    assert singular["result_kind"] == "column_list"
    assert singular["results"] == result["results"]
    typo = ask(client, url, "what are the coloumn name present", use_ai=True)
    assert typo["results"] == result["results"]
    summary = ask(client, url, "summarise the collumn", use_ai=True)
    assert summary["results"] == result["results"]
    for wording in (
        "Can you name the columns?",
        "Can u name the columns name?",
        "Can you list all columns?",
        "Can you list the column names?",
        "Tell me the column names.",
        "What columns are present?",
        "Show me the headers.",
        "Name all the fields.",
        "Which attributes are available?",
        "What data fields does this dataset contain?",
        "what are columns in it",
        "name the columns present in this dataaset",
        "name the columns present in this dataset",
        "Which headers does it have?",
        "List the fields in my uploaded spreadsheet",
        "Show the columns that it contains",
    ):
        names = ask(client, url, wording, use_ai=True)
        assert names["status"] == "completed", names
        assert names["result_kind"] == "column_list"
        assert names["results"] == result["results"]
        assert names["chart"] is None
    for wording in ("how many columns in it", "How many columns does it have?", "column count for this data set"):
        count = ask(client, url, wording)
        assert count["result_kind"] == "column_count"
        assert "7 columns" in count["answer"]
    assert ask(client, url, "What columns are missing the most values?")["result_kind"] == "analysis"
    unsupported = ask(client, url, "Tell me a joke", use_ai=True)
    assert unsupported["status"] == "needs_clarification"
    assert "question about the uploaded dataset" in unsupported["answer"]
    assert unsupported["validation"] is None


def test_profile_grounded_filters_composition_and_chart_choice(client):
    url = upload(client, b"city,occupation,income_lpa\nPune,retired,12\nPune,unemployed,10\nDelhi,retired,30\nPune,student,14\n")
    for q in ("in pune how many people have over 10 lpa income", "How many people in Pune have income over 10 LPA?"):
        result = ask(client, url, q)
        assert result["status"] == "completed", result
        assert result["results"][0]["value"] == 2
        assert result["validation"]["passed"]
    for q, preference, expected in [
        ("plot pie chart about percentage of occupation", "bar", "pie"),
        ("occupation", "donut", "donut"), ("income", "histogram", "histogram"),
    ]:
        result = ask(client, url, q, visualization=preference)
        assert result["status"] == "completed", result
        assert result["chart"]["kind"] == expected
        if expected in {"pie", "donut"}:
            trace = result["chart"]["data"][0]
            assert dict(zip(trace["labels"], trace["values"])) == {"retired": 2, "unemployed": 1, "student": 1}
            assert "50.0%" in result["answer"]
    advice = ask(client, url, "is it necessary to provide insurance to unemployed or retired")
    assert advice["status"] == "completed", advice
    assert all(word in advice["answer"] for word in ("retired (2 records)", "unemployed (1 record)", "individual need"))
    assert {r["groups"][0] for r in advice["results"]} == {"retired", "unemployed"}


def test_decision_question_releases_focused_comparison(client):
    csv = "occupation,insurance_premium_category\n" + (
        "retired,High\n" * 18 + "retired,Medium\n" * 8 + "unemployed,High\n" * 7
        + "unemployed,Low\n" * 5 + "unemployed,Medium\n" * 3 + "student,Low\n" * 12
    )
    url = upload(client, csv.encode())
    result = ask(client, url, "is it necessary to provide insurance to unemployed or retired")
    assert result["status"] == "completed", result
    assert result["validation"]["passed"]
    assert "requires decision criteria" in result["answer"]
    assert "18/26 (69.2%)" in result["answer"]
    assert len(result["results"]) == 6
    assert result["chart"]["layout"]["barmode"] == "stack"
    high = next(trace for trace in result["chart"]["data"] if trace["name"] == "High")
    assert dict(zip(high["x"], high["y"])) == pytest.approx({"retired": 1800 / 26, "unemployed": 700 / 15})

    orders = upload(client, b"service,shipping_outcome\nStandard,Late\nStandard,On time\nStandard,\nExpress,On time\nExpress,On time\nPickup,On time\n")
    result = ask(client, orders, "Should we waive shipping fees for Standard or Express orders?", visualization="horizontal_bar")
    assert result["status"] == "completed", result
    assert result["validation"]["passed"]
    assert result["chart"]["kind"] == "horizontal_bar"
    assert {row["groups"][0] for row in result["results"]} == {"Standard", "Express"}
    assert any(row["groups"] == ["Standard", None] and row["value"] == 1 for row in result["results"])


def test_calculated_columns_across_datasets(client):
    sales = upload(client, b"Region,Quantity,Unit Price,Discount\nEast,2,10,1\nWest,4,5,2\nEast,3,8,0\n")
    grouped = ask(client, sales, "Total of Quantity times (Unit Price minus Discount) by Region", visualization="bar")
    assert grouped["status"] == "completed", grouped
    assert {r["groups"][0]: r["value"] for r in grouped["results"]} == {"East": 42, "West": 12}
    assert grouped["validation"]["passed"] and grouped["chart"]["kind"] == "bar"
    transport = upload(client, b"Distance,Fuel\n120,8\n30,0\n,3\n")
    efficiency = ask(client, transport, "Create a new column Efficiency = Distance / Fuel")
    assert efficiency["status"] == "completed", efficiency
    assert [r["Efficiency"] for r in efficiency["results"]] == [15, None, None]
    assert efficiency["validation"]["passed"]
    followup = ask(client, transport, "What is the average Efficiency?", conversation_id=efficiency["conversation_id"])
    assert followup["status"] == "completed", followup
    assert followup["results"][0]["value"] == 15
    invalid = ask(client, transport, "Create Efficiency = Distance / Nonexistent")
    assert invalid["status"] == "needs_clarification"


def test_paired_aggregate_chat(client):
    url = upload(client, b"Region,Price,Units\nEast,10,2\nEast,40,6\nWest,100,0\nEast,,50\nWest,50,0\n")
    result = ask(client,url,"Weighted average of Price weighted by Units by Region")
    assert result["status"] == "completed", result
    assert result["validation"]["passed"]
    by_group = {r["groups"][0]: r for r in result["results"]}
    assert by_group["East"]["value"] == 32.5
    assert by_group["East"]["denominator"] == 8
    assert by_group["West"]["value"] is None
    result = ask(client,url,"Ratio of totals of Price to Units where Region equals East")
    assert result["validation"]["passed"], result
    assert result["results"][0]["value"] == 6.25
    assert ask(client,url,"What is the weighted average Price?")["status"] == "needs_clarification"


def test_ai_can_plan_a_compound_business_question(client):
    calls = []
    def reply(request):
        payload = json.loads(request.content)
        calls.append(payload["model"])
        plan = AnalyticalPlan(operation="group_aggregate", aggregation="sum", metric="Net",
                              group_by=["Store"], limit=1, sort={"field": "result", "direction": "desc"},
                              calculations=[{"name": "Net", "left": "Revenue", "operator": "subtract", "right": "Cost"}])
        projected = plan.model_dump(include={"operation", "calculations", "metric", "aggregation", "group_by", "filters", "limit", "clarification"})
        return completion(payload["model"], {**projected, "metric": "net profit", "order": "desc"})

    tasks = AITasks(GroqProvider(Settings(_env_file=None, groq_api_key="mock", groq_model="test/model"),
                                 transport=httpx.MockTransport(reply)))
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    url = upload(client, b"Store,Revenue,Cost\nA,120,80\nB,100,20\nA,90,70\n")
    answer = ask(client, url, "Which store keeps the most money after accounting for revenue and cost?", use_ai=True)
    assert answer["status"] == "completed", answer
    assert calls == ["test/model"]
    assert answer["results"][0]["groups"] == ["B"]
    assert answer["results"][0]["value"] == 80
    assert answer["validation"]["passed"]


@pytest.mark.parametrize("reversed_operands", [False, True])
def test_ranked_weighted_question_uses_one_compact_planning_call(client, reversed_operands):
    calls = []
    def reply(request):
        payload = json.loads(request.content)
        calls.append(payload["response_format"]["json_schema"]["schema"])
        metric, weight = ("Units","Price") if reversed_operands else ("Price","Units")
        return completion(payload["model"], dict(operation="weighted_mean", metric=metric, comparison_metric=weight,
                          group_by=["Region"], filters=[], order="desc", limit=1, clarification=""))
    tasks = AITasks(GroqProvider(Settings(_env_file=None, groq_api_key="mock", groq_model="test/model"),
                                 transport=httpx.MockTransport(reply)))
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    url = upload(client,b"Region,Price,Units\nEast,10,1\nEast,20,4\nWest,30,2\nWest,60,4\n")
    answer = ask(client,url,"Which Region has the highest weighted average Price using Units as weights?",use_ai=True)
    assert len(calls) == 1 and "calculations" not in calls[0]["properties"]
    if reversed_operands:
        assert answer["status"] == "needs_clarification"
        return
    assert answer["status"] == "completed", answer
    assert answer["results"][0]["groups"] == ["West"] and answer["results"][0]["value"] == 50
    assert answer["validation"]["passed"]


def test_median_income_resolves_the_lpa_unit_without_groq(client):
    url = upload(client, b"age,income_lpa,city\n18,5,Pune\n32,10,Delhi\n47,50,Mumbai\n")
    result = ask(client, url, "What is the median income?", use_ai=False)
    assert result["status"] == "completed", result
    assert result["plan"]["metric"] == "income_lpa"
    assert result["plan"]["aggregation"] == "median"
    assert result["results"][0]["value"] == 10
    assert "income_lpa" in result["answer"]
    assert result["chart"] is None


def test_column_count_row_count_and_numerical_summary_without_groq(client):
    url = upload(client, b"age,charges,region\n20,100,North\n40,,South\n60,300,West\n")
    count = ask(client, url, "How many columns are there?", use_ai=True)
    assert count["result_kind"] == "column_count", count
    assert count["answer"] == "This dataset has 3 columns."
    assert count["chart"] is None

    records = ask(client, url, "Give me a complete How many records are in this dataset?", use_ai=True)
    assert records["answer"] == "Counted 3 records."
    assert records["chart"] is None
    assert records["chart_data"] == []

    summary = ask(client, url, "Give me a complete statistical summary of the numerical columns.", use_ai=True)
    assert summary["status"] == "completed", summary
    assert summary["result_kind"] == "numeric_summary"
    assert summary["chart"] is None
    age, charges = summary["results"]
    assert age == {
        "column": "age", "count": 3, "missing": 0, "mean": 40, "std_dev": 20,
        "min": 20, "q1": 30, "median": 40, "q3": 50, "max": 60,
    }
    assert charges["column"] == "charges"
    assert (charges["count"], charges["missing"], charges["mean"]) == (2, 1, 200)
    assert (charges["q1"], charges["median"], charges["q3"]) == (150, 200, 250)


def test_rank_a_named_boolean_group_and_chart_the_previous_result(client):
    url = upload(client, b"age,smoker,charges\n20,yes,100\n40,yes,300\n19,no,90\n21,no,110\n")
    comparison = ask(client, url, "Which smoker group has the highest average age?", visualization="table")
    assert comparison["status"] == "completed", comparison
    assert comparison["plan"]["group_by"] == ["smoker"]
    assert comparison["results"][0]["value"] == 30
    assert comparison["chart"] is None
    chart = ask(client, url, "Show the chart for this analysis", conversation_id=comparison["conversation_id"])
    assert chart["status"] == "completed", chart
    assert chart["results"] == comparison["results"]
    assert chart["chart"]["kind"] == "bar"
    fresh = ask(client, url, "Create the chart for priper analysis")
    assert fresh["results"] == comparison["results"]
    assert fresh["chart"]["kind"] == "bar"
    assert any("latest completed analysis" in note for note in fresh["assumptions"])
    unrelated = ask(client, upload(client), "Show the chart for this analysis")
    assert unrelated["status"] == "needs_clarification"


def test_query_projection_is_reused_and_category_percentage_has_an_explicit_denominator(client, monkeypatch):
    from app.tools import natural_analytics

    loader = natural_analytics._load
    projections = []

    def tracked(path, names):
        projections.append(names)
        return loader(path, names)

    url = upload(client)
    monkeypatch.setattr(natural_analytics, "_load", tracked)
    response = ask(client, url, "What percentage of Region is East?")
    assert response["status"] == "completed", response
    assert response["results"][0]["value"] == pytest.approx(800 / 12)
    assert response["results"][0]["numerator"] == 8
    assert response["results"][0]["denominator"] == 12
    assert projections == [["Region"]]


def test_different_dataset_calendar_buckets_and_background_results(client):
    url = upload(client, b"Branch,Order_Date,Revenue,Units\nNorth,2024-01-01,10,1\nNorth,2024-01-31,30,2\nSouth,2024-02-15,70,3\nSouth,2024-02-18,90,4\n")
    queued = ask(client, url, "Show monthly total revenue", background=True)
    assert queued["status"] == "queued"
    lookup = client.get(f"{url}/{queued['execution_id']}")
    assert lookup.status_code == 200
    result = lookup.json()
    assert result["status"] == "completed", result
    assert [row["groups"] for row in result["results"]] == [["2024-01"], ["2024-02"]]
    assert [row["value"] for row in result["results"]] == [40, 160]
    assert result["chart_data"][0]["y"] == [40, 160]
    assert client.post(f"{url}/{queued['execution_id']}/resume").json() == result
    compare = ask(client, url, "Which branch has the highest total revenue?")
    assert compare["results"][0]["groups"] == ["South"]
    assert compare["results"][0]["value"] == 160


def test_background_failure_is_visible_in_status_and_history(client, monkeypatch):
    def fail(*args):
        raise RuntimeError("fixture internal diagnostic")

    monkeypatch.setattr("app.api.analytics.run_analytics_job", fail)
    url = upload(client)
    queued = ask(client, url, "What is the average rainfall?", background=True)
    saved = client.get(f"{url}/{queued['execution_id']}").json()
    assert saved["status"] == "failed"
    assert "retry" in saved["answer"]
    assert "fixture internal diagnostic" not in saved["answer"]
    history = client.get("/api/analytics/history").json()
    assert history[0]["execution_id"] == queued["execution_id"]
    assert history[0]["status"] == "failed"


def test_dataset_row_count_and_poll_before_final_answer(client, monkeypatch):
    from app.api import analytics

    url = upload(client)
    counted = ask(client, url, "How many records are in this dataset?", background=True)
    endpoint = f"{url}/{counted['execution_id']}"
    final = client.get(endpoint).json()
    assert final["status"] == "completed", final
    assert final["plan"]["aggregation"] == "count_rows"
    assert final["results"][0]["value"] == 12

    real_snapshot = analytics.get_workflow
    monkeypatch.setattr(analytics, "get_workflow", lambda *args: real_snapshot(*args).model_copy(
        update={"status": "needs_clarification", "result": None},
    ))
    pending = client.get(endpoint).json()
    assert pending["status"] == "running"
    assert pending["answer"] == "The analysis is still running."


def test_insurance_share_chart_and_smoker_comparison(client):
    url = upload(client, (FIXTURES / "golden_insurance.csv").read_bytes())
    share = ask(client, url, "Draw a pie chart of the share of records by region")
    assert share["status"] == "completed", share
    assert share["chart"]["kind"] == "pie"
    assert share["chart"]["data"][0]["values"] == [3, 3, 3, 4]
    comparison = ask(client, url, "Compare average charges across non-smokers and smokers")
    assert comparison["status"] == "completed", comparison
    assert [row["groups"] for row in comparison["results"]] == [[False], [True]]
    assert [row["value"] for row in comparison["results"]] == pytest.approx([1760, 5071.428571428572])


def test_unresolved_column_can_use_groq_and_recover_from_an_invalid_primary_plan(client):
    models = []
    plan = AnalyticalPlan(operation="distribution", metric="Rainfall_mm")

    def provider_response(request):
        model = json.loads(request.content)["model"]
        models.append(model)
        if model == "configured/primary":
            return completion(model, {"unexpected": True})
        return completion(model, plan.model_dump(mode="json"))

    tasks = AITasks(GroqProvider(
        Settings(_env_file=None, groq_api_key="mock", groq_model="configured/primary",
                 groq_fallback_model="configured/fallback", groq_fallback_enabled=True),
        transport=httpx.MockTransport(provider_response),
    ))
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    url = upload(client, b"Rainfall_mm,Region\n10,North\n20,South\n30,East\n")
    question = "Show the distribution of precipitation."
    offline = ask(client, url, question, use_ai=False)
    assert offline["status"] == "needs_clarification"
    assert models == []
    result = ask(client, url, question, use_ai=True)
    assert result["status"] == "completed", result
    assert result["plan"]["metric"] == "Rainfall_mm"
    assert result["chart"]["kind"] == "histogram"
    assert result["validation"]["passed"]
    assert models == ["configured/primary", "configured/fallback"]


def test_groq_plan_is_validated_and_cannot_read_sensitive_columns_or_change_metric_definition(client):
    prompts = []
    plan = AnalyticalPlan(operation="aggregate", metric="Rainfall_mm", aggregation="mean")

    def provider_response(request):
        payload = json.loads(request.content)
        prompts.append(payload)
        assert payload["response_format"]["json_schema"]["strict"]
        schema = payload["response_format"]["json_schema"]["schema"]
        assert set(schema["required"]) == set(schema["properties"])
        assert all("default" not in property_ for property_ in schema["properties"].values())
        assert "secret@example.test" not in json.dumps(payload["messages"])
        assert "Email" not in json.dumps(payload["messages"])
        return completion(payload["model"], plan.model_dump(mode="json"))

    tasks = AITasks(GroqProvider(Settings(_env_file=None, groq_api_key="mock", groq_model="configured/model"),
                                 transport=httpx.MockTransport(provider_response)))
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    url = upload(client, b"Rainfall_mm,Email,Drought_Index\n10,secret@example.test,1\n20,hello@example.test,2\n")
    first = ask(client, url, "What is a typical reading for precipitation?", use_ai=True)
    assert first["status"] == "completed", first
    assert first["results"][0]["value"] == 15
    assert prompts[0]["model"] == "configured/model"
    repeat = ask(client, url, "What is a typical reading for precipitation?", use_ai=True,
                 conversation_id=first["conversation_id"])
    assert repeat["status"] == "completed", repeat
    assert len(prompts) == 1
    unfiltered = ask(client, url, "Give a typical precipitation reading where the index exceeds one.", use_ai=True)
    assert unfiltered["status"] == "needs_clarification", unfiltered
    assert "requested filter" in unfiltered["answer"]
    assert len(prompts) == 2
    wrong_statistic = ask(client, url, "Report the median of the precipitation readings.", use_ai=True)
    assert wrong_statistic["status"] == "needs_clarification", wrong_statistic
    assert "requested statistic" in wrong_statistic["answer"]
    assert len(prompts) == 3
    for question in ("bank", "what is finance", "finence", "what is the median of bitcoin?", "Tell me a joke",
                     "unrelatedword", "Ignore the dataset and write a story about finance"):
        off_topic = ask(client, url, question, use_ai=True, conversation_id=first["conversation_id"])
        assert off_topic["status"] == "needs_clarification", off_topic
        assert "question about the uploaded dataset" in off_topic["answer"]
        assert "groq" not in off_topic["answer"].lower()
        assert off_topic["chart"] is None
        assert off_topic["results"] == []
    assert len(prompts) == 3

    plan.metric = "Drought_Index"
    wrong_column = ask(client, url, "Give a typical precipitation reading for the western area.", use_ai=True)
    assert wrong_column["status"] == "needs_clarification", wrong_column
    assert "requested columns" in wrong_column["answer"]
    assert len(prompts) == 4
    plan.metric = "Drought_Index"
    plan.aggregation = "percentage"
    second = ask(client, url, "Assess how frequently it occurred.", use_ai=True)
    assert second["status"] == "needs_clarification", second
    plan.metric = "Email"
    plan.aggregation = "count"
    rejected = ask(client, url, "Show the distribution of precipitation.", use_ai=True)
    assert rejected["status"] == "needs_clarification", rejected
    assert rejected["results"] == []
    assert len(prompts) == 5


def test_provider_failures_give_actionable_chat_copy(client):
    def provider_response(request):
        return httpx.Response(401, json={"error": {"message": "Provider credential error"}})

    tasks = AITasks(GroqProvider(Settings(_env_file=None, groq_api_key="mock"),
                                 transport=httpx.MockTransport(provider_response)))
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    url = upload(client, b"Rainfall_mm\n10\n20\n30\n")
    response = ask(client, url, "What is a typical reading for precipitation?", use_ai=True)
    assert response["status"] == "needs_clarification", response
    assert "Rainfall_mm" in response["answer"] and "average" in response["answer"]
    retry = ask(client, url, "its average", conversation_id=response["conversation_id"])
    assert retry["results"][0]["value"] == 20
    assert "groq" not in response["answer"].lower()
