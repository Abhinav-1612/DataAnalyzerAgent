"""Natural-language operations plugged into the existing workflow agents."""

from app.core.llm.exceptions import LLMError
from app.graph.state import WorkflowContext, WorkflowState
from app.schemas.analytics import AnalyticalPlan
from app.schemas.semantic import SemanticProfile
from app.services.analytics_planning import (
    NeedsClarification, asks_for_column_count, asks_for_column_names, asks_for_numeric_summary,
    asks_for_overview, describe_measure, plan_analytics, requested_chart,
)
from app.services.analytics_results import cohort_breakdown, summarize
from app.services.dataset_storage import dataset_artifact, get_dataset
from app.services.visualization import build_figure, select_encoding, verify_figure
from app.schemas.visualization import AnalyticsValidation
from app.tools import natural_analytics as tools

RETRY_LIMIT = 1
CHECKS = ("columns", "grouping", "aggregation", "filters", "missing_data", "denominators", "numerical_results",
          "chart_values", "explanation")


def planning(state: WorkflowState, context: WorkflowContext):
    profile = SemanticProfile.model_validate(state["semantic_metadata"])
    context.db.rollback()
    question = state["user_question"]
    column_count = asks_for_column_count(question)
    overview = asks_for_overview(question)
    if overview or column_count or asks_for_column_names(question):
        columns = [{"column": column.column_name, "data_type": column.data_type} for column in profile.columns]
        if len(columns) != profile.column_count or profile.dataset_version != state["dataset_version"]:
            raise ValueError("The column list does not match the current dataset profile.")
        noun = "column" if len(columns) == 1 else "columns"
        answer = f"This dataset has {len(columns)} {noun}."
        if overview:
            answer = f"This dataset has {profile.row_count:,} rows and {len(columns)} {noun}."
            for label, roles in (("Measures", {"numerical_measure"}), ("Groups", {"categorical_dimension", "boolean", "geographic_dimension"}),
                                 ("Time", {"date_time"})):
                names = [c.column_name for c in profile.columns if c.role in roles]
                if names:
                    answer += f" {label} include {', '.join(names[:5])}."
            if profile.relationships:
                left, right = profile.relationships[0].columns
                answer += f" You can explore the relationship between {left} and {right}."
        return {
            "terminal_status": "completed",
            "validation_result": _assessment({"columns": "passed"}, []),
            "analytics_draft": {
                "result_kind": "column_count" if column_count else "column_list",
                "answer": answer,
                "results": [] if column_count else columns,
            },
        }, {"operation": "list_columns", "source": "dataset_schema"}, []
    if asks_for_numeric_summary(question):
        dataset = get_dataset(context.db, state["dataset_id"], context.owner_id)
        path = dataset_artifact(dataset, context.storage_root, state["cleaned_dataset_path"])
        context.db.rollback()
        try:
            summary = tools.numerical_summary(path)
        except NeedsClarification as error:
            clarification = AnalyticalPlan(operation="clarify", clarification=str(error))
            return {"terminal_status": "needs_clarification", "analytical_plan": clarification.model_dump(mode="json")}, {
                "operation": "numeric_summary",
            }, []
        count = len(summary)
        return {
            "terminal_status": "completed",
            "validation_result": _assessment({"columns": "passed"}, []),
            "analytics_draft": {
                "result_kind": "numeric_summary",
                "answer": f"Numerical summary for {count} {'column' if count == 1 else 'columns'}." if count
                else "This dataset has no numerical columns to summarize.",
                "metric_definition": "Statistics use finite numeric values. Standard deviation uses the sample formula." if count else "",
                "results": summary,
            },
        }, {"operation": "numeric_summary", "source": "dataset_artifact"}, []
    prior = state.get("previous_analytics")
    dataset = get_dataset(context.db, state["dataset_id"], context.owner_id)
    if dataset.current_version != state["dataset_version"]:
        raise ValueError("The dataset version changed before query planning.")
    columns = (dataset.profile_json or {}).get("columns", [])
    context.db.rollback()
    plan, source = plan_analytics(state["user_question"], profile, prior,
                                  state.get("relevant_message_history", []), context.ai, state["use_ai"],
                                  columns, state.get("preferred_visualization"))
    named_chart = requested_chart(state["user_question"])
    preference = named_chart if named_chart != "auto" else state.get("preferred_visualization")
    if preference and preference != "auto":
        plan = plan.model_copy(update={"visualization": preference})
    updates: WorkflowState = {"analytical_plan": plan.model_dump(mode="json")}
    if source == "column_profile" and plan.operation == "distribution":
        updates["column_description"] = describe_measure(plan.metric, columns, profile)
    if preference and preference != "auto":
        updates["visualize"] = preference not in {"none", "table"}
    if plan.operation == "clarify":
        updates["terminal_status"] = "needs_clarification"
    return updates, {"operation": plan.operation, "source": source}, []


