"""Dataset API response schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class DatasetMetadata(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    dataset_id: str
    name: str
    original_filename: str
    uploaded_at: datetime
    row_count: int
    column_count: int
    file_size_bytes: int
    processing_status: str
    current_version: int
    original_column_names: list[str]
    normalized_column_names: list[str]


class DatasetUploadResponse(DatasetMetadata):
    profile: dict[str, Any]


class DatasetProfileResponse(BaseModel):
    dataset_id: str
    profile: dict[str, Any]


class DatasetPreviewResponse(BaseModel):
    dataset_id: str
    columns: list[str]
    offset: int
    limit: int
    returned_rows: int
    total_rows: int
    data: list[dict[str, Any]]
