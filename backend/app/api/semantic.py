"""Version-aware semantic profiles and dataset-specific questions."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.datasets import OwnedDataset, get_storage_root
from app.database.session import get_db
from app.models import Dataset
from app.schemas.semantic import SemanticProfile, SuggestedQuestionsResponse
from app.services.dataset_storage import DatasetNotFoundError
from app.services.semantic_storage import SemanticVersionChanged, get_semantic_profile

router = APIRouter(prefix="/datasets/{dataset_id}", tags=["semantic"])
Database = Annotated[Session, Depends(get_db)]
Storage = Annotated[Path, Depends(get_storage_root)]


def _read_profile(dataset: Dataset, db: Session, root: Path, *, refresh: bool = False) -> SemanticProfile:
    try:
        return get_semantic_profile(db, dataset, root, refresh=refresh)
    except DatasetNotFoundError as error:
        raise HTTPException(404, "Dataset storage was not found.") from error
    except SemanticVersionChanged as error:
        raise HTTPException(409, str(error)) from error


@router.get("/semantic-profile", response_model=SemanticProfile)
def semantic_profile(dataset: OwnedDataset, db: Database, root: Storage) -> SemanticProfile:
    return _read_profile(dataset, db, root)


@router.get("/suggested-questions", response_model=SuggestedQuestionsResponse)
def suggested_questions(dataset: OwnedDataset, db: Database, root: Storage) -> SuggestedQuestionsResponse:
    profile = _read_profile(dataset, db, root)
    return SuggestedQuestionsResponse(
        dataset_id=profile.dataset_id, dataset_version=profile.dataset_version,
        suggested_questions=profile.suggested_questions,
    )


@router.post("/semantic-profile/refresh", response_model=SemanticProfile)
def refresh_semantic_profile(dataset: OwnedDataset, db: Database, root: Storage) -> SemanticProfile:
    return _read_profile(dataset, db, root, refresh=True)
