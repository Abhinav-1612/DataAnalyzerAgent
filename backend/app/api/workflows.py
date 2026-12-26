"""Start, inspect, and resume dataset workflows."""

from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.datasets import OwnedDataset, get_storage_root
from app.database.session import get_db
from app.schemas.workflow import WorkflowRequest, WorkflowResume, WorkflowSnapshot
from app.services.ai_tasks import AITasks, get_ai_tasks
from app.services.workflows import WorkflowConflict, WorkflowNotFound, get_workflow, resume_workflow, start_workflow

router = APIRouter(prefix="/datasets/{dataset_id}/workflows", tags=["workflows"])
Database = Annotated[Session, Depends(get_db)]
Storage = Annotated[Path, Depends(get_storage_root)]
Tasks = Annotated[AITasks, Depends(get_ai_tasks)]


@router.post("", status_code=201, response_model=WorkflowSnapshot)
def start(dataset: OwnedDataset, request: WorkflowRequest, db: Database, root: Storage, ai: Tasks) -> WorkflowSnapshot:
    try:
        return start_workflow(dataset, db, root, ai, request)
    except WorkflowNotFound as error:
        raise HTTPException(404, str(error)) from None
    except WorkflowConflict as error:
        raise HTTPException(409, str(error)) from None


@router.get("/{workflow_id}", response_model=WorkflowSnapshot)
def status(dataset: OwnedDataset, workflow_id: UUID, db: Database, root: Storage) -> WorkflowSnapshot:
    try:
        return get_workflow(dataset, db, root, str(workflow_id))
    except WorkflowNotFound as error:
        raise HTTPException(404, str(error)) from None


@router.get("/{workflow_id}/activity")
def activity(dataset: OwnedDataset, workflow_id: UUID, db: Database, root: Storage) -> dict:
    try:
        snapshot = get_workflow(dataset, db, root, str(workflow_id))
    except WorkflowNotFound as error:
        raise HTTPException(404, str(error)) from None
    return {"status": snapshot.status, "agents": [
        event.model_dump(exclude={"inputs", "outputs"}) for event in snapshot.agents
    ]}


@router.post("/{workflow_id}/resume", response_model=WorkflowSnapshot)
def resume(
    dataset: OwnedDataset, workflow_id: UUID, request: WorkflowResume, db: Database, root: Storage, ai: Tasks,
) -> WorkflowSnapshot:
    try:
        return resume_workflow(dataset, db, root, ai, str(workflow_id), request)
    except WorkflowNotFound as error:
        raise HTTPException(404, str(error)) from None
    except WorkflowConflict as error:
        raise HTTPException(409, str(error)) from None
