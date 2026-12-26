"""Unit & lifecycle tests for Phase 2 reusable LLM provider clients.

Verifies:
  1. Application-scoped provider caching and safe config-fingerprint invalidation.
  2. Gemini SDK client reuse across sequential calls, retries, and concurrent requests.
  3. Groq pooled `httpx.AsyncClient` reuse and real TCP keep-alive reuse on local loopback.
  4. Separate measurement of `client_init_ms`, `inference_ms`, and `retry_wait_ms`.
  5. FastAPI `lifespan` startup warmup and clean shutdown closing all reusable clients.
  6. Concurrent multi-user isolation (zero cross-user prompt/response leakage) and zero secret logging.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent import llm_provider
from app.agent.llm_provider import (
    FallbackLLMProvider,
    GeminiProvider,
    GroqProvider,
    close_llm_providers,
    get_llm_lifecycle_stats,
    get_llm_provider,
    warmup_llm_provider,
)
from app.core.config import get_settings


class _LoopbackKeepAliveServer:
    """Minimal local HTTP/1.1 keep-alive server counting TCP connections & serving JSON."""

    def __init__(self) -> None:
        self.tcp_connections = 0
        self.http_requests = 0
        self.fail_first_n = 0
        self._server: asyncio.AbstractServer | None = None
        self.port = 0

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.tcp_connections += 1
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                content_len = 0
                while True:
                    hdr = await reader.readline()
                    if not hdr or hdr == b"\r\n":
                        break
                    decoded = hdr.decode("latin-1").strip()
                    if decoded.lower().startswith("content-length:"):
                        content_len = int(decoded.split(":", 1)[1].strip())
                body = await reader.readexactly(content_len) if content_len > 0 else b""
                self.http_requests += 1
                marker = ""
                try:
                    data = json.loads(body.decode("utf-8"))
                    msgs = data.get("messages") or []
                    marker = str(msgs[-1].get("content", "")) if msgs else ""
                except Exception:
                    marker = ""

                if self.http_requests <= self.fail_first_n:
                    status = "HTTP/1.1 429 Too Many Requests"
                    extra = "Retry-After: 0.01\r\n"
                    resp_bytes = json.dumps({"error": {"code": "rate_limit", "message": "slow down"}}).encode()
                else:
                    status = "HTTP/1.1 200 OK"
                    extra = ""
                    resp_bytes = json.dumps(
                        {
                            "choices": [{"message": {"content": f"echo:{marker}"}}],
                            "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
                        }
                    ).encode()

                raw = (
                    f"{status}\r\n"
                    f"Content-Type: application/json\r\n"
                    f"Content-Length: {len(resp_bytes)}\r\n"
                    f"Connection: keep-alive\r\n"
                    f"{extra}\r\n"
                ).encode("latin-1") + resp_bytes
                writer.write(raw)
                await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass


@pytest.mark.asyncio
async def test_provider_singleton_reuses_instance_and_invalidates_on_config_change(monkeypatch):
    await close_llm_providers()
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gem-12345")
    monkeypatch.setenv("GROQ_API_KEY", "secret-groq-67890")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "true")
    get_settings.cache_clear()
    try:
        p1 = get_llm_provider()
        p2 = get_llm_provider()
        assert p1 is p2

        # Lifecycle stats and config fingerprint must NEVER expose raw API keys
        stats = get_llm_lifecycle_stats()
        stats_blob = json.dumps(stats)
        assert "secret-gem-12345" not in stats_blob
        assert "secret-groq-67890" not in stats_blob
        assert "secret-gem-12345" not in repr(llm_provider._CACHED_PROVIDER_KEY)
        assert "secret-groq-67890" not in repr(llm_provider._CACHED_PROVIDER_KEY)

        # Changing settings creates a fresh provider cleanly
        monkeypatch.setenv("LLM_FALLBACK_ENABLED", "false")
        get_settings.cache_clear()
        p3 = get_llm_provider()
        assert p3 is not p1
        assert isinstance(p3, GeminiProvider)
    finally:
        await close_llm_providers()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_gemini_reuses_client_across_calls_retries_and_closes_cleanly(monkeypatch):
    from google import genai

    created_clients: list[Any] = []
    seen_timeouts: list[int | None] = []
    call_counter = 0

    class _FakePart:
        text = "Gemini reused reply"
        function_call = None

    class _FakeCand:
        content = type("C", (), {"parts": [_FakePart()]})()

    class _FakeResp:
        candidates = [_FakeCand()]
        usage_metadata = None

    class _FakeAsyncClient:
        def __init__(self) -> None:
            self.aclosed = False

        async def aclose(self) -> None:
            self.aclosed = True

    class _FakeModels:
        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            nonlocal call_counter
            call_counter += 1
            ho = getattr(config, "http_options", None)
            seen_timeouts.append(getattr(ho, "timeout", None))
            if call_counter == 2:
                raise RuntimeError("429 RESOURCE_EXHAUSTED temporary rate limit")
            return _FakeResp()

    class _FakeGenaiClient:
        def __init__(self, *, api_key: str, http_options: Any = None) -> None:
            self.api_key = api_key
            self.http_options = http_options
            self.models = _FakeModels()
            self.aio = _FakeAsyncClient()
            self.closed = False
            created_clients.append(self)

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(genai, "Client", _FakeGenaiClient)

    prov = GeminiProvider(
        api_key="fake-gemini-secret-key",
        model="gemini-2.5-flash",
        request_timeout_s=12.0,
        max_retries=2,
        base_retry_delay_s=0.01,
        max_retry_delay_s=0.05,
    )

    # First call initializes client once
    r1 = await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "one"}], tool_schemas=[])
    assert r1.text == "Gemini reused reply"
    assert r1.attempts == 1
    assert len(created_clients) == 1
    assert prov.client_init_count == 1
    assert prov.client_reuse_count == 0

    # Second call triggers 1 retry (429 -> 200) and MUST reuse the exact same client (0 new clients!)
    r2 = await prov.generate(system_prompt="sys", messages=[{"role": "user", "content": "two"}], tool_schemas=[])
    assert r2.text == "Gemini reused reply"
    assert r2.attempts == 2
    assert r2.client_init_ms == 0.0
    assert r2.retry_wait_ms > 0.0
    assert r2.latency_ms >= r2.retry_wait_ms
    assert len(created_clients) == 1
    assert prov.client_init_count == 1
    assert prov.client_reuse_count == 2  # attempt 1 + retry attempt 2
    assert all(t is not None and t >= 1000 for t in seen_timeouts)

    # Shutdown closes both sync and async Gemini client handles
    await prov.aclose()
    assert created_clients[0].closed is True
    assert created_clients[0].aio.aclosed is True
    assert prov.lifecycle_stats()["client_active"] is False


@pytest.mark.asyncio
async def test_groq_reuses_client_and_tcp_keepalive_across_calls_retries_and_concurrency(monkeypatch):
    server = _LoopbackKeepAliveServer()
    await server.start()
    monkeypatch.setattr(GroqProvider, "BASE_URL", f"http://127.0.0.1:{server.port}/openai/v1/chat/completions")

    prov = GroqProvider(
        api_key="fake-groq-secret-key",
        model="openai/gpt-oss-120b",
        request_timeout_s=5.0,
        max_retries=2,
        base_retry_delay_s=0.01,
        max_retry_delay_s=0.05,
    )
    try:
        # 1. Retry scenario (2x 429 -> 200): strictly 1 client & 1 TCP connection
        server.fail_first_n = 2
        r_retry = await prov.generate(
            system_prompt="sys",
            messages=[{"role": "user", "content": "retry-ok"}],
            tool_schemas=[],
        )
        assert r_retry.text == "echo:retry-ok"
        assert r_retry.attempts == 3
        assert r_retry.retry_wait_ms > 0.0
        assert prov.client_init_count == 1
        assert server.tcp_connections == 1
        assert server.http_requests == 3

        # 2. 5 subsequent sequential calls: 0 new clients, 0 new TCP connections, client_init_ms == 0.0
        for i in range(5):
            r = await prov.generate(
                system_prompt="sys",
                messages=[{"role": "user", "content": f"seq-{i}"}],
                tool_schemas=[],
            )
            assert r.text == f"echo:seq-{i}"
            assert r.client_init_ms == 0.0
        assert prov.client_init_count == 1
        assert prov.client_reuse_count == 5
        assert server.tcp_connections == 1
        assert server.http_requests == 8

        # 3. 2 waves of 4 concurrent users: zero cross-user leakage & keep-alive socket reuse across waves
        async def _call_user(uid: int) -> str:
            res = await prov.generate(
                system_prompt=f"user-sys-{uid}",
                messages=[{"role": "user", "content": f"uid-{uid}"}],
                tool_schemas=[],
            )
            return res.text

        w1 = await asyncio.gather(*[_call_user(i) for i in range(4)])
        w2 = await asyncio.gather(*[_call_user(i) for i in range(4, 8)])
        assert list(w1) + list(w2) == [f"echo:uid-{i}" for i in range(8)]
        assert prov.client_init_count == 1
        assert server.tcp_connections <= 4  # Wave 2 reused wave 1 keep-alive connections!

        client_ref = prov._client
        assert isinstance(client_ref, httpx.AsyncClient)
        assert client_ref.is_closed is False
        await prov.aclose()
        assert client_ref.is_closed is True
        assert prov.lifecycle_stats()["client_active"] is False
    finally:
        await prov.aclose()
        await server.stop()


@pytest.mark.asyncio
async def test_fallback_provider_closes_all_children_even_if_one_errors():
    closed_flags: list[str] = []

    class _ClosingProv(llm_provider.LLMProvider):
        def __init__(self, name: str, fail_close: bool = False) -> None:
            self.provider_name = name
            self.model_name = "m"
            self._fail_close = fail_close

        async def generate(self, **kwargs: Any) -> Any:
            raise NotImplementedError

        async def aclose(self) -> None:
            closed_flags.append(self.provider_name)
            if self._fail_close:
                raise RuntimeError("close failure")

    fb = FallbackLLMProvider([_ClosingProv("gemini", fail_close=True), _ClosingProv("groq", fail_close=False)])
    await fb.aclose()
    assert closed_flags == ["gemini", "groq"]


def test_fastapi_lifespan_warms_up_and_closes_llm_clients_without_leaking_secrets(monkeypatch, caplog):
    from app.main import create_app

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "SUPER-SECRET-GEMINI-KEY-XYZ")
    monkeypatch.setenv("GROQ_API_KEY", "SUPER-SECRET-GROQ-KEY-ABC")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "true")
    get_settings.cache_clear()

    caplog.set_level(logging.INFO)
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        active_stats = get_llm_lifecycle_stats()
        assert active_stats["active_provider"] is not None
        sub_stats = active_stats["active_provider"]["providers"]
        assert len(sub_stats) == 2
        assert all(s["client_active"] is True for s in sub_stats)
        assert all(s["client_init_count"] == 1 for s in sub_stats)

        # Keep direct references to verify closed state after lifespan exit
        cached = get_llm_provider()
        assert isinstance(cached, FallbackLLMProvider)
        gem_prov, groq_prov = cached.providers[0], cached.providers[1]
        assert isinstance(groq_prov, GroqProvider)
        groq_http_client = groq_prov._client
        assert groq_http_client is not None and not groq_http_client.is_closed

    # After exiting TestClient (FastAPI lifespan shutdown), all clients & cache are closed!
    assert groq_http_client.is_closed is True
    assert gem_prov.lifecycle_stats()["client_active"] is False
    assert groq_prov.lifecycle_stats()["client_active"] is False
    assert get_llm_lifecycle_stats()["active_provider"] is None

    # Verify zero secrets leaked into logs
    log_text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "SUPER-SECRET-GEMINI-KEY-XYZ" not in log_text
    assert "SUPER-SECRET-GROQ-KEY-ABC" not in log_text
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_warmup_llm_provider_preinitializes_without_network_calls(monkeypatch):
    await close_llm_providers()
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "offline-test-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_FALLBACK_ENABLED", "false")
    get_settings.cache_clear()
    try:
        prov = await warmup_llm_provider()
        assert isinstance(prov, GroqProvider)
        assert prov.client_init_count == 1
        assert prov.lifecycle_stats()["client_active"] is True
    finally:
        await close_llm_providers()
        get_settings.cache_clear()
