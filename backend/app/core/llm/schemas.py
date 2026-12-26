"""Provider-neutral request, response, and monitoring types."""

from typing import Generic, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.core.llm.exceptions import ErrorCode

T = TypeVar("T", bound=BaseModel)
Task = Literal["semantic", "cleaning", "query_plan", "clarification", "explanation", "agent_decision"]


class StrictResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ConversationTurn(StrictResult):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1000)


class StructuredRequest(StrictResult):
    task: Task
    system: str
    context: str
    history: tuple[ConversationTurn, ...] = ()
    model: Literal["primary", "fallback"] = "primary"
    max_output_tokens: int | None = Field(default=None, ge=128)


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class RateLimits(BaseModel):
    request_limit: int | None = None
    requests_remaining: int | None = None
    token_limit: int | None = None
    tokens_remaining: int | None = None
    request_reset_seconds: float | None = None
    token_reset_seconds: float | None = None
    retry_after_seconds: float | None = None


class StructuredResponse(BaseModel, Generic[T]):
    data: T
    provider: str
    model: str
    usage: TokenUsage
    fallback_reason: ErrorCode | None = None


class UsageRecord(BaseModel):
    task: Task
    model: str
    attempts: int = 0
    successes: int = 0
    errors: dict[ErrorCode, int] = Field(default_factory=dict)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    rate_limits: RateLimits | None = None


class ProviderHealth(BaseModel):
    provider: str
    status: Literal["ready", "disabled", "degraded"]
    primary_available: bool | None = None
    fallback_available: bool | None = None
    issue: ErrorCode | None = None
    message: str | None = None


class LLMProvider(Protocol):
    def generate(self, request: StructuredRequest, output: type[T]) -> StructuredResponse[T]: ...

    def health(self) -> ProviderHealth: ...

    def usage(self) -> list[UsageRecord]: ...
