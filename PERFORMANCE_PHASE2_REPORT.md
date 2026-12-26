# Twiggy Genie â€” Performance Optimization Phase 2 Report

**Date (UTC):** `2026-12-26`
**Phase Objective:** Reuse Gemini (`google-genai`) and Groq (`httpx.AsyncClient`) provider clients safely across requests via application-lifecycle-managed startup warmup and shutdown cleanup, eliminate repeated client initialization and unnecessary TCP/TLS handshakes, separate client-initialization timing from model inference timing, and preserve all retry, timeout, fallback, rate-limit, concurrency, and safety behaviors.
**Production Quotas / Neon Touched:** **None** (all benchmarks ran against a local HTTP/1.1 keep-alive loopback server on `127.0.0.1` using real `google.genai.Client` and real `httpx.AsyncClient` instances; PostgreSQL tests ran against a disposable local PostgreSQL `16.16` instance on `127.0.0.1:5433/twiggy_isolated_test`, subsequently stopped and removed).

---

## 1. Files Changed

### Application Code Modified (2 files)
1. `backend/app/agent/llm_provider.py`
2. `backend/app/main.py`

### Tests Added (1 file)
3. `backend/tests/unit/test_llm_client_lifecycle.py`

### Documentation Added (1 file)
4. `PERFORMANCE_PHASE2_REPORT.md`

*(Zero changes to prompts, model names, config defaults, database schema, frontend code, REST/MCP response schemas, or frozen evaluation/audit artifacts.)*

---

## 2. Exact Changes Made

| Component | File & Symbol(s) | Exact Optimization & Lifecycle Mechanism |
|---|---|---|
| **1. Separate Client Init vs. Inference Telemetry** | `backend/app/agent/llm_provider.py` (`LLMResponse`, `GeminiProvider.generate`, `GroqProvider.generate`, `FallbackLLMProvider.generate`) | Added backward-compatible fields `client_init_ms`, `inference_ms`, `retry_wait_ms`, and `attempts` on `LLMResponse`, and moved `t_gen_start = time.perf_counter()` outside the retry/fallback loops so `latency_ms` accurately captures total wall time across retries and primaryâ†’secondary failover while keeping `client_init_ms` strictly isolated from `inference_ms`. |
| **2. Reusable Thread-Safe Gemini SDK Client** | `backend/app/agent/llm_provider.py` (`GeminiProvider._get_or_create_client`, `_call_sdk`, `warmup`, `close`, `aclose`, `lifecycle_stats`) | Replaced per-call `genai.Client(...)` construction inside `_call_sdk` with a double-checked lock-protected reusable `self._client`. Per-call deadline timeouts are passed immutably via `config.model_copy(update={"http_options": types.HttpOptions(timeout=...)})` (verified thread-safe in `google-genai 1.75.0` `patch_http_options`). Added `warmup()` (offloaded via `asyncio.to_thread`), `close()`, and `aclose()` (closing both sync `client.close()` and async `await client.aio.aclose()`). |
| **3. Reusable Pooled Groq `httpx.AsyncClient`** | `backend/app/agent/llm_provider.py` (`GroqProvider._get_or_create_client`, `generate`, `warmup`, `aclose`, `lifecycle_stats`) | Replaced per-attempt `async with httpx.AsyncClient(...)` with a reusable pooled `httpx.AsyncClient(limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=60.0), timeout=httpx.Timeout(...))` bound safely to the active running event loop (handling test event-loop boundaries cleanly). Client acquisition runs once before the retry loop so retries reuse the same client and TCP socket with per-attempt `timeout=call_timeout`. |
| **4. Config-Fingerprinted Provider Singleton & Lifecycle Hooks** | `backend/app/agent/llm_provider.py` (`_provider_config_key`, `get_llm_provider`, `warmup_llm_provider`, `close_llm_providers`, `get_llm_lifecycle_stats`, `FallbackLLMProvider.warmup/aclose`) | Cached the active provider instance keyed by an immutable SHA-256 config fingerprint (never storing raw API keys in cache keys or stats). Environment/settings changes automatically rebuild the provider while retiring old ones for clean shutdown. `FallbackLLMProvider.aclose()` closes every child provider independently even if one raises. |
| **5. FastAPI Lifespan Startup & Shutdown Integration** | `backend/app/main.py` (`lifespan`) | Invokes `await warmup_llm_provider()` during FastAPI startup (pre-initializing SDK/HTTP clients once before the first request with zero outbound network traffic) and `await close_llm_providers()` inside a `finally:` block on shutdown so zero HTTP sockets leak. |

---

## 3. Before / After Benchmark Results (Real `genai.Client` & Real `httpx.AsyncClient` on Local Loopback Keep-Alive Server)

All 7 scenarios ran against a local HTTP/1.1 keep-alive loopback server on `127.0.0.1` measuring real constructor counts, constructor timings, real TCP connection accepts, retry/fallback behavior, and concurrent multi-user isolation:

