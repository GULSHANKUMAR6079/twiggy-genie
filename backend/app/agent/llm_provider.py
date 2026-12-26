"""Provider-agnostic LLM tool-calling abstraction supporting Gemini and Groq
with deadline-aware bounded retries and cross-provider fallback.

Allows swapping LLM providers via environment variables (`LLM_PROVIDER=gemini|groq`)
and automatically failing over to a configured secondary provider on HTTP 429,
timeouts, or transient 5xx errors — without duplicating tool execution or cart mutations.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import get_logger, log_event

logger = get_logger("agent.llm")


@dataclass
class ToolCallSpec:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCallSpec] = field(default_factory=list)
    usage: TokenUsage | None = None
    provider: str = ""
    model: str = ""
    latency_ms: float = 0.0
    raw_assistant_parts: Any = None
    client_init_ms: float = 0.0
    inference_ms: float = 0.0
    retry_wait_ms: float = 0.0
    attempts: int = 1
    ttft_ms: float | None = None


@dataclass
class LLMStreamEvent:
    """Chunk emitted during genuine asynchronous LLM streaming (`token` delta or `final` assembled response)."""

    kind: Literal["token", "final"]
    delta: str = ""
    response: LLMResponse | None = None


class LLMProvider(ABC):
    provider_name: str
    model_name: str

    @abstractmethod
    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> LLMResponse:
        raise NotImplementedError

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> AsyncGenerator[LLMStreamEvent, None]:
        """Default streaming fallback for custom/test providers that only implement `generate()`."""
        import inspect

        params = inspect.signature(self.generate).parameters
        if "deadline" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            resp = await self.generate(
                system_prompt=system_prompt,
                messages=messages,
                tool_schemas=tool_schemas,
                deadline=deadline,
            )
        else:
            resp = await self.generate(
                system_prompt=system_prompt,
                messages=messages,
                tool_schemas=tool_schemas,
            )
        yield LLMStreamEvent(kind="final", response=resp)

    async def warmup(self) -> None:
        """Optional lifecycle hook to pre-initialize reusable SDK/HTTP clients."""
        return None

    async def aclose(self) -> None:
        """Optional lifecycle hook to close reusable SDK/HTTP clients cleanly."""
        return None

    def lifecycle_stats(self) -> dict[str, Any]:
        """Return non-sensitive client init/reuse telemetry for observability and tests."""
        return {}


def _remaining_timeout(deadline: float | None, default_timeout: float, provider_name: str) -> float:
    """Return bounded timeout for the next upstream call, respecting request deadline."""
    if deadline is None:
        return max(0.5, float(default_timeout))
    remaining = deadline - time.monotonic()
    if remaining <= 0.25:
        raise AppError(
            code="LLM_PROVIDER_ERROR",
            message=f"Request deadline exceeded before calling {provider_name} provider.",
            status_code=504,
            details={
                "provider": provider_name,
                "category": "deadline_exceeded",
                "retryable": False,
            },
        )
    return max(0.25, min(float(default_timeout), remaining))


def _compute_retry_delay(
    *,
    attempt: int,
    base_delay: float,
    max_delay: float,
    retry_after: float | None = None,
    deadline: float | None = None,
) -> float | None:
    """Compute bounded retry delay, returning None if sleeping would violate the deadline."""
    if retry_after is not None and retry_after > 0:
        delay = min(max_delay, float(retry_after))
    else:
        delay = min(max_delay, max(0.0, float(base_delay)) * (2**attempt))

    if deadline is not None:
        remaining = deadline - time.monotonic()
        # Require at least 1.0s of budget left after sleeping so the retry can actually run
        if remaining <= delay + 1.0:
            return None
    return delay


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        val = float(header_value.strip())
        return val if val >= 0 else None
    except ValueError:
        return None


def _classify_gemini_exception(exc: Exception) -> tuple[str, int, bool]:
    """Return (category, http_status, retryable) for a Gemini SDK exception."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)):
        return "timeout", 504, True
    msg = str(exc).lower()
    if any(k in msg for k in ("429", "resource_exhausted", "rate limit", "too many requests", "quota")):
        return "rate_limit", 503, True
    if any(k in msg for k in ("deadline", "timed out", "timeout")):
        return "timeout", 504, True
    if any(k in msg for k in ("500", "502", "503", "504", "unavailable", "internal error", "overloaded", "connection")):
        return "upstream_5xx", 503, True
    if any(k in msg for k in ("400", "401", "403", "invalid_argument", "permission_denied", "api_key")):
        return "client_error", 503, False
    return "provider_error", 503, False


