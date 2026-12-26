# Twiggy Genie â€” End-to-End Latency & Performance Audit

**Audit Date (UTC):** `2026-12-26`
**Audit Scope:** Read-only code, SQL-query, payload, and historical telemetry audit of `D:\Twiggy`
**Deployed Environment Under Review (NOT modified or queried during this audit):**
- Frontend: `https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app` (Vercel)
- Backend: `https://twiggy-genie-api-e9rq.onrender.com` (Render Free Docker container, `uvicorn` single worker)
- Database: Neon Serverless PostgreSQL (remote TLS; **never accessed during this audit**)
- Repository: `https://github.com/GULSHANKUMAR6079/twiggy-genie` (HEAD `9f17e16`)

> **Measurement Discipline:** Every figure in this report is labeled as either **(a) Measured Historical Telemetry** (from `evals/results/latest.json`, `audit/reports/FINAL_AUDIT_RESULTS.json`, `audit/reruns/20261225T113500Z/RERUN_RESULTS.json`, and `audit/development/GROQ_MODEL_COMPARISON.md`), **(b) Measured Local Instrumentation** (SQLAlchemy query/commit/checkout hooks on a disposable local SQLite DB seeded with the official `120` restaurants / `3,000` dishes dataset, plus local `google-genai` client instantiation timing), or **(c) Modeled Remote RTT Estimate** (`measured_round_trips Ã— RTT_band`) where live Neon/Render network probes were intentionally withheld to obey strict non-production-access rules.

---

## Executive Summary & Deconstruction of the `~5,900 ms` Observation

Previously, the Genie frontend displayed **`~5,900 ms` for five MCP tool calls**. Code inspection and SQL profiling prove two critical facts that prevent misdiagnosing the system:

1. **What the `~5,900 ms` badge actually measures â€” and what it hides:**
   - `frontend/src/components/ToolTraceCard.tsx:16` computes `const totalMs = traces.reduce((acc, t) => acc + (t.duration_ms || 0), 0)`.
   - Each `duration_ms` comes strictly from backend `execute_mcp_tool()` (`backend/app/agent/tool_executor.py:158-193`), wrapping `_run_tool()` (`backend/app/mcp/tools.py:57-76`).
   - It measures **only backend MCP tool execution** (DB connection checkout + `pool_pre_ping` + `load_user_full` + SQL queries + `commit()` + Pydantic serialization). It **excludes** LLM inference, pre-LLM auth/session setup, post-stream REST reloads, and browser network latency.

2. **Why 5 local SQLite tool calls take `29â€“147 ms` yet 5 live Render â†’ Neon tool calls reach `~5,900 ms`:**
   - In the 40-intent local SQLite benchmark (`evals/results/latest.json`), total backend tool time averaged **`61.63 ms`** (`p50 = 56.56 ms`, `p95 = 139.35 ms`, `max = 167.99 ms`).
   - However, our SQLAlchemy query profiler proves that a 5-tool chain (`search_restaurants â†’ get_menu â†’ add_to_cart â†’ view_cart â†’ preview_order`) executes **17 SQL statements + 2 `COMMIT`s + 6 `pool_pre_ping` (`SELECT 1`) checkouts = 25 sequential PostgreSQL network round-trips** (rising to **28â€“34 sequential round-trips** if two cart mutations or `add_to_cart(action="set")` occur).
   - Over Render Free â†’ Neon Serverless TLS, **`25â€“34` sequential round-trips Ã— `150â€“220 ms` cross-region RTT = `3,750â€“7,480 ms`** â€” quantitatively accounting for the observed `~5,900 ms` (especially if the first query incurs a Neon scale-to-zero wake or `0.1 vCPU` ORM hydration).

3. **The larger end-to-end reality:**
   - Even when DB latency is near zero (local SQLite), **end-to-end turn latency averages `10,774.84 ms` (`p50 = 7,999.59 ms`, `p95 = 24,666.15 ms`, `p99 = 34,526.63 ms`, `max = 40,070.38 ms`)** across the 40 official intents!
   - **75.03%** (`8,083.97 ms` avg) is **reported LLM generation**, and **24.40%** (`2,629.24 ms` avg, `max = 19,727.85 ms`!) is **unattributed non-tool overhead** caused by (i) **`genai.Client()` re-instantiation taking `~245 ms` per single LLM step** (`242â€“348 ms` measured locally Ã— 2â€“9 steps/turn!) and (ii) **retry/backoff latency silently dropped** when `t0 = time.perf_counter()` resets inside the retry loop.
   - Because there is **zero true LLM token streaming** (`orchestrator.py:767-770` slices the already-finished reply into 48-char fake SSE chunks), **Time-To-First-Token (TTFT) â‰ˆ 100% of total turn latency** (`8â€“25+ seconds`).

---

## 1. Architecture & Complete End-to-End Request-Flow Trace

### 1.1 Logical Request Path

```mermaid
sequenceDiagram
    autonumber
    participant UI as Genie React UI (Vercel)
    participant API as FastAPI chat.py (Render)
    participant DB as Neon PostgreSQL (TLS)
    participant OR as Agent Orchestrator
    participant LLM as Gemini / Groq API
    participant MCP as MCP Tool Layer (mcp/tools.py)

    UI->>API: POST /api/chat/conversations/{id}/messages/stream (Bearer)
    Note over API,DB: SEQUENTIAL Pre-LLM Setup (3 Sessions, 14 PG RTTs!)
    API->>DB: Session #1 (get_db): SELECT auth_token + UPDATE last_used_at + COMMIT + pre-ping #2 + load_user_full (6 RTTs)
    API->>DB: Session #2 (check_db, BLOCKS event loop): pre-ping + load_user_full + load_conversation_owned (3 RTTs)
    API->>DB: Session #3 (event_generator, HELD OPEN for entire SSE turn!): pre-ping + load_user_full + load_conversation_owned + INSERT user_msg + COMMIT + refresh + get_cart (5+ RTTs)

    loop Step 1..8 (STRICTLY SEQUENTIAL: MAX_AGENT_STEPS = 8)
        OR->>LLM: Fresh genai.Client() (~245ms init) or fresh httpx.AsyncClient() (new TCP+TLS) + full prompt (~2.9k tok) + growing tool JSONs
        LLM-->>OR: Full non-streaming response (tool_calls[] OR final text)
        loop For each tc in resp.tool_calls (STRICTLY SEQUENTIAL)
            OR-->>UI: SSE event: tool_start
            OR->>MCP: asyncio.to_thread(execute_mcp_tool)
            MCP->>DB: Fresh SessionLocal() -> pre-ping SELECT 1 + load_user_full (4-table join) + tool SQL + COMMIT (+ expire_all 2nd checkout on cart writes!)
            DB-->>MCP: Rows
            MCP-->>OR: Pydantic model_dump(mode="json") -> 0.7 KB to 24.7 KB JSON
            OR-->>UI: SSE event: tool_end (+ cart_update / preview / order_placed)
        end
    end

    Note over OR,UI: Post-hoc FAKE streaming (chunk_size=48 after final LLM completes!)
    OR-->>UI: SSE event: token (N chunks, asyncio.sleep(0))
    OR->>DB: Session #3 (BLOCKS event loop): INSERT assistant_msg + UPDATE conv + COMMIT + refresh
    OR-->>UI: SSE event: done (contains assistant_message, traces, cart, preview, order)

    Note over UI,DB: PARALLEL Post-Stream Fan-Out (4 REST calls = 33 PG RTTs; 6 REST calls on order_placed!)
    par App.tsx:264-269 unconditional reload
        UI->>API: GET /api/chat/conversations/{id} (6 auth RTTs + conv)
        UI->>API: GET /api/chat/conversations (6 auth RTTs + all convs & msgs)
        UI->>API: GET /api/cart (6 auth RTTs + cart)
        UI->>API: GET /api/orders (6 auth RTTs + N+1 orders reload!)
    end
```

