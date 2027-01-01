"""Index and resume durable workflow threads for each dataset."""

from contextlib import contextmanager
import sqlite3
from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from langsmith import tracing_context
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.graph.state import WorkflowContext, WorkflowState
from app.graph.activity import PENDING_NODES, active_agent
from app.graph.workflow import compile_workflow
from app.models import AnalyticsJob, Conversation, Dataset, WorkflowRun
from app.schemas.workflow import AgentEvent, WorkflowRequest, WorkflowResume, WorkflowSnapshot
from app.services.ai_tasks import AITasks
from app.services.analytics_planning import asks_to_chart_result

class WorkflowNotFound(LookupError):
    pass


class WorkflowConflict(ValueError):
    pass


@contextmanager
def _writer_guard(path: Path):
    # Keep this lock separate from the saver database so LangGraph can commit
    # checkpoints while exclusive ownership of this workflow operation is held.
    guard = path.with_suffix(".lock.sqlite")
    if guard.resolve() != guard:
        raise WorkflowNotFound("The dataset workflow lock was not found.")
    connection = sqlite3.connect(guard, timeout=0.2)
    try:
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                raise WorkflowConflict("Another workflow request is running for this dataset.") from None
            raise
        yield
    finally:
        connection.close()


@contextmanager
def open_workflow_graph(root: Path, dataset_id: str, *, write: bool = False):
    path = root.resolve() / "datasets" / dataset_id / "workflows.sqlite"
    if not path.parent.is_dir() or path.resolve() != path:
        raise WorkflowNotFound("The dataset checkpoint directory was not found.")
    # The application closes the saver connection after each request, so a restart
    # simply reopens this file, including on Windows.
    if write:
        with _writer_guard(path), SqliteSaver.from_conn_string(str(path)) as saver:
            yield compile_workflow(saver)
    else:
        with SqliteSaver.from_conn_string(str(path)) as saver:
            yield compile_workflow(saver)


def _config(workflow_id: str) -> dict:
    return {"configurable": {"thread_id": workflow_id}, "recursion_limit": 24}


def _history(graph, db: Session, run: WorkflowRun, version: int, *, chart_request="") -> tuple[list[dict[str, str]], dict]:
    if run.conversation_id is None:
        return [], {}
    previous = db.scalars(
        select(WorkflowRun).where(
            WorkflowRun.conversation_id == run.conversation_id, WorkflowRun.id != run.id,
        ).order_by(WorkflowRun.created_at.desc()).limit(12)
    )
    turns = []
    recent_analytics = {}
    for entry in previous:
        state = graph.get_state(_config(entry.id)).values
        if not state or state.get("dataset_version") != version or not state.get("user_question"):
            continue
        if state.get("terminal_status") not in {"completed", "needs_clarification"}:
            continue
        advanced = state.get("analytical_plan")
        plan = advanced or state.get("analysis_plan", {})
        draft = state.get("analytics_draft") or {}
        if not plan and draft.get("result_kind"):
            if chart_request and not recent_analytics:
                recent_analytics = {"overview": True}
            turns.append([{"role": "user", "content": state["user_question"][:1000]},
                          {"role": "assistant", "content": draft["answer"][:500]}])
            continue
        if not plan:
            continue
        if advanced and not recent_analytics and state.get("terminal_status") == "completed":
            recent_analytics = {"plan": advanced, "selection": state.get("analytics_selection"),
                                "question": state["user_question"]}
        if plan.get("intent") == "clarify" or plan.get("operation") == "clarify":
            assistant = plan.get("clarification", "")
        else:
            columns = ", ".join(plan.get("group_by", []))
            metric = plan.get("metric") or plan.get("measure") or "rows"
            assistant = (f"Operation: {plan.get('operation')}. Previous aggregation: {plan.get('aggregation')}. "
                         f"Measure: {metric}. Groups: {columns or 'none'}. "
                         f"Comparison: {plan.get('comparison_metric', '')}. "
                         f"Filters: {plan.get('filters', [])}. Limit: {plan.get('limit')}.")
        if assistant:
            turns.append([{"role": "user", "content": state["user_question"][:1000]},
                          {"role": "assistant", "content": assistant[:1000]}])
        if len(turns) >= 4 and recent_analytics:
            break
    # Only a request for a prior analysis can look outside this conversation.
    if not recent_analytics and any(word in chart_request.casefold() for word in ("prior", "previous", "last", "analysis")):
        dataset_runs = db.scalars(select(WorkflowRun).where(
            WorkflowRun.dataset_pk == run.dataset_pk, WorkflowRun.task == "analytics",
            WorkflowRun.id != run.id, WorkflowRun.conversation_id != run.conversation_id,
        ).order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc()).limit(20))
        for entry in dataset_runs:
            state = graph.get_state(_config(entry.id)).values
            if (state.get("terminal_status") == "completed" and state.get("dataset_version") == version
                    and state.get("analytical_plan")):
                recent_analytics = {
                    "plan": state["analytical_plan"], "selection": state.get("analytics_selection"),
                    "question": state.get("user_question", ""), "from_dataset_history": True,
                }
                break
    return [message for pair in reversed(turns[:4]) for message in pair], recent_analytics


