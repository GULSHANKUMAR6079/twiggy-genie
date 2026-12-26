# Twiggy Genie — Genie Assistant Performance Optimization & Audit Hardening Report

**Date:** 2026-12-26
**Scope:**
1. **Genie Performance Optimization:** Compact LLM-only catalog projections, Gemini 2.5 Flash bounded `ThinkingConfig`, genuine async token streaming across Gemini/Groq/Fallback, instant optimistic user bubble rendering, SSE `done` hydration eliminating 4 redundant post-stream REST reloads, and safe read-only tool optimizations.
2. **Post-Audit Correctness Hardening:** All 6 correctness fixes from the read-only Genie audit (parallel sibling exception isolation & cancellation propagation, same-batch read-only deduplication, mid-stream P0-3/max-steps fallback corruption guard, Gemini iterator `aclose()` cleanup, Groq backoff-outside-response + premature EOF / truncated tool-call JSON detection, and `FallbackLLMProvider` empty vs. partial-no-`final` stream handling).

**Environment & Isolation:**
- Full backend + PostgreSQL integration suite executed against a disposable, official EDB **PostgreSQL 16.16** cluster (`127.0.0.1:5433/twiggy_isolated_test`, SHA-256 `0E826C1A89861D42EBD2CBBB39A98A6EE500E5A4777851B28649351813A9DD96` verified), stopped and removed after execution.
- Live Chrome CDP benchmarks executed against isolated local FastAPI (`127.0.0.1:8000`, seeded scratch SQLite DB with `120` official restaurants & `3,000` dishes) + rebuilt `frontend/dist` (`127.0.0.1:4173`) under **`250 ms` emulated network RTT** and real `gemini-2.5-flash` inference.
- Production Neon, Render, Vercel, public MCP/REST contracts, and frozen audit/dataset artifacts were **never modified or accessed**.

---

## 1. Executive Summary (Before vs. Post-Fix After)

Measured end-to-end in live headless Chrome at **`250 ms` emulated RTT** on the identical Flow 4 prompt (`"Show me top rated South Indian veg restaurants in Bengaluru"`, fresh authenticated user, 0 prior conversations, `gemini-2.5-flash`):

| Metric (Live Chrome @ `250 ms` RTT) | Before (`FULL_APP_PERFORMANCE_AUDIT.md`) | Post-Optimization Pass 1 | Post-Audit-Fix Pass 2 (Fresh) | Delta (Before → Fresh) |
|---|---:|---:|---:|---:|
| **Optimistic user bubble paint** (Turn 1, new chat) | `297.2 ms` | `13.2 ms` | **`13.2 ms`** | **`-95.6%`** (`-284.0 ms`) |
| **First MCP tool trace visible** | `8,366.0 ms` | `1,926.4 ms` | **`2,307.5 ms`** | **`-72.4%`** (`-6,058.5 ms`) |
| **Time to first streamed token (TTFT)** | `10,662.1 ms` | `3,277.5 ms` | **`3,824.2 ms`** | **`-64.1%`** (**2.79× faster**) |
| **Total turn settled in UI** | `10,933.0 ms` | `3,870.5 ms` | **`4,368.5 ms`** | **`-60.0%`** (**2.50× faster**) |
| **API requests per Genie turn** (Turn 1 / Turn 2) | `6` / `5` | `2` / `1` | **`2` / `1`** | **`-66.7%` / `-80.0%`** |
| **Redundant post-stream REST `GET` reloads** | `4` (`+261.1 ms` tail) | `0` (`0 ms`) | **`0`** (`0 ms`) | **`-100%`** |
| **Progressive live DOM growth samples** | Batch dump (`97.5%` wait) | `9` samples (`593 ms`) | **`8` samples** (`544 ms`) | Genuine streaming |
| **Scroll behavior during live streaming** | `6` smooth scrolls | `11` `'auto'` + `1` `'smooth'` | **`12` `'auto'` + `1` `'smooth'`** | Zero scroll thrash |

**LLM-Only Catalog Payload Compaction (public `/mcp` & REST contracts 100% unchanged):**

