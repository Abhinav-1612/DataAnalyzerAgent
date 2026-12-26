import json

import httpx
import pytest

from app.config import Settings
from app.core.llm.exceptions import LLMError
from app.core.llm.groq_provider import GroqProvider
from app.core.llm.schemas import ConversationTurn, StructuredRequest
from app.schemas.ai import SemanticDescriptions

TEST_KEY = "unit-test-groq-key"
VALID = {"columns": [{"column_id": "c1", "description": "Possible measurement of rain."}]}


def completion(model, content=VALID, *, headers=None):
    return httpx.Response(200, headers=headers, json={
        "id": "completion-test", "object": "chat.completion", "created": 1, "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(content)},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 12, "total_tokens": 52},
    })


def make_provider(handler, waits=None, **options):
    settings = Settings(_env_file=None, groq_api_key=TEST_KEY, **options)
    return GroqProvider(settings, transport=httpx.MockTransport(handler), sleeper=(waits if waits is not None else []).append)


def generate(provider, **options):
    return provider.generate(
        StructuredRequest(task="semantic", system="Interpret column labels.", context="Rainfall", **options),
        SemanticDescriptions,
    )


def test_json_schema_config_and_usage_headers():
    def transport(request):
        assert request.url.path == "/openai/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {TEST_KEY}"
        payload = json.loads(request.content)
        assert payload["model"] == "example-primary"
        assert payload["temperature"] == 0.4
        assert payload.get("max_tokens", payload.get("max_completion_tokens")) == 350
        assert not payload.get("tools")
        format = payload["response_format"]
        assert format["type"] == "json_schema"
        assert format["json_schema"]["strict"] is True
        assert format["json_schema"]["schema"]["additionalProperties"] is False
        assert request.extensions["timeout"]["read"] == 7
        return completion(payload["model"], headers={
            "x-ratelimit-limit-requests": "51", "x-ratelimit-remaining-requests": "50",
            "x-ratelimit-limit-tokens": "900", "x-ratelimit-reset-tokens": "1m2.5s",
        })

    provider = make_provider(
        transport, groq_model="example-primary", groq_temperature=0.4, groq_timeout_seconds=7, groq_max_output_tokens=350,
    )
    response = generate(provider, max_output_tokens=500)
    assert response.data.model_dump() == VALID
    assert response.usage.total_tokens == 52
    record = provider.usage()[0]
    assert record.successes == record.attempts == 1
    assert record.rate_limits.request_limit == 51
    assert record.rate_limits.token_reset_seconds == 62.5


@pytest.mark.parametrize("content", [
    {"columns": [{"column_id": 1, "description": "Wrong type."}]},
    {"columns": [], "unexpected": "Field"},
    {"columns": [{"column_id": "c1", "description": TEST_KEY}]},
])
def test_invalid_structured_output_has_safe_error_and_records_usage(content):
    provider = make_provider(lambda request: completion("model", content))
    with pytest.raises(LLMError) as caught:
        generate(provider)
    assert caught.value.code == "invalid_output"
    assert TEST_KEY not in str(caught.value)
    assert caught.value.__cause__ is None
    assert provider.usage()[0].usage.total_tokens == 52


def test_missing_key_requires_no_transport():
    def unexpected(request):
        pytest.fail("Missing credentials must never trigger a Groq request.")

    provider = GroqProvider(
        Settings(_env_file=None, groq_api_key=""), transport=httpx.MockTransport(unexpected),
    )
    assert provider.health().status == "disabled"
    with pytest.raises(LLMError, match="backend environment") as caught:
        generate(provider)
    assert caught.value.code == "missing_api_key"
    assert not provider.usage()


