"""Saved cleaning versions and their transformation logs."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, JSON, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class DatasetVersion(Base):
    __tablename__ = "dataset_versions"

    dataset_pk: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    parent_version: Mapped[int]
    storage_path: Mapped[str] = mapped_column(String(1024))
    operations: Mapped[list[dict]] = mapped_column(JSON)
    comparison: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