| Scenario | Metric | Before Phase 2 | After Phase 2 | Delta / Impact |
|---|---|---:|---:|---:|
| **1. Gemini: 10 sequential turns** (`get_llm_provider` + `generate`) | Wall total (ms) | `2,627.48` | **`337.19`** | **`-87.2%` (`7.8Ã—` faster)** |
| | Provider / Client inits (`reuses`) | `10 / 10 (0)` | **`1 / 1 (9)`** | **`-90.0%` inits** |
| | Client init time (ms) | `2,497.89` | **`293.50`** *(0 ms after call 1)* | **`-88.2%`** |
| | Non-init HTTP/SDK overhead (ms) | `129.59` | **`43.69`** | **`-66.3%`** |
| | TCP connections opened (`10` HTTP reqs) | `10` | **`1`** | **`-90.0%` handshakes** |
| **2. Groq: 10 sequential turns** (`get_llm_provider` + `generate`) | Wall total (ms) | `1,261.23` | **`132.89`** | **`-89.5%` (`9.5Ã—` faster)** |
| | Provider / Client inits (`reuses`) | `10 / 10 (0)` | **`1 / 1 (9)`** | **`-90.0%` inits** |
| | Client init time (ms) | `1,215.15` | **`120.06`** *(0 ms after call 1)* | **`-90.1%`** |
| | Non-init HTTP/JSON overhead (ms) | `46.08` | **`12.83`** | **`-72.2%`** |
| | TCP connections opened (`10` HTTP reqs) | `10` | **`1`** | **`-90.0%` handshakes** |
| **3. Gemini: 2 retries (`429 â†’ 429 â†’ 200`)** | Wall total (ms) | `840.53` | **`310.66`** | **`-63.0%`** |
| | Client inits / TCP connections (`3` attempts) | `3 / 3` | **`1 / 1`** | **`0` new clients on retry** |
| | Reported `latency_ms` accuracy | `269.47` *(dropped `571 ms`!)* | **`308.11`** *(matches wall)* | **Fixed retry telemetry** |
| **4. Groq: 2 retries (`429 â†’ 429 â†’ 200`)** | Wall total (ms) | `389.50` | **`165.42`** | **`-57.5%`** |
| | Client inits / TCP connections (`3` attempts) | `3 / 3` | **`1 / 1`** | **`0` new clients on retry** |
| | Reported `latency_ms` accuracy | `134.46` *(dropped `255 ms`!)* | **`162.75`** *(matches wall)* | **Fixed retry telemetry** |
| **5. Fallback: Gemini `429` â†’ Groq (3 turns, 12 HTTP reqs)** | Wall total (ms) | `2,738.14` | **`567.35`** | **`-79.3%` (`4.8Ã—` faster)** |
| | Total provider inits (`gem+groq+fb`) | `9` | **`3`** *(1 each)* | **`-66.7%`** |
| | `genai.Client` / `httpx.AsyncClient` inits | `9 / 21` | **`1 / 3`** | **`-88.9% / -85.7%`** |
| | Total client init time (ms) | `2,489.70` | **`387.62`** | **`-84.4%`** |
| | TCP connections opened (`12` HTTP reqs) | `12` | **`2`** *(1 Gem + 1 Groq)* | **`-83.3%` handshakes** |
| | Reported `latency_ms` sum accuracy | `362.47` *(dropped `2,375 ms`!)* | **`564.61`** *(matches wall)* | **Fixed fallback telemetry** |
| **6. Groq: 10 concurrent users (2 waves Ã— 5)** | Wall total (ms) | `1,235.10` | **`132.69`** | **`-89.3%` (`9.3Ã—` faster)** |
| | Provider / Client inits | `10 / 10` | **`1 / 1`** | **`-90.0%`** |
| | TCP connections opened (`10` reqs, wave 2 reuse) | `10` | **`5`** | **100% wave-2 reuse** |
| | Cross-user leakage | None | **None (`10/10` exact echo)** | **Verified** |
| **7. Gemini: 10 concurrent users (2 waves Ã— 5)** | Wall total (ms) | `1,307.59` | **`260.62`** | **`-80.1%` (`5.0Ã—` faster)** |
| | Provider / Client inits | `10 / 10` | **`1 / 1`** | **`-90.0%`** |
| | Cumulative client init CPU (ms) | `6,234.09` | **`239.53`** | **`-96.2%` CPU contention** |
| | TCP connections opened (`10` reqs, wave 2 reuse) | `10` | **`5`** | **100% wave-2 reuse** |
| | Cross-user leakage | None | **None (`10/10` exact echo)** | **Verified** |

### FastAPI `lifespan` Startup Warmup & Shutdown Benchmark
Measured via `warmup_llm_provider()` â†’ `10Ã— get_llm_provider()` â†’ `close_llm_providers()` (offline, zero network calls):
- **Startup warmup (`warmup_ms`):** `1,548.75 ms` once at server boot (cold `google.genai` import + `gemini_client_initialized = 328.91 ms` + `groq_client_initialized = 120.51 ms`), eliminating cold import & client init cost from the very first user request (`client_init_ms == 0.0` on every request after startup!).
- **Provider reuse after warmup:** `provider_init_count = 1`, `provider_reuse_count = 10`, both child clients `client_active = True` (`client_init_count = 1` each).
- **Shutdown cleanup (`close_ms`):** `21.47 ms` â€” cleanly closed both clients and reset `active_provider = null`.