def test_short_rate_limit_honors_retry_after_and_keeps_same_model():
    models, delays = [], []

    def transport(request):
        models.append(json.loads(request.content)["model"])
        if len(models) == 1:
            return httpx.Response(429, headers={"retry-after": "1.5"}, json={"error": {"code": "rate_limit_exceeded"}})
        return completion(models[-1])

    provider = make_provider(transport, delays, groq_model="primary", groq_fallback_model="fallback")
    assert generate(provider).fallback_reason is None
    assert models == ["primary", "primary"]
    assert delays == [1.5]
    assert provider.usage()[0].errors == {"rate_limited": 1}


@pytest.mark.parametrize(("headers", "code"), [
    ({"retry-after": "120"}, "rate_limited"),
    ({"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "2h3m"}, "daily_quota_exhausted"),
])
def test_quota_or_long_delay_stops_without_fallback(headers, code):
    models, delays = [], []

    def transport(request):
        models.append(json.loads(request.content)["model"])
        return httpx.Response(429, headers=headers, json={"error": {"code": "rate_limit_exceeded"}})

    provider = make_provider(transport, delays, groq_model="primary", groq_fallback_model="fallback")
    for _ in range(2):
        with pytest.raises(LLMError) as caught:
            generate(provider)
        assert caught.value.code == code
        assert caught.value.retry_after > 100
    assert models == ["primary"]
    assert not delays


def test_timeout_is_bounded():
    delays = []

    def timeout(request):
        raise httpx.ReadTimeout("unsanitized timeout", request=request)

    provider = make_provider(timeout, delays, groq_max_retries=2, groq_fallback_enabled=False)
    with pytest.raises(LLMError) as caught:
        generate(provider)
    assert caught.value.code == "timeout"
    assert delays == [0.5, 1.0]
    assert provider.usage()[0].attempts == 3


@pytest.mark.parametrize("enabled", [True, False])
def test_unavailable_model_uses_configured_fallback_at_most_once(enabled):
    models = []

    def transport(request):
        model = json.loads(request.content)["model"]
        models.append(model)
        if model == "configured/primary":
            return httpx.Response(400, json={"error": {"code": "model_decommissioned", "message": TEST_KEY}})
        return completion(model)

    provider = make_provider(
        transport, groq_model="configured/primary", groq_fallback_model="configured/alternate", groq_fallback_enabled=enabled,
    )
    if enabled:
        result = generate(provider)
        assert result.fallback_reason == "model_unavailable"
        assert result.model == "configured/alternate"
        assert models == ["configured/primary", "configured/alternate"]
    else:
        with pytest.raises(LLMError, match="unavailable"):
            generate(provider)
        assert models == ["configured/primary"]


def test_invalid_key_is_not_retried():
    provider = make_provider(lambda request: httpx.Response(401, json={"error": {"message": TEST_KEY}}))
    with pytest.raises(LLMError) as caught:
        generate(provider)
    assert caught.value.code == "invalid_credentials"
    assert TEST_KEY not in str(caught.value)
    assert provider.usage()[0].attempts == 1


def test_health_validates_models_without_a_completion():
    def transport(request):
        assert request.url.path == "/openai/v1/models"
        return httpx.Response(200, json={"object": "list", "data": [
            {"id": "configured/alternate", "object": "model", "active": True, "created": 1, "owned_by": "test"},
        ]})

    provider = make_provider(transport, groq_model="configured/primary", groq_fallback_model="configured/alternate")
    health = provider.health()
    assert health.status == "degraded"
    assert health.primary_available is False
    assert health.fallback_available is True
    assert provider.usage() == []


def test_explicit_model_selection_and_history_bound():
    def transport(request):
        payload = json.loads(request.content)
        assert payload["model"] == "alternate"
        assert [message["content"] for message in payload["messages"]] == [
            "Interpret column labels.", "most recent turn", "Rainfall",
        ]
        return completion(payload["model"])

    provider = make_provider(transport, groq_fallback_model="alternate", groq_history_turns=1)
    assert generate(provider, model="fallback", history=(
        ConversationTurn(role="user", content="discarded turn"),
        ConversationTurn(role="assistant", content="most recent turn"),
    )).model == "alternate"
