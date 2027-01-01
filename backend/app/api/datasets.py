"""Dataset upload, metadata, preview, profile, and deletion routes."""

from __future__ import annotations

import logging
import tempfile
from datetime import timezone
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.auth import CurrentUser
from app.config import settings
from app.database.session import get_db
from app.models import Dataset
from app.schemas.dataset import (
    DatasetMetadata,
    DatasetPreviewResponse,
    DatasetProfileResponse,
    DatasetUploadResponse,
)
from app.services.dataset_storage import (
    DatasetNotFoundError,
    create_dataset,
    delete_dataset,
    get_dataset,
    dataset_artifact,
    list_datasets,
    read_preview,
    sanitize_filename,
)
from app.services.ingestion import DatasetIngestionError, SUPPORTED_EXTENSIONS
from app.services.profiling import json_value
from app.services.gallery import warm_gallery

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/datasets", tags=["datasets"])


def get_storage_root() -> Path:
    return Path(settings.storage_dir).resolve()


def get_upload_limit() -> int:
    return settings.max_upload_size_bytes


def _metadata(dataset: Dataset) -> DatasetMetadata:
    uploaded_at = dataset.created_at
    if uploaded_at.tzinfo is None:
        uploaded_at = uploaded_at.replace(tzinfo=timezone.utc)
    return DatasetMetadata(
        dataset_id=dataset.dataset_id,
        name=dataset.name,
        original_filename=dataset.original_filename,
        uploaded_at=uploaded_at,
        row_count=dataset.row_count or 0,
        column_count=dataset.column_count or 0,
        file_size_bytes=dataset.file_size_bytes,
        processing_status=dataset.processing_status,
        current_version=dataset.current_version,
        original_column_names=dataset.original_column_names or [],
        normalized_column_names=dataset.normalized_column_names or [],
    )


def owned_dataset(dataset_id: UUID, db: Annotated[Session, Depends(get_db)], user: CurrentUser) -> Dataset:
    try:
        return get_dataset(db, str(dataset_id), user.id)
    except DatasetNotFoundError as error:
        raise HTTPException(status_code=404, detail="Dataset not found.") from error


OwnedDataset = Annotated[Dataset, Depends(owned_dataset)]


@router.post("/upload", response_model=DatasetUploadResponse, status_code=status.HTTP_201_CREATED)
def upload_dataset(
    background: BackgroundTasks,
    file: Annotated[UploadFile, File(...)],
    db: Annotated[Session, Depends(get_db)],
    storage_root: Annotated[Path, Depends(get_storage_root)],
    max_upload_bytes: Annotated[int, Depends(get_upload_limit)],
    user: CurrentUser,
) -> DatasetUploadResponse:
    original_filename = sanitize_filename(file.filename or "")
    extension = Path(original_filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only .csv and .xlsx files are supported.")

    staging_dir = storage_root / ".staging"
    if staging_dir.resolve() != staging_dir:
        raise HTTPException(503, "Upload storage is unavailable.")
    staging_dir.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    total_size = 0
    try:
        with tempfile.NamedTemporaryFile(prefix="upload-", suffix=extension, dir=staging_dir, delete=False) as temp_file:
            temporary_path = Path(temp_file.name)
            while chunk := file.file.read(1024 * 1024):
                total_size += len(chunk)
                if total_size > max_upload_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Upload exceeds the configured limit of {max_upload_bytes} bytes.",
                    )
                temp_file.write(chunk)

        if total_size == 0:
            raise HTTPException(status_code=422, detail="The uploaded file is empty.")

        try:
            dataset = create_dataset(temporary_path, original_filename, total_size, storage_root, db, owner_id=user.id)
        except DatasetIngestionError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except Exception as error:
            logger.error("Dataset upload failed (%s).", type(error).__name__)
            raise HTTPException(status_code=500, detail="Unable to store and profile the uploaded dataset.") from error

        background.add_task(warm_gallery, db.get_bind(), dataset.id, dataset.current_version, storage_root)
        return DatasetUploadResponse(**_metadata(dataset).model_dump(), profile=dataset.profile_json or {})
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink(missing_ok=True)


@router.get("", response_model=list[DatasetMetadata])
def get_datasets(
    db: Annotated[Session, Depends(get_db)],
    user: CurrentUser,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
) -> list[DatasetMetadata]:
    return [_metadata(dataset) for dataset in list_datasets(db, user.id, offset, limit)]


@router.get("/upload-policy")
def upload_policy(_: CurrentUser) -> dict:
    return {"max_size_bytes": settings.max_upload_size_bytes, "extensions": sorted(SUPPORTED_EXTENSIONS)}


@router.get("/{dataset_id}", response_model=DatasetMetadata)
def get_dataset_metadata(dataset: OwnedDataset) -> DatasetMetadata:
    return _metadata(dataset)


@router.get("/{dataset_id}/preview", response_model=DatasetPreviewResponse)
def preview_dataset(
    dataset: OwnedDataset,
    storage_root: Annotated[Path, Depends(get_storage_root)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    search: Annotated[str, Query(max_length=200)] = "",
) -> DatasetPreviewResponse:
    try:
        total = dataset.row_count or 0
        if search.strip():
            import duckdb
            path = dataset_artifact(dataset, storage_root, dataset.storage_path)
            quoted = ['"' + n.replace('"', '""') + '"' for n in dataset.normalized_column_names]
            predicate = " OR ".join(f"contains(lower(CAST({name} AS VARCHAR)), lower(?))" for name in quoted)
            args = [str(path), *([search.strip()] * len(quoted))]
            source = " FROM read_parquet(?) WHERE " + predicate
            with duckdb.connect(config={"threads": 1}) as connection:
                total = connection.execute("SELECT count(*)" + source, args).fetchone()[0]
                values = connection.execute("SELECT *" + source + " LIMIT ? OFFSET ?", [*args,limit,offset]).fetchall()
                rows = [dict(zip(dataset.normalized_column_names,row)) for row in values]
        else:
            rows = read_preview(dataset, storage_root, offset, limit)
    except DatasetNotFoundError as error:
        raise HTTPException(status_code=404, detail="Dataset storage was not found.") from error
    data = [{key: json_value(value) for key, value in row.items()} for row in rows]
    return DatasetPreviewResponse(
        dataset_id=dataset.dataset_id,
        columns=dataset.normalized_column_names or [],
        offset=offset,
        limit=limit,
        returned_rows=len(data),
        total_rows=total,
        data=data,
    )


@router.get("/{dataset_id}/profile", response_model=DatasetProfileResponse)
def profile_dataset_endpoint(dataset: OwnedDataset) -> DatasetProfileResponse:
    if not dataset.profile_json:
        raise HTTPException(status_code=409, detail="Dataset profile is not available.")
    return DatasetProfileResponse(dataset_id=dataset.dataset_id, profile=dataset.profile_json)


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_dataset(
    dataset: OwnedDataset,
    db: Annotated[Session, Depends(get_db)],
    storage_root: Annotated[Path, Depends(get_storage_root)],
) -> None:
    delete_dataset(db, dataset, storage_root)