| Tool Call (Seeded Dataset) | Raw MCP JSON | Old LLM Framed Payload | New LLM Framed Payload | Reduction |
|---|---:|---:|---:|---:|
| `search_restaurants` (Bengaluru, `veg_only=true`, `limit=10`) | `24,575 chars` | `24,700 chars` (`~6,175 est. tok`) | **`7,177 chars`** (`~1,794 est. tok`) | **`-70.9%`** |
| `search_restaurants` (Bengaluru, South Indian, `veg_only=true`, `limit=8`) | `5,042 chars` | `5,167 chars` (`~1,292 est. tok`) | **`1,485 chars`** (`~371 est. tok`) | **`-71.3%`** |
| `get_menu` (`R001`, 25 dishes) | `10,814 chars` | `10,939 chars` (`~2,735 est. tok`) | **`4,107 chars`** (`~1,027 est. tok`) | **`-62.5%`** |

---

## 2. Audit Correctness Fixes Implemented

1. **Orchestrator Parallel Partial Failures & Cancellation (`backend/app/agent/orchestrator.py`)**
   - Switched parallel read-only batch execution to `asyncio.gather(*unique_coros, return_exceptions=True)`.
   - Explicitly checks for `BaseException` (not `Exception`) first so `asyncio.CancelledError` propagates immediately and is never converted into a tool error.
   - Isolates per-tool `Exception`s into structured `(False, {"error": {"code": "TOOL_EXECUTION_ERROR", ...}}, 0.0, msg, "TOOL_EXECUTION_ERROR")` traces so healthy sibling results survive intact and every `tool_start` receives a matching `tool_end` in original deterministic order with exact `tool_call_id` mapping.
2. **Same-Batch Read-Only Deduplication (`backend/app/agent/orchestrator.py`)**
   - Canonicalizes `f"{tc.name}:{_canonical_tool_args_key(tc.arguments)}"` across `READ_ONLY_TOOLS` (`search_restaurants`, `get_menu`, `view_cart`, `track_order`).
   - Dispatches strictly one worker per unique call key in a parallel batch and fans the result back to every original `tc.id` / `step_id` in original deterministic order (emitting `cart_update` at most once per batch).
   - Never runs or deduplicates mutations (`add_to_cart`, `preview_order`, `place_order`, `cancel_order`); mixed read+mutation batches always execute sequentially.
3. **Mid-Stream Fallback Corruption Guard (`backend/app/agent/orchestrator.py`)**
   - Hardened both P0-3 degenerate retry and max-steps final synthesis blocks: tracks `retry_emitted` / `synth_emitted` outside `try ... except`.
   - If any content token has already been emitted to the client and the stream subsequently errors or ends without a `final` response, propagates the error cleanly instead of falling through to `build_deterministic_tool_fallback(...)` and concatenating duplicate text.
   - Preserves pre-first-token retry and deterministic fallback when zero content tokens were emitted.
4. **Gemini Stream Cleanup (`backend/app/agent/llm_provider.py`)**
   - Wrapped `stream_iter` iteration in `try ... finally` calling `await aclose()` on `ait` / `stream_iter` when present, guaranteeing cleanup on chunk timeout, mid-stream error, or `asyncio.CancelledError`.
   - Preserves `emitted_any_token` pre-token-only retry guard and `CancelledError` propagation.
5. **Groq Stream Correctness (`backend/app/agent/llm_provider.py`)**
   - Moved retry backoff `await asyncio.sleep(retry_delay)` outside `async with client.stream(...)` so pooled `httpx` connections are released immediately during backoff.
   - Added `_GroqStreamTruncatedError` and `_parse_stream_tool_arguments(..., stream_completed=...)` to detect premature EOF (neither `data: [DONE]` nor `finish_reason`) and reject incomplete/invalid streamed tool-call JSON rather than coercing it to `{}`.
   - Wrapped `resp.aiter_lines()` in `try ... finally` `aclose()` inside `async with client.stream(...)` so HTTP connections and line iterators close cleanly on cancellation and errors, with zero retries after token emission.
6. **Fallback Stream Completion (`backend/app/agent/llm_provider.py`)**
   - Added `saw_final` tracking per provider in `FallbackLLMProvider.generate_stream()`.
   - An empty stream (`not saw_final and not emitted_any_token`) records an `empty_stream` failure and allows safe pre-token failover to the secondary provider.
   - A partial stream (`not saw_final and emitted_any_token`) raises `AppError(..., category="incomplete_stream", emitted_any_token=True)` immediately without switching providers.
   - Preserves `asyncio.CancelledError` propagation without invoking secondary providers.

