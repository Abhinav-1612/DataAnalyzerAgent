"""Read and persist cleaning versions without modifying the source artifacts."""

import hashlib
import json
import logging
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import pandas as pd
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Dataset, DatasetVersion
from app.schemas.cleaning import ApprovedCleaningPlan, CleaningPlan
from app.services.cleaning import execute_cleaning
from app.services.dataset_storage import dataset_artifact, read_current_dataframe
from app.services.ingestion import parquet_compatible
from app.services.profiling import profile_dataset

logger = logging.getLogger(__name__)


class CleaningConflict(ValueError):
    """The plan needs approval or was based on an outdated version."""


def _plan_result(dataset: Dataset, root: Path, plan: CleaningPlan):
    source = read_current_dataframe(dataset, root)
    original = None
    if plan.operations[0].action == "revert_original":
        if dataset.current_version == 1:
            original = source
        else:
            reference = f"datasets/{dataset.dataset_id}/normalized.parquet"
            original = pd.read_parquet(dataset_artifact(dataset, root, reference))
    return execute_cleaning(source, plan, original)


def _preview_token(dataset: Dataset, plan: CleaningPlan) -> str:
    content = {
        "dataset_id": dataset.dataset_id, "version": dataset.current_version,
        "operations": [operation.model_dump(mode="json", exclude_none=True) for operation in plan.operations],
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _has_changes(operations: list[dict]) -> bool:
    return any(op["affected_records"] != 0 or op["before_dtype"] != op["after_dtype"] for op in operations)


def preview_cleaning(dataset: Dataset, root: Path, plan: CleaningPlan) -> dict:
    result = _plan_result(dataset, root, plan)
    return {
        "dataset_id": dataset.dataset_id, "base_version": dataset.current_version,
        "preview_token": _preview_token(dataset, plan), "requires_approval": True,
        "has_changes": _has_changes(result.operations),
        "comparison": result.comparison, "operations": result.operations,
    }


def apply_cleaning(
    db: Session, dataset: Dataset, root: Path, plan: ApprovedCleaningPlan,
    *, on_save: Callable[[int], None] | None = None,
) -> dict:
    if not plan.approved:
        raise CleaningConflict("Explicit approval is required before applying cleaning operations.")
    if plan.preview_token != _preview_token(dataset, plan):
        raise CleaningConflict("The plan or dataset version changed. Preview it again before applying.")
    base_version = dataset.current_version
    next_version = base_version + 1
    result = _plan_result(dataset, root, plan)
    if not _has_changes(result.operations):
        raise CleaningConflict("This plan makes no changes. Review the preview and select a transformation.")

    frame = parquet_compatible(result.frame)
    profile = profile_dataset(frame, dataset.original_column_names)
    dataset_id = dataset.dataset_id
    directory = root.resolve() / "datasets" / dataset_id / "versions"
    if directory.resolve() != directory:
        raise CleaningConflict("The version storage directory is unavailable.")
    directory.mkdir(exist_ok=True)
    # A unique artifact name prevents competing requests from overwriting each other's output.
    path = directory / f"{next_version}-{uuid4().hex}.parquet"
    reference = path.relative_to(root.resolve()).as_posix()
    operations = [{key: value for key, value in op.items() if key not in {"before", "after"}} for op in result.operations]
    try:
        frame.to_parquet(path, index=False, engine="pyarrow")
        updated = db.execute(
            update(Dataset)
            .where(Dataset.id == dataset.id, Dataset.current_version == base_version)
            .values(current_version=next_version, storage_path=reference, row_count=len(frame), profile_json=profile)
            .execution_options(synchronize_session=False)
        )
        if not updated.rowcount:
            raise CleaningConflict("The dataset changed while cleaning. Preview it again before applying.")
        db.add(DatasetVersion(
            dataset_pk=dataset.id, version=next_version, parent_version=base_version, storage_path=reference,
            operations=operations, comparison=result.comparison,
        ))
        if on_save is not None:
            on_save(next_version)
        db.commit()
    except Exception:
        db.rollback()
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove uncommitted artifact %s", path.name)
        raise
    return {
        "dataset_id": dataset_id, "version": next_version, "parent_version": base_version,
        "operations": operations, "comparison": result.comparison,
    }


def cleaning_history(db: Session, dataset: Dataset) -> dict:
    versions = db.scalars(
        select(DatasetVersion).where(DatasetVersion.dataset_pk == dataset.id).order_by(DatasetVersion.version)
    )
    return {
        "dataset_id": dataset.dataset_id, "current_version": dataset.current_version,
        "versions": [
            {"version": 1, "parent_version": None, "created_at": dataset.created_at,
             "operations": [], "comparison": None},
            *[
                {"version": entry.version, "parent_version": entry.parent_version, "created_at": entry.created_at,
                 "operations": entry.operations, "comparison": entry.comparison}
                for entry in versions
            ],
        ],
    }
