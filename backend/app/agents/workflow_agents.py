"""The supervisor and specialized agents used by the shared StateGraph."""

from collections.abc import Callable
from datetime import datetime, timezone
from html import escape
from time import sleep

from langgraph.runtime import Runtime
from langgraph.types import interrupt
from sqlalchemy.exc import OperationalError

from app.core.llm.exceptions import LLMError
from app.agents import natural_analytics
from app.core.llm.schemas import ConversationTurn
from app.graph.state import WorkflowContext, WorkflowState
from app.graph.activity import running_agent
from app.models import WorkflowRun
from app.schemas.ai import QueryPlan
from app.schemas.cleaning import ApprovedCleaningPlan, CleaningPlan
from app.schemas.semantic import SemanticProfile
from app.schemas.workflow import AgentEvent, WorkflowIssue
from app.services.cleaning import CleaningError, recommend_cleaning
from app.services.cleaning_versions import CleaningConflict, apply_cleaning, cleaning_history, preview_cleaning
from app.services.dataset_storage import DatasetNotFoundError, dataset_artifact, get_dataset, read_current_dataframe
from app.services.profiling import profile_dataset
from app.services.semantic_storage import SemanticVersionChanged, get_semantic_profile
from app.tools.analytical_execution import AnalysisError, execute_aggregation, prepare_analysis, verify_aggregation

SUPERVISOR = "supervisor"
PROFILING = "data_profiling"
CLEANING = "data_cleaning"
SEMANTIC = "semantic_analysis"
PLANNER = "query_planning"
EXECUTION = "data_execution"
VISUALIZATION = "visualization"
CRITIC = "critic"


def now() -> datetime:
    return datetime.now(timezone.utc)


def issue(agent: str, code: str, message: str, recoverable: bool = False) -> dict:
    return WorkflowIssue(agent=agent, code=code, message=message, recoverable=recoverable).model_dump()


