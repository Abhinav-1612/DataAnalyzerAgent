import json

import httpx
from sqlalchemy.exc import OperationalError

from app.api.ai import get_ai_tasks
from app.config import Settings
from app.core.llm.groq_provider import GroqProvider
from app.main import app
from app.services.ai_tasks import AITasks
from tests.test_datasets_api import FIXTURES, client
from tests.test_groq_provider import completion


def upload(client, data=None):
    source = data or (FIXTURES / "sample.csv").read_bytes()
    response = client.post("/api/datasets/upload", files={"file": ("sample.csv", source)})
    assert response.status_code == 201, response.text
    return f"/api/datasets/{response.json()['dataset_id']}"


def plan(**changes):
    return {
        "intent": "aggregate", "aggregation": "mean", "measure": "rainfall", "group_by": ["country"],
        "filters": [], "order": "descending", "limit": 10, "clarification": "", **changes,
    }


def start(client, base, **request):
    response = client.post(f"{base}/workflows", json=request)
    assert response.status_code == 201, response.text
    return response.json()


def resume(client, base, run, action, **extras):
    response = client.post(f"{base}/workflows/{run['workflow_id']}/resume", json={
        "action": action, "interrupt_id": run["pending"]["interrupt_id"], **extras,
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_prepare_pause_select_approve_resume_and_profile(client, tmp_path):
    base = upload(client)
    run = start(client, base, task="prepare", use_ai=False)
    assert run["status"] == "requires_selection", run
    assert run["profile"]["duplicate_row_count"] == 1
    assert run["pending"]["recommendations"]
    assert "sample_values" not in run["profile"]["columns"][0]
    workflow = f"{base}/workflows/{run['workflow_id']}"
    checkpoint_path = tmp_path / "storage" / "datasets" / run["dataset_id"] / "workflows.sqlite"
    assert checkpoint_path.is_file()
    assert client.get(workflow).json()["pending"]["interrupt_id"] == run["pending"]["interrupt_id"]
    selected = resume(client, base, run, "select", cleaning_plan={"operations": [{"action": "remove_duplicates"}]})
    assert selected["status"] == "requires_approval", selected
    assert selected["pending"]["preview"]["comparison"]["after"]["rows"] == 3
    assert client.get(base).json()["current_version"] == 1
    stale = client.post(f"{workflow}/resume", json={"action": "approve", "interrupt_id": run["pending"]["interrupt_id"]})
    assert stale.status_code == 409
    done = resume(client, base, selected, "approve")
    assert done["status"] == "completed", done
    assert done["dataset_version"] == 2
    assert done["profile"]["row_count"] == 3
    assert done["cleaning_history"][-1]["actions"] == ["remove_duplicates"]
    assert done["semantic_metadata"]["dataset_version"] == 2
    assert client.get(base).json()["current_version"] == 2
    assert client.post(f"{workflow}/resume", json={
        "action": "approve", "interrupt_id": selected["pending"]["interrupt_id"],
    }).status_code == 409
    assert {event["agent"] for event in done["agents"]} == {
        "supervisor", "data_profiling", "data_cleaning", "semantic_analysis",
    }
    assert client.delete(base).status_code == 204
    assert not checkpoint_path.exists()


def test_reject_cleaning_and_detect_stale_approval(client):
    base = upload(client)
    cleaning = {"operations": [{"action": "remove_duplicates"}]}
    run = start(client, base, task="prepare", cleaning_plan=cleaning, use_ai=False)
    assert run["status"] == "requires_approval", run
    rejected = resume(client, base, run, "reject")
    assert rejected["status"] == "completed", rejected
    assert rejected["result"]["cleaning_decision"] == "reject"
    assert rejected["dataset_version"] == 1
    run = start(client, base, task="prepare", cleaning_plan=cleaning, use_ai=False)
    preview = client.post(f"{base}/cleaning/preview", json=cleaning).json()
    applied = client.post(f"{base}/cleaning/apply", json={**cleaning, "approved": True, "preview_token": preview["preview_token"]})
    assert applied.status_code == 201
    failed = resume(client, base, run, "approve")
    assert failed["status"] == "failed", failed
    assert failed["errors"][0]["code"] == "version_conflict"
    assert client.get(base).json()["current_version"] == 2


def test_offline_analysis_executes_filters_and_validates_chart(client):
    base = upload(client)
    analysis = start(client, base, task="analyze", use_ai=False, analysis_plan=plan(
        filters=[{"column": "rainfall", "operator": "gte", "value": "2"}],
    ))
    assert analysis["status"] == "completed", analysis
    assert analysis["execution_result"]["matched_rows"] == 2
    assert analysis["execution_result"]["rows"] == [
        {"groups": ["C"], "value": 1000.0, "observations": 1},
        {"groups": ["B"], "value": 2.0, "observations": 1},
    ]
    assert analysis["chart"]["data"][0]["y"] == [1000.0, 2.0]
    assert analysis["validation"]["passed"]
    assert [item["agent"] for item in analysis["agents"]] == [
        "supervisor", "semantic_analysis", "query_planning", "data_execution", "visualization", "critic", "supervisor",
    ]
    assert all(item["started_at"] and item["completed_at"] for item in analysis["agents"])
    profile = start(client, base, task="profile")
    assert [item["agent"] for item in profile["agents"]] == ["supervisor", "data_profiling", "supervisor"]


def test_time_trend_boolean_rate_excludes_null_observations(client):
    base = upload(client, b"year,alert\n2021,yes\n2021,no\n2021,\n2020,yes\n2020,yes\n")
    trend = start(client, base, task="analyze", use_ai=False, analysis_plan=plan(
        aggregation="true_rate", measure="alert", group_by=["year"],
    ))
    assert trend["status"] == "completed", trend
    assert trend["execution_result"]["matched_rows"] == 5
    assert trend["execution_result"]["rows"] == [
        {"groups": [2020], "value": 1.0, "observations": 2},
        {"groups": [2021], "value": 0.5, "observations": 2},
    ]
    assert trend["chart"]["data"][0]["type"] == "scatter"
    assert trend["chart"]["data"][0]["x"] == [2020, 2021]


def test_mocked_groq_routes_real_analysis_and_reuses_conversation(client):
    requests = []

    def transport(request: httpx.Request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert payload["model"] == "mock/configured-model"
        assert payload["response_format"]["json_schema"]["strict"] is True
        if payload["response_format"]["json_schema"]["name"] == "SemanticDescriptions":
            return completion(payload["model"], {"columns": [{"column_id": "c1", "description": "Candidate measurement."}]})
        return completion(payload["model"], plan())

    provider = GroqProvider(
        Settings(_env_file=None, groq_api_key="mock-key", groq_model="mock/configured-model"),
        transport=httpx.MockTransport(transport),
    )
    tasks = AITasks(provider)
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    base = upload(client)
    semantic = start(client, base, task="semantic")
    assert semantic["status"] == "completed", semantic
    assert any(column["suggested_description"] for column in semantic["semantic_metadata"]["columns"])
    first = start(client, base, task="analyze", question="Compare average rainfall by country.")
    assert first["status"] == "completed", first
    assert first["agents"][2]["outputs"]["model"] == "mock/configured-model"
    followup = start(client, base, task="analyze", question="Repeat that comparison.", conversation_id=first["conversation_id"])
    assert followup["status"] == "completed", followup
    assert len(requests) == 3
    assert any("Previous aggregation" in message["content"] for message in requests[-1]["messages"])
    assert "sample_values" not in requests[-1]["messages"][-1]["content"]


def test_failed_validation_withholds_result_and_chart(client, monkeypatch):
    from app.agents import workflow_agents

    monkeypatch.setattr(workflow_agents, "verify_aggregation", lambda *_: False)
    base = upload(client)
    analysis = start(client, base, task="analyze", analysis_plan=plan(), use_ai=False)
    assert analysis["status"] == "failed", analysis
    assert analysis["execution_result"] is None and analysis["chart"] is None
    assert analysis["errors"][0]["code"] == "validation_failed"
    assert analysis["agents"][-2]["status"] == "failed"


def test_critic_rejects_a_chart_with_changed_values(client, monkeypatch):
    from app.agents import workflow_agents

    chart = workflow_agents.chart_spec

    def tampered(*args):
        spec = chart(*args)
        spec["data"][0]["y"][0] += 1
        return spec

    monkeypatch.setattr(workflow_agents, "chart_spec", tampered)
    result = start(client, upload(client), task="analyze", analysis_plan=plan(), use_ai=False)
    assert result["validation"] == {"passed": False, "aggregation_checked": True, "chart_checked": False}
    assert result["chart"] is None and result["execution_result"] is None


def test_agent_retries_temporary_lock_once(client, monkeypatch):
    from app.agents import workflow_agents

    fetch = workflow_agents.read_current_dataframe
    calls = 0

    def locked_once(*args):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OperationalError(None, None, RuntimeError("database is locked"))
        return fetch(*args)

    monkeypatch.setattr(workflow_agents, "read_current_dataframe", locked_once)
    run = start(client, upload(client), task="prepare", use_ai=False)
    assert run["status"] == "requires_selection", run
    assert [item["retry_count"] for item in run["agents"] if item["task"] == "recommend_operations"] == [1]


def test_missing_key_and_unsupported_plan_fail_safely(client):
    provider = GroqProvider(Settings(_env_file=None, groq_api_key=""), transport=httpx.MockTransport(
        lambda request: (_ for _ in ()).throw(AssertionError("A missing key must not send a request.")),
    ))
    tasks = AITasks(provider)
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    base = upload(client)
    no_key = start(client, base, task="analyze", question="What is the average rainfall?")
    assert no_key["status"] == "failed", no_key
    assert no_key["errors"][0]["code"] == "missing_api_key"
    invalid = start(client, base, task="analyze", use_ai=False, analysis_plan=plan(group_by=["not_a_column"]))
    assert invalid["status"] == "failed", invalid
    assert invalid["errors"][0]["code"] == "unsupported_analysis"
    assert client.get(f"{base}/profile").status_code == 200
