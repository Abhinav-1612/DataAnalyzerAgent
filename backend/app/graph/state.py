"""Serializable graph state and dependencies kept outside the checkpoints."""

from dataclasses import dataclass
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
    terminal_status: WorkflowStatus
    final_result: dict


@dataclass(frozen=True)
class WorkflowContext:
    db: Session
    storage_root: Path
    ai: AITasks