def _clean_json_schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert standard JSON Schema (from Pydantic/MCP) into Gemini-compatible schema."""
    if not isinstance(schema, dict):
        return {}
    out: dict[str, Any] = {}
    if "anyOf" in schema:
        non_null = [s for s in schema["anyOf"] if s.get("type") != "null"]
        chosen = non_null[0] if non_null else {"type": "string"}
        merged = {**chosen}
        if "description" in schema:
            merged["description"] = schema["description"]
        return _clean_json_schema_for_gemini(merged)

    t = schema.get("type")
    if isinstance(t, list):
        non_null_t = [x for x in t if x != "null"]
        t = non_null_t[0] if non_null_t else "string"
    if t:
        out["type"] = t.upper() if isinstance(t, str) else "STRING"
    if "description" in schema:
        out["description"] = schema["description"]
    if "enum" in schema:
        out["enum"] = schema["enum"]
    if "properties" in schema and isinstance(schema["properties"], dict):
        out["properties"] = {
            k: _clean_json_schema_for_gemini(v) for k, v in schema["properties"].items()
        }
    if "required" in schema and isinstance(schema["required"], list):
        out["required"] = schema["required"]
    if "items" in schema and isinstance(schema["items"], dict):
        out["items"] = _clean_json_schema_for_gemini(schema["items"])
    return out


class GeminiProvider(LLMProvider):
    """Google Gemini API provider using a reusable pooled `google-genai` SDK client."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash",
        *,
        thinking_budget: int | None = 128,
        request_timeout_s: float = 25.0,
        max_retries: int = 2,
        base_retry_delay_s: float = 0.75,
        max_retry_delay_s: float = 4.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.provider_name = "gemini"
        self.model_name = model.strip() or "gemini-2.5-flash"
        self.thinking_budget = int(thinking_budget) if thinking_budget is not None else None
        self.request_timeout_s = max(0.5, float(request_timeout_s))
        self.max_retries = max(0, int(max_retries))
        self.base_retry_delay_s = max(0.0, float(base_retry_delay_s))
        self.max_retry_delay_s = max(0.0, float(max_retry_delay_s))

        self._client: Any = None
        self._client_lock = threading.Lock()
        self.client_init_count: int = 0
        self.client_reuse_count: int = 0
        self.last_client_init_ms: float = 0.0
        self.total_client_init_ms: float = 0.0

    def _get_or_create_client(self) -> tuple[Any, float]:
        """Return the shared thread-safe `genai.Client`, initializing it lazily once."""
        client = self._client
        if client is not None:
            with self._client_lock:
                if self._client is not None:
                    self.client_reuse_count += 1
                    return self._client, 0.0

        with self._client_lock:
            if self._client is not None:
                self.client_reuse_count += 1
                return self._client, 0.0

            from google import genai
            from google.genai import types

            t0 = time.perf_counter()
            http_opts = types.HttpOptions(timeout=max(1000, int(self.request_timeout_s * 1000)))
            client = genai.Client(api_key=self.api_key, http_options=http_opts)
            init_ms = round((time.perf_counter() - t0) * 1000, 2)

            self._client = client
            self.client_init_count += 1
            self.last_client_init_ms = init_ms
            self.total_client_init_ms = round(self.total_client_init_ms + init_ms, 2)
            log_event(
                logger,
                "gemini_client_initialized",
                model=self.model_name,
                init_ms=init_ms,
                init_count=self.client_init_count,
            )
            return client, init_ms

    def close(self) -> None:
        """Close the synchronous Gemini SDK HTTP client cleanly."""
        with self._client_lock:
            client = self._client
            self._client = None
        if client is not None:
            try:
                client.close()
            except Exception as exc:
                log_event(logger, "gemini_client_close_error", err=type(exc).__name__)

    async def warmup(self) -> None:
        if not self.api_key:
            return
        await asyncio.to_thread(self._get_or_create_client)

    async def aclose(self) -> None:
        with self._client_lock:
            client = self._client
            self._client = None
        if client is None:
            return
        try:
            client.close()
        except Exception as exc:
            log_event(logger, "gemini_client_close_error", err=type(exc).__name__)
        aio_client = getattr(client, "aio", None)
        aclose_fn = getattr(aio_client, "aclose", None)
        if callable(aclose_fn):
            try:
                await aclose_fn()
            except Exception as exc:
                log_event(logger, "gemini_async_client_close_error", err=type(exc).__name__)

    def lifecycle_stats(self) -> dict[str, Any]:
        with self._client_lock:
            return {
                "provider": self.provider_name,
                "model": self.model_name,
                "thinking_budget": self.thinking_budget,
                "client_active": self._client is not None,
                "client_init_count": self.client_init_count,
                "client_reuse_count": self.client_reuse_count,
                "last_client_init_ms": self.last_client_init_ms,
                "total_client_init_ms": self.total_client_init_ms,
            }

    def _build_request_args(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
    ) -> tuple[list[Any], Any]:
        from google.genai import types

        fn_decls = [
            types.FunctionDeclaration(
                name=t["name"],
                description=t["description"],
                parameters=_clean_json_schema_for_gemini(t["parameters"]),
            )
            for t in tool_schemas
        ]
        tools = [types.Tool(function_declarations=fn_decls)] if fn_decls else None

        contents: list[types.Content] = []
        for msg in messages:
            role = msg["role"]
            if role == "user":
                contents.append(types.Content(role="user", parts=[types.Part.from_text(text=msg["content"])]))
            elif role == "assistant":
                parts: list[types.Part] = []
                if msg.get("raw_parts"):
                    parts.extend(msg["raw_parts"])
                else:
                    if msg.get("content"):
                        parts.append(types.Part.from_text(text=msg["content"]))
                    for tc in msg.get("tool_calls", []):
                        parts.append(types.Part.from_function_call(name=tc["name"], args=tc.get("arguments", {})))
                if parts:
                    contents.append(types.Content(role="model", parts=parts))
            elif role == "tool":
                resp_payload: dict[str, Any]
                raw = msg.get("content", "")
                try:
                    parsed = json.loads(raw)
                    resp_payload = parsed if isinstance(parsed, dict) else {"result": parsed}
                except Exception:
                    resp_payload = {"result": raw}
                contents.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_function_response(
                                name=msg["name"],
                                response=resp_payload,
                            )
                        ],
                    )
                )

        config_kwargs: dict[str, Any] = {
            "system_instruction": system_prompt,
            "tools": tools,
            "temperature": 0.2,
        }
        # Apply bounded ThinkingConfig only on Gemini 2.5+ models when configured (>= 0).
        if (
            self.thinking_budget is not None
            and self.thinking_budget >= 0
            and "2.5" in self.model_name
            and hasattr(types, "ThinkingConfig")
        ):
            config_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_budget=self.thinking_budget,
                include_thoughts=False,
            )

        config = types.GenerateContentConfig(**config_kwargs)
        return contents, config

    def _call_sdk(
        self,
        *,
        contents: list[Any],
        config: Any,
        timeout_s: float,
    ) -> Any:
        from google.genai import types

        client, _ = self._get_or_create_client()
        per_call_opts = types.HttpOptions(timeout=max(1000, int(timeout_s * 1000)))
        if hasattr(config, "model_copy"):
            call_config = config.model_copy(update={"http_options": per_call_opts})
        else:
            call_config = config
        return client.models.generate_content(
            model=self.model_name,
            contents=contents,
            config=call_config,
        )

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> LLMResponse:
        if not self.api_key:
            raise AppError(
                code="LLM_NOT_CONFIGURED",
                message="GEMINI_API_KEY is not configured in .env. Please add your Gemini API key.",
                status_code=503,
                details={"provider": self.provider_name, "category": "not_configured", "retryable": False},
            )

        contents, config = self._build_request_args(
            system_prompt=system_prompt,
            messages=messages,
            tool_schemas=tool_schemas,
        )

        last_err: Exception | None = None
        last_category = "provider_error"
        last_status = 503
        attempts_made = 0
        t_gen_start = time.perf_counter()
        call_client_init_ms = 0.0
        call_inference_ms = 0.0
        call_retry_wait_ms = 0.0

        for attempt in range(self.max_retries + 1):
            call_timeout = _remaining_timeout(deadline, self.request_timeout_s, self.provider_name)
            attempts_made += 1
            init_ms_before = self.total_client_init_ms
            t0 = time.perf_counter()
            try:
                resp = await asyncio.wait_for(
                    asyncio.to_thread(
                        self._call_sdk,
                        contents=contents,
                        config=config,
                        timeout_s=call_timeout,
                    ),
                    timeout=call_timeout,
                )
                attempt_wall_ms = (time.perf_counter() - t0) * 1000.0
                init_delta_ms = max(0.0, self.total_client_init_ms - init_ms_before)
                call_client_init_ms += init_delta_ms
                call_inference_ms += max(0.0, attempt_wall_ms - init_delta_ms)
                total_latency_ms = round((time.perf_counter() - t_gen_start) * 1000.0, 2)

                text_chunks: list[str] = []
                tool_calls: list[ToolCallSpec] = []
                raw_parts: list[Any] = []

                if resp.candidates:
                    cand = resp.candidates[0]
                    if cand.content and cand.content.parts:
                        for idx, part in enumerate(cand.content.parts):
                            raw_parts.append(part)
                            if getattr(part, "text", None) and not getattr(part, "thought", False):
                                text_chunks.append(part.text)
                            fc = getattr(part, "function_call", None)
                            if fc and getattr(fc, "name", None):
                                args = dict(fc.args) if fc.args else {}
                                tool_calls.append(
                                    ToolCallSpec(
                                        id=f"call_{idx}_{fc.name}",
                                        name=fc.name,
                                        arguments=args,
                                    )
                                )

                um = getattr(resp, "usage_metadata", None)
                usage = (
                    TokenUsage(
                        input_tokens=getattr(um, "prompt_token_count", None),
                        output_tokens=getattr(um, "candidates_token_count", None),
                        total_tokens=getattr(um, "total_token_count", None),
                    )
                    if um is not None
                    else None
                )
                return LLMResponse(
                    text="\n".join(text_chunks).strip(),
                    tool_calls=tool_calls,
                    usage=usage,
                    provider=self.provider_name,
                    model=self.model_name,
                    latency_ms=total_latency_ms,
                    raw_assistant_parts=raw_parts,
                    client_init_ms=round(call_client_init_ms, 2),
                    inference_ms=round(call_inference_ms, 2),
                    retry_wait_ms=round(call_retry_wait_ms, 2),
                    attempts=attempts_made,
                )
            except AppError:
                raise
            except Exception as exc:
                attempt_wall_ms = (time.perf_counter() - t0) * 1000.0
                init_delta_ms = max(0.0, self.total_client_init_ms - init_ms_before)
                call_client_init_ms += init_delta_ms
                call_inference_ms += max(0.0, attempt_wall_ms - init_delta_ms)
                last_err = exc
                last_category, last_status, retryable = _classify_gemini_exception(exc)
                if retryable and attempt < self.max_retries:
                    delay = _compute_retry_delay(
                        attempt=attempt,
                        base_delay=self.base_retry_delay_s,
                        max_delay=self.max_retry_delay_s,
                        deadline=deadline,
                    )
                    if delay is not None:
                        log_event(
                            logger,
                            "gemini_retry",
                            attempt=attempt + 1,
                            delay_s=round(delay, 2),
                            category=last_category,
                            err=type(exc).__name__,
                        )
                        t_sleep = time.perf_counter()
                        await asyncio.sleep(delay)
                        call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                        continue
                break

        raise AppError(
            code="LLM_PROVIDER_ERROR",
            message=f"Gemini provider failed ({last_category}) after {attempts_made} attempt(s): {type(last_err).__name__ if last_err else 'UnknownError'}",
            status_code=last_status,
            details={
                "provider": self.provider_name,
                "model": self.model_name,
                "category": last_category,
                "attempts": attempts_made,
                "client_init_ms": round(call_client_init_ms, 2),
                "inference_ms": round(call_inference_ms, 2),
                "retry_wait_ms": round(call_retry_wait_ms, 2),
                "retryable": last_category in ("rate_limit", "timeout", "upstream_5xx"),
            },
        )

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> AsyncGenerator[LLMStreamEvent, None]:
        """Native asynchronous streaming via `client.aio.models.generate_content_stream`.

        Emits real token deltas as Gemini generates them. Retries are allowed strictly
        before any user-visible token delta has been yielded so text is never duplicated.
        """
        if not self.api_key:
            raise AppError(
                code="LLM_NOT_CONFIGURED",
                message="GEMINI_API_KEY is not configured in .env. Please add your Gemini API key.",
                status_code=503,
                details={"provider": self.provider_name, "category": "not_configured", "retryable": False},
            )

        from google.genai import types

        contents, config = self._build_request_args(
            system_prompt=system_prompt,
            messages=messages,
            tool_schemas=tool_schemas,
        )

        last_err: Exception | None = None
        last_category = "provider_error"
        last_status = 503
        attempts_made = 0
        t_gen_start = time.perf_counter()
        call_client_init_ms = 0.0
        call_inference_ms = 0.0
        call_retry_wait_ms = 0.0
        emitted_any_token = False

        for attempt in range(self.max_retries + 1):
            call_timeout = _remaining_timeout(deadline, self.request_timeout_s, self.provider_name)
            attempts_made += 1
            init_ms_before = self.total_client_init_ms
            t0 = time.perf_counter()
            attempt_deadline = time.monotonic() + call_timeout
            try:
                if self._client is None:
                    client, _ = await asyncio.to_thread(self._get_or_create_client)
                else:
                    client, _ = self._get_or_create_client()

                per_call_opts = types.HttpOptions(timeout=max(1000, int(call_timeout * 1000)))
                call_config = (
                    config.model_copy(update={"http_options": per_call_opts})
                    if hasattr(config, "model_copy")
                    else config
                )

                stream_iter = await asyncio.wait_for(
                    client.aio.models.generate_content_stream(
                        model=self.model_name,
                        contents=contents,
                        config=call_config,
                    ),
                    timeout=max(0.25, attempt_deadline - time.monotonic()),
                )

                text_chunks: list[str] = []
                tool_calls: list[ToolCallSpec] = []
                raw_parts: list[Any] = []
                usage_meta: Any = None
                ttft_ms: float | None = None
                fc_counter = 0

                ait = stream_iter.__aiter__()
                try:
                    while True:
                        rem = attempt_deadline - time.monotonic()
                        if rem <= 0.05:
                            raise TimeoutError("Gemini stream chunk timeout exceeded")
                        try:
                            chunk = await asyncio.wait_for(ait.__anext__(), timeout=rem)
                        except StopAsyncIteration:
                            break

                        if getattr(chunk, "usage_metadata", None) is not None:
                            usage_meta = chunk.usage_metadata

                        if chunk.candidates:
                            cand = chunk.candidates[0]
                            if cand.content and cand.content.parts:
                                for part in cand.content.parts:
                                    raw_parts.append(part)
                                    p_text = getattr(part, "text", None)
                                    if p_text and not getattr(part, "thought", False):
                                        text_chunks.append(p_text)
                                        if ttft_ms is None:
                                            ttft_ms = round((time.perf_counter() - t_gen_start) * 1000.0, 2)
                                        emitted_any_token = True
                                        yield LLMStreamEvent(kind="token", delta=p_text)
                                    fc = getattr(part, "function_call", None)
                                    if fc and getattr(fc, "name", None):
                                        args = dict(fc.args) if fc.args else {}
                                        tool_calls.append(
                                            ToolCallSpec(
                                                id=f"call_{fc_counter}_{fc.name}",
                                                name=fc.name,
                                                arguments=args,
                                            )
                                        )
                                        fc_counter += 1
                finally:
                    aclose_fn = getattr(ait, "aclose", None) or getattr(stream_iter, "aclose", None)
                    if callable(aclose_fn):
                        try:
                            await aclose_fn()
                        except Exception:
                            pass

                attempt_wall_ms = (time.perf_counter() - t0) * 1000.0
                init_delta_ms = max(0.0, self.total_client_init_ms - init_ms_before)
                call_client_init_ms += init_delta_ms
                call_inference_ms += max(0.0, attempt_wall_ms - init_delta_ms)
                total_latency_ms = round((time.perf_counter() - t_gen_start) * 1000.0, 2)

                usage = (
                    TokenUsage(
                        input_tokens=getattr(usage_meta, "prompt_token_count", None),
                        output_tokens=getattr(usage_meta, "candidates_token_count", None),
                        total_tokens=getattr(usage_meta, "total_token_count", None),
                    )
                    if usage_meta is not None
                    else None
                )
                yield LLMStreamEvent(
                    kind="final",
                    response=LLMResponse(
                        text="".join(text_chunks).strip(),
                        tool_calls=tool_calls,
                        usage=usage,
                        provider=self.provider_name,
                        model=self.model_name,
                        latency_ms=total_latency_ms,
                        raw_assistant_parts=raw_parts,
                        client_init_ms=round(call_client_init_ms, 2),
                        inference_ms=round(call_inference_ms, 2),
                        retry_wait_ms=round(call_retry_wait_ms, 2),
                        attempts=attempts_made,
                        ttft_ms=ttft_ms,
                    ),
                )
                return
            except AppError:
                raise
            except Exception as exc:
                attempt_wall_ms = (time.perf_counter() - t0) * 1000.0
                init_delta_ms = max(0.0, self.total_client_init_ms - init_ms_before)
                call_client_init_ms += init_delta_ms
                call_inference_ms += max(0.0, attempt_wall_ms - init_delta_ms)
                last_err = exc
                last_category, last_status, retryable = _classify_gemini_exception(exc)
                if not emitted_any_token and retryable and attempt < self.max_retries:
                    delay = _compute_retry_delay(
                        attempt=attempt,
                        base_delay=self.base_retry_delay_s,
                        max_delay=self.max_retry_delay_s,
                        deadline=deadline,
                    )
                    if delay is not None:
                        log_event(
                            logger,
                            "gemini_retry",
                            attempt=attempt + 1,
                            delay_s=round(delay, 2),
                            category=last_category,
                            err=type(exc).__name__,
                        )
                        t_sleep = time.perf_counter()
                        await asyncio.sleep(delay)
                        call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                        continue
                break

        raise AppError(
            code="LLM_PROVIDER_ERROR",
            message=f"Gemini provider failed ({last_category}) after {attempts_made} attempt(s): {type(last_err).__name__ if last_err else 'UnknownError'}",
            status_code=last_status,
            details={
                "provider": self.provider_name,
                "model": self.model_name,
                "category": last_category,
                "attempts": attempts_made,
                "client_init_ms": round(call_client_init_ms, 2),
                "inference_ms": round(call_inference_ms, 2),
                "retry_wait_ms": round(call_retry_wait_ms, 2),
                "retryable": (not emitted_any_token) and last_category in ("rate_limit", "timeout", "upstream_5xx"),
                "emitted_any_token": emitted_any_token,
            },
        )


