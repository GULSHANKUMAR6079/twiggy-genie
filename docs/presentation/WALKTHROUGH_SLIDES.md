# Twiggy Genie — Technical Walkthrough Slide Deck (14 Slides)

Target time: **20 minutes** (~1.3 minutes per slide + 2 minutes live demo).

---

### Slide 1: Twiggy Genie (0:30)
- **Subtitle:** Production-Grade MCP-Powered AI Food Ordering Platform
- **Stack:** Python 3.12 • FastAPI • SQLAlchemy 2 / PostgreSQL • Official MCP SDK (Streamable HTTP) • Gemini / Groq • React + TypeScript
- **Visual:** App hero / `01_genie_welcome.png`

---

### Slide 2: The Problem (1:00)
- Ordering food requires juggling **hard constraints**: diet (Veg, Jain, Eggetarian), medical allergens, spice, ETA, and budget.
- Naive AI wrappers fail dangerously:
  - Hallucinated dishes & prices
  - Allergen or non-Jain violations
  - Prompt injections hidden in restaurant text
  - Skipped confirmation & duplicate orders under retries
- **Visual:** Example of official dataset prompt injection (`R041`)

---

### Slide 3: Proposed Solution (1:00)
- **Two Front Doors, One Source of Truth:**
  1. External MCP Clients (MCP Inspector, Claude Desktop, Cursor) → `/mcp`
  2. Genie Conversational Web App (React + SSE) → same 8 MCP tools
- **Core Rule:** LLM orchestrates conversation; **backend code enforces every safety & transaction invariant**.
- **Visual:** High-level 3-tier flow (`docs/diagrams/system_architecture.mmd`)

---

### Slide 4: System Architecture (1:30)
- Modular FastAPI monolith → zero distributed transaction overhead
- Shared `commerce_service.py` + centralized `policy_engine.py`
- 15 normalized relational tables (Alembic-migrated, Decimal pricing, UTC timestamps)
- Provider-agnostic LLM layer (`GeminiProvider` + `GroqProvider`)
- **Visual:** `docs/diagrams/system_architecture.mmd`

---

