"""Actual in-process node activity while durable graph writes are pending."""

from contextlib import contextmanager
from threading import Lock

from app.schemas.workflow import AgentEvent

_lock = Lock()
_running: dict[str, AgentEvent] = {}


@contextmanager
def running_agent(workflow_id: str, *, agent: str, task: str, started_at, retry_count: int):
    event = AgentEvent(agent=agent, task=task, status="running", started_at=started_at,
                       completed_at=None, retry_count=retry_count)
    with _lock:
        _running[workflow_id] = event
    try:
        yield
    finally:
        with _lock:
            if _running.get(workflow_id) is event:
                _running.pop(workflow_id, None)


def active_agent(workflow_id: str) -> AgentEvent | None:
    with _lock:
        return _running.get(workflow_id)


PENDING_NODES = {
    "supervise": ("supervisor", "route_request"),
    "profile": ("data_profiling", "inspect_dataset_quality"),
    "recommend_cleaning": ("data_cleaning", "recommend_operations"),
    "preview_cleaning": ("data_cleaning", "preview_operations"),
    "apply_cleaning": ("data_cleaning", "save_approved_version"),
    "semantic": ("semantic_analysis", "interpret_columns"),
    "plan_query": ("query_planning", "plan_analysis"),
    "execute": ("data_execution", "execute_allowlisted_plan"),
    "visualization": ("visualization", "build_plotly_spec"),
    "compose": ("supervisor", "compose_analytical_answer"),
    "critic": ("critic", "independently_verify_result"),
    "finalize": ("supervisor", "release_result"),
}
