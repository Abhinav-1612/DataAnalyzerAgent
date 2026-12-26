"""Public LLM error messages. Provider exceptions never cross this boundary."""

from typing import Literal

ErrorCode = Literal[
    "missing_api_key", "invalid_credentials", "rate_limited", "daily_quota_exhausted",
    "timeout", "model_unavailable", "unsupported_request", "invalid_output", "unavailable",
    "context_limit",
]
MESSAGES: dict[ErrorCode, str] = {
    "missing_api_key": "AI features require GROQ_API_KEY in the backend environment.",
    "invalid_credentials": "Groq did not authorize the configured credentials.",
    "rate_limited": "Groq rate limited the request. Try again after the provider's reset window.",
    "daily_quota_exhausted": "Groq reported that a daily quota was exhausted. Try again after it resets.",
    "timeout": "Groq did not respond within the configured timeout.",
    "model_unavailable": "The configured Groq model is unavailable for this account.",
    "unsupported_request": "Groq rejected this model or structured response configuration.",
    "invalid_output": "Groq did not return a valid response for this task.",
    "unavailable": "Groq is temporarily unavailable.",
    "context_limit": "The AI request exceeds the configured context budget.",
}


class LLMError(Exception):
    def __init__(self, code: ErrorCode, retry_after: float | None = None):
        super().__init__(MESSAGES[code])
        self.code = code
        self.retry_after = retry_after
