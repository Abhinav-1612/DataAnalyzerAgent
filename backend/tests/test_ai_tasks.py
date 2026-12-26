from datetime import datetime, timezone
import json
from uuid import uuid4

import pandas as pd
import pytest

from app.core.llm.exceptions import LLMError
from app.schemas.semantic import SemanticProfile
from app.services.ai_tasks import AITasks
from app.services.semantic_analysis import analyze_semantics
from tests.test_groq_provider import completion, make_provider


@pytest.fixture
def profile() -> SemanticProfile:
    report = analyze_semantics(pd.DataFrame({
        "Region": ["A", "A", "B", "B"], "Rainfall": [1, 2, 3, 4],
        "Contact Email": ["private@example.test"] * 4,
    }))
    return SemanticProfile(
        dataset_id=uuid4(), dataset_version=1, generated_at=datetime.now(timezone.utc), **report.model_dump(),
    )


def test_query_plan_validates_column_and_aggregation_allowlists(profile):
    output = {
        "intent": "aggregate", "aggregation": "mean", "measure": "Rainfall", "group_by": ["Region"],
        "filters": [], "order": "descending", "limit": 10, "clarification": "",
    }

    def handler(request):
        payload = json.loads(request.content)
        assert "Contact Email" not in payload["messages"][-1]["content"]
        return completion(payload["model"], output)

    tasks = AITasks(make_provider(handler))
    assert tasks.plan_query("Compare average rainfall by region", profile).data.measure == "Rainfall"
    output["group_by"] = ["Contact Email"]
    with pytest.raises(LLMError, match="valid response"):
        tasks.plan_query("Compare average rainfall by region", profile)


def test_semantics_rejects_invented_columns_and_does_not_cache_failures(profile):
    calls = []

    def handler(request):
        payload = json.loads(request.content)
        calls.append(payload)
        column_id = "invented" if len(calls) == 1 else "c1"
        return completion(payload["model"], {"columns": [{"column_id": column_id, "description": "Possible dimension."}]})

    tasks = AITasks(make_provider(handler))
    with pytest.raises(LLMError) as caught:
        tasks.describe_columns(profile)
    assert caught.value.code == "invalid_output"
    assert len(tasks.describe_columns(profile).items) == 1
    assert tasks.describe_columns(profile).cached
    assert len(calls) == 2


def test_clarification_decisions_and_verified_explanation(profile):
    replies = {
        "Clarification": {"needed": True, "question": "Which time period?"},
        "AgentDecision": {"next_step": "inspect_profile"},
        "ResultExplanation": {"explanation": "The observed groups differ in rainfall.", "evidence_ids": ["fact1"]},
    }

    def handler(request):
        payload = json.loads(request.content)
        name = payload["response_format"]["json_schema"]["name"]
        return completion(payload["model"], replies[name])

    tasks = AITasks(make_provider(handler))
    assert tasks.clarify("Compare rainfall", profile).data.needed
    assert tasks.choose_next_step("Compare rainfall", profile_available=False).data.next_step == "inspect_profile"
    assert tasks.explain_verified_results("Compare rainfall", {"fact1": "Observed means: A=1.5, B=3.5"}).data.evidence_ids == ["fact1"]
    replies["ResultExplanation"]["evidence_ids"] = ["invented"]
    with pytest.raises(LLMError):
        tasks.explain_verified_results("Compare rainfall", {"fact1": "Observed means: A=1.5, B=3.5"})