class _GroqStreamTruncatedError(Exception):
    """Internal marker for premature Groq SSE EOF or incomplete tool-call JSON."""


class GroqProvider(LLMProvider):
    """Groq OpenAI-compatible chat completions provider using a reusable pooled `httpx.AsyncClient`."""

    BASE_URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(
        self,
        api_key: str,
        model: str = "",
        *,
        request_timeout_s: float = 25.0,
        max_retries: int = 2,
        base_retry_delay_s: float = 0.75,
        max_retry_delay_s: float = 4.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.provider_name = "groq"
        self.model_name = model.strip()
        self.request_timeout_s = max(0.5, float(request_timeout_s))
        self.max_retries = max(0, int(max_retries))
        self.base_retry_delay_s = max(0.0, float(base_retry_delay_s))
        self.max_retry_delay_s = max(0.0, float(max_retry_delay_s))

        self._client: httpx.AsyncClient | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None
        self.client_init_count: int = 0
        self.client_reuse_count: int = 0
        self.last_client_init_ms: float = 0.0
        self.total_client_init_ms: float = 0.0

    def _get_or_create_client(self) -> tuple[httpx.AsyncClient, float]:
        """Return the pooled `httpx.AsyncClient` bound to the active running event loop."""
        loop = asyncio.get_running_loop()
        if self._client is not None and not self._client.is_closed and self._client_loop is loop:
            self.client_reuse_count += 1
            return self._client, 0.0

        t0 = time.perf_counter()
        limits = httpx.Limits(
            max_connections=20,
            max_keepalive_connections=10,
            keepalive_expiry=60.0,
        )
        timeout = httpx.Timeout(
            self.request_timeout_s,
            connect=min(10.0, self.request_timeout_s),
        )
        client = httpx.AsyncClient(limits=limits, timeout=timeout)
        init_ms = round((time.perf_counter() - t0) * 1000, 2)

        self._client = client
        self._client_loop = loop
        self.client_init_count += 1
        self.last_client_init_ms = init_ms
        self.total_client_init_ms = round(self.total_client_init_ms + init_ms, 2)
        log_event(
            logger,
            "groq_client_initialized",
            model=self.model_name,
            init_ms=init_ms,
            init_count=self.client_init_count,
        )
        return client, init_ms

    async def warmup(self) -> None:
        if not self.api_key or not self.model_name:
            return
        self._get_or_create_client()

    async def aclose(self) -> None:
        client = self._client
        client_loop = self._client_loop
        self._client = None
        self._client_loop = None
        if client is None or client.is_closed:
            return
        try:
            current_loop = asyncio.get_running_loop()
            if client_loop is None or (client_loop is current_loop and not client_loop.is_closed()):
                await client.aclose()
        except Exception as exc:
            log_event(logger, "groq_client_close_error", err=type(exc).__name__)

    def lifecycle_stats(self) -> dict[str, Any]:
        return {
            "provider": self.provider_name,
            "model": self.model_name,
            "client_active": self._client is not None and not self._client.is_closed,
            "client_init_count": self.client_init_count,
            "client_reuse_count": self.client_reuse_count,
            "last_client_init_ms": self.last_client_init_ms,
            "total_client_init_ms": self.total_client_init_ms,
        }

    def _build_payload(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        stream: bool = False,
    ) -> dict[str, Any]:
        oai_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for msg in messages:
            role = msg["role"]
            if role == "user":
                oai_messages.append({"role": "user", "content": msg["content"]})
            elif role == "assistant":
                entry: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
                if msg.get("tool_calls"):
                    entry["tool_calls"] = [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": json.dumps(tc.get("arguments", {})),
                            },
                        }
                        for tc in msg["tool_calls"]
                    ]
                oai_messages.append(entry)
            elif role == "tool":
                oai_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg["tool_call_id"],
                        "name": msg["name"],
                        "content": msg["content"],
                    }
                )

        oai_tools = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["parameters"],
                },
            }
            for t in tool_schemas
        ]

        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": oai_messages,
            "temperature": 0.2,
        }
        if stream:
            payload["stream"] = True
        if oai_tools:
            payload["tools"] = oai_tools
            payload["tool_choice"] = "auto"
        return payload

    def _validate_configured(self) -> None:
        if not self.api_key:
            raise AppError(
                code="LLM_NOT_CONFIGURED",
                message="GROQ_API_KEY is not configured in .env. Please add your Groq API key.",
                status_code=503,
                details={"provider": self.provider_name, "category": "not_configured", "retryable": False},
            )
        if not self.model_name:
            raise AppError(
                code="LLM_NOT_CONFIGURED",
                message=(
                    "GROQ_MODEL is not configured. Set GROQ_MODEL in .env to a verified "
                    "tool-calling model enabled on your Groq account (for example, 'openai/gpt-oss-120b')."
                ),
                status_code=503,
                details={"provider": self.provider_name, "category": "model_not_configured", "retryable": False},
            )

    @staticmethod
    def _parse_tool_arguments(tool_name: str, raw_args: Any) -> dict[str, Any]:
        if raw_args is None or raw_args == "":
            return {}
        if isinstance(raw_args, dict):
            return dict(raw_args)
        try:
            decoded = json.loads(str(raw_args))
            return decoded if isinstance(decoded, dict) else {}
        except Exception as parse_exc:
            log_event(
                logger,
                "groq_tool_args_parse_error",
                tool_name=tool_name,
                err=type(parse_exc).__name__,
            )
            return {}

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> LLMResponse:
        self._validate_configured()

        payload = self._build_payload(
            system_prompt=system_prompt,
            messages=messages,
            tool_schemas=tool_schemas,
            stream=False,
        )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        last_category = "provider_error"
        last_status = 503
        last_detail = "Unknown error"
        attempts_made = 0
        t_gen_start = time.perf_counter()
        client, call_client_init_ms = self._get_or_create_client()
        call_inference_ms = 0.0
        call_retry_wait_ms = 0.0

        for attempt in range(self.max_retries + 1):
            call_timeout = _remaining_timeout(deadline, self.request_timeout_s, self.provider_name)
            attempts_made += 1
            t0 = time.perf_counter()
            try:
                resp = await asyncio.wait_for(
                    client.post(self.BASE_URL, headers=headers, json=payload, timeout=call_timeout),
                    timeout=call_timeout,
                )
                call_inference_ms += (time.perf_counter() - t0) * 1000.0

                if resp.status_code == 429 or resp.status_code in (500, 502, 503, 504):
                    last_category = "rate_limit" if resp.status_code == 429 else "upstream_5xx"
                    last_status = 504 if resp.status_code == 504 else 503
                    last_detail = f"HTTP {resp.status_code}"
                    if attempt < self.max_retries:
                        retry_after = _parse_retry_after(resp.headers.get("retry-after"))
                        delay = _compute_retry_delay(
                            attempt=attempt,
                            base_delay=self.base_retry_delay_s,
                            max_delay=self.max_retry_delay_s,
                            retry_after=retry_after,
                            deadline=deadline,
                        )
                        if delay is not None:
                            log_event(
                                logger,
                                "groq_retry",
                                attempt=attempt + 1,
                                status=resp.status_code,
                                delay_s=round(delay, 2),
                                category=last_category,
                            )
                            t_sleep = time.perf_counter()
                            await asyncio.sleep(delay)
                            call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                            continue
                    break

                if resp.status_code >= 400:
                    upstream_code = ""
                    upstream_msg = ""
                    try:
                        err_body = resp.json().get("error") or {}
                        upstream_code = str(err_body.get("code") or err_body.get("type") or "")
                        upstream_msg = str(err_body.get("message") or "")[:200]
                    except Exception:
                        upstream_msg = resp.text[:200]
                    detail_suffix = f" ({upstream_code}: {upstream_msg})" if upstream_code else (f": {upstream_msg}" if upstream_msg else "")
                    raise AppError(
                        code="LLM_PROVIDER_ERROR",
                        message=f"Groq API error (HTTP {resp.status_code}) for model '{self.model_name}'{detail_suffix}",
                        status_code=503,
                        details={
                            "provider": self.provider_name,
                            "model": self.model_name,
                            "category": "model_not_found" if upstream_code == "model_not_found" else "client_error",
                            "upstream_status": resp.status_code,
                            "upstream_error_code": upstream_code or None,
                            "attempts": attempts_made,
                            "client_init_ms": round(call_client_init_ms, 2),
                            "inference_ms": round(call_inference_ms, 2),
                            "retry_wait_ms": round(call_retry_wait_ms, 2),
                            "retryable": False,
                        },
                    )

                data = resp.json()
                msg_obj = data["choices"][0]["message"]
                text = (msg_obj.get("content") or "").strip()
                tool_calls: list[ToolCallSpec] = []
                for tc in msg_obj.get("tool_calls") or []:
                    fn = tc["function"]
                    parsed_args = self._parse_tool_arguments(fn.get("name", ""), fn.get("arguments"))
                    tool_calls.append(
                        ToolCallSpec(id=tc["id"], name=fn["name"], arguments=parsed_args)
                    )
                u = data.get("usage") or {}
                usage = TokenUsage(
                    input_tokens=u.get("prompt_tokens"),
                    output_tokens=u.get("completion_tokens"),
                    total_tokens=u.get("total_tokens"),
                )
                total_latency_ms = round((time.perf_counter() - t_gen_start) * 1000.0, 2)
                return LLMResponse(
                    text=text,
                    tool_calls=tool_calls,
                    usage=usage,
                    provider=self.provider_name,
                    model=self.model_name,
                    latency_ms=total_latency_ms,
                    client_init_ms=round(call_client_init_ms, 2),
                    inference_ms=round(call_inference_ms, 2),
                    retry_wait_ms=round(call_retry_wait_ms, 2),
                    attempts=attempts_made,
                )
            except AppError:
                raise
            except (TimeoutError, httpx.TimeoutException) as exc:
                call_inference_ms += (time.perf_counter() - t0) * 1000.0
                last_category = "timeout"
                last_status = 504
                last_detail = type(exc).__name__
                if attempt < self.max_retries:
                    delay = _compute_retry_delay(
                        attempt=attempt,
                        base_delay=self.base_retry_delay_s,
                        max_delay=self.max_retry_delay_s,
                        deadline=deadline,
                    )
                    if delay is not None:
                        log_event(
                            logger,
                            "groq_retry",
                            attempt=attempt + 1,
                            delay_s=round(delay, 2),
                            category="timeout",
                        )
                        t_sleep = time.perf_counter()
                        await asyncio.sleep(delay)
                        call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                        continue
                break
            except Exception as exc:
                call_inference_ms += (time.perf_counter() - t0) * 1000.0
                last_category = "network_error"
                last_status = 503
                last_detail = type(exc).__name__
                if attempt < self.max_retries:
                    delay = _compute_retry_delay(
                        attempt=attempt,
                        base_delay=self.base_retry_delay_s,
                        max_delay=self.max_retry_delay_s,
                        deadline=deadline,
                    )
                    if delay is not None:
                        t_sleep = time.perf_counter()
                        await asyncio.sleep(delay)
                        call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                        continue
                break

        raise AppError(
            code="LLM_PROVIDER_ERROR",
            message=f"Groq provider failed ({last_category}) after {attempts_made} attempt(s): {last_detail}",
            status_code=last_status,
            details={
                "provider": self.provider_name,
                "model": self.model_name,
                "category": last_category,
                "attempts": attempts_made,
                "client_init_ms": round(call_client_init_ms, 2),
                "inference_ms": round(call_inference_ms, 2),
                "retry_wait_ms": round(call_retry_wait_ms, 2),
                "retryable": last_category in ("rate_limit", "timeout", "upstream_5xx", "network_error"),
            },
        )

    @staticmethod
    def _parse_stream_tool_arguments(
        tool_name: str,
        raw_args: str,
        *,
        stream_completed: bool,
    ) -> dict[str, Any]:
        """Strictly parse streamed tool-call JSON arguments; never coerce truncated JSON into `{}`."""
        stripped = (raw_args or "").strip()
        if not stripped:
            if not stream_completed:
                raise _GroqStreamTruncatedError(
                    f"Truncated tool-call arguments for '{tool_name}' before stream completion"
                )
            return {}
        try:
            decoded = json.loads(stripped)
        except Exception as parse_exc:
            log_event(
                logger,
                "groq_stream_tool_args_truncated",
                tool_name=tool_name,
                err=type(parse_exc).__name__,
            )
            raise _GroqStreamTruncatedError(
                f"Incomplete or invalid JSON tool arguments for '{tool_name}'"
            ) from parse_exc
        if not isinstance(decoded, dict):
            raise _GroqStreamTruncatedError(
                f"Non-object JSON tool arguments for '{tool_name}'"
            )
        return decoded

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> AsyncGenerator[LLMStreamEvent, None]:
        """Native SSE streaming via Groq's OpenAI-compatible `stream=True` API."""
        self._validate_configured()

        payload = self._build_payload(
            system_prompt=system_prompt,
            messages=messages,
            tool_schemas=tool_schemas,
            stream=True,
        )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

        last_category = "provider_error"
        last_status = 503
        last_detail = "Unknown error"
        attempts_made = 0
        t_gen_start = time.perf_counter()
        client, call_client_init_ms = self._get_or_create_client()
        call_inference_ms = 0.0
        call_retry_wait_ms = 0.0
        emitted_any_token = False

        for attempt in range(self.max_retries + 1):
            call_timeout = _remaining_timeout(deadline, self.request_timeout_s, self.provider_name)
            attempts_made += 1
            t0 = time.perf_counter()
            attempt_deadline = time.monotonic() + call_timeout
            retry_delay: float | None = None
            retry_status: int | None = None
            should_break = False

            try:
                text_chunks: list[str] = []
                tc_acc: dict[int, dict[str, str]] = {}
                usage_dict: dict[str, Any] = {}
                ttft_ms: float | None = None
                saw_done = False
                saw_finish_reason = False
                saw_any_sse_event = False

                async with client.stream(
                    "POST",
                    self.BASE_URL,
                    headers=headers,
                    json=payload,
                    timeout=call_timeout,
                ) as resp:
                    if resp.status_code == 429 or resp.status_code in (500, 502, 503, 504):
                        call_inference_ms += (time.perf_counter() - t0) * 1000.0
                        last_category = "rate_limit" if resp.status_code == 429 else "upstream_5xx"
                        last_status = 504 if resp.status_code == 504 else 503
                        last_detail = f"HTTP {resp.status_code}"
                        if not emitted_any_token and attempt < self.max_retries:
                            retry_after = _parse_retry_after(resp.headers.get("retry-after"))
                            delay = _compute_retry_delay(
                                attempt=attempt,
                                base_delay=self.base_retry_delay_s,
                                max_delay=self.max_retry_delay_s,
                                retry_after=retry_after,
                                deadline=deadline,
                            )
                            if delay is not None:
                                retry_delay = delay
                                retry_status = resp.status_code
                            else:
                                should_break = True
                        else:
                            should_break = True
                    elif resp.status_code >= 400:
                        call_inference_ms += (time.perf_counter() - t0) * 1000.0
                        raw_err = await resp.aread()
                        upstream_code = ""
                        upstream_msg = ""
                        try:
                            err_body = json.loads(raw_err.decode("utf-8", errors="replace")).get("error") or {}
                            upstream_code = str(err_body.get("code") or err_body.get("type") or "")
                            upstream_msg = str(err_body.get("message") or "")[:200]
                        except Exception:
                            upstream_msg = raw_err.decode("utf-8", errors="replace")[:200]
                        detail_suffix = (
                            f" ({upstream_code}: {upstream_msg})"
                            if upstream_code
                            else (f": {upstream_msg}" if upstream_msg else "")
                        )
                        raise AppError(
                            code="LLM_PROVIDER_ERROR",
                            message=f"Groq API error (HTTP {resp.status_code}) for model '{self.model_name}'{detail_suffix}",
                            status_code=503,
                            details={
                                "provider": self.provider_name,
                                "model": self.model_name,
                                "category": "model_not_found" if upstream_code == "model_not_found" else "client_error",
                                "upstream_status": resp.status_code,
                                "upstream_error_code": upstream_code or None,
                                "attempts": attempts_made,
                                "client_init_ms": round(call_client_init_ms, 2),
                                "inference_ms": round(call_inference_ms, 2),
                                "retry_wait_ms": round(call_retry_wait_ms, 2),
                                "retryable": False,
                                "emitted_any_token": emitted_any_token,
                            },
                        )
                    else:
                        ait = resp.aiter_lines().__aiter__()
                        try:
                            while True:
                                rem = attempt_deadline - time.monotonic()
                                if rem <= 0.05:
                                    raise TimeoutError("Groq stream chunk timeout exceeded")
                                try:
                                    line = await asyncio.wait_for(ait.__anext__(), timeout=rem)
                                except StopAsyncIteration:
                                    break
                                if not line or not line.startswith("data:"):
                                    continue
                                data_str = line[5:].strip()
                                if not data_str:
                                    continue
                                if data_str == "[DONE]":
                                    saw_done = True
                                    break
                                try:
                                    chunk = json.loads(data_str)
                                except Exception:
                                    continue
                                saw_any_sse_event = True

                                u_chunk = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")
                                if isinstance(u_chunk, dict) and u_chunk:
                                    usage_dict = u_chunk

                                choices = chunk.get("choices") or []
                                if not choices:
                                    continue
                                if choices[0].get("finish_reason"):
                                    saw_finish_reason = True
                                delta = choices[0].get("delta") or {}

                                c_delta = delta.get("content")
                                if c_delta:
                                    text_chunks.append(c_delta)
                                    if ttft_ms is None:
                                        ttft_ms = round((time.perf_counter() - t_gen_start) * 1000.0, 2)
                                    emitted_any_token = True
                                    yield LLMStreamEvent(kind="token", delta=c_delta)

                                for dtc in delta.get("tool_calls") or []:
                                    idx = int(dtc.get("index", len(tc_acc)))
                                    entry = tc_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                                    if dtc.get("id"):
                                        entry["id"] = str(dtc["id"])
                                    fn = dtc.get("function") or {}
                                    if fn.get("name"):
                                        entry["name"] += str(fn["name"])
                                    if fn.get("arguments"):
                                        entry["arguments"] += str(fn["arguments"])
                        finally:
                            aclose_fn = getattr(ait, "aclose", None)
                            if callable(aclose_fn):
                                try:
                                    await aclose_fn()
                                except Exception:
                                    pass

                # Sleep strictly AFTER exiting `async with client.stream(...)` so pooled
                # HTTP connections are released back to httpx immediately during backoff.
                if retry_delay is not None:
                    log_event(
                        logger,
                        "groq_retry",
                        attempt=attempt + 1,
                        status=retry_status,
                        delay_s=round(retry_delay, 2),
                        category=last_category,
                    )
                    t_sleep = time.perf_counter()
                    await asyncio.sleep(retry_delay)
                    call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                    continue
                if should_break:
                    break

                call_inference_ms += (time.perf_counter() - t0) * 1000.0
                stream_completed = saw_done or saw_finish_reason
                if not stream_completed:
                    if not saw_any_sse_event:
                        raise _GroqStreamTruncatedError(
                            "Groq SSE stream closed prematurely without events or [DONE]"
                        )
                    raise _GroqStreamTruncatedError(
                        "Groq SSE stream reached premature EOF before [DONE] or finish_reason"
                    )

                tool_calls: list[ToolCallSpec] = []
                for idx in sorted(tc_acc):
                    item = tc_acc[idx]
                    if not item["name"]:
                        continue
                    tc_id = item["id"] or f"call_{idx}_{item['name']}"
                    parsed_args = self._parse_stream_tool_arguments(
                        item["name"],
                        item["arguments"],
                        stream_completed=stream_completed,
                    )
                    tool_calls.append(ToolCallSpec(id=tc_id, name=item["name"], arguments=parsed_args))

                usage = (
                    TokenUsage(
                        input_tokens=usage_dict.get("prompt_tokens"),
                        output_tokens=usage_dict.get("completion_tokens"),
                        total_tokens=usage_dict.get("total_tokens"),
                    )
                    if usage_dict
                    else None
                )
                total_latency_ms = round((time.perf_counter() - t_gen_start) * 1000.0, 2)
                yield LLMStreamEvent(
                    kind="final",
                    response=LLMResponse(
                        text="".join(text_chunks).strip(),
                        tool_calls=tool_calls,
                        usage=usage,
                        provider=self.provider_name,
                        model=self.model_name,
                        latency_ms=total_latency_ms,
                        client_init_ms=round(call_client_init_ms, 2),
                        inference_ms=round(call_inference_ms, 2),
                        retry_wait_ms=round(call_retry_wait_ms, 2),
                        attempts=attempts_made,
                        ttft_ms=ttft_ms,
                    ),
                )
                return
            except AppError:
                raise
            except _GroqStreamTruncatedError as exc:
                last_category = "truncated_stream"
                last_status = 503
                last_detail = str(exc)
                if not emitted_any_token and attempt < self.max_retries:
                    delay = _compute_retry_delay(
                        attempt=attempt,
                        base_delay=self.base_retry_delay_s,
                        max_delay=self.max_retry_delay_s,
                        deadline=deadline,
                    )
                    if delay is not None:
                        log_event(
                            logger,
                            "groq_retry",
                            attempt=attempt + 1,
                            delay_s=round(delay, 2),
                            category="truncated_stream",
                        )
                        t_sleep = time.perf_counter()
                        await asyncio.sleep(delay)
                        call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                        continue
                break
            except (TimeoutError, httpx.TimeoutException) as exc:
                call_inference_ms += (time.perf_counter() - t0) * 1000.0
                last_category = "timeout"
                last_status = 504
                last_detail = type(exc).__name__
                if not emitted_any_token and attempt < self.max_retries:
                    delay = _compute_retry_delay(
                        attempt=attempt,
                        base_delay=self.base_retry_delay_s,
                        max_delay=self.max_retry_delay_s,
                        deadline=deadline,
                    )
                    if delay is not None:
                        log_event(
                            logger,
                            "groq_retry",
                            attempt=attempt + 1,
                            delay_s=round(delay, 2),
                            category="timeout",
                        )
                        t_sleep = time.perf_counter()
                        await asyncio.sleep(delay)
                        call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                        continue
                break
            except Exception as exc:
                call_inference_ms += (time.perf_counter() - t0) * 1000.0
                last_category = "network_error"
                last_status = 503
                last_detail = type(exc).__name__
                if not emitted_any_token and attempt < self.max_retries:
                    delay = _compute_retry_delay(
                        attempt=attempt,
                        base_delay=self.base_retry_delay_s,
                        max_delay=self.max_retry_delay_s,
                        deadline=deadline,
                    )
                    if delay is not None:
                        t_sleep = time.perf_counter()
                        await asyncio.sleep(delay)
                        call_retry_wait_ms += (time.perf_counter() - t_sleep) * 1000.0
                        continue
                break

        raise AppError(
            code="LLM_PROVIDER_ERROR",
            message=f"Groq provider failed ({last_category}) after {attempts_made} attempt(s): {last_detail}",
            status_code=last_status,
            details={
                "provider": self.provider_name,
                "model": self.model_name,
                "category": last_category,
                "attempts": attempts_made,
                "client_init_ms": round(call_client_init_ms, 2),
                "inference_ms": round(call_inference_ms, 2),
                "retry_wait_ms": round(call_retry_wait_ms, 2),
                "retryable": (not emitted_any_token) and last_category in ("rate_limit", "timeout", "upstream_5xx", "network_error", "truncated_stream"),
                "emitted_any_token": emitted_any_token,
            },
        )