def _prepared(state: WorkflowState, context: WorkflowContext) -> tools.PreparedAnalytics:
    key = (state["workflow_id"], state["dataset_version"])
    cached = context.analysis_cache.get(key)
    if cached is not None:
        return cached
    dataset = get_dataset(context.db, state["dataset_id"], context.owner_id)
    path = dataset_artifact(dataset, context.storage_root, state["cleaned_dataset_path"])
    profile = SemanticProfile.model_validate(state["semantic_metadata"])
    plan = AnalyticalPlan.model_validate(state["analytical_plan"])
    previous = state.get("previous_analytics", {})
    prepared = tools.prepare(path, profile, plan, previous.get("selection"))
    context.analysis_cache[key] = prepared
    return prepared


def execution(state: WorkflowState, context: WorkflowContext):
    try:
        prepared = _prepared(state, context)
        result = tools.execute(prepared)
    except NeedsClarification as error:
        clarification = AnalyticalPlan(operation="clarify", clarification=str(error)[:500])
        return {"terminal_status": "needs_clarification", "analytical_plan": clarification.model_dump(mode="json")}, {
            "operation": "clarify",
        }, []
    return {"analytics_result": result, "analytics_assumptions": prepared.assumptions}, {
        "matched_rows": result["matched_rows"], "result_rows": len(result["rows"]),
    }, []


def visualization(state: WorkflowState, context: WorkflowContext):
    plan = AnalyticalPlan.model_validate(state["analytical_plan"])
    try:
        figure, note = build_figure(plan, state["analytics_result"], _preference(state))
    except (ValueError, TypeError, KeyError):
        figure, note = None, None
    return {"analytics_figure": figure, "analytics_chart_note": note}, {
        "chart_type": figure.get("kind") if isinstance(figure, dict) else None,
    }, []


def _preference(state: WorkflowState):
    if not state.get("visualize"):
        return "none"
    return "auto" if "visualization" in state.get("repair_history", []) else None


def _draft(plan: AnalyticalPlan, state: WorkflowState) -> dict:
    figure = state.get("analytics_figure")
    chart_kind = figure.get("kind") if isinstance(figure, dict) else None
    visible_plan = plan.model_copy(update={"visualization": "box" if chart_kind == "box" else (
        "histogram" if plan.visualization == "box" else plan.visualization
    )})
    draft = summarize(visible_plan, state["analytics_result"], figure.get("data", []) if isinstance(figure, dict) else [],
                      state.get("analytics_assumptions", []))
    if state.get("column_description"):
        draft["answer"] = state["column_description"] + " " + draft["answer"]
    if (state.get("previous_analytics") or {}).get("from_dataset_history"):
        draft["assumptions"].append("This chart request uses the latest completed analysis for this dataset version.")
    if state.get("analytics_chart_note"):
        draft["limitations"] = [*draft["limitations"], state["analytics_chart_note"]]
        draft["chart_note"] = state["analytics_chart_note"]
    elif not figure and state.get("visualize") and plan.visualization not in {"auto", "none", "table"}:
        draft["chart_note"] = "Choose a grouping column or ask for a distribution to plot more detail." if (
            plan.operation == "aggregate" and not plan.group_by and draft["results"]
        ) else "There are no suitable values to plot for the requested chart."
    if "visualization" in state.get("repair_history", []):
        draft["limitations"] = [*draft["limitations"], "The chart was rebuilt using automatic selection."]
    return draft


def compose(state: WorkflowState, context: WorkflowContext):
    plan = AnalyticalPlan.model_validate(state["analytical_plan"])
    draft = _draft(plan, state)
    return {"analytics_draft": draft}, {"result_rows": len(draft["results"])}, []


def _verified_rows(plan: AnalyticalPlan, observed: dict, draft: dict) -> bool:
    if plan.cohort_values and len(plan.group_by) == 2:
        return draft.get("results") == cohort_breakdown(observed)
    if plan.aggregation != "percentage":
        return draft.get("results") == observed["rows"]
    public_rows = draft.get("results", [])
    if len(public_rows) != len(observed["rows"]):
        return False
    for raw, released in zip(observed["rows"], public_rows, strict=True):
        n = raw["observations"]
        value = raw["value"]
        numerator = round(value * n) if n and value is not None else 0
        if released.get("groups") != raw["groups"] or released.get("observations") != n:
            return False
        if released.get("numerator") != numerator or released.get("denominator") != n or not 0 <= numerator <= n:
            return False
        if released.get("value") != (value * 100 if value is not None else None):
            return False
    return True


