"""Read or regenerate the semantic analysis for a dataset version."""

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import Dataset, DatasetSemanticProfile
from app.schemas.semantic import SemanticProfile
from app.services.dataset_storage import read_current_dataframe
from app.services.semantic_analysis import analyze_semantics


class SemanticVersionChanged(ValueError):
    """The dataset changed while semantic analysis was running."""


def get_semantic_profile(db: Session, dataset: Dataset, root: Path, refresh: bool = False) -> SemanticProfile:
    dataset_id, version = dataset.dataset_id, dataset.current_version
    key = (dataset.id, version)
    if not refresh and (cached := db.get(DatasetSemanticProfile, key)) is not None:
        generated_at = cached.generated_at
        if generated_at.tzinfo is None:
            generated_at = generated_at.replace(tzinfo=timezone.utc)
        return SemanticProfile(
            dataset_id=dataset_id, dataset_version=version, generated_at=generated_at, **cached.analysis,
        )

    analysis = analyze_semantics(read_current_dataframe(dataset, root))
    generated_at = datetime.now(timezone.utc)
    payload = analysis.model_dump(mode="json")
    try:
        # Serialize competing cache writes and ensure the computed version is still current.
        current = db.execute(
            update(Dataset).where(Dataset.id == key[0], Dataset.current_version == version)
            .values(current_version=version).execution_options(synchronize_session=False)
        )
        if current.rowcount != 1:
            raise SemanticVersionChanged("The dataset changed during semantic analysis. Try again on the current version.")
        cached = db.get(DatasetSemanticProfile, key)
        if cached is None:
            cached = DatasetSemanticProfile(dataset_pk=key[0], dataset_version=version)
            db.add(cached)
        cached.generated_at = generated_at
        cached.analysis = payload
        db.commit()
    except Exception:
        db.rollback()
        raise
    return SemanticProfile(dataset_id=dataset_id, dataset_version=version, generated_at=generated_at, **payload)