### Slide 5: Official Dataset Audit (1:00)
- **120** restaurants (`R001`–`R120`), **3,000** dishes (`D0001`–`D3000`), **40** official intents
- **100% JSON == CSV parity**, 0 orphan dishes, original IDs preserved
- Real anomalies surfaced before coding:
  - `9` closed restaurants (`R013`..`R117`)
  - `8` prompt-injected descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`)
  - `430` dishes with `spice_level = 0` (README stated `1..5`)
- **Visual:** Snippet of `reports/dataset_validation.json`

---

### Slide 6: Remote MCP Server (`/mcp`) (2:00)
- Built with official **`mcp==1.30.0`** Python SDK (`FastMCP` + Streamable HTTP)
- **Exact 8 typed tools:** `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`
- `MCPBearerAuthMiddleware` → SHA-256 token lookup → `ContextVar` user isolation (zero `user_id` args!)
- Verified live with `mcp.client.streamable_http.ClientSession`
- **Visual:** `docs/diagrams/mcp_tool_execution.mmd` + `11_mcp_inspector_tools.png`

---

### Slide 7: Live Product Demo (2:00)
- Provision isolated session via `/api/eval/token`
- Natural-language multi-constraint query → live SSE MCP tool trace
- Verified Order Preview card → explicit confirmation → atomic order → Live SSE tracking
- **Visual:** Live browser (`04_tool_execution_trace.png`, `06_order_preview_card.png`)

---

### Slide 8: Genie Agent Orchestration (1:30)
- Bounded tool loop (`MAX_AGENT_STEPS = 8`) executing exact MCP tools
- Persistent multi-turn `state_json` (tightens `"Actually make it Jain"` without losing allergens/budget)
- Clarification policy for vague intents (`"something nice"`, empty-cart `"make it two"`)
- Real SSE events: `meta`, `tool_start`, `tool_end`, `cart_update`, `preview`, `order_placed`, `token`, `done`
- **Visual:** `docs/diagrams/agent_execution_flow.mmd`

---

### Slide 9: Security & Deterministic Guardrails (2:00)
- **Auth:** Argon2id + 256-bit SHA-256 opaque Bearer tokens (expirable & revocable)
- **Policy Engine (`policy_engine.py`):**
  - 4 diets (`veg`, `jain`, `eggetarian`, `nonveg`)
  - Canonical allergens + egg inference + dish-name scan + **fail-closed on missing metadata**
  - Closed-restaurant blocking + >₹2,000 mandatory second confirmation
- **Prompt Injection:** 4-layer defense (prompt separation, `<UNTRUSTED_CATALOG_DATA>` framing, hard confirmation gate, server `cnf_` tokens)
- **Visual:** `docs/diagrams/threat_model.mmd`

---

### Slide 10: Order Confirmation & Transaction Safety (2:00)
- `preview_order` → cryptographically random `cnf_` token bound to `(user_id, cart_version, SHA-256 snapshot hash, total, 300s TTL)`
- `place_order` → `FOR UPDATE` (Postgres) + conditional `UPDATE ... WHERE consumed_at IS NULL` (`rowcount == 1`) + `UNIQUE(orders.confirmation_id)`
- Proven under **8-thread concurrency test**: exactly 1 order created, 7 rejected
- Deterministic lazy-progression order simulator (`PLACED` → `DELIVERED`, cancel only in `PLACED`/`ACCEPTED`)
- **Visual:** `docs/diagrams/order_confirmation_flow.mmd` & `order_lifecycle.mmd`

---

### Slide 11: Database & Commerce Architecture (1:00)
- 15 normalized SQLAlchemy 2 tables + Alembic migrations
- Authoritative server-side `Decimal` pricing + frozen historical `order_items`
- Transparent simulated Haversine ETA (`prep + 5m handoff + distance / 20 km/h`, `simulated=True`)
- **Visual:** `docs/diagrams/database_er_diagram.mmd`

---

### Slide 12: Testing & Evaluation Methodology (1:30)
- **71 / 71 Automated Tests Passing** (`9.15s`), **0 Ruff Lint Errors**, **0 TypeScript Build Errors**
  - 43 Unit tests | 21 Integration & all 20 Security tests | 5 Agent Gate tests | 1 E2E SSE | 1 Live MCP Protocol test
- **40-Intent Live Evaluation (`gemini-2.5-flash`, `EVALUATION_REPORT.md`):**
  - **90.0% (36 / 40)** Task Success (**100%** of the 36 feasible dataset intents)
  - **0.0%** Constraint Violation Rate across Allergens (`0/27`), Diet (`0/28`), Budget (`0/11`), Confirmation (`0/40`), Ownership (`0/40`)
  - Avg **2.9** tool calls/task • Backend MCP latency **61.6ms avg / 56.6ms median / 139.4ms p95**
- **Visual:** `13_pytest_results.png` + `14_evaluation_report.png`

---

### Slide 13: Real Engineering Challenges Solved (1:30)
1. `FastMCP` `StreamableHTTPSessionManager` single-use crash & 307/421 routing traps → factory pattern + direct ASGI rewrite
2. `SessionLocal` stale test binding → in-place `SessionLocal.configure(bind=engine)`
3. Dataset audit discoveries (`spice_level=0`, `"peanuts"` alias, Intent #5 budget vs >₹2,000 gate, zero hidden fees)
4. SQLite naive vs aware UTC sorting across multi-turn sessions
- **Visual:** Summary callout box

---

### Slide 14: Honest Limitations & Production Roadmap (1:00)
- **Disclosed Simulations:** Haversine ETA (no live traffic) & time-based lifecycle transitions (no kitchen POS)
- **At 100k Users:** PostGIS + JSONB GIN SQL filtering, async SQLAlchemy + PgBouncer, Redis rate limiting & SSE pub/sub, OpenTelemetry tracing, real payment/POS webhooks
- **Questions?**
