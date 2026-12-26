"""Dataset cleaning recommendations, previews, and approved version changes."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.datasets import OwnedDataset, get_storage_root
from app.database.session import get_db
from app.schemas.cleaning import ApprovedCleaningPlan, CleaningPlan
from app.services.cleaning import CleaningError, recommend_cleaning
from app.services.cleaning_versions import (
    CleaningConflict, apply_cleaning, cleaning_history, preview_cleaning,
)
from app.services.dataset_storage import DatasetNotFoundError, read_current_dataframe

router = APIRouter(prefix="/datasets/{dataset_id}/cleaning", tags=["cleaning"])
Database = Annotated[Session, Depends(get_db)]
Storage = Annotated[Path, Depends(get_storage_root)]


@router.get("/recommendations")
def recommendations(dataset: OwnedDataset, root: Storage, limit: Annotated[int, Query(ge=1, le=50)] = 10):
    try:
        report = recommend_cleaning(read_current_dataframe(dataset, root), limit)
    except DatasetNotFoundError as error:
        raise HTTPException(404, "Dataset storage was not found.") from error
    return {"dataset_id": dataset.dataset_id, "base_version": dataset.current_version, **report}


@router.post("/preview")
def preview(dataset: OwnedDataset, plan: CleaningPlan, root: Storage):
    try:
        return preview_cleaning(dataset, root, plan)
    except CleaningError as error:
        raise HTTPException(422, str(error)) from error
    except DatasetNotFoundError as error:
        raise HTTPException(404, "Dataset storage was not found.") from error


@router.post("/apply", status_code=201)
def apply(dataset: OwnedDataset, plan: ApprovedCleaningPlan, db: Database, root: Storage):
    try:
        return apply_cleaning(db, dataset, root, plan)
    except CleaningError as error:
        raise HTTPException(422, str(error)) from error
    except CleaningConflict as error:
        raise HTTPException(409, str(error)) from error
    except DatasetNotFoundError as error:
        raise HTTPException(404, "Dataset storage was not found.") from error


@router.get("/history")
def history(dataset: OwnedDataset, db: Database):
    return cleaning_history(db, dataset)
