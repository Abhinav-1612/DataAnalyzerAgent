"""Serializable graph state and dependencies kept outside the checkpoints."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import TypedDict

from sqlalchemy.orm import Session

from app.schemas.workflow import WorkflowStatus, WorkflowTask
from app.services.ai_tasks import AITasks


class WorkflowState(TypedDict, total=False):
    workflow_id: str
    task: WorkflowTask
    dataset_id: str
    dataset_version: int
    original_dataset_path: str
    cleaned_dataset_path: str
    dataset_profile: dict
    cleaning_plan: dict
    cleaning_preview: dict
    cleaning_history: list[dict]
    cleaning_recommendations: list[dict]
    cleaning_decision: str
    semantic_metadata: dict
    user_question: str
    analysis_plan: dict
    analytical_plan: dict
    descriptive_alternative: bool
    previous_analytics: dict
    analytics_result: dict
    analytics_chart: list[dict]
    analytics_figure: dict | None
    analytics_chart_note: str | None
    analytics_draft: dict
    analytics_assumptions: list[str]
    analytics_selection: dict | None
    execution_result: dict
    chart_specification: dict | None
    validation_result: dict
    conversation_id: int | None
    relevant_message_history: list[dict[str, str]]
    agent_execution_status: list[dict]
    errors: list[dict]
    use_ai: bool
    ai_cleaning: bool
    visualize: bool
    explain: bool
    preferred_visualization: str | None
    repair_target: str | None
    repair_history: list[str]
    terminal_status: WorkflowStatus
    final_result: dict


@dataclass(frozen=True)
class WorkflowContext:
    db: Session
    storage_root: Path
    ai: AITasks
    owner_id: int
    analysis_cache: dict = field(default_factory=dict)