---

## 4. Test & Verification Results

| Verification Check | Command | Actual Outcome | Exit Code |
|---|---|---|---:|
| **Ruff Linting** | `ruff check backend/app backend/tests` | `All checks passed!` | `0` |
| **Provider Resilience + New Lifecycle Suite** | `pytest backend/tests/unit/test_llm_resilience.py backend/tests/unit/test_llm_client_lifecycle.py -vv` | **`20 passed, 0 failed`** in `5.03s` (14 existing + 6 new lifecycle/concurrency tests) | `0` |
| **Complete Backend Suite (incl. Live PG 16.16)** | `$env:DATABASE_URL='sqlite:///:memory:'; $env:TEST_POSTGRES_URL=<isolated_pg16>; pytest backend/tests -v -rs` | **`120 passed, 0 failed, 0 skipped`** in `27.59s` (includes 5/5 live PostgreSQL 16.16 transaction tests + 5/5 Phase 1 DB tests + 6/6 Phase 2 lifecycle tests) | `0` |
| **Frontend Tests** | `cd frontend; npm test` | **`12 passed, 0 failed`** (`372.0 ms`) | `0` |
| **Frontend TypeScript + Production Build** | `cd frontend; npm run build` (`tsc -b && vite build`) | **`âœ“ built in 2.25s`** (`1589 modules`) | `0` |
| **Frozen Audit Artifact Integrity (9 / 9)** | SHA-256 check against frozen baseline | **`ALL_9_FROZEN_MATCH=True`** | `0` |
| **Secret Scan & Diff Hygiene** | Scan changed files + `git diff --check` | `PHASE2_SECRET_HITS: []`, `git diff --check` clean | `0` |
| **Disposable PG 16 Cleanup** | `pg_ctl -m fast stop` + `Remove-Item -Recurse -Force` | `POSTGRES_PROCS=0`, `PORT_5433=0`, `DIR_EXISTS=False` | `0` |

---

## 5. Lifecycle, Concurrency & Security Verification

- **No mutable per-user state shared across concurrent requests:** Both `GeminiProvider` and `GroqProvider` hold only static provider credentials, model/retry settings, lock-protected counters, and pooled HTTP clients. All prompts, conversation histories, tool schemas, and deadlines are strictly request-local; verified by 10-user concurrent wave tests (`zero_cross_user_leakage = True`).
- **Per-call timeouts without shared mutation:** Verified `google-genai 1.75.0` `patch_http_options` copies `HttpOptions` and `headers` per request; `GroqProvider` passes `timeout=call_timeout` per `client.post(...)` call.
- **No leaked HTTP connections:** Verified via `test_fastapi_lifespan_warms_up_and_closes_llm_clients_without_leaking_secrets` (`groq_http_client.is_closed is True`, both `client_active is False`, `active_provider is None` after `TestClient` exit) and `test_fallback_provider_closes_all_children_even_if_one_errors`.
- **Zero credential leakage in logs or stats:** Verified `caplog`, `get_llm_lifecycle_stats()`, and `_CACHED_PROVIDER_KEY` never contain raw Gemini or Groq API keys.
- **Prompt, model, and guardrail preservation:** Zero changes to `prompts.py`, `config.py`, `policy_engine.py`, or `commerce_service.py`; all tool-calling, structured output, fallback, and security tests pass unchanged.

---

## 6. Remaining Risks & Next Phases

1. **Sync `asyncio.to_thread` Gemini Call on Hard Timeout:** `GeminiProvider.generate()` still invokes sync `client.models.generate_content` inside `asyncio.to_thread` to preserve compatibility with sync `_call_sdk` hooks and avoid breaking tests. If `asyncio.wait_for` fires before the SDK's own HTTP timeout, the worker thread waits until the socket closes. Moving to native async `await client.aio.models.generate_content_stream(...)` belongs cleanly to the **True Streaming phase**.
2. **Groq HTTP/2 Multiplexing:** `GroqProvider` currently uses HTTP/1.1 persistent keep-alive connections (`max_connections=20`, `max_keepalive_connections=10`), avoiding an extra `h2` dependency while already reusing sockets across requests and concurrent waves (`10 â†’ 1` sequential, `10 â†’ 5` concurrent). Enabling `http2=True` (after pinning `h2` in `requirements.txt`) is an optional later micro-optimization.
3. **Dominant Remaining End-to-End Bottlenecks (Out of Scope for Phase 2):**
   - Tool-result payload compaction & zero-result search hints (`23k` avg input tokens/turn â†’ future **Prompt/Payload Compaction phase**).
   - True async LLM token streaming for lower TTFT (**True Streaming phase**).
   - Frontend post-stream 4â€“6 REST reload removal (`App.tsx`) & Render â†” Neon region co-location.