class FallbackLLMProvider(LLMProvider):
    """Resilient composite provider that fails over cleanly from primary to secondary
    provider on rate limits (429), timeouts, or transient 5xx errors while enforcing
    a single shared request deadline and never duplicating tool executions."""

    def __init__(
        self,
        providers: list[LLMProvider],
        *,
        turn_deadline_seconds: float = 75.0,
    ) -> None:
        if not providers:
            raise ValueError("FallbackLLMProvider requires at least one provider.")
        self.providers = list(providers)
        self.provider_name = providers[0].provider_name
        self.model_name = providers[0].model_name
        self.turn_deadline_seconds = max(1.0, float(turn_deadline_seconds))

    async def warmup(self) -> None:
        for prov in self.providers:
            await prov.warmup()

    async def aclose(self) -> None:
        for prov in self.providers:
            try:
                await prov.aclose()
            except Exception as exc:
                log_event(
                    logger,
                    "llm_provider_close_error",
                    provider=prov.provider_name,
                    err=type(exc).__name__,
                )

    def lifecycle_stats(self) -> dict[str, Any]:
        return {
            "provider": "fallback",
            "providers": [p.lifecycle_stats() for p in self.providers],
        }

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> LLMResponse:
        effective_deadline = deadline if deadline is not None else (time.monotonic() + self.turn_deadline_seconds)
        t_fb_start = time.perf_counter()
        failures: list[dict[str, Any]] = []
        prior_client_init_ms = 0.0
        prior_inference_ms = 0.0
        prior_retry_wait_ms = 0.0
        prior_attempts = 0

        for idx, prov in enumerate(self.providers):
            remaining = effective_deadline - time.monotonic()
            if remaining <= 0.25:
                failures.append(
                    {
                        "provider": prov.provider_name,
                        "model": prov.model_name,
                        "category": "deadline_exceeded",
                        "status_code": 504,
                    }
                )
                break
            try:
                resp = await prov.generate(
                    system_prompt=system_prompt,
                    messages=messages,
                    tool_schemas=tool_schemas,
                    deadline=effective_deadline,
                )
                if failures:
                    total_fb_ms = round((time.perf_counter() - t_fb_start) * 1000.0, 2)
                    resp.latency_ms = total_fb_ms
                    resp.client_init_ms = round(prior_client_init_ms + resp.client_init_ms, 2)
                    resp.inference_ms = round(prior_inference_ms + resp.inference_ms, 2)
                    resp.retry_wait_ms = round(prior_retry_wait_ms + resp.retry_wait_ms, 2)
                    resp.attempts = prior_attempts + resp.attempts
                return resp
            except AppError as exc:
                category = exc.details.get("category", "provider_error")
                prior_client_init_ms += float(exc.details.get("client_init_ms") or 0.0)
                prior_inference_ms += float(exc.details.get("inference_ms") or 0.0)
                prior_retry_wait_ms += float(exc.details.get("retry_wait_ms") or 0.0)
                prior_attempts += int(exc.details.get("attempts") or 1)
                failures.append(
                    {
                        "provider": prov.provider_name,
                        "model": prov.model_name,
                        "category": category,
                        "status_code": exc.status_code,
                    }
                )
                has_next = idx + 1 < len(self.providers)
                if has_next and (effective_deadline - time.monotonic()) >= 1.0:
                    next_prov = self.providers[idx + 1]
                    log_event(
                        logger,
                        "llm_provider_fallback",
                        from_provider=prov.provider_name,
                        to_provider=next_prov.provider_name,
                        reason_category=category,
                    )
                    continue
                break

        all_timeouts = bool(failures) and all(f["category"] in ("timeout", "deadline_exceeded") for f in failures)
        status_code = 504 if all_timeouts else 503
        summary = ", ".join(f"{f['provider']}:{f['category']}" for f in failures)
        raise AppError(
            code="LLM_PROVIDER_ERROR",
            message=f"All configured LLM providers failed ({summary}). No order was placed.",
            status_code=status_code,
            details={
                "category": "timeout" if all_timeouts else failures[-1]["category"] if failures else "provider_error",
                "provider_failures": failures,
                "attempts": prior_attempts,
                "client_init_ms": round(prior_client_init_ms, 2),
                "inference_ms": round(prior_inference_ms, 2),
                "retry_wait_ms": round(prior_retry_wait_ms, 2),
            },
        )

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        deadline: float | None = None,
    ) -> AsyncGenerator[LLMStreamEvent, None]:
        """Proxy real token streams with clean failover strictly before any token is emitted."""
        effective_deadline = deadline if deadline is not None else (time.monotonic() + self.turn_deadline_seconds)
        t_fb_start = time.perf_counter()
        failures: list[dict[str, Any]] = []
        prior_client_init_ms = 0.0
        prior_inference_ms = 0.0
        prior_retry_wait_ms = 0.0
        prior_attempts = 0
        emitted_any_token = False

        for idx, prov in enumerate(self.providers):
            remaining = effective_deadline - time.monotonic()
            if remaining <= 0.25:
                failures.append(
                    {
                        "provider": prov.provider_name,
                        "model": prov.model_name,
                        "category": "deadline_exceeded",
                        "status_code": 504,
                    }
                )
                break
            saw_final = False
            try:
                async for event in prov.generate_stream(
                    system_prompt=system_prompt,
                    messages=messages,
                    tool_schemas=tool_schemas,
                    deadline=effective_deadline,
                ):
                    if event.kind == "token":
                        emitted_any_token = True
                        yield event
                    elif event.kind == "final" and event.response is not None:
                        saw_final = True
                        resp = event.response
                        if failures:
                            total_fb_ms = round((time.perf_counter() - t_fb_start) * 1000.0, 2)
                            resp.latency_ms = total_fb_ms
                            resp.client_init_ms = round(prior_client_init_ms + resp.client_init_ms, 2)
                            resp.inference_ms = round(prior_inference_ms + resp.inference_ms, 2)
                            resp.retry_wait_ms = round(prior_retry_wait_ms + resp.retry_wait_ms, 2)
                            resp.attempts = prior_attempts + resp.attempts
                        yield LLMStreamEvent(kind="final", response=resp)
                        return

                if not saw_final:
                    if emitted_any_token:
                        raise AppError(
                            code="LLM_PROVIDER_ERROR",
                            message=(
                                f"{prov.provider_name} stream terminated without a final response "
                                "after emitting partial content. No order was placed."
                            ),
                            status_code=503,
                            details={
                                "provider": prov.provider_name,
                                "model": prov.model_name,
                                "category": "incomplete_stream",
                                "emitted_any_token": True,
                                "retryable": False,
                            },
                        )
                    prior_attempts += 1
                    failures.append(
                        {
                            "provider": prov.provider_name,
                            "model": prov.model_name,
                            "category": "empty_stream",
                            "status_code": 503,
                        }
                    )
                    has_next = idx + 1 < len(self.providers)
                    if has_next and (effective_deadline - time.monotonic()) >= 1.0:
                        next_prov = self.providers[idx + 1]
                        log_event(
                            logger,
                            "llm_provider_fallback",
                            from_provider=prov.provider_name,
                            to_provider=next_prov.provider_name,
                            reason_category="empty_stream",
                        )
                        continue
                    break
            except AppError as exc:
                if emitted_any_token or exc.details.get("emitted_any_token"):
                    raise
                category = exc.details.get("category", "provider_error")
                prior_client_init_ms += float(exc.details.get("client_init_ms") or 0.0)
                prior_inference_ms += float(exc.details.get("inference_ms") or 0.0)
                prior_retry_wait_ms += float(exc.details.get("retry_wait_ms") or 0.0)
                prior_attempts += int(exc.details.get("attempts") or 1)
                failures.append(
                    {
                        "provider": prov.provider_name,
                        "model": prov.model_name,
                        "category": category,
                        "status_code": exc.status_code,
                    }
                )
                has_next = idx + 1 < len(self.providers)
                if has_next and (effective_deadline - time.monotonic()) >= 1.0:
                    next_prov = self.providers[idx + 1]
                    log_event(
                        logger,
                        "llm_provider_fallback",
                        from_provider=prov.provider_name,
                        to_provider=next_prov.provider_name,
                        reason_category=category,
                    )
                    continue
                break

        all_timeouts = bool(failures) and all(f["category"] in ("timeout", "deadline_exceeded") for f in failures)
        status_code = 504 if all_timeouts else 503
        summary = ", ".join(f"{f['provider']}:{f['category']}" for f in failures)
        raise AppError(
            code="LLM_PROVIDER_ERROR",
            message=f"All configured LLM providers failed ({summary}). No order was placed.",
            status_code=status_code,
            details={
                "category": "timeout" if all_timeouts else failures[-1]["category"] if failures else "provider_error",
                "provider_failures": failures,
                "attempts": prior_attempts,
                "client_init_ms": round(prior_client_init_ms, 2),
                "inference_ms": round(prior_inference_ms, 2),
                "retry_wait_ms": round(prior_retry_wait_ms, 2),
            },
        )