def _snapshot(graph, run: WorkflowRun, dataset: Dataset) -> WorkflowSnapshot:
    checkpoint = graph.get_state(_config(run.id))
    state = checkpoint.values
    pending = None
    status = state.get("terminal_status", "running")
    events = list(state.get("agent_execution_status", []))
    if checkpoint.interrupts:
        paused = checkpoint.interrupts[0]
        pending = {"interrupt_id": paused.id, **paused.value}
        status = "requires_selection" if pending["kind"] == "select_cleaning" else "requires_approval"
        events.append(AgentEvent(
            agent="data_cleaning", task=pending["kind"], status="waiting",
            started_at=pending["started_at"], completed_at=None, retry_count=0,
            inputs={"dataset_version": pending["dataset_version"]},
        ).model_dump(mode="json"))
    elif status == "running":
        current = active_agent(run.id)
        if current is not None:
            events.append(current.model_dump(mode="json"))
        else:
            for node in checkpoint.next:
                if node in PENDING_NODES:
                    agent, task = PENDING_NODES[node]
                    events.append(AgentEvent(agent=agent, task=task, status="pending", started_at=None,
                                             completed_at=None, retry_count=0).model_dump(mode="json"))
    validated = bool(state.get("validation_result", {}).get("passed")) and status == "completed"
    return WorkflowSnapshot(
        workflow_id=run.id, dataset_id=dataset.dataset_id, dataset_version=state.get("dataset_version", dataset.current_version),
        conversation_id=run.conversation_id, task=run.task, status=status, pending=pending, profile=state.get("dataset_profile"),
        cleaning_history=state.get("cleaning_history", []), semantic_metadata=state.get("semantic_metadata"),
        analysis_plan=state.get("analysis_plan"), execution_result=state.get("execution_result") if validated else None,
        chart=state.get("chart_specification") if validated else None, validation=state.get("validation_result"),
        result=state.get("final_result"), agents=events, errors=state.get("errors", []),
    )


def _lookup(db: Session, dataset: Dataset, workflow_id: str) -> WorkflowRun:
    run = db.get(WorkflowRun, workflow_id)
    if not run or run.dataset_pk != dataset.id:
        raise WorkflowNotFound("Workflow was not found for this dataset.")
    return run


def reserve_workflow(dataset: Dataset, db: Session, request: WorkflowRequest, *, background: bool = False) -> WorkflowRun:
    conversation_id = request.conversation_id
    if request.task in {"analyze", "analytics"}:
        if conversation_id is None:
            conversation = Conversation(dataset_id=dataset.id)
            db.add(conversation)
            db.flush()
            conversation_id = conversation.id
        else:
            conversation = db.get(Conversation, conversation_id)
            if conversation is None or conversation.dataset_id != dataset.id:
                raise WorkflowNotFound("Conversation was not found for this dataset.")
    run = WorkflowRun(id=str(uuid4()), dataset_pk=dataset.id, conversation_id=conversation_id, task=request.task)
    db.add(run)
    if background:
        db.flush()
        db.add(AnalyticsJob(workflow_id=run.id, dataset_version=dataset.current_version,
                            request=request.model_dump(mode="json")))
    db.commit()
    return run


