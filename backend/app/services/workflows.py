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
from app.graph.workflow import compile_workflow
from app.models import Conversation, Dataset, WorkflowRun
from app.schemas.workflow import AgentEvent, WorkflowRequest, WorkflowResume, WorkflowSnapshot
from app.services.ai_tasks import AITasks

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


def _history(graph, db: Session, run: WorkflowRun, version: int) -> list[dict[str, str]]:
    if run.conversation_id is None:
        return []
    previous = db.scalars(
        select(WorkflowRun).where(
            WorkflowRun.conversation_id == run.conversation_id, WorkflowRun.id != run.id,
        ).order_by(WorkflowRun.created_at.desc()).limit(6)
    )
    turns = []
    for entry in previous:
        state = graph.get_state(_config(entry.id)).values
        if not state or state.get("dataset_version") != version or not state.get("user_question"):
            continue
        if state.get("terminal_status") not in {"completed", "needs_clarification"}:
            continue
        plan = state.get("analysis_plan", {})
        if plan.get("intent") == "clarify":
            assistant = plan.get("clarification", "")
        else:
            columns = ", ".join(plan.get("group_by", []))
            assistant = f"Previous aggregation: {plan.get('aggregation')}. Measure: {plan.get('measure') or 'rows'}. Groups: {columns or 'none'}."
        if assistant:
            turns.append([{"role": "user", "content": state["user_question"][:1000]},
                          {"role": "assistant", "content": assistant[:1000]}])
        if len(turns) == 2:
            break
    return [message for pair in reversed(turns) for message in pair]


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


def start_workflow(dataset: Dataset, db: Session, root: Path, ai: AITasks, request: WorkflowRequest) -> WorkflowSnapshot:
    with open_workflow_graph(root, dataset.dataset_id, write=True) as graph:
        db.refresh(dataset)
        conversation_id = request.conversation_id
        if request.task == "analyze":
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
        db.commit()
        state: WorkflowState = {
            "workflow_id": run.id, "task": request.task, "dataset_id": dataset.dataset_id,
            "dataset_version": dataset.current_version, "original_dataset_path": dataset.original_file_reference,
            "cleaned_dataset_path": dataset.storage_path, "conversation_id": conversation_id,
            "user_question": (request.question or "").strip(), "use_ai": request.use_ai,
            "ai_cleaning": request.ai_cleaning, "visualize": request.visualize, "explain": request.explain,
            "agent_execution_status": [], "errors": [],
            "relevant_message_history": _history(graph, db, run, dataset.current_version),
        }
        if request.cleaning_plan is not None:
            state["cleaning_plan"] = request.cleaning_plan.model_dump(mode="json", exclude_none=True)
        if request.analysis_plan is not None:
            state["analysis_plan"] = request.analysis_plan.model_dump(mode="json")
        config = _config(run.id)
        with tracing_context(enabled=False):
            graph.invoke(state, config, context=WorkflowContext(db, root, ai), durability="sync")
        return _snapshot(graph, run, dataset)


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
            graph.invoke(command, config, context=WorkflowContext(db, root, ai), durability="sync")
        return _snapshot(graph, run, dataset)
