"""Requests and public snapshots for the LangGraph workflows."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.ai import QueryPlan
from app.schemas.cleaning import CleaningPlan
from app.schemas.visualization import ChartPreference

WorkflowTask = Literal["prepare", "profile", "semantic", "analyze", "analytics"]
WorkflowStatus = Literal["running", "requires_selection", "requires_approval", "needs_clarification", "completed", "failed"]


class WorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: WorkflowTask
    question: str | None = Field(default=None, min_length=1, max_length=1000)
    conversation_id: int | None = Field(default=None, gt=0)
    cleaning_plan: CleaningPlan | None = None
    analysis_plan: QueryPlan | None = None
    use_ai: bool = True
    ai_cleaning: bool = False
    visualize: bool = True
    explain: bool = False
    preferred_visualization: ChartPreference | None = None

    @model_validator(mode="after")
    def check_task(self):
        if self.task == "analytics":
            if not (self.question and self.question.strip()) or self.analysis_plan is not None:
                raise ValueError("Natural-language analytics requires a question.")
        elif self.task == "analyze":
            if not (self.question and self.question.strip()) and self.analysis_plan is None:
                raise ValueError("Analysis requires a question or a structured analysis plan.")
            if not self.use_ai and self.analysis_plan is None:
                raise ValueError("Set an explicit analysis plan to analyze without AI.")
        elif self.question is not None or self.analysis_plan is not None or self.conversation_id is not None:
            raise ValueError("Questions, conversations and analysis plans are for analytics workflows.")
        if self.task != "prepare" and (self.cleaning_plan is not None or self.ai_cleaning):
            raise ValueError("Cleaning options belong to dataset preparation.")
        if self.preferred_visualization is not None and self.task != "analytics":
            raise ValueError("Chart preferences belong to natural-language analytics.")
        if self.explain and (self.task not in {"analyze", "analytics"} or not self.use_ai):
            raise ValueError("AI-assisted explanation requires an analysis workflow with AI enabled.")
        return self


class WorkflowResume(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["select", "skip", "approve", "reject", "continue"]
    interrupt_id: str | None = Field(default=None, min_length=1, max_length=100)
    cleaning_plan: CleaningPlan | None = None

    @model_validator(mode="after")
    def check_action(self):
        if (self.cleaning_plan is not None) != (self.action == "select"):
            raise ValueError("Only select accepts and requires a cleaning plan.")
        if (self.interrupt_id is not None) != (self.action != "continue"):
            raise ValueError("Human decisions require the current interrupt ID.")
        return self


class AgentEvent(BaseModel):
    agent: str
    task: str
    status: Literal["pending", "running", "completed", "failed", "degraded", "waiting"]
    started_at: datetime | None
    completed_at: datetime | None
    retry_count: int
    inputs: dict = Field(default_factory=dict)
    outputs: dict = Field(default_factory=dict)
    error: str | None = None


class WorkflowIssue(BaseModel):
    agent: str
    code: str
    message: str
    recoverable: bool = False


class WorkflowSnapshot(BaseModel):
    workflow_id: UUID
    dataset_id: UUID
    dataset_version: int
    conversation_id: int | None
    task: WorkflowTask
    status: WorkflowStatus
    pending: dict | None = None
    profile: dict | None = None
    cleaning_history: list[dict] = Field(default_factory=list)
    semantic_metadata: dict | None = None
    analysis_plan: QueryPlan | None = None
    execution_result: dict | None = None
    chart: dict | None = None
    validation: dict | None = None
    result: dict | None = None
    agents: list[AgentEvent] = Field(default_factory=list)
    errors: list[WorkflowIssue] = Field(default_factory=list)
