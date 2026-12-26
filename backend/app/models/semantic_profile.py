"""Persist computed semantic metadata for each dataset version."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class DatasetSemanticProfile(Base):
    __tablename__ = "dataset_semantic_profiles"

    dataset_pk: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), primary_key=True)
    dataset_version: Mapped[int] = mapped_column(primary_key=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    analysis: Mapped[dict] = mapped_column(JSON)