def validate_runtime_llm_config(settings: Any | None = None) -> None:
    """Fail fast at startup if Groq is enabled (as primary or fallback) without GROQ_MODEL.

    Prevents production deployments from starting up silently believing fallback is
    available when Groq would fail at request time with LLM_NOT_CONFIGURED.
    """
    cfg = settings if settings is not None else get_settings()
    choice = (cfg.llm_provider or "gemini").strip().lower()
    groq_key_set = bool((cfg.groq_api_key or "").strip())
    groq_model_set = bool((cfg.groq_model or "").strip())

    if choice == "groq" and groq_key_set and not groq_model_set:
        raise RuntimeError(
            "Invalid LLM configuration: LLM_PROVIDER='groq' with GROQ_API_KEY set, "
            "but GROQ_MODEL is empty. Set GROQ_MODEL (e.g., 'openai/gpt-oss-120b')."
        )
    if choice != "groq" and cfg.llm_fallback_enabled and groq_key_set and not groq_model_set:
        raise RuntimeError(
            "Invalid LLM fallback configuration: GROQ_API_KEY is set and LLM_FALLBACK_ENABLED=true, "
            "but GROQ_MODEL is empty. Set GROQ_MODEL (e.g., 'openai/gpt-oss-120b') or set "
            "LLM_FALLBACK_ENABLED=false."
        )


