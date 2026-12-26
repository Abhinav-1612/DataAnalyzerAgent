"""Conditional LangGraph routes for preparation and analytical requests."""

from langgraph.graph import END, START, StateGraph

from app.agents import workflow_agents as agent
from app.agents import natural_analytics
from app.graph.state import WorkflowContext, WorkflowState


def _route(state: WorkflowState) -> str:
    return "finalize" if state.get("terminal_status") == "failed" else (
        "profile" if state["task"] in {"prepare", "profile"} else "semantic"
    )


def _profile_route(state: WorkflowState) -> str:
    return "recommend_cleaning" if state["task"] == "prepare" and "terminal_status" not in state else "finalize"


def _recommendation_route(state: WorkflowState) -> str:
    if "terminal_status" in state:
        return "finalize"
    if state.get("cleaning_plan"):
        return "preview_cleaning"
    return "select_cleaning" if state.get("cleaning_recommendations") else "semantic"


def _semantic_route(state: WorkflowState) -> str:
    return "plan_query" if state["task"] in {"analyze", "analytics"} and "terminal_status" not in state else "finalize"


def _execution_route(state: WorkflowState) -> str:
    if "terminal_status" in state:
        return "finalize"
    return "visualization" if state.get("visualize") else "compose" if state["task"] == "analytics" else "critic"


def _after_visualization(state: WorkflowState) -> str:
    if "terminal_status" in state:
        return "finalize"
    return "compose" if state["task"] == "analytics" else "critic"


def _after_critic(state: WorkflowState) -> str:
    if "terminal_status" not in state:
        if state.get("repair_target") == "visualization":
            return "visualization"
        if state.get("repair_target") == "explanation":
            return "compose"
    return "finalize"


def _unless_stopped(destination: str):
    def route(state: WorkflowState) -> str:
        return "finalize" if "terminal_status" in state else destination
    return route


def compile_workflow(checkpointer):
    graph = StateGraph(WorkflowState, context_schema=WorkflowContext)
    for name, role, task, method in (
        ("supervise", agent.SUPERVISOR, "route_request", agent.supervise),
        ("profile", agent.PROFILING, "inspect_dataset_quality", agent.profiling),
        ("recommend_cleaning", agent.CLEANING, "recommend_operations", agent.cleaning_recommendations),
        ("preview_cleaning", agent.CLEANING, "preview_operations", agent.preview_selected_cleaning),
        ("apply_cleaning", agent.CLEANING, "save_approved_version", agent.execute_cleaning),
        ("semantic", agent.SEMANTIC, "interpret_columns", agent.semantic),
        ("plan_query", agent.PLANNER, "plan_analysis", agent.planning),
        ("execute", agent.EXECUTION, "execute_allowlisted_plan", agent.execution),
        ("visualization", agent.VISUALIZATION, "build_plotly_spec", agent.visualization),
        ("compose", agent.SUPERVISOR, "compose_analytical_answer", natural_analytics.compose),
        ("critic", agent.CRITIC, "independently_verify_result", agent.critic),
        ("finalize", agent.SUPERVISOR, "release_result", agent.finalize),
    ):
        graph.add_node(name, agent.traced(role, task, method))
    graph.add_node("select_cleaning", agent.select_cleaning)
    graph.add_node("approve_cleaning", agent.approve_cleaning)
    graph.add_edge(START, "supervise")
    graph.add_conditional_edges("supervise", _route, ["profile", "semantic", "finalize"])
    graph.add_conditional_edges("profile", _profile_route, ["recommend_cleaning", "finalize"])
    graph.add_conditional_edges("recommend_cleaning", _recommendation_route,
                                ["preview_cleaning", "select_cleaning", "semantic", "finalize"])
    graph.add_conditional_edges(
        "select_cleaning", lambda state: "preview_cleaning" if state["cleaning_decision"] == "select" else "semantic",
        ["preview_cleaning", "semantic"],
    )
    graph.add_conditional_edges("preview_cleaning", _unless_stopped("approve_cleaning"), ["approve_cleaning", "finalize"])
    graph.add_conditional_edges(
        "approve_cleaning", lambda state: "apply_cleaning" if state["cleaning_decision"] == "approve" else "semantic",
        ["apply_cleaning", "semantic"],
    )
    graph.add_conditional_edges("apply_cleaning", _unless_stopped("semantic"), ["semantic", "finalize"])
    graph.add_conditional_edges("semantic", _semantic_route, ["plan_query", "finalize"])
    graph.add_conditional_edges("plan_query", _unless_stopped("execute"), ["execute", "finalize"])
    graph.add_conditional_edges("execute", _execution_route, ["visualization", "compose", "critic", "finalize"])
    graph.add_conditional_edges("visualization", _after_visualization, ["compose", "critic", "finalize"])
    graph.add_conditional_edges("compose", _unless_stopped("critic"), ["critic", "finalize"])
    graph.add_conditional_edges("critic", _after_critic, ["visualization", "compose", "finalize"])
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)
