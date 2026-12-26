"""Natural-language operations plugged into the existing workflow agents."""

from app.graph.state import WorkflowContext, WorkflowState
from app.schemas.analytics import AnalyticalPlan
from app.schemas.semantic import SemanticProfile
from app.services.analytics_planning import NeedsClarification, plan_analytics
from app.services.analytics_results import charts, summarize
from app.services.dataset_storage import dataset_artifact, get_dataset
from app.tools import natural_analytics as tools


def planning(state: WorkflowState, context: WorkflowContext):
    profile = SemanticProfile.model_validate(state["semantic_metadata"])
    context.db.rollback()
    prior = state.get("previous_analytics")
    plan, source = plan_analytics(state["user_question"], profile, prior,
                                  state.get("relevant_message_history", []), context.ai, state["use_ai"])
    updates: WorkflowState = {"analytical_plan": plan.model_dump(mode="json")}
    if plan.operation == "clarify":
        updates["terminal_status"] = "needs_clarification"
    return updates, {"operation": plan.operation, "source": source}, []


def _prepared(state: WorkflowState, context: WorkflowContext) -> tools.PreparedAnalytics:
    key = (state["workflow_id"], state["dataset_version"])
    cached = context.analysis_cache.get(key)
    if cached is not None:
        return cached
    dataset = get_dataset(context.db, state["dataset_id"])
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
    trace = charts(AnalyticalPlan.model_validate(state["analytical_plan"]), state["analytics_result"])
    return {"analytics_chart": trace}, {"chart_type": trace[0]["type"] if trace else None}, []


def critic(state: WorkflowState, context: WorkflowContext):
    prepared = _prepared(state, context)
    observed = state["analytics_result"]
    valid = tools.verify(prepared, observed)
    expected = charts(prepared.plan, observed) if state["visualize"] else []
    consistent = expected == state.get("analytics_chart", [])
    validation = {"passed": valid and consistent, "aggregation_checked": valid, "chart_checked": consistent}
    if not validation["passed"]:
        return {"terminal_status": "failed", "validation_result": validation}, validation, [{
            "agent": "critic", "code": "validation_failed",
            "message": "The analytical result failed independent validation.", "recoverable": False,
        }]
    selection = None
    plan = prepared.plan
    if plan.operation == "group_aggregate" and len(plan.group_by) == 1:
        values = [row["groups"][0] for row in observed["rows"]
                  if row["groups"][0] is not None and row["value"] is not None and row["observations"] > 0]
        if values:
            selection = {"column": plan.group_by[0], "values": values}
    return {"validation_result": validation, "analytics_selection": selection}, validation, []


def final_result(state: WorkflowState) -> dict:
    status = state.get("terminal_status", "completed")
    plan = AnalyticalPlan.model_validate(state["analytical_plan"]) if state.get("analytical_plan") else None
    if status == "needs_clarification":
        return {"answer": plan.clarification, "plan": plan.model_dump(mode="json")}
    if status == "failed" or not state.get("validation_result", {}).get("passed"):
        errors = state.get("errors", [])
        return {"answer": errors[-1]["message"] if errors else "The analysis could not be verified."}
    return {
        **summarize(plan, state["analytics_result"], state.get("analytics_chart", []), state.get("analytics_assumptions", [])),
        "plan": plan.model_dump(mode="json"),
    }