---

## 3. Exact Files Changed

### Backend
- `backend/app/agent/orchestrator.py` — Live `_invoke_llm_stream` forwarding (no 48-char fake chunking), parallel read-only batching with `return_exceptions=True`, cancellation propagation, same-batch deduplication, mid-stream P0-3/max-steps fallback corruption guards, zero-result search dedup, and deterministic post-`place_order` empty cart projection.
- `backend/app/agent/llm_provider.py` — Gemini 2.5 bounded `ThinkingConfig` + `generate_stream` (`aclose()` cleanup), Groq `generate_stream` (backoff outside response context, premature EOF + truncated tool-call JSON detection, `aclose()` cleanup), `FallbackLLMProvider.generate_stream` (`saw_final` empty vs. partial stream completion guard), and `gemini_thinking_budget` config fingerprinting.
- `backend/app/agent/prompts.py` — LLM-only catalog compaction for `search_restaurants` and `get_menu` inside `frame_untrusted_tool_output()` (deep copy, pre-trim injection stripping, conservative unknown Jain/allergen preservation, zero-result `catalog_hint`).
- `backend/app/core/config.py` & `.env.example` — Added `GEMINI_THINKING_BUDGET=128`.

### Frontend
- `frontend/src/types.ts` & `frontend/src/api.ts` — Typed `TokenUsage`, `AgentTurnResult`, and `StreamHandlers.onDone`.
- `frontend/src/chatSync.ts` *(new)* — Pure SSE hydration helpers (`reconcileUserMessageId`, `appendOrReplaceAssistantMessage`, `upsertConversationSummaryFromTurn`, `upsertOrderInList`, `needsOrdersRefreshFromTraces`).
- `frontend/src/App.tsx` — Instant optimistic user bubble before `createConversation` + full SSE `meta`/`order_placed`/`done` state hydration eliminating 4 redundant post-stream REST reloads.
- `frontend/src/components/ChatView.tsx` — `scrollIntoView({ behavior: isStreaming ? 'auto' : 'smooth' })`.

### Tests & Documentation
- `backend/tests/integration/test_genie_performance.py` *(new — 16 tests covering all performance optimizations & all audit correctness fixes)*
- `frontend/tests/chatStreamSync.test.ts` *(new — 6 tests covering SSE hydration & optimistic user bubble ordering)*
- `GENIE_PERFORMANCE_REPORT.md` *(this report)*

---

## 4. Fresh Post-Fix Benchmark Results

### 4.1 Live Chrome CDP Flow 4 @ `250 ms` Emulated RTT (`frontend/dist`)

| Metric | BEFORE (Turn 1) | Fresh AFTER (Turn 1, New Chat) | Fresh AFTER (Turn 2, Existing Chat `get_menu`) |
|---|---:|---:|---:|
| Optimistic user bubble | `297.2 ms` | **`13.2 ms`** | **`11.2 ms`** |
| First MCP tool trace | `8,366.0 ms` | **`2,307.5 ms`** | **`1,355.9 ms`** |
| First streamed token (TTFT) | `10,662.1 ms` | **`3,824.2 ms`** | **`3,764.4 ms`** |
| Turn settled in UI | `10,933.0 ms` | **`4,368.5 ms`** | **`3,949.5 ms`** |
| Streaming DOM growth samples | Batch dump | **`8`** (`544.3 ms` span) | **`4`** (`185.1 ms` span) |
| API calls count | `6` | **`2`** | **`1`** |
| Post-stream REST `GET`s | `4` (`+261.1 ms`) | **`0`** | **`0`** |
| Error banner | `null` | `null` | `null` |

### 4.2 Direct SSE Stream Measurements (Localhost FastAPI + Real `gemini-2.5-flash`)

Prompt: `"Show me top rated South Indian veg restaurants in Bengaluru"`:

