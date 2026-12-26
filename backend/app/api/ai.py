"""Explicit opt-in AI endpoints and provider monitoring."""

from math import ceil
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
import pandas as pd
from sqlalchemy.orm import Session

from app.api.datasets import _get_or_404, get_storage_root
from app.core.llm.exceptions import LLMError
from app.core.llm.factory import get_llm_provider
from app.core.llm.schemas import LLMProvider, ProviderHealth, UsageRecord
from app.database.session import get_db
from app.schemas.ai import AICleaningRecommendation, DatasetAIResponse, SemanticDescriptionItem
from app.services.ai_tasks import AITasks, get_ai_tasks
from app.services.cleaning import recommend_cleaning
from app.services.dataset_storage import DatasetNotFoundError, dataset_artifact
from app.services.semantic_storage import SemanticVersionChanged, get_semantic_profile

router = APIRouter(tags=["AI provider"])
Database = Annotated[Session, Depends(get_db)]
Storage = Annotated[Path, Depends(get_storage_root)]
Provider = Annotated[LLMProvider, Depends(get_llm_provider)]
Tasks = Annotated[AITasks, Depends(get_ai_tasks)]


def _http_error(error: LLMError) -> HTTPException:
    status = {
        "rate_limited": 429, "daily_quota_exhausted": 429, "timeout": 504,
        "invalid_output": 502, "unsupported_request": 502, "context_limit": 422,
    }.get(error.code, 503)
    headers = {"Retry-After": str(ceil(error.retry_after))} if error.retry_after is not None else None
    return HTTPException(status, detail={"code": error.code, "message": str(error)}, headers=headers)


@router.get("/llm/health", response_model=ProviderHealth)
def provider_health(provider: Provider) -> ProviderHealth:
    return provider.health()


@router.get("/llm/usage", response_model=list[UsageRecord])
def provider_usage(provider: Provider) -> list[UsageRecord]:
    return provider.usage()


@router.post("/datasets/{dataset_id}/semantic-profile/interpret", response_model=DatasetAIResponse[SemanticDescriptionItem])
def interpret(dataset_id: UUID, db: Database, root: Storage, tasks: Tasks) -> DatasetAIResponse[SemanticDescriptionItem]:
    dataset = _get_or_404(db, dataset_id)
    try:
        profile = get_semantic_profile(db, dataset, root)
        db.rollback()
        return tasks.describe_columns(profile)
    except LLMError as error:
        raise _http_error(error) from None
    except DatasetNotFoundError:
        raise HTTPException(404, "Dataset storage was not found.") from None
    except SemanticVersionChanged as error:
        raise HTTPException(409, str(error)) from None


@router.post("/datasets/{dataset_id}/cleaning/ai-recommendations", response_model=DatasetAIResponse[AICleaningRecommendation])
def ai_cleaning(dataset_id: UUID, db: Database, root: Storage, tasks: Tasks) -> DatasetAIResponse[AICleaningRecommendation]:
    dataset = _get_or_404(db, dataset_id)
    try:
        artifact = dataset_artifact(dataset, root, dataset.storage_path)
        profile = get_semantic_profile(db, dataset, root)
        db.rollback()

        def load_recommendations() -> list[dict]:
            return recommend_cleaning(pd.read_parquet(artifact), limit=1)["recommendations"]

        return tasks.prioritize_cleaning(profile, load_recommendations)
    except LLMError as error:
        raise _http_error(error) from None
    except (DatasetNotFoundError, FileNotFoundError):
        raise HTTPException(404, "Dataset storage was not found.") from None
    except SemanticVersionChanged as error:
        raise HTTPException(409, str(error)) from None
