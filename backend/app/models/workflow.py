"""Dataset workflow index and transactionally recorded cleaning receipt."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_pk: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"), index=True)
    task: Mapped[str] = mapped_column(String(24))
    cleaned_version: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AnalyticsJob(Base):
    """Input to restart a background analytics workflow after a process exit."""

    __tablename__ = "analytics_jobs"

    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflow_runs.id", ondelete="CASCADE"), primary_key=True)
    dataset_version: Mapped[int]
    request: Mapped[dict] = mapped_column(JSON)
    failure: Mapped[str | None] = mapped_column(String(255))