### 1.2 Explicit Sequential vs. Parallel Operation Map

| Phase | Operations | Execution Mode | Evidence (`file:line`) |
|---|---|---|---|
| **Pre-LLM Auth & Ownership** | `get_current_user` â†’ `check_db` ownership check â†’ `event_generator` reload â†’ `user_msg` commit â†’ `get_cart()` | **Strictly Sequential** (3 separate DB sessions; Sessions #2 & #3 run synchronously inside `async def`) | `backend/app/api/chat.py:114-140`, `backend/app/agent/orchestrator.py:362-386` |
| **Agent Reasoning Steps** | Step `k` LLM inference â†’ tool execution â†’ Step `k+1` LLM inference (up to `MAX_AGENT_STEPS=8`) | **Strictly Sequential** | `backend/app/agent/orchestrator.py:424-764` |
| **Multi-Tool Calls Within 1 LLM Turn** | `for tc in resp.tool_calls:` (even when LLM emits multiple read-only calls simultaneously) | **Strictly Sequential** (`await asyncio.to_thread(...)` inside `for` loop) | `backend/app/agent/orchestrator.py:584, 668-673` |
| **Inside Each MCP Tool** | `SessionLocal()` â†’ `pool_pre_ping` â†’ `load_user_full()` â†’ tool SQL â†’ `COMMIT` â†’ (on cart writes) `expire_all()` â†’ 2nd `pool_pre_ping` â†’ reload `User` + `Cart` | **Strictly Sequential** | `backend/app/mcp/tools.py:57-76`, `backend/app/services/commerce_service.py:487-590` |
| **LLM Retries & Failover** | Primary attempt 0 â†’ sleep â†’ attempt 1 â†’ sleep â†’ attempt 2 â†’ Secondary provider attempts 0..2 | **Strictly Sequential** (bounded by shared `turn_deadline=75s`) | `backend/app/agent/llm_provider.py:283-351, 488-629, 664-717` |
| **Post-`place_order` Cart Refresh** | `place_order` tool â†’ extra `execute_mcp_tool(user.id, "view_cart", {})` | **Strictly Sequential** | `backend/app/agent/orchestrator.py:710-721` |
| **Token Delivery to UI** | Full LLM completion awaited â†’ sliced into 48-char chunks (`for i in range(0, len(final_text), 48)`) | **Strictly Sequential (Post-Hoc)** | `backend/app/agent/orchestrator.py:767-770` |
| **Post-Stream Frontend Refresh** | `Promise.all([openConversation, refreshConversations, refreshCart, refreshOrders])` (plus earlier `onOrderPlaced` unawaited `refreshOrders` + `refreshCart`) | **Parallel on Client** (4â€“6 concurrent HTTP requests hitting a single Render uvicorn worker + 5-conn default SQLAlchemy pool!) | `frontend/src/App.tsx:251-252, 264-269` |
| **External `/mcp` Client Calls** | `MCPBearerAuthMiddleware` sync DB auth (6 RTTs) â†’ FastMCP tool dispatch â†’ `_run_tool` fresh DB session + `load_user_full` AGAIN | **Strictly Sequential** (auth runs on `async def` event loop) | `backend/app/mcp/server.py:217-268`, `backend/app/mcp/tools.py:57-76` |

---

## 2. Current Latency Instrumentation Inventory & Blind Spots

### 2.1 Currently Available Instrumentation

| Layer | Location | Measured Signals | Notes |
|---|---|---|---|
| **Turn Orchestrator** | `backend/app/agent/orchestrator.py:357, 784-821` | `total_latency_ms`, `llm_latency_ms` (sum of `resp.latency_ms`), `tool_latency_ms` (sum of `trace.duration_ms`), `tool_count`, `provider`, `model`, `usage` (`input_tokens`, `output_tokens`, `total_tokens`) | Logged via `agent_turn_completed` and returned in SSE `done` event (`AgentTurnResultOut`). |
| **LLM Providers** | `backend/app/agent/llm_provider.py:286, 297, 491, 498` | `LLMResponse.latency_ms` per successful call, `TokenUsage`, retry events (`gemini_retry`, `groq_retry`, `llm_provider_fallback`) | **Defective for failed attempts/retries** (see Â§2.2). |
| **MCP Tool Executor** | `backend/app/agent/tool_executor.py:174-193` & `backend/app/mcp/tools.py:59-75` | Per-tool `duration_ms`, `status`, `error_code`, logged as `mcp_tool_success` / `mcp_tool_error` | Double-timed (once inside `_run_tool`, once outside in `execute_mcp_tool` including `model_dump(mode="json")`). |
| **Frontend UI** | `frontend/src/components/ToolTraceCard.tsx:16, 42, 63` | Displays per-step `Math.round(step.duration_ms)` and summed `Verified â€¢ {Math.round(totalMs)}ms` | Does **not** display LLM latency, TTFT, total wall-clock latency, or provider/token usage (`done` event metadata is currently discarded by `App.tsx`!). |
| **Evaluation Suite** | `evals/metrics.py:67-86` | `avg`, `median`, `p95` for `total`, `llm_generation`, and `backend_tools`; `sum(input_tokens)`, `sum(output_tokens)` | Omits `p99`, `TTFT`, per-tool breakdown, LLM step count, retry count, and real cost calculation. |

### 2.2 Critical Instrumentation Blind Spots Discovered

1. **Silently Dropped Retry & Failover Latency (Measured up to `19,728 ms` missing!):**
   - Both `GeminiProvider.generate()` (`llm_provider.py:286`) and `GroqProvider.generate()` (`llm_provider.py:491`) set `t0 = time.perf_counter()` **inside** `for attempt in range(self.max_retries + 1):`.
   - When Attempt 0 fails after several seconds and sleeps, or when Gemini fails and `FallbackLLMProvider` switches to Groq, `LLMResponse.latency_ms` reports **only the final successful attempt**.
   - In `evals/results/latest.json`, the unattributed residual (`total_latency_ms - llm_latency_ms - tool_latency_ms`) averaged **`2,629.24 ms` (`24.40%` of total latency!)**, with `p95 = 9,664.77 ms` and `max = 19,727.85 ms` (Intent #36: `total = 25,855.6 ms`, `llm = 6,087.8 ms`, `tool = 40.0 ms`, **unattributed = `19,727.9 ms`**).
2. **Zero Time-To-First-Token (TTFT) Instrumentation:** Neither backend nor frontend records time from HTTP POST to first visible assistant token or first `tool_start` event.
3. **Zero DB vs. Python Compute Split:** `duration_ms` bundles connection pool checkout, `pool_pre_ping` `SELECT 1`, SQL query RTT, `COMMIT` RTT, ORM hydration, and Pydantic JSON serialization into one opaque scalar.
4. **Zero `X-Process-Time-Ms` / REST Endpoint Timing Middleware:** `request_context_middleware` (`backend/app/main.py:52-63`) sets `X-Request-Id` but emits no route duration metric.
5. **No Per-Step LLM Call Count:** `AgentTurnResultOut` records `tool_traces` count, not the actual number of LLM HTTP round-trips (which can differ when degenerate-response retries, `MAX_AGENT_STEPS` synthesis, or multi-tool turns occur).

---

## 3. Empirical Baseline Measurements

### 3.1 Historical Telemetry Analysis (`evals/results/latest.json` â€” 40 Official Intents, Local SQLite + `gemini-2.5-flash`)

| Metric | Min | Avg | p50 (Median) | p95 | p99 | Max | Share of Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Total Turn Latency (ms)** | `3,170.53` | **`10,774.84`** | `7,999.59` | **`24,666.15`** | **`34,526.63`** | `40,070.38` | `100.0%` |
| **Reported LLM Latency (ms)** | `2,456.37` | **`8,083.97`** | `6,136.96` | `18,469.69` | `29,620.09` | `35,900.58` | **`75.03%`** |
| **Unattributed Overhead (`tot - llm - tool`, ms)** | `492.09` | **`2,629.24`** | `1,385.49` | `9,664.77` | `17,827.72` | `19,727.85` | **`24.40%`** |
| **Backend MCP Tool Execution (local SQLite, ms)** | `1.47` | **`61.63`** | `56.56` | `139.35` | `159.94` | `167.99` | `0.57%` |
| **Tool Calls per Intent** | `1` | **`2.90`** | `3` | `6.1` | `8` | `8` | â€” |
| **Input Tokens per Intent** | `4,643` | **`23,081.4`** | `18,945` | `56,688` | `65,370` | `67,898` | `923,256` total |
| **Output Tokens per Intent** | `62` | **`166.0`** | `181` | `239` | `340` | `378` | `6,641` total |

*(Input-to-output token ratio is **`139 : 1`** â€” `923,256` input tokens vs. only `6,641` output tokens!)*

**Latency & Input Token Scaling by Tool Count (40 Official Intents):**

| Tool Calls | Intents (`n`) | Avg Total (ms) | Avg LLM (ms) | Avg Tool (SQLite, ms) | Avg Input Tokens |
|---:|---:|---:|---:|---:|---:|
| `1` | 11 | `4,313.42` | `3,575.93` | `22.72` | `6,136` |
| `2` | 2 | `14,899.88` | `9,485.93` | `49.09` | `13,535` |
| `3` | 20 | `10,848.36` | `7,940.43` | `80.11` | `25,779` |
| `4` | 2 | `9,041.67` | `6,623.14` | `108.29` | **`55,524`** |
| `5` | 1 | `22,042.39` | `19,796.77` | `29.23` | `24,208` |
| `6` | 2 | `15,989.71` | `13,801.80` | `39.13` | `37,849` |
| `8` | 2 | **`32,336.96`** | `22,798.30` | `95.37` | **`51,081`** |

**Cross-Audit Latency Comparison (Measured Local SQLite + Real Gemini):**
- **Original Audit (`FINAL_AUDIT_RESULTS.json`, 68 executed LLM scenarios):** `avg = 12,851.78 ms`, `p50 = 7,238.34 ms`, `p95 = 44,719.27 ms`, `p99 = 73,728.92 ms`, `max = 83,242.94 ms`. Per-tool local SQLite durations: `add_to_cart` `avg = 27.10 ms` (`n=23`), `preview_order` `avg = 17.15 ms` (`n=24`), `search_restaurants` `avg = 14.91 ms` (`n=78`), `get_menu` `avg = 3.10 ms` (`n=7`), `view_cart` `avg = 1.68 ms` (`n=10`).
- **Rerun Audit (`20261225T113500Z`, 19 executed LLM scenarios before quota exhaustion):** `avg = 7,569.36 ms`, `p50 = 6,669.67 ms`, `p95 = 16,988.79 ms`, `max = 18,023.27 ms`.
- **Groq Live Comparison (`GROQ_MODEL_COMPARISON.md`, `openai/gpt-oss-120b`):** Single HTTP 200 inference `497â€“5,255 ms`, but `8,000 TPM` / `100 RPD` free-tier cap triggered **HTTP 429 on `46.7%` (7/15) of requests** with `Retry-After` of `3sâ€“20s`, directly because a 1-tool turn consumes `5,330â€“6,357` tokens (`67%â€“79%` of the entire 60-second TPM bucket!).

### 3.2 Measured SQL Query, Commit, Pool Pre-Ping & Payload Profile (Isolated Seeded Local SQLite: 120 Restaurants / 3,000 Dishes)

| Operation | SQL Stmts | Verbs | `COMMIT`s | Pool Checkouts (`pre_ping`) | **Est. PG Network RTTs** | Local SQLite (ms) | Framed Payload Chars (~Tokens) |
|---|---:|---|---:|---:|---:|---:|---:|
| `authenticate_bearer_token` *(runs on every REST & `/mcp` call)* | `3` | `2 SELECT, 1 UPDATE` | `1` | **`2`** | **`6`** | `13.50` | â€” |
| `stream_message` pre-LLM setup *(Auth + `check_db` + `event_generator` + `get_cart`)* | **`9`** | `8 SELECT, 1 UPDATE` | `1` | **`4`** | **`14`** | `31.72` | â€” |
| `mcp: search_restaurants` *(city=Bengaluru, limit=10)* | `2` | `2 SELECT` | `0` | `1` | `3` | `49.20` | **`24,729` (`~6,182` tok)** |
| `mcp: search_restaurants` *(query="dosa", limit=8)* | `2` | `2 SELECT` | `0` | `1` | `3` | `45.38` | `12,633` (`~3,158` tok) |
| `rest: search_restaurants(city=None)` *(all 120 rest / 3,000 dishes)* | `2` | `2 SELECT` | `0` | `1` | `3` | **`120.34`** | â€” |
| `mcp: get_menu` *(25 dishes â€” DOUBLE restaurant+dishes load!)* | **`3`** | `3 SELECT` | `0` | `1` | `4` | `9.37` | **`10,968` (`~2,742` tok)** |
| `mcp: add_to_cart(action="add")` *(commits + `expire_all` + 2nd checkout!)* | **`7`** | `5 SELECT, 1 UPD, 1 INS` | `1` | **`2`** | **`10`** | `28.22` | `723` (`~181` tok) |
| `mcp: add_to_cart(action="set")` *(extra `get_cart` + `expire_all` + 2nd checkout!)* | **`8`** | `6 SELECT, 2 UPDATE` | `1` | **`2`** | **`11`** | `24.91` | `~914` (`~228` tok) |
| `mcp: view_cart` | `2` | `2 SELECT` | `0` | `1` | `3` | `2.58` | `914` (`~228` tok) |
| `mcp: preview_order` | `3` | `2 SELECT, 1 INSERT` | `1` | `1` | `5` | `15.36` | `1,161` (`~290` tok) |
| `rest: list_orders` (`0` / `1` / `5` orders â€” **N+1**) | `2 / 3 / 7` | `2 / 3 / 7 SELECT` | `0` | `1` | `3 / 4 / 8` | `8.8 / 6.6 / 7.8` | â€” |
| **Post-stream 4-REST fan-out** (`App.tsx:264-269`, 5 orders) | **`21`** | `17 SELECT, 4 UPDATE` | **`4`** | **`8`** | **`33`** | `61.12` | â€” |
| **Baseline System Prompt + 8 Tool Schemas** *(sent on EVERY LLM step)* | â€” | â€” | â€” | â€” | â€” | â€” | **`11,665` (`~2,916` tok)** |

**Composite 5-Tool Trace Model (`search_restaurants â†’ get_menu â†’ add_to_cart â†’ view_cart â†’ preview_order`):**
- **Total DB work inside `ToolTraceCard`:** `17` SQL statements + `2` `COMMIT`s + `6` `pool_pre_ping` `SELECT 1`s = **`25` sequential PostgreSQL network round-trips** (and **`28â€“34` RTTs** with multiple cart mutations or `action="set"`).
- **Modeled remote DB wait (excluding Neon cold-wake & `0.1 vCPU` ORM hydration):**
  - `50 ms` same-region RTT â†’ `1,250 ms`
  - `100 ms` Neon pooler / cross-AZ RTT â†’ `2,500 ms`
  - `150 ms` cross-region RTT â†’ `3,750 ms`
  - `180 ms` cross-region TLS RTT â†’ `4,500 ms`
  - `200 ms` inter-region TLS RTT â†’ `5,000 ms` *(plus `~500â€“1,000 ms` ORM hydration on `0.1 vCPU` or Neon idle wake â†’ **`~5,500â€“6,000 ms`**, matching the observed `~5,900 ms`!)*

---

## 4. Identified Bottlenecks (Code Evidence, Impact & Complexity)

### Bottleneck 1 â€” Per-Step LLM Client Re-Instantiation & Zero HTTP Connection Reuse
- **Files & Functions:**
  - `backend/app/agent/llm_provider.py:190-206` (`GeminiProvider._call_sdk`): executes `client = genai.Client(api_key=self.api_key, http_options=http_opts)` on **every single LLM call and every retry** inside `asyncio.to_thread`.
  - `backend/app/agent/llm_provider.py:493-496` (`GroqProvider.generate`): executes `async with httpx.AsyncClient(timeout=call_timeout) as client:` on **every single call and retry**, destroying the TCP/TLS connection pool after every step.
  - `backend/app/agent/llm_provider.py:754-813` (`get_llm_provider`) called from `backend/app/agent/orchestrator.py:360`: instantiates brand-new provider objects on every user turn.
- **Measured Evidence:**
  - Local timing of `genai.Client(...)` Ã— 5: **`[347.66, 248.18, 242.53, 237.23, 247.08] ms` (`~245 ms/step` steady-state!)** just to construct the client and load OS/certifi TLS trust roots â€” before a single byte hits the wire.
  - In `evals/results/latest.json`, minimum `diff` (`total - llm - tool`) scales with an **exact slope of `~245 ms Ã— (tool_calls + 1)`**: `1` tool (2 steps) â†’ `492.09 ms`, `3` tools (4 steps) â†’ `989.80 ms`, `4` tools (5 steps) â†’ `1,212.35 ms`, `6` tools (7 steps) â†’ `1,692.30 ms`!
  - On Render's `0.1 vCPU` free tier, CPU-bound client + TLS context construction and fresh TLS 1.3 handshakes are significantly slower than on a local desktop CPU.
- **Expected Impact:** **High** â€” eliminates **`~1,000â€“2,500 ms`** per typical 3â€“4 tool turn (and removes per-step TLS handshake overhead for both Gemini and Groq).
- **Complexity:** **Low** (module-level singleton / lifespan-managed `genai.Client` with native async `client.aio.models.generate_content` and shared pooled `httpx.AsyncClient` with per-request `timeout=...`).

### Bottleneck 2 â€” Massive Tool Payload Bloat & Redundant Multi-Step Tool Loops
- **Files & Functions:**
  - `backend/app/services/commerce_service.py:174-301` (`search_restaurants`): returns up to `10` full `RestaurantSummaryOut` objects, each carrying full `description`, `lat/lng`, `open_hours`, full `eta` breakdown object, AND up to `5` full `DishOut` objects (14 fields each).
  - `backend/app/services/commerce_service.py:339-384` (`get_menu`): returns all `25` `DishOut` objects (including incompatible dishes unless `compatible_only=True`).
  - `backend/app/agent/prompts.py:19-161` (`build_system_prompt`, `frame_untrusted_tool_output`) & `backend/app/agent/tool_executor.py:37-143` (`TOOL_SCHEMAS`): baseline prompt (`7,172 chars`) + 8 schemas (`4,493 chars`) = **`11,665 chars (~2,916 tokens)`** resent on every step; `search_restaurants` adds **`24,729 chars (~6,182 tokens)`** and `get_menu` adds **`10,968 chars (~2,742 tokens)`** to `llm_messages` for every subsequent step!
  - `backend/app/agent/orchestrator.py:424-764`: no deduplication or search-retry cap when `search_restaurants` repeatedly returns `0` matches.
- **Measured Evidence:**
  - Across 40 intents (`evals/results/latest.json`): **`923,256` input tokens (`23,081` avg, `56,688` p95, `67,898` max)** vs. only `6,641` output tokens!
  - **`search_restaurants` accounted for `75 / 116` (`64.7%`) of all tool calls**, and **`13 / 40` intents (`32.5%`) called `search_restaurants` 2â€“8 times in a single turn**!
  - Worst offenders (missing-category/city loops):
    - Intent #20: **`8Ã— search_restaurants` â†’ `40,070 ms`**, `34,263` input tokens.
    - Intent #29: **`7Ã— search_restaurants` + `1Ã— get_menu` â†’ `24,604 ms`**, **`67,898` input tokens**.
    - Intent #5: **`6Ã— search_restaurants` â†’ `21,058 ms`**, `56,439` input tokens.
    - Intent #15: **`4Ã— search_restaurants` + `1Ã— get_menu` â†’ `22,042 ms`**, `24,208` input tokens.
  - On Groq's `8,000 TPM` free tier (`GROQ_MODEL_COMPARISON.md`), one `search_restaurants` + `add_to_cart` + `preview_order` turn pushes total tokens to `~8,500â€“9,500`, mathematically guaranteeing `HTTP 429`!
  - `14 / 40` intents (`35%`) follow the exact 3-step chain `search_restaurants â†’ add_to_cart â†’ preview_order` across **4 sequential LLM round-trips** (`avg 10,848 ms`), even though step 2 (`add_to_cart`) and step 3 (`preview_order`) could be prompted/emitted in fewer round-trips once a concrete dish ID is known.
- **Expected Impact:** **Very High** â€” trimming LLM-facing tool payloads (`~60â€“70%` smaller JSON), compacting old search tool results after the model moves past discovery, and surfacing available cities/cuisines when `total_found == 0` cuts input tokens by **50â€“70%**, directly reduces LLM prefill latency, eliminates `4â€“8`-step search thrashing (`20â€“40s` tail spikes!), and stops Groq `8,000 TPM` saturation.
- **Complexity:** **Lowâ€“Medium** (preserve full typed MCP schemas on `/mcp`, apply compact projection or field trimming / `available_cities`+`available_cuisines` hint on zero-result searches, and cap duplicate zero-result searches in `orchestrator.py`).

### Bottleneck 3 â€” Database Session Thrashing, `pool_pre_ping` Multiplication, Synchronous Auth Writes & Event-Loop Blocking
- **Files & Functions:**
  - `backend/app/db/session.py:28-47` (`build_engine`, `SessionLocal`): `pool_pre_ping=True` sends `SELECT 1` over remote Neon TLS on **every** pool checkout; default `pool_size=5, max_overflow=10` with no `pool_recycle`.
  - `backend/app/services/auth_service.py:199-230` (`authenticate_bearer_token`): runs `SELECT auth_tokens` â†’ `UPDATE auth_tokens SET last_used_at = now` â†’ **`db.commit()`** (ending transaction & returning connection) â†’ **`load_user_full()`** (checking out a **2nd** connection with a **2nd `SELECT 1` pre-ping**!) = **6 PG RTTs on every single HTTP request**, including read-only `GET`s!
  - `backend/app/api/chat.py:114-146` (`stream_message`): opens **3 separate DB sessions**, calls `load_user_full()` **3 times** and `load_conversation_owned()` **2 times** before step 0 (**14 PG RTTs pre-LLM**), runs sync SQLAlchemy directly on the `async def` event loop, AND holds Session #3 checked out for the entire 10â€“75s SSE stream!
  - `backend/app/mcp/tools.py:57-76` (`_run_tool`): opens a brand-new `SessionLocal()` + `pool_pre_ping` + 4-table `load_user_full()` for **every single MCP tool call** inside an agent turn (even though the orchestrator ALREADY authenticated and loaded `user`!).
  - `backend/app/mcp/server.py:242-245` (`MCPBearerAuthMiddleware.__call__`): runs sync `authenticate_bearer_token` directly on the `async def` ASGI event loop, hydrates the entire 4-table `User` graph, discards everything except `user.id`, and then `_run_tool` immediately reloads `load_user_full` AGAIN!
  - `backend/app/services/commerce_service.py:540-543, 572-575, 587-590` (`add_to_cart`, `update_cart_item`, `clear_cart`): `db.commit(); db.expire_all(); cart = _load_or_create_cart(db, user)` expires `user` too, causing a **2nd `pool_pre_ping` checkout + `User` reload + `Cart` reload = 10â€“11 PG RTTs per cart mutation**!
  - `backend/app/mcp/tools.py:175-186` (`exec_add_to_cart`): on `action="set"` or `"remove"`, calls `commerce_service.get_cart()` first just to resolve `item.id`, then calls `update_cart_item()` which re-queries `CartItem` + `Cart` + commits + `expire_all()` + reloads `User` + `Cart` (`11 PG RTTs`).
- **Measured Evidence:**
  - Verified directly by SQLAlchemy hook counts: `authenticate_bearer_token = 6 RTTs`, `stream_message pre-LLM = 14 RTTs`, `add_to_cart = 10â€“11 RTTs`, 5-tool chain = **`25â€“34` PG RTTs** (`~3,750â€“7,480 ms` modeled on Render â†’ Neon).
- **Expected Impact:** **Very High on Live Render â†’ Neon** â€” eliminates **60â€“75% of DB round-trips** (cutting a 5-tool chain from `25â€“34` RTTs down to `~7â€“10` RTTs, i.e., **`~5,900 ms â†’ ~1,200â€“1,800 ms`** on Render â†’ Neon, plus cutting `stream_message` pre-LLM DB setup from `14` RTTs to `~3â€“4` RTTs and eliminating event-loop stalls).
- **Complexity:** **Medium** (throttle `last_used_at` writes to e.g. 5-minute intervals or skip on read-only paths; keep `load_user_full` inside the same transaction before commit; remove `db.expire_all()` in favor of targeted cart refresh; collapse `stream_message` 3 sessions into 1 short-lived pre-stream + 1 short-lived post-stream session offloaded via `asyncio.to_thread`; pass/reuse verified read-only `User` snapshot within a single turn where profile isn't mutated; replace `pool_pre_ping` on every checkout with `pool_recycle=300` or Neon pooler health handling).

### Bottleneck 4 â€” Fake Post-Hoc SSE Streaming (TTFT â‰ˆ 100% of Turn Latency) & Post-Stream Frontend REST Fan-Out
- **Files & Functions:**
  - `backend/app/agent/orchestrator.py:766-770`: `chunk_size = 48; for i in range(0, len(final_text), chunk_size): yield {"event": "token", ...}; await asyncio.sleep(0)`.
  - `backend/app/agent/llm_provider.py:190-351, 405-635`: neither `GeminiProvider` nor `GroqProvider` implements streaming (`generate_content_stream` / `stream: true`).
  - `frontend/src/App.tsx:251-252, 264-269`: after SSE `done` arrives (already carrying canonical `assistant_message`, `cart`, `preview`, `order`), `App.tsx` unconditionally runs `Promise.all([openConversation, refreshConversations, refreshCart, refreshOrders])` â€” and on `onOrderPlaced` ALSO fires `refreshOrders` + `refreshCart` beforehand (**6 total REST calls** on order placement!).
  - `frontend/src/components/ChatView.tsx:55-57`: `bottomRef.current?.scrollIntoView({ behavior: 'smooth' })` executes on every `streamingText` state update (every 48 chars).
- **Measured Evidence:**
  - True TTFT equals full non-streaming turn completion (`p50 = ~8.0s`, `p95 = ~24.7s` locally; `~12â€“30s+` on Render â†’ Neon).
  - Post-stream 4-REST fan-out measured **`21 SQL statements + 4 auth UPDATEs + 4 COMMITs + 8 pool_pre_ping checkouts = 33 PG RTTs`** (with 5 orders) immediately after EVERY chat message, competing for the 5-connection SQLAlchemy pool!
- **Expected Impact:** **High Perceived Latency + High Backend Load Reduction** â€” true streaming on final synthesis cuts TTFT by **`1â€“3s`** on text responses; consuming the SSE `done` payload directly in `App.tsx` eliminates **3â€“5 redundant REST calls (`25â€“45 PG RTTs`) per turn**.
- **Complexity:** **Low** for removing redundant post-stream REST fan-out (`App.tsx`); **Medium** for true async LLM token streaming (`client.aio.models.generate_content_stream` / Groq SSE) while preserving strict tool-call detection before emitting text tokens.

### Bottleneck 5 â€” Redundant ORM Hydration & N+1 SQL Queries in `commerce_service.py`
- **Files & Functions:**
  - `backend/app/services/commerce_service.py:352-362` (`get_menu`): queries `select(Restaurant).options(joinedload(Restaurant.dishes))` and on line 361 immediately calls `summary = get_restaurant(db, user, rest.id)` which runs the **exact same `Restaurant + joinedload(Restaurant.dishes)` query a second time**!
  - `backend/app/services/commerce_service.py:194-298` (`search_restaurants`): `select(Restaurant).options(joinedload(Restaurant.dishes))` fetches **every dish of every restaurant in the city** (`~500` dishes/city; all `3,000` dishes when `city=None` â†’ **`120.34 ms` local SQLite**, ~10Ã— slower on Render's `0.1 vCPU`!) and runs veg/Jain/price/spice/allergen/keyword filtering in Python rather than SQL `WHERE` / `EXISTS`.
  - `backend/app/services/commerce_service.py:949-974` (`list_orders` & `get_order`): calls `advance_order_lifecycle(db, o)` and then **unconditionally** calls `_load_order_owned(db, user, o.id)` even when `advance_order_lifecycle` made `0` transitions (`N+1` queries in `list_orders`, `2Ã—` queries in `get_order`/`track_order`)!
  - `backend/app/agent/orchestrator.py:715-721`: after `place_order`, executes an extra `execute_mcp_tool(user.id, "view_cart", {})` call (another `SessionLocal` + `pre_ping` + `load_user_full` + `SELECT cart` = 3 PG RTTs) just to emit an empty cart event.
- **Measured Evidence:**
  - `mcp_get_menu` profiler confirmed **2 identical `SELECT restaurants ... JOIN dishes` statements** per single call (`statements_sample[1]` == `statements_sample[2]`).
  - `rest_list_orders` profiler confirmed linear N+1 scaling: `0` orders = `2` SQL, `1` order = `3` SQL, `5` orders = **`7` SQL** (`1 + N` full 4-table joined loads!).
  - `rest_search_restaurants_all_cities` took **`120.34 ms`** locally (highest single-query CPU/ORM cost in the backend).
- **Expected Impact:** **Mediumâ€“High** â€” cuts `get_menu` DB queries by 50%, eliminates `list_orders` N+1 (`7 â†’ 2` SQL for 5 orders), eliminates post-`place_order` `view_cart` call, and cuts `search_restaurants` row transfer & ORM hydration by 5â€“10Ã—.
- **Complexity:** **Low** for `get_menu`, `list_orders`/`get_order`, and post-`place_order` empty-cart emit; **Medium** for SQL pushdown in `search_restaurants` (must preserve exact policy parity with `policy_engine.py`).

### Bottleneck 6 â€” Sequential Execution of Multi-Tool Calls & Uncancellable Sync Gemini Threads
- **Files & Functions:**
  - `backend/app/agent/orchestrator.py:584-729`: executes `resp.tool_calls` sequentially in a `for` loop even when a single LLM turn requests multiple independent read-only calls (e.g., `search_restaurants` + `view_cart`, or `get_menu` on two restaurants).
  - `backend/app/agent/llm_provider.py:288-296`: `asyncio.wait_for(asyncio.to_thread(self._call_sdk, ...), timeout=call_timeout)` cannot terminate the blocked sync worker thread if `wait_for` times out early; the thread continues consuming memory/sockets until the SDK timeout expires.
  - `backend/app/core/config.py:25-29` & `backend/app/agent/llm_provider.py:322-336, 505-525`: when Gemini is rate-limited, `max_retries=2` with exponential backoff (`0.75s + 1.5s = 2.25s` plus 3 failed upstream RTTs = **`4â€“10s`**) delays failover to Groq; conversely, on Groq `8,000 TPM`, `max_retry_delay_s=4.0s` cannot bridge `10sâ€“20s` `Retry-After` windows, causing wasted retries before failing anyway.
- **Expected Impact:** **Medium** â€” eliminates wasted backoff before failover on hard quota-exhausted 429s, prevents leaked worker threads on timeout (via native `client.aio`), and parallelizes read-only tool batches when emitted together.
- **Complexity:** **Lowâ€“Medium**.

---

## 5. Safety & Correctness Risk Evaluation of Proposed Optimizations

No optimization may weaken diet, allergen, unknown-metadata, closed-restaurant, budget, `>â‚¹2,000` double-confirmation, user-ownership, or single-use confirmation guardrails.

| Optimization Category | Specific Proposal | Safe? | Security & Correctness Risks | Mandatory Safeguard |
|---|---|---|---|---|
| **Caching** | **Catalog Read-Through Cache** (120 restaurants + 3,000 dishes in memory with short TTL e.g. 60s or static-version invalidation) | **Conditional (High Care)** | **Stale `is_open` or `is_available` status!** If an admin/test toggles `restaurant.is_open = False` or `dish.is_available = False` or mutates `jain_friendly = None`, cached discovery/menu could serve stale safety/availability data! | **NEVER cache inside `add_to_cart`, `preview_order`, or `place_order`** (write/confirmation paths MUST always read authoritative DB inside transaction). For `search_restaurants`/`get_menu`, only safe if cache is **explicitly invalidated on catalog writes or disabled in tests**, OR better: use SQL pushdown + indexed queries first (zero staleness risk!). |
| **Caching** | **In-Memory User Profile / Auth Token Cache** | **NO for Profile / Conditional for `last_used_at`** | Caching `UserProfile` (`diet`, `allergens`, `default_budget`) across requests risks stale dietary/allergen enforcement after `PATCH /api/users/me`; caching tokens risks accepting revoked tokens after logout. | **Do NOT cache auth validity or user profile across requests.** Instead, **reuse `User` within a single request/turn** (only when no profile-mutating call occurred) and **debounce `UPDATE auth_tokens.last_used_at`** (e.g., write only if `last_used_at` is `NULL` or `> 5 minutes` old â€” still verifies `revoked_at IS NULL` & `expires_at > now` on every request!). |
| **Caching** | **Reuse `genai.Client` & `httpx.AsyncClient` Singletons** | **YES (100% Safe)** | Must not leak per-user headers or mutable state across requests. | Clients carry only static provider API keys; all user/conversation context is passed per request. Close cleanly in FastAPI `lifespan`. |
| **Batching / DB Session Sharing** | **Remove `db.expire_all()`, Collapse `stream_message` 3 Sessions, Fix `get_menu` Double Query & `list_orders` N+1** | **YES (100% Safe)** | Must ensure `place_order` still runs in an isolated atomic transaction with row locking (`SELECT ... FOR UPDATE` on PG) and that `cart_version` / `cart_snapshot_hash` are read fresh from DB. | Keep `place_order` and `preview_order` in dedicated short atomic transactions; only skip `_load_order_owned` reload when `advance_order_lifecycle()` returns `False` (`0` transitions). |
| **Concurrency** | **Parallelize Multiple Read-Only MCP Tool Calls (`asyncio.gather`)** | **YES ONLY for Read-Only Tools** | Parallelizing mutating tools (`add_to_cart`, `preview_order`, `place_order`, `cancel_order`) would create race conditions on `cart.version`, `cart_snapshot_hash`, and single-use `confirmation_id`! | Restrict `asyncio.gather` strictly to pure read-only tools (`search_restaurants`, `get_menu`, `view_cart`, `track_order`) when `len(resp.tool_calls) > 1` and ALL tools in that batch are read-only; execute any batch containing a write tool strictly sequentially. Preserve deterministic `tool_traces` ordering. |
| **Payload Trimming** | **Compact LLM-Facing Tool JSON Projection** (`search_restaurants` / `get_menu`) | **YES (with Strict Safety Fields Retained)** | Stripping `allergens`, `allergens_known`, `jain_friendly`, `jain_known`, `veg_type`, `is_open`, `price`, `eta.total_minutes`, or `description` sanitization could mislead the LLM into recommending unsafe dishes. | **Keep every safety & pricing field** (`id`, `name`, `price`, `veg_type`, `jain_friendly`, `jain_known`, `allergens`, `allergens_known`, `spice_level`, `prep_minutes`, `is_open`, `eta.total_minutes`, `compatible_with_profile`, `incompatibility_reason`) and `<UNTRUSTED_CATALOG_DATA>` framing; trim only redundant verbose fields (e.g., verbose `eta.formula` repeated 10Ã—, `lat`/`lng` decimals, non-matching dishes, or `matching_dishes` capped at 3â€“4 instead of 5; omit/truncate non-essential raw fields). **Never change `/mcp` public Pydantic schema** â€” trim only the LLM scratch-history representation in `orchestrator.py`! |
| **Deterministic Shortcuts** | **Zero-Result Search Circuit Breaker + Direct Clarification Fast-Path** | **Conditional (High Care)** | Over-aggressive regex shortcuts can cause false positives (refusing valid orders or bypassing real MCP tool traces required by rubric/tests). | **Do NOT bypass MCP tools** for valid browse/cart/order flows (`view_cart`, `preview_order`, `place_order` must ALWAYS execute real MCP tools). Safe shortcuts: (1) enrich zero-result `search_restaurants` output with `available_cities` & `available_cuisines_in_city` so the LLM stops after 1 search instead of looping 6â€“8Ã—; (2) cap identical/zero-result `search_restaurants` retries at 2 per turn. |

---

## 6. Prioritized Optimization Plan

### Phase P0 â€” Quick Wins (Low Complexity, Immediate High Impact, Zero Guardrail Risk)

1. **Reuse Singleton Async LLM Clients (`GeminiProvider` via `client.aio` + Shared `httpx.AsyncClient` for Groq)**
   - *Files:* `backend/app/agent/llm_provider.py`, `backend/app/main.py` (`lifespan` teardown).
   - *Expected Impact:* **`-1,000 to -2,500 ms` per turn** (`~245 ms/step` local, more on Render `0.1 vCPU`), eliminates per-step TLS handshakes, eliminates un-cancellable sync Gemini threads.
   - *Complexity:* Low.
2. **Eliminate Redundant DB Round-Trips in Auth, Cart, Menu & Orders**
   - *Files:* `backend/app/services/auth_service.py` (debounce `last_used_at` write + keep `load_user_full` inside same transaction before commit â†’ `6 â†’ 1â€“2` PG RTTs on read requests), `backend/app/services/commerce_service.py` (remove duplicate `get_restaurant()` inside `get_menu()`, remove `db.expire_all()` post-commit full reload in `add_to_cart`/`update_cart_item`/`clear_cart`, only re-query in `list_orders`/`get_order` when `advance_order_lifecycle()` actually transitioned), `backend/app/mcp/tools.py` (avoid redundant `get_cart()` before `update_cart_item` in `exec_add_to_cart`).
   - *Expected Impact:* Cuts 5-tool chain from **`25â€“34` PG RTTs to `~10â€“13` PG RTTs** (**`-50% to -60%` live Render â†’ Neon tool latency**).
   - *Complexity:* Low.
3. **Eliminate Frontend Post-Stream Redundant REST Fan-Out**
   - *Files:* `frontend/src/App.tsx:250-269` (consume `done` event's `assistant_message`, `cart`, `preview`, `order` directly in state instead of firing 4â€“6 unconditional REST calls after every turn; only refresh orders when an order was placed/cancelled/tracked).
   - *Expected Impact:* Eliminates **`21â€“33+` PG RTTs** (`4â€“6` HTTP calls) after every single chat turn and relieves Render's 5-connection DB pool.
   - *Complexity:* Low.
4. **Fix Retry Latency Instrumentation & Add Zero-Result Catalog Hints**
   - *Files:* `backend/app/agent/llm_provider.py` (measure `t0` **outside** retry loop + record `attempts`, `retry_wait_ms`, `failed_provider_ms`), `backend/app/agent/orchestrator.py` (track `ttft_ms`, `llm_calls`, `db_ms`), `backend/app/mcp/tools.py` (when `total_found == 0`, return `available_cities` and `available_cuisines_in_city` so LLM stops in 1 step instead of 6â€“8 steps).
   - *Expected Impact:* Collapses `20â€“40s` `p95`/`p99` tail loops (`Intents #5, #15, #20, #29, #34`) down to `~4â€“6s` and restores 100% honest latency accounting.
   - *Complexity:* Low.

### Phase P1 â€” High-Impact Structural Optimizations (Medium Complexity)

5. **Trim LLM-Facing Tool Payload Projection & Compact Historical Tool Outputs**
   - *Files:* `backend/app/agent/prompts.py`, `backend/app/agent/orchestrator.py`.
   - *Details:* Preserve full Pydantic `/mcp` schemas for external MCP clients, but pass a compact safety-complete projection into `llm_messages` (drop repeated `eta.formula`/`lat`/`lng`/excess descriptions, cap `matching_dishes` to 3â€“4, and summarize older `search_restaurants` payloads once subsequent steps advance).
   - *Expected Impact:* **`-50% to -65%` input tokens** (`23k â†’ ~8â€“10k` avg/turn), faster LLM prefill (`-15% to -30%` LLM latency), and enables multi-step turns to fit under Groq's `8,000 TPM` fallback cap!
   - *Complexity:* Medium.
6. **Eliminate Event-Loop Blocking & Session Pinning in `stream_message` and `MCPBearerAuthMiddleware` + Share Intra-Turn Read Context**
   - *Files:* `backend/app/api/chat.py`, `backend/app/mcp/server.py`, `backend/app/mcp/tools.py`, `backend/app/db/session.py`.
   - *Details:* Collapse `stream_message`'s 3 DB sessions into 1 short pre-stream session + 1 short post-stream commit session (never hold a DB connection open during 10â€“75s LLM waits!), offload sync DB ops via `asyncio.to_thread`, avoid `load_user_full()` duplication between `MCPBearerAuthMiddleware` and `_run_tool`, and tune SQLAlchemy pool (`pool_size`, `max_overflow`, `pool_recycle=300`) instead of paying `pool_pre_ping` `SELECT 1` on every single checkout.
   - *Expected Impact:* Cuts pre-LLM DB setup from **`14 â†’ 3` PG RTTs**, eliminates connection-pool exhaustion under concurrent users on Render Free, and eliminates event-loop stalls during SSE streaming.
   - *Complexity:* Medium.
7. **Enable True LLM Token Streaming for Final Synthesis + Throttle Frontend Auto-Scroll**
   - *Files:* `backend/app/agent/llm_provider.py`, `backend/app/agent/orchestrator.py`, `frontend/src/components/ChatView.tsx`.
   - *Details:* Stream tokens live via `client.aio.models.generate_content_stream` (Gemini) and `stream: true` (Groq) when producing text (buffering only while checking if the model emits a function call), and throttle `scrollIntoView` via `requestAnimationFrame` with `behavior: 'auto'` during streaming.
   - *Expected Impact:* Cuts perceived **TTFT by `1,000â€“3,000 ms`** on text-heavy responses and removes UI scroll jitter.
   - *Complexity:* Medium.

### Phase P2 â€” Advanced / Scale Optimizations (Mediumâ€“High Complexity)

8. **SQL Pushdown for `search_restaurants` + Read-Only Parallel Tool Batching**
   - *Files:* `backend/app/services/commerce_service.py`, `backend/app/agent/orchestrator.py`.
   - *Details:* Push `veg_type`, `jain_friendly`/`jain_known`, `price`, `spice_level`, `is_available`, and `ILIKE` filters into SQL (`EXISTS` / filtered subquery) so `search_restaurants` hydrates only matching rows instead of `500â€“3,000` ORM `Dish` objects; run multi-tool batches concurrently via `asyncio.gather` strictly when all calls in the batch are read-only.
   - *Expected Impact:* Cuts `search_restaurants` Python CPU/RAM & wire payload by `5â€“10Ã—` (critical on Render `0.1 vCPU` / `512 MB` RAM); saves `1` tool RTT whenever LLM emits multiple read calls together.
   - *Complexity:* Mediumâ€“High (requires strict parity test suite against `policy_engine.py`).
9. **Region Co-Location (Render â†” Neon) & Smart Failover Fast-Path**
   - *Infrastructure / Config:* Verify Render service region matches Neon compute region (e.g., both US-East / Oregon / Singapore) to drop per-RTT DB latency from `~150â€“220 ms` to **`~10â€“30 ms`**! Also skip redundant exponential backoff when primary returns quota-exhausted (`RESOURCE_EXHAUSTED` with `limit: 0`), failing over immediately to secondary.
   - *Expected Impact:* Single biggest infrastructure win for live DB latency (`5â€“10Ã—` lower per-RTT wait if currently cross-region), zero code complexity.

---

## 7. Reproducible Benchmark Methodology

To measure before/after gains honestly without touching production Neon, placing real orders, or modifying frozen audit artifacts:

### 7.1 Tracked Metrics Contract

Every benchmark run MUST capture and compare against this baseline:

| Metric | Definition | Current Local Baseline (`evals/results/latest.json`, `n=40`) | Target Post-P0/P1 |
|---|---|---:|---:|
| **`p50` Total Latency** | Median wall-clock ms (request start â†’ SSE `done`) | `7,999.59 ms` | `< 4,500 ms` |
| **`p95` Total Latency** | 95th percentile wall-clock ms | `24,666.15 ms` | `< 10,000 ms` |
| **`p99` Total Latency** | 99th percentile wall-clock ms | `34,526.63 ms` | `< 14,000 ms` |
| **TTFT (`p50` / `p95`)** | Time from POST to first non-empty visible `token` chunk | *Unmeasured* (`â‰ˆ Total`, `~8.0s / ~24.7s`) | `< 2,500 ms / < 6,000 ms` |
| **Avg Backend Tool Latency** | Sum of `duration_ms` per turn (SQLite / PG 16 / Remote PG) | `61.63 ms` *(local SQLite)* / `~5,900 ms` *(5-tool live obs.)* | `< 25 ms` *(local)* / `< 1,500 ms` *(5-tool remote)* |
| **DB Round-Trips (5-tool chain)** | `SQL + COMMIT + pre_ping` count via SQLAlchemy events | `25â€“34 RTTs` | `â‰¤ 10 RTTs` |
| **LLM Calls / Turn (avg)** | Actual HTTP inference calls including retries & fallbacks | `~3.9` *(inferred from `2.9` tools + 1)* | `â‰¤ 2.5` |
| **MCP Tool Calls / Turn (avg)** | Executed tool calls per turn | `2.90` (`max 8`) | `â‰¤ 2.0` (`max 4`) |
| **Tokens / Turn (avg in / out)** | Sum of prompt + completion tokens across turn | `23,081 in / 166 out` | `â‰¤ 10,000 in / â‰¤ 200 out` |
| **Task Success Rate** | Exact pass rate on official intents (with `0%` safety violations!) | `36/40` (`90.0%`; 4 dataset-coverage gaps), `0%` violations | `â‰¥ 36/40` (`0%` violations!) |

### 7.2 Three-Tier Reproducible Benchmark Protocol

1. **Tier 1 â€” Deterministic Micro-Benchmark (Zero LLM, Zero Network, Repeatable in `< 5s`):**
   - Run an isolated SQLAlchemy event-hook profiler against (a) disposable local SQLite and (b) disposable local PostgreSQL 16 (`127.0.0.1:5433`, database `twiggy_isolated_test`, using `TEST_POSTGRES_URL`, never `DATABASE_URL`).
   - Measure exact `sql_statements`, `commits`, `pool_pre_pings`, `est_pg_rtts`, JSON payload bytes, and `p50`/`p95`/`p99` latency over `N = 20` iterations of: `authenticate_bearer_token`, `stream_message` setup, `search_restaurants` (city & unfiltered), `get_menu`, `add_to_cart` (`add` & `set`), `view_cart`, `preview_order`, `list_orders(5)`, and the 5-tool composite chain.
   - Optional RTT injection: add a controlled `toxiproxy` or synthetic latency wrapper (`100 ms` and `180 ms` per DB round-trip) against local PG 16 to reproduce Render â†’ Neon network physics deterministically without touching production Neon!
2. **Tier 2 â€” Live LLM End-to-End Evaluation (Isolated Local DB + Real Gemini / Groq):**
   - Run `python evals/run_evals.py --limit 40 --pace-seconds 2.0` against an isolated disposable local DB during an adequate API quota window, extended with `p99`, `ttft_ms`, `llm_calls`, `retry_wait_ms`, and `db_rtts`.
   - Confirm **zero regressions** on all `100` backend tests, `12` frontend tests, and the unchanged frozen audit (`audit/run_audit.py`).
3. **Tier 3 â€” Non-Destructive Live Staging / Smoke Latency Check (Post-Optimization Only):**
   - Never place real orders; use read-only discovery + preview scenarios against a dedicated staging environment (or bounded `/api/eval/token` smoke turns strictly stopping at `preview_order`) and capture browser Performance API timings (`TTFB`, first `tool_start`, first `token`, `done`, post-stream REST count).

---

## 8. Audit Integrity & Safety Confirmation

- **Application source code modified:** **None** (`0` lines changed in `backend/`, `frontend/`, `scripts/`, `evals/`).
- **Frozen audit artifacts modified:** **None** (all 9 frozen SHA-256 baseline hashes verified unchanged).
- **Production Neon PostgreSQL accessed:** **None** (profiler explicitly asserted `sqlite:///` URL and destroyed its temporary scratch database on exit).
- **Real orders placed:** **None**.
- **Secrets exposed:** **None**.