_PROVIDER_LOCK = threading.Lock()
_CACHED_PROVIDER: LLMProvider | None = None
_CACHED_PROVIDER_KEY: tuple[Any, ...] | None = None
_RETIRED_PROVIDERS: list[LLMProvider] = []
_PROVIDER_INIT_COUNT: int = 0
_PROVIDER_REUSE_COUNT: int = 0


def _provider_config_key(settings: Any) -> tuple[Any, ...]:
    """Compute a non-secret config fingerprint so cached providers invalidate automatically
    whenever environment/settings change (e.g., in tests) without storing raw API keys."""
    gem_raw = (settings.gemini_api_key or "").strip()
    groq_raw = (settings.groq_api_key or "").strip()
    gem_hash = hashlib.sha256(gem_raw.encode("utf-8")).hexdigest() if gem_raw else ""
    groq_hash = hashlib.sha256(groq_raw.encode("utf-8")).hexdigest() if groq_raw else ""
    return (
        (settings.llm_provider or "gemini").strip().lower(),
        gem_hash,
        (settings.gemini_model or "gemini-2.5-flash").strip(),
        getattr(settings, "gemini_thinking_budget", None),
        groq_hash,
        (settings.groq_model or "").strip(),
        bool(settings.llm_fallback_enabled),
        float(settings.llm_request_timeout_seconds),
        float(settings.llm_turn_deadline_seconds),
        int(settings.llm_max_retries),
        float(settings.llm_retry_base_delay_seconds),
        float(settings.llm_retry_max_delay_seconds),
    )


