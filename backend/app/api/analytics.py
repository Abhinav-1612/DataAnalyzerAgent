"""Natural-language analytics with synchronous or recoverable background runs."""

from pathlib import Path
from datetime import timezone
import logging
from time import sleep
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import CurrentUser
from app.api.datasets import OwnedDataset, get_storage_root
from app.database.session import get_db
from app.models import AnalyticsJob, Dataset, WorkflowRun
from app.schemas.analytics import AnalyticsRequest, AnalyticsResponse
from app.schemas.workflow import WorkflowRequest, WorkflowSnapshot
from app.services.ai_tasks import AITasks, get_ai_tasks
from app.services.workflows import (
    WorkflowConflict, WorkflowNotFound, get_workflow, reserve_workflow, run_analytics_job, start_workflow,
    open_workflow_graph, _config,
)

router = APIRouter(prefix="/datasets/{dataset_id}/analytics", tags=["analytics"])
history_router = APIRouter(prefix="/analytics", tags=["analytics"])
logger = logging.getLogger(__name__)
Database = Annotated[Session, Depends(get_db)]
Storage = Annotated[Path, Depends(get_storage_root)]
Tasks = Annotated[AITasks, Depends(get_ai_tasks)]


@history_router.get("/history")
def history(
    db: Database, root: Storage, user: CurrentUser, dataset_id: UUID | None = None,
    conversation_id: Annotated[int | None, Query(gt=0)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[dict]:
    query = select(WorkflowRun, Dataset, AnalyticsJob).join(Dataset, Dataset.id == WorkflowRun.dataset_pk).outerjoin(
        AnalyticsJob, AnalyticsJob.workflow_id == WorkflowRun.id,
    ).where(WorkflowRun.task == "analytics", Dataset.owner_id == user.id)
    if dataset_id is not None:
        query = query.where(Dataset.dataset_id == str(dataset_id))
    if conversation_id is not None:
        query = query.where(WorkflowRun.conversation_id == conversation_id)
    rows = db.execute(query.order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc()).limit(limit)).all()
    groups = {}
    for run, dataset, job in rows:
        groups.setdefault(dataset.dataset_id, []).append((run, dataset, job))
    entries = {}
    for public_id, group in groups.items():
        try:
            with open_workflow_graph(root, public_id) as graph:
                for run, dataset, job in group:
                    state = graph.get_state(_config(run.id)).values
                    result = state.get("final_result") or {}
                    status = "failed" if job and job.failure else (state.get("terminal_status") if result else None)
                    status = status or ("running" if state else "queued")
                    created = run.created_at
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                    entries[run.id] = {
                        "execution_id": run.id, "dataset_id": public_id, "dataset_name": dataset.name,
                        "conversation_id": run.conversation_id, "created_at": created,
                        "question": state.get("user_question") or (job.request.get("question") if job else None),
                        "status": status,
                        "answer": result.get("answer") or (job.failure if job else None),
                    }
        except WorkflowNotFound:
            continue
    return [entries[run.id] for run, _, _ in rows if run.id in entries]


def _result(snapshot: WorkflowSnapshot) -> AnalyticsResponse:
    payload = snapshot.result or {"answer": "The analysis is still running."}
    status = snapshot.status if snapshot.result else "running"
    return AnalyticsResponse(
        execution_id=snapshot.workflow_id, dataset_id=snapshot.dataset_id, dataset_version=snapshot.dataset_version,
        conversation_id=snapshot.conversation_id, status=status, **payload,
    )


def _queued(run: WorkflowRun, dataset: Dataset, job: AnalyticsJob) -> AnalyticsResponse:
    return AnalyticsResponse(
        execution_id=run.id, dataset_id=dataset.dataset_id, dataset_version=job.dataset_version,
        conversation_id=run.conversation_id, status="failed" if job.failure else "queued",
        answer=job.failure or "The analysis is queued. Poll this execution ID for the result.",
    )


def _background(bind, dataset_pk: int, root: Path, ai: AITasks, execution_id: str) -> None:
    with Session(bind) as db:
        for attempt in range(3):
            try:
                dataset = db.get(Dataset, dataset_pk)
                if dataset is None:
                    return
                run_analytics_job(dataset, db, root, ai, execution_id)
                return
            except WorkflowConflict:
                db.rollback()
                if attempt < 2:
                    sleep(0.25 * (attempt + 1))
            except Exception as error:
                db.rollback()
                job = db.get(AnalyticsJob, execution_id)
                if job is not None and not job.failure:
                    job.failure = "The background analysis could not finish. Submit the question again to retry."
                    db.commit()
                logger.warning("Background analytics stopped (%s).", type(error).__name__)
                return


def _get_run(db: Session, dataset: Dataset, execution_id: UUID) -> WorkflowRun:
    run = db.get(WorkflowRun, str(execution_id))
    if run is None or run.dataset_pk != dataset.id or run.task != "analytics":
        raise HTTPException(404, "Analysis was not found for this dataset.")
    return run


def _read(dataset: Dataset, db: Session, root: Path, run: WorkflowRun) -> AnalyticsResponse:
    job = db.get(AnalyticsJob, run.id)
    if job is not None and job.failure:
        return _queued(run, dataset, job)
    snapshot = get_workflow(dataset, db, root, run.id)
    if job is not None and snapshot.status == "running" and not snapshot.agents:
        return _queued(run, dataset, job)
    return _result(snapshot)


@router.post("", response_model=AnalyticsResponse, responses={202: {"description": "Background analysis accepted"}})
def ask(
    dataset: OwnedDataset, request: AnalyticsRequest, response: Response, background: BackgroundTasks,
    db: Database, root: Storage, ai: Tasks,
) -> AnalyticsResponse:
    spec = WorkflowRequest(
        task="analytics", question=request.question, conversation_id=request.conversation_id, use_ai=request.use_ai,
        preferred_visualization=request.visualization, explain=request.review_interpretation and request.use_ai,
        visualize=request.visualization not in {"none", "table"},
    )
    try:
        if request.background:
            run = reserve_workflow(dataset, db, spec, background=True)
            job = db.get(AnalyticsJob, run.id)
            background.add_task(_background, db.get_bind(), dataset.id, root, ai, run.id)
            response.status_code = 202
            return _queued(run, dataset, job)
        return _result(start_workflow(dataset, db, root, ai, spec))
    except WorkflowNotFound as error:
        raise HTTPException(404, str(error)) from None
    except WorkflowConflict as error:
        raise HTTPException(409, str(error)) from None


@router.get("/{execution_id}", response_model=AnalyticsResponse)
def status(dataset: OwnedDataset, execution_id: UUID, db: Database, root: Storage) -> AnalyticsResponse:
    try:
        return _read(dataset, db, root, _get_run(db, dataset, execution_id))
    except WorkflowNotFound as error:
        raise HTTPException(404, str(error)) from None


@router.post("/{execution_id}/resume", response_model=AnalyticsResponse, status_code=202)
def resume(
    dataset: OwnedDataset, execution_id: UUID, response: Response, background: BackgroundTasks,
    db: Database, root: Storage, ai: Tasks,
) -> AnalyticsResponse:
    run = _get_run(db, dataset, execution_id)
    job = db.get(AnalyticsJob, run.id)
    if job is None:
        raise HTTPException(409, "Only background analyses can be requeued.")
    try:
        snapshot = _read(dataset, db, root, run)
    except WorkflowNotFound as error:
        raise HTTPException(404, str(error)) from None
    if snapshot.status not in {"queued", "running"}:
        response.status_code = 200
        return snapshot
    background.add_task(_background, db.get_bind(), dataset.id, root, ai, run.id)
    return _queued(run, dataset, job)