def _invoke_initial(graph, dataset: Dataset, db: Session, root: Path, ai: AITasks,
                    request: WorkflowRequest, run: WorkflowRun) -> WorkflowSnapshot:
    history, previous = _history(
        graph, db, run, dataset.current_version,
        chart_request=request.question if request.task == "analytics" and asks_to_chart_result(request.question or "") else "",
    )
    state: WorkflowState = {
        "workflow_id": run.id, "task": request.task, "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.current_version, "original_dataset_path": dataset.original_file_reference,
        "cleaned_dataset_path": dataset.storage_path, "conversation_id": run.conversation_id,
        "user_question": (request.question or "").strip(), "use_ai": request.use_ai,
        "ai_cleaning": request.ai_cleaning, "visualize": request.visualize, "explain": request.explain,
        "preferred_visualization": request.preferred_visualization,
        "agent_execution_status": [], "errors": [],
        "relevant_message_history": history, "previous_analytics": previous,
    }
    if request.cleaning_plan is not None:
        state["cleaning_plan"] = request.cleaning_plan.model_dump(mode="json", exclude_none=True)
    if request.analysis_plan is not None:
        state["analysis_plan"] = request.analysis_plan.model_dump(mode="json")
    config = _config(run.id)
    with tracing_context(enabled=False):
        graph.invoke(state, config, context=WorkflowContext(db, root, ai, dataset.owner_id), durability="sync")
    return _snapshot(graph, run, dataset)


def start_workflow(dataset: Dataset, db: Session, root: Path, ai: AITasks, request: WorkflowRequest) -> WorkflowSnapshot:
    with open_workflow_graph(root, dataset.dataset_id, write=True) as graph:
        db.refresh(dataset)
        run = reserve_workflow(dataset, db, request)
        return _invoke_initial(graph, dataset, db, root, ai, request, run)


def run_analytics_job(dataset: Dataset, db: Session, root: Path, ai: AITasks, workflow_id: str) -> None:
    with open_workflow_graph(root, dataset.dataset_id, write=True) as graph:
        run = _lookup(db, dataset, workflow_id)
        job = db.get(AnalyticsJob, workflow_id)
        if job is None or job.failure:
            return
        checkpoint = graph.get_state(_config(run.id))
        if checkpoint.values.get("final_result"):
            return
        db.refresh(dataset)
        if dataset.current_version != job.dataset_version:
            job.failure = "The dataset changed before this job finished. Start a new analysis on its current version."
            db.commit()
            return
        if checkpoint.next:
            with tracing_context(enabled=False):
                graph.invoke(None, _config(run.id), context=WorkflowContext(db, root, ai, dataset.owner_id), durability="sync")
        elif not checkpoint.values:
            _invoke_initial(graph, dataset, db, root, ai, WorkflowRequest.model_validate(job.request), run)


def get_workflow(dataset: Dataset, db: Session, root: Path, workflow_id: str) -> WorkflowSnapshot:
    run = _lookup(db, dataset, workflow_id)
    with open_workflow_graph(root, dataset.dataset_id) as graph:
        return _snapshot(graph, run, dataset)


def resume_workflow(
    dataset: Dataset, db: Session, root: Path, ai: AITasks, workflow_id: str, request: WorkflowResume,
) -> WorkflowSnapshot:
    with open_workflow_graph(root, dataset.dataset_id, write=True) as graph:
        run = _lookup(db, dataset, workflow_id)
        config = _config(run.id)
        checkpoint = graph.get_state(config)
        if checkpoint.interrupts:
            pending = checkpoint.interrupts[0]
            actions = {"select", "skip"} if pending.value["kind"] == "select_cleaning" else {"approve", "reject"}
            if pending.id != request.interrupt_id or request.action not in actions:
                raise WorkflowConflict("The decision must match the current pending workflow request.")
            command = Command(resume=request.model_dump(mode="json", exclude_none=True))
        elif request.action == "continue" and checkpoint.next:
            command = None
        else:
            raise WorkflowConflict("This workflow has no matching pending step to resume.")
        with tracing_context(enabled=False):
            graph.invoke(command, config, context=WorkflowContext(db, root, ai, dataset.owner_id), durability="sync")
        return _snapshot(graph, run, dataset)