| Metric | Pass 1 Run 1 / Run 2 | Fresh Post-Fix Run 1 / Run 2 |
|---|---|---|
| Provider / Model | `gemini` / `gemini-2.5-flash` | `gemini` / `gemini-2.5-flash` |
| SSE `meta` event | `24.4 ms` / `16.8 ms` | `23.9 ms` / `16.9 ms` |
| First `tool_start` (`search_restaurants`) | `1,171.6 ms` / `1,553.8 ms` | `9,200.7 ms` / `3,888.3 ms` *(upstream Gemini variance)* |
| Tool execution duration | `10.32 ms` / `7.39 ms` | `10.00 ms` / `5.40 ms` |
| First `token` SSE event (TTFT) | `3,037.2 ms` / `2,877.3 ms` | `16,290.2 ms` / `10,277.1 ms` *(upstream Gemini variance)* |
| Live token chunks / span | `9` (`539.1 ms`) / `8` (`474.2 ms`) | `9` (`488.7 ms`) / `9` (`439.0 ms`) |
| Token usage (`input` / `output` / `total`) | `6,823` / `225` / `7,048` & `6,975` / `224` / `7,461` | `6,823` / `240` / `7,063` & `6,823` / `225` / `7,048` |
| Errors | `none` | `none` |

*(Note: During the fresh direct SSE runs immediately preceding Chrome, Google's Gemini 2.5 Flash endpoint exhibited a temporary upstream latency spike—`16.29 s` then `10.28 s`, settling back to `3.82 s` TTFT during the Chrome Flow 4 runs moments later. Local tool execution stayed `5.4–10.0 ms` and token usage stayed identical at `6,823` input tokens.)*

---

## 5. Verification & Test Suite Results

| Check | Command / Environment | Result |
|---|---|---|
| **Ruff Linter** | `ruff check backend/app backend/tests` | **PASS** (`0` issues, exit `0`) |
| **Genie Performance & Correctness Suite** | `pytest backend/tests/integration/test_genie_performance.py -v` | **PASS** (`16/16 passed` in `5.24s`) |
| **Full Backend + Live PostgreSQL 16.16 Suite** | Isolated EDB PostgreSQL 16.16 (`127.0.0.1:5433/twiggy_isolated_test`, SHA-256 verified) + `pytest backend/tests -q -rs` | **PASS** (**`150 passed, 0 failed, 0 skipped`** in `53s`; all `9/9` PostgreSQL transaction/migration/concurrency tests executed live) |
| **Frontend Test Suite** | `cd frontend; npm test` | **PASS** (**`50/50 passed`** across 7 suites, incl. `6/6` `chatStreamSync.test.ts`) |
| **Frontend Production Build** | `cd frontend; npm run build` (`tsc -b && vite build`) | **PASS** (clean build in `3.90s`) |
| **Public MCP/REST & Frozen Artifacts** | `git status --short audit data/raw backend/app/mcp backend/app/api backend/app/services backend/app/schemas` | **PASS** (`0` modifications) |
| **Cleanup Verification** | Temp PG 16.16 stopped & removed; temp `uvicorn`, `dist_proxy_server.py`, and scratch DB removed | **PASS** (`OPEN_PORTS=0`, `PG_PROCS=0`, `TEMP_DIR_REMOVED=True`) |

---

## 6. Remaining Limitations

1. **Upstream Gemini 2.5 Flash Tail Latency Variance:** Even with `thinking_budget=128`, pooled clients, and `71%` smaller catalog payloads, external Gemini API inference latency fluctuates significantly under upstream load (observed `2.88–3.82 s` TTFT in normal runs vs. `10.28–16.29 s` during a transient upstream spike across 2 sequential LLM round trips).
2. **Static Prompt + 8 Tool Schema Input Token Baseline (`~3,000` tok/step):** On a small search (`~371` compacted catalog tokens), `~6,000` of the `6,823` total input tokens across 2 LLM steps come from the repeated system prompt + 8 JSON tool schemas.
3. **Production Render ↔ Neon RTT & Cold Starts:** Local benchmarks used SQLite (`5–10 ms` tool time); production Render + Neon adds cross-region DB RTT per tool call and free-tier cold starts.
4. **First-Turn `POST /api/chat/conversations` RTT (`~278 ms` at `250 ms` RTT):** Although the user's bubble paints in `13.2 ms`, opening the SSE stream on a brand-new conversation still waits one RTT for conversation creation.
5. **Python Thread Cancellation Semantics (`asyncio.to_thread`):** When `asyncio.CancelledError` aborts a parallel read-only DB batch, cancellation propagates immediately out of the coroutine and never emits fake tool errors, though an already-started worker thread running a read-only SQL query finishes its short read in the background before releasing its session.
