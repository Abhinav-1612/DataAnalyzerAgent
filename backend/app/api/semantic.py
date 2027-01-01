"""Version-aware semantic profiles and dataset-specific questions."""

from pathlib import Path
import json
from uuid import uuid4, UUID
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.datasets import OwnedDataset, get_storage_root
from app.database.session import get_db
from app.models import Dataset
from app.schemas.semantic import SemanticProfile, SuggestedQuestionsResponse
from app.services.dataset_storage import DatasetNotFoundError
from app.services.semantic_storage import SemanticVersionChanged, get_semantic_profile
from app.services.dataset_storage import dataset_artifact
from app.services.visualization_planner import candidates
from app.services.gallery import publish, render
from pydantic import BaseModel, Field
from app.services.analytics_planning import NeedsClarification, public_columns
from app.schemas.analytics import AnalyticalPlan

router = APIRouter(prefix="/datasets/{dataset_id}", tags=["semantic"])
Database = Annotated[Session, Depends(get_db)]
Storage = Annotated[Path, Depends(get_storage_root)]


class Bookmark(BaseModel):
    key: str = Field(pattern="^[a-f0-9]{64}$")
    title: str = Field(min_length=1, max_length=160)
    x_label: str = Field(default="", max_length=160)
    y_label: str = Field(default="", max_length=160)
    legend: bool = True


def _folder(dataset, root):
    return root / "datasets" / dataset.dataset_id / "gallery"


@router.post("/visualizations/{version}/save", status_code=201)
def save_chart(version: int, bookmark: Bookmark, dataset: OwnedDataset, root: Storage):
    directory = _folder(dataset, root)
    if not (directory / f"v{version}" / f"{bookmark.key}.json").is_file():
        raise HTTPException(404, "Chart snapshot not found.")
    item = dict(id=str(uuid4()), version=version, **bookmark.model_dump())
    publish(directory / "saved" / (item["id"] + ".json"), item)
    return item


@router.get("/visualizations/saved")
def saved_charts(dataset: OwnedDataset, root: Storage):
    return [json.loads(path.read_text(encoding="utf-8")) for path in (_folder(dataset, root) / "saved").glob("*.json")]


@router.get("/visualizations/saved/{bookmark_id}")
def open_saved(bookmark_id: UUID, dataset: OwnedDataset, root: Storage):
    directory = _folder(dataset, root)
    file = directory / "saved" / f"{bookmark_id}.json"
    if not file.is_file():
        raise HTTPException(404, "Saved chart not found.")
    bookmark = json.loads(file.read_text(encoding="utf-8"))
    snapshot = directory / f"v{bookmark['version']}" / (bookmark["key"] + ".json")
    return {"snapshot": json.loads(snapshot.read_text(encoding="utf-8")), "bookmark": bookmark}


@router.get("/visualizations")
def gallery(dataset: OwnedDataset, db: Database, root: Storage):
    profile = _read_profile(dataset, db, root)
    return {"version": profile.dataset_version, "candidates": candidates(profile,(dataset.profile_json or {}).get("columns", [])),
            "fields": {n: c.role for n, c in public_columns(profile).items()}}


@router.post("/visualizations/{version}/render")
def render_chart(version: int, plan: AnalyticalPlan, dataset: OwnedDataset, db: Database, root: Storage):
    reference = dataset.storage_path
    profile = _read_profile(dataset, db, root)
    if version != profile.dataset_version or dataset.storage_path != reference:
        raise HTTPException(409, "The dataset version changed. Reload the gallery.")
    path = dataset_artifact(dataset, root, reference)
    try:
        return render(path, profile, plan, root / "datasets" / str(profile.dataset_id) / "gallery")
    except (NeedsClarification, ValueError) as error:
        raise HTTPException(422, str(error)) from error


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