def _build_llm_provider(settings: Any) -> LLMProvider:
    choice = (settings.llm_provider or "gemini").strip().lower()

    common_kwargs = {
        "request_timeout_s": settings.llm_request_timeout_seconds,
        "max_retries": settings.llm_max_retries,
        "base_retry_delay_s": settings.llm_retry_base_delay_seconds,
        "max_retry_delay_s": settings.llm_retry_max_delay_seconds,
    }
    thinking_budget = getattr(settings, "gemini_thinking_budget", 128)

    gemini = (
        GeminiProvider(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model or "gemini-2.5-flash",
            thinking_budget=thinking_budget,
            **common_kwargs,
        )
        if settings.gemini_api_key.strip()
        else None
    )
    groq = (
        GroqProvider(
            api_key=settings.groq_api_key,
            model=settings.groq_model.strip(),
            **common_kwargs,
        )
        if settings.groq_api_key.strip()
        else None
    )

    ordered: list[LLMProvider] = []
    if choice == "groq":
        if groq:
            ordered.append(groq)
        if settings.llm_fallback_enabled and gemini:
            ordered.append(gemini)
    else:
        if gemini:
            ordered.append(gemini)
        if settings.llm_fallback_enabled and groq:
            if not groq.model_name:
                log_event(
                    logger,
                    "groq_fallback_model_not_configured",
                    hint="Set GROQ_MODEL in .env to a verified tool-calling model (e.g., openai/gpt-oss-120b).",
                )
            ordered.append(groq)

    if len(ordered) > 1:
        return FallbackLLMProvider(
            ordered,
            turn_deadline_seconds=settings.llm_turn_deadline_seconds,
        )
    if len(ordered) == 1:
        return ordered[0]

    # Neither key is configured -> return unconfigured primary so explicit LLM_NOT_CONFIGURED is raised
    if choice == "groq":
        return GroqProvider(api_key="", model=settings.groq_model.strip(), **common_kwargs)
    return GeminiProvider(
        api_key="",
        model=settings.gemini_model or "gemini-2.5-flash",
        thinking_budget=thinking_budget,
        **common_kwargs,
    )


