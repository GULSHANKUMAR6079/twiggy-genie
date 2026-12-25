"""Deterministic resilience unit tests for LLM providers (HTTP 429, timeouts, 5xx,
deadline enforcement, retry bounds, and cross-provider fallback).

NOTE: These tests strictly use deterministic simulated failures to verify retry/fallback
machinery and are kept completely separate from real-LLM evaluation suites.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest

from app.agent.llm_provider import (
    FallbackLLMProvider,
    GeminiProvider,
    GroqProvider,
    LLMProvider,
    LLMResponse,
    _compute_retry_delay,
    get_llm_provider,
    validate_runtime_llm_config,
)
from app.core.config import get_settings
from app.core.errors import AppError


class _StubProvider(LLMProvider):
    def __init__(self, name: str, model: str, outcomes: list[Any]) -> None:
        self.provider_name = name
        self.model_name = model
        self._outcomes = list(outcomes)
        self.calls = 0

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> LLMResponse:
        self.calls += 1
        nxt = self._outcomes.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


@pytest.mark.asyncio
async def test_gemini_retries_bounded_on_429_and_succeeds(monkeypatch):
    prov = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        request_timeout_s=5.0,
        max_retries=2,
        base_retry_delay_s=0.01,
        max_retry_delay_s=0.05,
    )
    calls = 0

    class _FakePart:
        text = "Recovered after 429"
        function_call = None

    class _FakeCand:
        content = type("C", (), {"parts": [_FakePart()]})()

    class _FakeResp:
        candidates = [_FakeCand()]
        usage_metadata = None

    def _fake_sdk(**kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: rate limit exceeded")
        return _FakeResp()

    monkeypatch.setattr(prov, "_call_sdk", _fake_sdk)
    res = await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert calls == 3  # 1 initial + 2 retries
    assert res.text == "Recovered after 429"
    assert res.provider == "gemini"


@pytest.mark.asyncio
async def test_gemini_enforces_hard_per_call_timeout(monkeypatch):
    prov = GeminiProvider(
        api_key="test-key",
        model="gemini-2.5-flash",
        request_timeout_s=0.5,
        max_retries=1,
        base_retry_delay_s=0.01,
        max_retry_delay_s=0.05,
    )

    def _slow_sdk(**kwargs: Any) -> Any:
        time.sleep(2.0)
        raise AssertionError("Should have timed out")

    monkeypatch.setattr(prov, "_call_sdk", _slow_sdk)
    t0 = time.monotonic()
    with pytest.raises(AppError) as exc:
        await prov.generate(
            system_prompt="sys",
            messages=[{"role": "user", "content": "hi"}],
            tool_schemas=[],
            deadline=time.monotonic() + 0.8,
        )
    elapsed = time.monotonic() - t0
    assert elapsed < 2.5
    assert exc.value.code == "LLM_PROVIDER_ERROR"
    assert exc.value.status_code == 504
    assert exc.value.details["category"] == "timeout"


@pytest.mark.asyncio
async def test_gemini_success_preserves_provider_and_usage(monkeypatch):
    prov = GeminiProvider(api_key="test-key", model="gemini-2.5-flash", request_timeout_s=5.0, max_retries=1)

    class _FakePart:
        text = "Gemini primary answer"
        function_call = None

    class _FakeCand:
        content = type("C", (), {"parts": [_FakePart()]})()

    class _FakeUsage:
        prompt_token_count = 42
        candidates_token_count = 11
        total_tokens = 53
        total_token_count = 53

    class _FakeResp:
        candidates = [_FakeCand()]
        usage_metadata = _FakeUsage()

    monkeypatch.setattr(prov, "_call_sdk", lambda **kwargs: _FakeResp())
    res = await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert res.provider == "gemini"
    assert res.model == "gemini-2.5-flash"
    assert res.text == "Gemini primary answer"
    assert res.usage is not None and res.usage.input_tokens == 42 and res.usage.output_tokens == 11


@pytest.mark.asyncio
async def test_groq_retries_429_and_503_then_succeeds(monkeypatch):
    prov = GroqProvider(
        api_key="test-groq-key",
        model="openai/gpt-oss-120b",
        request_timeout_s=5.0,
        max_retries=2,
        base_retry_delay_s=0.01,
        max_retry_delay_s=0.05,
    )
    responses = [
        httpx.Response(429, headers={"retry-after": "0.01"}, text="rate limited"),
        httpx.Response(503, text="service unavailable"),
        httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Groq recovered cleanly!"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        ),
    ]
    call_count = 0

    async def _fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return responses.pop(0)

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    res = await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert call_count == 3
    assert res.text == "Groq recovered cleanly!"
    assert res.provider == "groq"


@pytest.mark.asyncio
async def test_groq_does_not_retry_non_retryable_400(monkeypatch):
    prov = GroqProvider(
        api_key="test-groq-key",
        model="openai/gpt-oss-120b",
        max_retries=2,
        base_retry_delay_s=0.01,
    )
    calls = 0

    async def _fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, text="bad schema")

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    with pytest.raises(AppError) as exc:
        await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert calls == 1  # No retry storm on client 400
    assert exc.value.code == "LLM_PROVIDER_ERROR"
    assert exc.value.details["category"] == "client_error"


@pytest.mark.asyncio
async def test_groq_missing_model_raises_clear_actionable_config_error():
    prov = GroqProvider(api_key="test-groq-key", model="")
    with pytest.raises(AppError) as exc:
        await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert exc.value.code == "LLM_NOT_CONFIGURED"
    assert exc.value.status_code == 503
    assert "GROQ_MODEL" in exc.value.message
    assert exc.value.details["category"] == "model_not_configured"


@pytest.mark.asyncio
async def test_groq_404_model_not_found_surfaces_explicit_category_without_retry(monkeypatch):
    prov = GroqProvider(api_key="test-groq-key", model="nonexistent-model", max_retries=2, base_retry_delay_s=0.01)
    calls = 0

    async def _fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            404,
            json={"error": {"message": "The model `nonexistent-model` does not exist", "code": "model_not_found"}},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    with pytest.raises(AppError) as exc:
        await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert calls == 1
    assert exc.value.code == "LLM_PROVIDER_ERROR"
    assert exc.value.details["category"] == "model_not_found"
    assert "nonexistent-model" in exc.value.message


@pytest.mark.asyncio
async def test_groq_tool_call_argument_parsing_handles_typed_empty_and_malformed_args(monkeypatch):
    prov = GroqProvider(api_key="test-groq-key", model="openai/gpt-oss-120b")

    async def _fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "fc_1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_restaurants",
                                        "arguments": '{"city": "Bengaluru", "max_price": 300, "veg_only": true}',
                                    },
                                },
                                {
                                    "id": "fc_2",
                                    "type": "function",
                                    "function": {"name": "view_cart", "arguments": "null"},
                                },
                                {
                                    "id": "fc_3",
                                    "type": "function",
                                    "function": {"name": "preview_order", "arguments": "{not-valid-json"},
                                },
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 25, "total_tokens": 75},
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    res = await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert res.provider == "groq"
    assert res.model == "openai/gpt-oss-120b"
    assert len(res.tool_calls) == 3
    assert res.tool_calls[0].name == "search_restaurants"
    assert res.tool_calls[0].arguments == {"city": "Bengaluru", "max_price": 300, "veg_only": True}
    assert res.tool_calls[1].name == "view_cart"
    assert res.tool_calls[1].arguments == {}
    assert res.tool_calls[2].name == "preview_order"
    assert res.tool_calls[2].arguments == {}


@pytest.mark.asyncio
async def test_fallback_provider_switches_from_primary_429_to_secondary():
    primary = _StubProvider(
        "gemini",
        "gemini-2.5-flash",
        [
            AppError(
                code="LLM_PROVIDER_ERROR",
                message="429 rate limited",
                status_code=503,
                details={"provider": "gemini", "category": "rate_limit"},
            )
        ],
    )
    secondary = _StubProvider(
        "groq",
        "openai/gpt-oss-120b",
        [LLMResponse(text="Served via Groq fallback", provider="groq", model="openai/gpt-oss-120b", latency_ms=12.0)],
    )
    comp = FallbackLLMProvider([primary, secondary], turn_deadline_seconds=10.0)
    res = await comp.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert primary.calls == 1
    assert secondary.calls == 1
    assert res.provider == "groq"
    assert res.model == "openai/gpt-oss-120b"
    assert res.text == "Served via Groq fallback"


@pytest.mark.asyncio
async def test_fallback_provider_raises_structured_error_when_all_providers_fail():
    primary = _StubProvider(
        "gemini",
        "gemini-2.5-flash",
        [AppError(code="LLM_PROVIDER_ERROR", message="rate limit", status_code=503, details={"category": "rate_limit"})],
    )
    secondary = _StubProvider(
        "groq",
        "openai/gpt-oss-120b",
        [AppError(code="LLM_PROVIDER_ERROR", message="timeout", status_code=504, details={"category": "timeout"})],
    )
    comp = FallbackLLMProvider([primary, secondary], turn_deadline_seconds=10.0)
    with pytest.raises(AppError) as exc:
        await comp.generate(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tool_schemas=[])
    assert exc.value.code == "LLM_PROVIDER_ERROR"
    assert exc.value.status_code == 503
    assert "No order was placed" in exc.value.message
    assert len(exc.value.details["provider_failures"]) == 2


def test_retry_delay_respects_deadline_and_prevents_retry_storm():
    # When deadline is only 0.5s away, sleeping even 0.5s would exceed deadline -> abort retry (None)
    assert _compute_retry_delay(attempt=0, base_delay=0.75, max_delay=4.0, deadline=time.monotonic() + 0.5) is None
    # When deadline is far away, exponential backoff is capped at max_delay
    d = _compute_retry_delay(attempt=5, base_delay=1.0, max_delay=4.0, deadline=time.monotonic() + 60.0)
    assert d == 4.0


def test_get_llm_provider_wires_fallback_when_both_keys_present(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem-key")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "true")
    get_settings.cache_clear()
    try:
        p = get_llm_provider()
        assert isinstance(p, FallbackLLMProvider)
        assert [(sub.provider_name, sub.model_name) for sub in p.providers] == [
            ("gemini", "gemini-2.5-flash"),
            ("groq", "openai/gpt-oss-120b"),
        ]
    finally:
        get_settings.cache_clear()


def test_validate_runtime_llm_config_fails_fast_when_groq_fallback_model_missing(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem-key")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setenv("GROQ_MODEL", "")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "true")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="GROQ_MODEL"):
            validate_runtime_llm_config()
    finally:
        get_settings.cache_clear()


def test_validate_runtime_llm_config_succeeds_with_explicit_groq_model_or_disabled_fallback(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gem-key")
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "true")
    get_settings.cache_clear()
    try:
        validate_runtime_llm_config()
    finally:
        get_settings.cache_clear()

    # Also valid when fallback is explicitly disabled even if GROQ_MODEL is empty
    monkeypatch.setenv("GROQ_MODEL", "")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "false")
    get_settings.cache_clear()
    try:
        validate_runtime_llm_config()
    finally:
        get_settings.cache_clear()
