"""Persistent storage and lookup operations for uploaded datasets."""

from __future__ import annotations

import logging
import os
import re
import shutil
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

import pyarrow.parquet as pq
import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import AnalyticsJob, Conversation, Dataset, DatasetSemanticProfile, DatasetVersion, WorkflowRun
from app.services.ingestion import DatasetIngestionError, SUPPORTED_EXTENSIONS, load_dataset, parquet_compatible
from app.services.profiling import profile_dataset

logger = logging.getLogger(__name__)


class DatasetNotFoundError(LookupError):
    """A requested dataset ID does not exist."""


def sanitize_filename(filename: str) -> str:
    normalized = filename.replace("\\", "/")
    basename = PurePosixPath(normalized).name
    basename = re.sub(r'[\x00-\x1f\x7f<>:"|?*]', "_", basename).strip(" .")
    if not basename or basename in {".", ".."}:
        return "upload"
    if len(basename) > 240:
        suffix = Path(basename).suffix[:12]
        basename = f"{basename[: 240 - len(suffix)]}{suffix}"
    return basename


def create_dataset(
    staged_path: Path,
    original_filename: str,
    file_size_bytes: int,
    storage_root: Path,
    db: Session,
    *,
    owner_id: int,
) -> Dataset:
    safe_name = sanitize_filename(original_filename)
    extension = Path(safe_name).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise DatasetIngestionError("Only .csv and .xlsx files are supported.")

    dataframe, original_columns, normalized_columns = load_dataset(staged_path, extension)
    profile = profile_dataset(dataframe, original_columns)
    parquet_dataframe = parquet_compatible(dataframe)

    dataset_id = str(uuid.uuid4())
    datasets_root = (storage_root / "datasets").resolve()
    dataset_dir = (datasets_root / dataset_id).resolve()
    if datasets_root.parent != storage_root.resolve() or dataset_dir != datasets_root / dataset_id:
        raise RuntimeError("Generated dataset storage path escaped the configured storage directory.")

    original_dir = dataset_dir / "original"
    original_dir.mkdir(parents=True, exist_ok=False)
    original_path = original_dir / safe_name
    normalized_path = dataset_dir / "normalized.parquet"
    parquet_temp = dataset_dir / ".normalized.parquet.tmp"
    try:
        os.replace(staged_path, original_path)
        parquet_dataframe.to_parquet(parquet_temp, index=False, engine="pyarrow")
        os.replace(parquet_temp, normalized_path)

        dataset = Dataset(
            dataset_id=dataset_id,
            owner_id=owner_id,
            name=Path(safe_name).stem[:255] or "Untitled dataset",
            original_filename=safe_name,
            storage_path=str(normalized_path.relative_to(storage_root.resolve())),
            original_file_reference=str(original_path.relative_to(storage_root.resolve())),
            file_size_bytes=file_size_bytes,
            row_count=int(dataframe.shape[0]),
            column_count=int(dataframe.shape[1]),
            processing_status="ready",
            current_version=1,
            original_column_names=original_columns,
            normalized_column_names=normalized_columns,
            profile_json=profile,
        )
        db.add(dataset)
        db.commit()
    except Exception:
        db.rollback()
        shutil.rmtree(dataset_dir, ignore_errors=True)
        raise
    db.refresh(dataset)
    return dataset


def get_dataset(db: Session, dataset_id: str, owner_id: int) -> Dataset:
    if owner_id is None:
        raise DatasetNotFoundError(dataset_id)
    dataset = db.scalar(select(Dataset).where(Dataset.dataset_id == dataset_id, Dataset.owner_id == owner_id))
    if dataset is None:
        raise DatasetNotFoundError(dataset_id)
    return dataset


def list_datasets(db: Session, owner_id: int, offset: int, limit: int) -> list[Dataset]:
    return list(db.scalars(select(Dataset).where(Dataset.owner_id == owner_id)
                          .order_by(Dataset.created_at.desc(), Dataset.id.desc()).offset(offset).limit(limit)))


def dataset_artifact(dataset: Dataset, storage_root: Path, reference: str) -> Path:
    directory = storage_root.resolve() / "datasets" / dataset.dataset_id
    path = (storage_root / reference).resolve()
    if directory not in path.parents or not path.is_file():
        raise DatasetNotFoundError(dataset.dataset_id)
    return path


def read_current_dataframe(dataset: Dataset, storage_root: Path) -> pd.DataFrame:
    return pd.read_parquet(dataset_artifact(dataset, storage_root, dataset.storage_path))


def read_preview(dataset: Dataset, storage_root: Path, offset: int, limit: int) -> list[dict[str, Any]]:
    parquet_file = pq.ParquetFile(dataset_artifact(dataset, storage_root, dataset.storage_path))
    remaining_skip = offset
    rows: list[dict[str, Any]] = []
    for batch in parquet_file.iter_batches(batch_size=max(limit, 1000)):
        frame = batch.to_pandas()
        if remaining_skip >= len(frame):
            remaining_skip -= len(frame)
            continue
        if remaining_skip:
            frame = frame.iloc[remaining_skip:]
            remaining_skip = 0
        needed = limit - len(rows)
        rows.extend(frame.head(needed).to_dict(orient="records"))
        if len(rows) >= limit:
            break
    return rows


def delete_dataset(db: Session, dataset: Dataset, storage_root: Path) -> None:
    db.execute(delete(AnalyticsJob).where(AnalyticsJob.workflow_id.in_(
        select(WorkflowRun.id).where(WorkflowRun.dataset_pk == dataset.id),
    )))
    db.execute(delete(WorkflowRun).where(WorkflowRun.dataset_pk == dataset.id))
    db.query(Conversation).filter_by(dataset_id=dataset.id).update({Conversation.dataset_id: None})
    db.execute(delete(DatasetSemanticProfile).where(DatasetSemanticProfile.dataset_pk == dataset.id))
    db.execute(delete(DatasetVersion).where(DatasetVersion.dataset_pk == dataset.id))
    db.delete(dataset)
    db.commit()
    datasets_root = storage_root.resolve() / "datasets"
    dataset_dir = datasets_root / dataset.dataset_id
    if dataset_dir.resolve() == dataset_dir:
        try:
            shutil.rmtree(dataset_dir)
        except OSError:
            logger.exception("Dataset record deleted, but storage cleanup failed for %s", dataset.dataset_id)