def get_llm_provider() -> LLMProvider:
    """Return the application-scoped reusable LLM provider for the active settings."""
    global _CACHED_PROVIDER, _CACHED_PROVIDER_KEY, _PROVIDER_INIT_COUNT, _PROVIDER_REUSE_COUNT
    settings = get_settings()
    key = _provider_config_key(settings)
    with _PROVIDER_LOCK:
        if _CACHED_PROVIDER is not None and _CACHED_PROVIDER_KEY == key:
            _PROVIDER_REUSE_COUNT += 1
            return _CACHED_PROVIDER
        if _CACHED_PROVIDER is not None:
            _RETIRED_PROVIDERS.append(_CACHED_PROVIDER)
        provider = _build_llm_provider(settings)
        _CACHED_PROVIDER = provider
        _CACHED_PROVIDER_KEY = key
        _PROVIDER_INIT_COUNT += 1
        return provider


async def warmup_llm_provider() -> LLMProvider:
    """Lifecycle startup hook: instantiate and pre-warm reusable provider SDK/HTTP clients."""
    provider = get_llm_provider()
    await provider.warmup()
    log_event(
        logger,
        "llm_provider_warmed_up",
        provider=provider.provider_name,
        model=provider.model_name,
    )
    return provider


async def close_llm_providers() -> None:
    """Lifecycle shutdown hook: close all cached and retired reusable SDK/HTTP clients."""
    global _CACHED_PROVIDER, _CACHED_PROVIDER_KEY
    with _PROVIDER_LOCK:
        to_close: list[LLMProvider] = []
        if _CACHED_PROVIDER is not None:
            to_close.append(_CACHED_PROVIDER)
            _CACHED_PROVIDER = None
        _CACHED_PROVIDER_KEY = None
        if _RETIRED_PROVIDERS:
            to_close.extend(_RETIRED_PROVIDERS)
            _RETIRED_PROVIDERS.clear()

    for prov in to_close:
        try:
            await prov.aclose()
        except Exception as exc:
            log_event(
                logger,
                "llm_provider_shutdown_error",
                provider=prov.provider_name,
                err=type(exc).__name__,
            )
    if to_close:
        log_event(logger, "llm_providers_closed", closed_count=len(to_close))


def get_llm_lifecycle_stats() -> dict[str, Any]:
    """Return non-sensitive lifecycle statistics for cached LLM providers and clients."""
    with _PROVIDER_LOCK:
        active = _CACHED_PROVIDER
        return {
            "provider_init_count": _PROVIDER_INIT_COUNT,
            "provider_reuse_count": _PROVIDER_REUSE_COUNT,
            "active_provider": active.lifecycle_stats() if active is not None else None,
        }
