"""ChatGroq transport and bounded retry policy for structured requests."""

from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
import re
from threading import Lock
from time import monotonic, sleep

import groq
import httpx
from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_function
from langchain_groq import ChatGroq
from langsmith import tracing_context
from pydantic import ValidationError

from app.config import Settings
from app.core.llm.exceptions import ErrorCode, LLMError
from app.core.llm.schemas import (
    ProviderHealth, RateLimits, StructuredRequest, StructuredResponse, T, Task, TokenUsage, UsageRecord,
)

@dataclass
class _HeaderCapture:
    limits: RateLimits | None = None


_response_capture: ContextVar[_HeaderCapture | None] = ContextVar("groq_response_capture", default=None)
_retryable = {"rate_limited", "timeout", "unavailable"}
_allow_fallback = {"model_unavailable", "timeout", "unavailable"}


def _duration(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if len(value) > 64:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return float(value)
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", value)
    if not parts or "".join(number + unit for number, unit in parts) != value:
        return None
    units = {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400}
    return sum(float(number) * units[unit] for number, unit in parts)


def _retry_after(value: str | None) -> float | None:
    seconds = _duration(value)
    if seconds is not None or not value or len(value) > 64:
        return seconds
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _limits(headers: Mapping[str, str]) -> RateLimits | None:
    def count(key: str) -> int | None:
        value = headers.get(key, "")
        return int(value) if re.fullmatch(r"[0-9]{1,18}", value) else None

    limits = RateLimits(
        request_limit=count("x-ratelimit-limit-requests"),
        requests_remaining=count("x-ratelimit-remaining-requests"),
        token_limit=count("x-ratelimit-limit-tokens"),
        tokens_remaining=count("x-ratelimit-remaining-tokens"),
        request_reset_seconds=_duration(headers.get("x-ratelimit-reset-requests")),
        token_reset_seconds=_duration(headers.get("x-ratelimit-reset-tokens")),
        retry_after_seconds=_retry_after(headers.get("retry-after")),
    )
    return limits if any(value is not None for value in limits.model_dump().values()) else None


def _capture_limits(response: httpx.Response) -> None:
    capture = _response_capture.get()
    if capture is not None:
        capture.limits = _limits(response.headers)


def _classify(error: Exception, limits: RateLimits | None) -> LLMError:
    if isinstance(error, (groq.APITimeoutError, httpx.TimeoutException, TimeoutError)):
        return LLMError("timeout")
    if not isinstance(error, groq.APIStatusError):
        return LLMError("unavailable")

    status = error.status_code
    limits = _limits(error.response.headers) or limits
    body = error.body if isinstance(error.body, dict) else {}
    nested = body.get("error")
    if isinstance(nested, dict):
        body = nested
    reason = str(body.get("code") or "").lower()
    message = str(body.get("message") or error.message).lower()
    if status == 429:
        daily = (
            (limits is not None and limits.requests_remaining == 0)
            or reason in {"insufficient_quota", "daily_quota_exceeded", "daily_limit_exceeded"}
            or any(word in message for word in ("tokens per day", "requests per day", "daily quota", "daily limit", "(tpd)", "(rpd)"))
        )
        retry = limits.retry_after_seconds if limits else None
        if retry is None and limits and not daily:
            retry = limits.token_reset_seconds
        if retry is None and limits and daily and limits.requests_remaining == 0:
            retry = limits.request_reset_seconds
        return LLMError("daily_quota_exhausted" if daily else "rate_limited", retry)
    if status == 401 or (status == 403 and reason not in {"model_permission_denied", "model_not_allowed"}):
        return LLMError("invalid_credentials")
    if status == 404 or reason in {
        "model_not_found", "model_decommissioned", "model_unavailable", "model_permission_denied", "model_not_allowed",
    }:
        return LLMError("model_unavailable")
    if status == 408:
        return LLMError("timeout")
    if status >= 500:
        return LLMError("unavailable")
    if reason in {"json_validate_failed", "structured_output_validation_failed"} or "generated json does not match" in message:
        return LLMError("invalid_output")
    return LLMError("unsupported_request")


def _tokens(raw: AIMessage) -> TokenUsage:
    metadata = raw.usage_metadata or {}
    return TokenUsage(
        input_tokens=metadata.get("input_tokens", 0),
        output_tokens=metadata.get("output_tokens", 0),
        total_tokens=metadata.get("total_tokens", 0),
    )


class GroqProvider:
    name = "groq"

    def __init__(
        self, settings: Settings, *, transport: httpx.BaseTransport | None = None,
        sleeper: Callable[[float], None] = sleep,
    ):
        self.settings = settings
        self._key = settings.groq_api_key
        self._http = httpx.Client(
            transport=transport, timeout=settings.groq_timeout_seconds, event_hooks={"response": [_capture_limits]},
        )
        self._sleep = sleeper
        self._lock = Lock()
        self._usage: dict[tuple[Task, str], UsageRecord] = {}
        self._cooldown: dict[str, tuple[float, ErrorCode]] = {}

    @lru_cache(maxsize=16)
    def _chat(self, model: str, max_tokens: int) -> ChatGroq:
        # The retry budget is centralized here rather than duplicated by the SDK and agents.
        return ChatGroq(
            model=model, api_key=self._key, temperature=self.settings.groq_temperature,
            timeout=self.settings.groq_timeout_seconds, max_retries=0,
            max_tokens=max_tokens, http_client=self._http,
        )

    def _configured(self) -> bool:
        return bool(self._key.get_secret_value().strip())

    def _record(
        self, task: Task, model: str, usage: TokenUsage, limits: RateLimits | None, error: LLMError | None,
    ) -> None:
        with self._lock:
            record = self._usage.setdefault((task, model), UsageRecord(task=task, model=model))
            record.attempts += 1
            record.usage.input_tokens += usage.input_tokens
            record.usage.output_tokens += usage.output_tokens
            record.usage.total_tokens += usage.total_tokens
            if limits is not None:
                record.rate_limits = limits
            if error is None:
                record.successes += 1
            else:
                record.errors[error.code] = record.errors.get(error.code, 0) + 1

    def usage(self) -> list[UsageRecord]:
        with self._lock:
            return [record.model_copy(deep=True) for record in self._usage.values()]

    def health(self) -> ProviderHealth:
        if not self._configured():
            error = LLMError("missing_api_key")
            return ProviderHealth(provider=self.name, status="disabled", issue=error.code, message=str(error))
        capture = _HeaderCapture()
        token = _response_capture.set(capture)
        try:
            client = groq.Groq(
                api_key=self._key.get_secret_value(), timeout=self.settings.groq_timeout_seconds,
                max_retries=0, http_client=self._http,
            )
            available = {model.id for model in client.models.list().data if model.active is not False}
        except (groq.APIError, httpx.RequestError) as error:
            issue = _classify(error, capture.limits)
            return ProviderHealth(provider=self.name, status="degraded", issue=issue.code, message=str(issue))
        finally:
            _response_capture.reset(token)
        primary = self.settings.groq_model in available
        fallback = self.settings.groq_fallback_model in available if self.settings.groq_fallback_model else None
        return ProviderHealth(
            provider=self.name, status="ready" if primary else "degraded", primary_available=primary,
            fallback_available=fallback, issue=None if primary else "model_unavailable",
            message=None if primary else str(LLMError("model_unavailable")),
        )

    def _call(
        self, request: StructuredRequest, output: type[T], model: str,
        messages: list[tuple[str, str]], max_tokens: int,
    ) -> StructuredResponse[T]:
        capture = _HeaderCapture()
        token = _response_capture.set(capture)
        usage = TokenUsage()
        issue = None
        try:
            # Bind the native format directly. ChatGroq's structured-output wrapper
            # may use strict for schema conversion without forwarding it to Groq.
            schema = convert_to_openai_function(output, strict=True)
            response_format = {
                "type": "json_schema",
                "json_schema": {"name": schema["name"], "schema": schema["parameters"], "strict": True},
            }
            with tracing_context(enabled=False):
                response = self._chat(model, max_tokens).bind(response_format=response_format).invoke(messages)
            usage = _tokens(response)
            if (
                not isinstance(response.content, str) or response.tool_calls
                or response.response_metadata.get("finish_reason") == "length"
            ):
                raise LLMError("invalid_output")
            data = output.model_validate_json(response.content, strict=True)
            if self._key.get_secret_value() in data.model_dump_json():
                raise LLMError("invalid_output")
            return StructuredResponse[output](data=data, provider=self.name, model=model, usage=usage)
        except LLMError as error:
            issue = error
        except ValidationError:
            issue = LLMError("invalid_output")
        except (groq.APIError, httpx.RequestError, TimeoutError) as error:
            if isinstance(error, groq.APIStatusError):
                capture.limits = _limits(error.response.headers) or capture.limits
            issue = _classify(error, capture.limits)
        except (ValueError, TypeError):
            issue = LLMError("unsupported_request")
        except Exception:
            # An unexpected SDK or parser failure must not expose headers, bodies, or prompts.
            issue = LLMError("unavailable")
        finally:
            _response_capture.reset(token)
            self._record(request.task, model, usage, capture.limits, issue)
        raise issue from None

    def _run_model(
        self, request: StructuredRequest, output: type[T], model: str,
        messages: list[tuple[str, str]], max_tokens: int,
    ) -> StructuredResponse[T]:
        with self._lock:
            cooldown = self._cooldown.get(model)
        if cooldown and (remaining := cooldown[0] - monotonic()) > 0:
            raise LLMError(cooldown[1], remaining)
        for attempt in range(self.settings.groq_max_retries + 1):
            try:
                return self._call(request, output, model, messages, max_tokens)
            except LLMError as error:
                delay = max(0.5 * (2 ** attempt), error.retry_after or 0)
                if (
                    error.code not in _retryable
                    or attempt >= self.settings.groq_max_retries
                    or delay > self.settings.groq_max_retry_delay_seconds
                ):
                    if error.code in {"rate_limited", "daily_quota_exhausted"} and error.retry_after:
                        with self._lock:
                            self._cooldown[model] = (monotonic() + error.retry_after, error.code)
                    raise
                self._sleep(delay)
        raise AssertionError("The configured retry loop must attempt the request.")

    def generate(self, request: StructuredRequest, output: type[T]) -> StructuredResponse[T]:
        if not self._configured():
            raise LLMError("missing_api_key")
        history_limit = self.settings.groq_history_turns
        history = [(turn.role, turn.content) for turn in request.history[-history_limit:]] if history_limit else []
        messages = [("system", request.system), *history, ("user", request.context)]
        budget = self.settings.groq_max_prompt_chars
        if len(request.system) + len(request.context) > budget:
            raise LLMError("context_limit")
        while len(messages) > 2 and sum(len(content) for _, content in messages) > budget:
            del messages[1]
        max_tokens = min(request.max_output_tokens or self.settings.groq_max_output_tokens, self.settings.groq_max_output_tokens)
        fallback = self.settings.groq_fallback_model
        model = self.settings.groq_model if request.model == "primary" else fallback
        if not model:
            raise LLMError("model_unavailable")
        try:
            return self._run_model(request, output, model, messages, max_tokens)
        except LLMError as error:
            plan_rejected = request.task == "query_plan" and error.code == "invalid_output"
            if (request.model != "primary" or not self.settings.groq_fallback_enabled
                    or not fallback or fallback == model
                    or (error.code not in _allow_fallback and not plan_rejected)):
                raise
            result = self._run_model(request, output, fallback, messages, max_tokens)
            return result.model_copy(update={"fallback_reason": error.code})