def _assessment(checks, history, failed=None, findings=()):
    return AnalyticsValidation(
        passed=failed is None and all(status == "passed" for status in checks.values()), checks=checks,
        retry_count=len(history), retry_limit=RETRY_LIMIT, failed_stage=failed,
        recovered_stages=list(history) if failed is None else [], findings=list(findings),
    ).model_dump(mode="json")


def _failure(state, checks, stage, message):
    history = state.get("repair_history", [])
    can_repair = stage in {"visualization", "explanation"} and len(history) < RETRY_LIMIT
    validation = _assessment(checks, history, stage, [message])
    change = {"validation_result": validation, "repair_target": stage if can_repair else None}
    if can_repair:
        change["repair_history"] = [*history, stage]
    else:
        change["terminal_status"] = "failed"
    return change, validation, [{"agent": "critic", "code": "validation_failed", "message": message, "recoverable": can_repair}]


def critic(state: WorkflowState, context: WorkflowContext):
    prepared = _prepared(state, context)
    plan = prepared.plan
    observed = state["analytics_result"]
    checks = dict.fromkeys(CHECKS, "not_run")
    checks["columns"] = "passed"
    if not tools.verify(prepared, observed):
        checks["numerical_results"] = "failed"
        return _failure(state, checks, "execution", "The execution result differs from the independent Pandas check.")
    checks.update(dict.fromkeys(CHECKS[1:7], "passed"))
    preference = _preference(state)
    encoding = select_encoding(plan, observed, preference)
    if (not verify_figure(plan, observed, state.get("analytics_figure"), preference)
            or state.get("analytics_chart_note") != (encoding.note if encoding else None)):
        checks["chart_values"] = "failed"
        return _failure(state, checks, "visualization", "The Plotly figure does not match the computed result.")
    checks["chart_values"] = "passed"
    draft = state.get("analytics_draft", {})
    if not _verified_rows(plan, observed, draft) or draft != _draft(plan, state):
        checks["explanation"] = "failed"
        return _failure(state, checks, "explanation", "The answer or supporting values do not match the verified result.")
    checks["explanation"] = "passed"
    findings = []
    warnings = []
    if state.get("explain"):
        facts = {"scope": f"{observed['matched_rows']} rows matched the analysis scope."}
        facts.update({f"finding_{i}": line for i, line in enumerate(draft["insights"][:4], 1)})
        try:
            review = context.ai.explain_verified_results(state["user_question"], facts)
            findings = list(dict.fromkeys(facts[key] for key in review.data.evidence_ids))
        except LLMError as error:
            warnings.append({"agent": "critic", "code": error.code, "message": str(error), "recoverable": True})
    validation = _assessment(checks, state.get("repair_history", []), findings=findings)
    selection = None
    if plan.operation == "group_aggregate" and len(plan.group_by) == 1:
        values = [row["groups"][0] for row in observed["rows"]
                  if row["groups"][0] is not None and row["value"] is not None and row["observations"] > 0]
        if values:
            selection = {"column": plan.group_by[0], "values": values}
    return {"validation_result": validation, "analytics_selection": selection, "repair_target": None}, validation, warnings


def final_result(state: WorkflowState) -> dict:
    status = state.get("terminal_status", "completed")
    plan = AnalyticalPlan.model_validate(state["analytical_plan"]) if state.get("analytical_plan") else None
    if status == "needs_clarification":
        return {"answer": plan.clarification, "plan": plan.model_dump(mode="json")}
    draft = state.get("analytics_draft", {})
    if status == "completed" and draft.get("result_kind") in {"column_list", "column_count", "numeric_summary"}:
        return draft
    if status == "failed" or not state.get("validation_result", {}).get("passed"):
        errors = state.get("errors", [])
        return {"answer": errors[-1]["message"] if errors else "The analysis could not be verified.",
                "validation": state.get("validation_result") or _assessment(dict.fromkeys(CHECKS, "not_run"), [], "execution")}
    return {
        **state["analytics_draft"], "chart": state.get("analytics_figure"),
        "plan": plan.model_dump(mode="json"), "validation": state["validation_result"],
    }