class AgentFailure(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _failure(agent: str, error: Exception) -> dict:
    if isinstance(error, (AgentFailure, LLMError)):
        return issue(agent, error.code, str(error))
    if isinstance(error, (CleaningConflict, SemanticVersionChanged)):
        return issue(agent, "version_conflict", "The cleaning plan or dataset version changed. Start a new workflow and review its preview.")
    if isinstance(error, (DatasetNotFoundError, FileNotFoundError)):
        return issue(agent, "artifact_unavailable", "A required dataset version or file was unavailable.")
    if isinstance(error, AnalysisError):
        return issue(agent, "unsupported_analysis", str(error))
    if isinstance(error, CleaningError):
        return issue(agent, "invalid_cleaning_plan", "The cleaning plan is incompatible with the current dataset. Review the selected columns and options.")
    return issue(agent, "agent_unavailable", "The agent could not complete this step.")


def traced(agent: str, task: str, action: Callable):
    """Persist safe event summaries. Retry only temporary SQLite lock errors."""
    def node(state: WorkflowState, runtime: Runtime[WorkflowContext]) -> WorkflowState:
        context = runtime.context
        started = now()
        retries = 0
        while True:
            try:
                with running_agent(state["workflow_id"], agent=agent, task=task, started_at=started, retry_count=retries):
                    updates, outputs, warnings = action(state, context)
                failed = False
                break
            except Exception as error:
                context.db.rollback()
                if isinstance(error, OperationalError) and retries == 0 and "database is locked" in str(error.orig).lower():
                    retries += 1
                    sleep(0.1)
                    continue
                failed = True
                warnings = [_failure(agent, error)]
                updates = {"terminal_status": "failed"}
                outputs = {}
                break
        event = AgentEvent(
            agent=agent, task=task,
            status="failed" if failed or updates.get("terminal_status") == "failed" else "degraded" if warnings else "completed",
            started_at=started, completed_at=now(), retry_count=retries,
            inputs={"dataset_version": state["dataset_version"]}, outputs=outputs,
            error=warnings[0]["code"] if warnings else None,
        )
        return {
            **updates, "errors": [*state.get("errors", []), *warnings],
            "agent_execution_status": [*state.get("agent_execution_status", []), event.model_dump(mode="json")],
        }
    return node


def _current(state: WorkflowState, context: WorkflowContext):
    dataset = get_dataset(context.db, state["dataset_id"], context.owner_id)
    if dataset.current_version != state["dataset_version"]:
        raise CleaningConflict("A newer dataset version is available.")
    return dataset


def _profile_summary(report: dict) -> dict:
    return {
        **{key: value for key, value in report.items() if key != "columns"},
        "columns": [
            {key: value for key, value in item.items() if key not in {"sample_values", "category_frequencies"}}
            for item in report.get("columns", [])
        ],
    }


def _history(context: WorkflowContext, dataset) -> list[dict]:
    entries = cleaning_history(context.db, dataset)["versions"]
    return [{
        "version": item["version"], "parent_version": item["parent_version"],
        "created_at": item["created_at"].isoformat(),
        "actions": [operation["action"] for operation in item["operations"]],
        "comparison": item["comparison"],
    } for item in entries[-10:]]


def supervise(state: WorkflowState, context: WorkflowContext):
    _current(state, context)
    return {}, {"route": state["task"]}, []


def profiling(state: WorkflowState, context: WorkflowContext):
    dataset = _current(state, context)
    report = dataset.profile_json
    if report is None:
        report = profile_dataset(read_current_dataframe(dataset, context.storage_root), dataset.original_column_names)
    summary = _profile_summary(report)
    return {"dataset_profile": summary}, {"rows": report["row_count"], "columns": report["column_count"]}, []


def cleaning_recommendations(state: WorkflowState, context: WorkflowContext):
    dataset = _current(state, context)
    report = recommend_cleaning(read_current_dataframe(dataset, context.storage_root), limit=1)
    recommendations = report["recommendations"]
    updates = {"cleaning_recommendations": recommendations[:20], "cleaning_history": _history(context, dataset)}
    outputs = {"recommendations": len(recommendations)}
    warnings = []
    if state.get("ai_cleaning"):
        profile = get_semantic_profile(context.db, dataset, context.storage_root)
        context.db.rollback()
        try:
            ranked = context.ai.prioritize_cleaning(profile, lambda: recommendations)
            if ranked.items:
                priorities = [item.recommendation.model_dump() for item in ranked.items]
                updates["cleaning_recommendations"] = (priorities + [
                    item for item in recommendations if item not in priorities
                ])[:20]
                outputs["model"] = ranked.model
        except LLMError as error:
            warnings.append(issue(CLEANING, error.code, str(error), recoverable=True))
    return updates, outputs, warnings


def _human_decision(state: WorkflowState, kind: str, payload: dict) -> dict:
    # This node may restart at the interrupt. It has no external side effects.
    started = datetime.fromisoformat(state["agent_execution_status"][-1]["completed_at"])
    answer = interrupt({"kind": kind, "dataset_version": state["dataset_version"], "started_at": started.isoformat(), **payload})
    decision = answer["action"]
    event = AgentEvent(
        agent=CLEANING, task=kind, status="completed", started_at=started, completed_at=now(),
        retry_count=0, inputs={"dataset_version": state["dataset_version"]}, outputs={"decision": decision},
    ).model_dump(mode="json")
    updates = {"cleaning_decision": decision, "agent_execution_status": [*state.get("agent_execution_status", []), event]}
    if decision == "select":
        updates["cleaning_plan"] = CleaningPlan.model_validate(answer["cleaning_plan"]).model_dump(mode="json", exclude_none=True)
    return updates


def select_cleaning(state: WorkflowState) -> WorkflowState:
    return _human_decision(state, "select_cleaning", {"recommendations": state["cleaning_recommendations"]})


def preview_selected_cleaning(state: WorkflowState, context: WorkflowContext):
    dataset = _current(state, context)
    preview = preview_cleaning(dataset, context.storage_root, CleaningPlan.model_validate(state["cleaning_plan"]))
    # Checkpoint changes and counts. Existing dataset preview APIs serve sample rows.
    preview["operations"] = [{key: value for key, value in item.items() if key not in {"before", "after"}}
                             for item in preview["operations"]]
    return {"cleaning_preview": preview}, {"operation_count": len(preview["operations"])}, []


def approve_cleaning(state: WorkflowState) -> WorkflowState:
    preview = {key: value for key, value in state["cleaning_preview"].items() if key != "preview_token"}
    return _human_decision(state, "approve_cleaning", {"preview": preview})


def execute_cleaning(state: WorkflowState, context: WorkflowContext):
    run = context.db.get(WorkflowRun, state["workflow_id"])
    dataset = get_dataset(context.db, state["dataset_id"], context.owner_id)
    if run.cleaned_version is None:
        if dataset.current_version != state["dataset_version"]:
            raise CleaningConflict("The approved preview is stale.")
        approved = ApprovedCleaningPlan.model_validate({
            **state["cleaning_plan"], "approved": True, "preview_token": state["cleaning_preview"]["preview_token"],
        })

        def record_version(version: int):
            run.cleaned_version = version

        result = apply_cleaning(context.db, dataset, context.storage_root, approved, on_save=record_version)
        version = result["version"]
    else:
        # A process can stop after the database commits but before LangGraph checkpoints this node.
        version = run.cleaned_version
    if dataset.current_version != version:
        raise CleaningConflict("The cleaned version is no longer current.")
    return {
        "dataset_version": version, "cleaned_dataset_path": dataset.storage_path,
        "dataset_profile": _profile_summary(dataset.profile_json or {}), "cleaning_history": _history(context, dataset),
    }, {"saved_version": version}, []


def semantic(state: WorkflowState, context: WorkflowContext):
    dataset = _current(state, context)
    profile = get_semantic_profile(context.db, dataset, context.storage_root)
    warnings = []
    outputs = {"columns": profile.column_count, "dimensions": len(profile.grouping_dimensions)}
    # Analytics uses the deterministic semantic profile in the planner; a separate LLM description is unnecessary.
    if state["task"] not in {"analyze", "analytics"} and state["use_ai"]:
        context.db.rollback()
        try:
            advisory = context.ai.describe_columns(profile)
            descriptions = {item.column_name: item.description for item in advisory.items}
            for column in profile.columns:
                column.suggested_description = descriptions.get(column.column_name)
            outputs["model"] = advisory.model
        except LLMError as error:
            warnings.append(issue(SEMANTIC, error.code, str(error), recoverable=True))
    return {"semantic_metadata": profile.model_dump(mode="json")}, outputs, warnings


def planning(state: WorkflowState, context: WorkflowContext):
    if state["task"] == "analytics":
        return natural_analytics.planning(state, context)
    if "analysis_plan" in state:
        plan = QueryPlan.model_validate(state["analysis_plan"])
        output = {"source": "explicit_plan"}
    else:
        profile = SemanticProfile.model_validate(state["semantic_metadata"])
        history = [ConversationTurn.model_validate(item) for item in state.get("relevant_message_history", [])]
        context.db.rollback()
        answer = context.ai.plan_query(state["user_question"], profile, history)
        plan = answer.data
        output = {"source": "groq", "model": answer.model, "fallback_reason": answer.fallback_reason}
    updates: WorkflowState = {"analysis_plan": plan.model_dump(mode="json")}
    if plan.intent == "clarify":
        if not plan.clarification.strip() or len(plan.clarification) > 280:
            raise AgentFailure("invalid_plan", "The plan did not include a valid clarification question.")
        updates["terminal_status"] = "needs_clarification"
    return updates, output, []


def _prepared(state: WorkflowState, context: WorkflowContext):
    dataset = get_dataset(context.db, state["dataset_id"], context.owner_id)
    path = dataset_artifact(dataset, context.storage_root, state["cleaned_dataset_path"])
    return prepare_analysis(
        path, SemanticProfile.model_validate(state["semantic_metadata"]), QueryPlan.model_validate(state["analysis_plan"]),
    )


def execution(state: WorkflowState, context: WorkflowContext):
    if state["task"] == "analytics":
        return natural_analytics.execution(state, context)
    result = execute_aggregation(_prepared(state, context))
    return {"execution_result": result}, {"matched_rows": result["matched_rows"], "result_rows": len(result["rows"])}, []


def chart_spec(result: dict, temporal_columns: list[str]) -> dict | None:
    rows = result["rows"]
    if not rows or any(row["value"] is not None and not isinstance(row["value"], (int, float)) for row in rows):
        return None
    if not any(row["value"] is not None for row in rows):
        return None
    groups = result["group_by"]
    title = escape(result["aggregation"] + (f" of {result['measure']}" if result["measure"] else ""))
    if not groups:
        return {"data": [{"type": "indicator", "mode": "number", "value": rows[0]["value"], "title": {"text": title}}], "layout": {}}
    time = len(groups) == 1 and groups[0] in temporal_columns
    if time:
        rows = sorted((row for row in rows if row["groups"][0] is not None), key=lambda row: row["groups"][0])
    if not rows or not any(row["value"] is not None for row in rows):
        return None
    labels = [row["groups"][0] if time else " | ".join(
        "(missing)" if item is None else escape(str(item)) for item in row["groups"]
    ) for row in rows]
    trace = {"type": "scatter" if time else "bar", "x": labels, "y": [row["value"] for row in rows]}
    if time:
        trace["mode"] = "lines+markers"
    return {"data": [trace], "layout": {"title": {"text": title}, "xaxis": {"title": {"text": escape(", ".join(groups))}}}}


def visualization(state: WorkflowState, context: WorkflowContext):
    if state["task"] == "analytics":
        return natural_analytics.visualization(state, context)
    spec = chart_spec(state["execution_result"], state["semantic_metadata"]["time_series_columns"])
    return {"chart_specification": spec}, {"chart_type": spec["data"][0]["type"] if spec else None}, []


def _verify_chart(state: WorkflowState, result: dict) -> bool:
    chart = state.get("chart_specification")
    if not state.get("visualize"):
        return chart is None
    groups = result["group_by"]
    timeline = len(groups) == 1 and groups[0] in state["semantic_metadata"]["time_series_columns"]
    rows = result["rows"]
    if any(row["value"] is not None and not isinstance(row["value"], (int, float)) for row in rows):
        return chart is None
    if timeline:
        rows = sorted((row for row in rows if row["groups"][0] is not None), key=lambda row: row["groups"][0])
    if not any(row["value"] is not None for row in rows):
        return chart is None
    if not chart or len(chart.get("data", [])) != 1:
        return False
    trace = chart["data"][0]
    if not groups:
        return trace.get("type") == "indicator" and trace.get("value") == rows[0]["value"]
    if trace.get("type") != ("scatter" if timeline else "bar"):
        return False
    if trace.get("y") != [row["value"] for row in rows]:
        return False
    x = trace.get("x", [])
    if len(x) != len(rows):
        return False
    for label, row in zip(x, rows, strict=True):
        expected = row["groups"][0] if timeline else " | ".join(
            "(missing)" if value is None else escape(str(value)) for value in row["groups"]
        )
        if label != expected:
            return False
    return True


def critic(state: WorkflowState, context: WorkflowContext):
    if state["task"] == "analytics":
        return natural_analytics.critic(state, context)
    result = state["execution_result"]
    numbers_match = verify_aggregation(_prepared(state, context), result)
    chart_matches = _verify_chart(state, result)
    validation = {"passed": numbers_match and chart_matches, "aggregation_checked": numbers_match, "chart_checked": chart_matches}
    if not validation["passed"]:
        return {"terminal_status": "failed", "validation_result": validation}, validation, [
            issue(CRITIC, "validation_failed", "The analytical result failed independent validation."),
        ]
    warnings = []
    if state.get("explain") and state.get("user_question"):
        facts = {"matched_rows": f"{result['matched_rows']} rows met all filters."}
        for i, row in enumerate(result["rows"][:4], start=1):
            if row["observations"] >= 2 and isinstance(row["value"], (int, float)):
                facts[f"result_{i}"] = f"The {result['aggregation']} was {row['value']} across {row['observations']} observations."
        context.db.rollback()
        try:
            advisory = context.ai.explain_verified_results(state["user_question"], facts)
            # Display only verified facts. The model selects evidence and cannot add numerical claims.
            validation["highlights"] = [facts[key] for key in advisory.data.evidence_ids]
            validation["reasoning_model"] = advisory.model
        except LLMError as error:
            warnings.append(issue(CRITIC, error.code, str(error), recoverable=True))
    return {"validation_result": validation}, validation, warnings


def finalize(state: WorkflowState, context: WorkflowContext):
    status = state.get("terminal_status", "completed")
    if state["task"] == "analytics":
        if status == "completed" and not state.get("validation_result", {}).get("passed"):
            status = "failed"
        result = natural_analytics.final_result({**state, "terminal_status": status})
        return {"terminal_status": status, "final_result": result}, {"status": status}, []
    if status == "failed":
        summary = "The workflow stopped. Review the recorded agent errors."
    elif status == "needs_clarification":
        summary = state["analysis_plan"]["clarification"]
    elif state["task"] == "prepare":
        summary = "The dataset is ready for analysis."
    elif state["task"] == "analyze":
        if not state.get("validation_result", {}).get("passed"):
            raise AgentFailure("validation_missing", "The result could not be released without deterministic validation.")
        count = state["execution_result"]["matched_rows"]
        summary = f"The validated plan matched {count} rows."
    else:
        summary = "The requested dataset inspection is complete."
    result = {"message": summary}
    if state["task"] == "prepare":
        result["cleaning_decision"] = state.get("cleaning_decision", "not_needed")
    return {"terminal_status": status, "final_result": result}, {"status": status}, []
