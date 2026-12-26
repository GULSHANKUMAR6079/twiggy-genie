# Twiggy Genie — MCP-Powered AI Food Ordering Platform

Twiggy Genie is a full-stack Indian food-ordering commerce platform that lets users discover restaurants, browse menus, manage carts, preview verified orders, place orders atomically, and track delivery lifecycles through natural language — using either:

1. **External MCP clients** (MCP Inspector, Claude Desktop, Cursor) connected to the remote Streamable HTTP MCP server at `/mcp`, or
2. **Genie**, the built-in React + TypeScript conversational web application powered by the exact same 8 MCP tool implementations and shared backend commerce service.

All critical business rules (dietary profiles, allergens, unknown dietary/allergen metadata, closed restaurants, server-side `Decimal` pricing, ₹2,000 high-value second confirmation, prompt-injection defense, and atomic single-use order confirmation) are enforced deterministically in backend Python code and database transactions — never trusted solely to the LLM.

---

## Deployed Links & Repository

- **Live Frontend — Public Production URL (Vercel):** https://frontend-six-gamma-m0pzlon78d.vercel.app *(confirmed publicly accessible in an incognito browser; note: the earlier per-deployment hash URL `https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app` remains behind Vercel SSO under Standard Protection, and `https://twiggy-genie.vercel.app` belongs to an unrelated Vercel project)*
- **Live Backend API (Render):** https://twiggy-genie-api-e9rq.onrender.com *(live `/health` `200`, `/ready` `200` connected to Neon with `120` restaurants & `3,000` dishes)*
- **Remote MCP Endpoint (Streamable HTTP):** `https://twiggy-genie-api-e9rq.onrender.com/mcp` *(verified live over HTTPS via official `mcp.client.streamable_http` SDK)*
- **Evaluation Token Endpoint:** `POST https://twiggy-genie-api-e9rq.onrender.com/api/eval/token`
- **Public GitHub Repository:** https://github.com/GULSHANKUMAR6079/twiggy-genie

> **Note on Render Free Tier:** The Render backend spins down after idle periods; the first request after inactivity may take 30–50 seconds while the container wakes.

---

## Feature & Verification Status (Local vs. Live)

We strictly distinguish automated local verification from live production verification (synchronized with commit `5ca745d` + final-fix CORS/documentation pass):

| Component | Local Verification | Live Deployment Status | Evidence & Notes |
|---|---|---|---|
| **Official Dataset (`120` restaurants, `3,000` dishes) & Cold-Start Seeding** | **VERIFIED LOCALLY** | **VERIFIED LIVE (`/ready`)** | `reports/dataset_validation.json`; `scripts/import_dataset.py` (`7/7` tests in `test_dataset_seeding.py`: empty seed, zero-write complete skip, partial/drift recovery, concurrent locking, user-data preservation); live Render `/ready` returns `120` restaurants / `3,000` dishes |
| **Backend Commerce API, Auth, Policy Engine, CORS & 20 Security Tests** | **VERIFIED LOCALLY** | **DEPLOYED** | **`150` backend tests** passed at `5ca745d` (`0` failed, `0` skipped on isolated PG 16) + **`5` focused explicit-CORS tests** added in final-fix pass = **`155` total backend tests** (`146` SQLite-isolated + `9` live PG 16); Ruff clean (`0` errors) |
| **PostgreSQL 16 Migrations (`9c4e2a7f1b0d`), Row Locking & Transactions** | **VERIFIED LOCALLY** | **DEPLOYED (Auto-migrate via Dockerfile)** | **`9/9` live PostgreSQL tests** in `test_postgres_transactions.py` passed natively on isolated official EDB PostgreSQL 16.16 (Alembic `base -> 6613203521bb -> 8b3c1f4d9a2e -> 9c4e2a7f1b0d` upgrade/downgrade, `SELECT ... FOR UPDATE` cart & confirmation serialization, `ON CONFLICT DO NOTHING` first-cart creation, `SAVEPOINT` `TG-XXXXX` order-number retries, auth token throttling & immediate revocation) |
| **Remote Streamable HTTP MCP Server (`/mcp`, exact 8 tools)** | **VERIFIED LOCALLY** | **VERIFIED LIVE (HTTPS Read-Only SDK Check)** | Local official `mcp.client.streamable_http` SDK tests + live HTTPS Render `/mcp` verification (`401 MISSING_TOKEN` unauth, isolated `/api/eval/token` auth, `initialize`, exact `8/8` tools discovered, read-only `search_restaurants` returned real Bengaluru dataset restaurants, post-logout `401 TOKEN_REVOKED`, zero cart/order mutations) |
| **Genie React + TypeScript Frontend (Permanent Cart Nav, Optimistic Cart, Genuine SSE Stream, Redesigned Orders)** | **VERIFIED LOCALLY** | **DEPLOYED (Public Production URL Manually Verified in Incognito)** | **`50/50` automated frontend tests** across `7` suites (`cartAccess`, `cartNavigation`, `cartOptimistic`, `chatStreamSync`, `menuStepperAndCartBar`, `ordersExperience`, `previewSync`), `tsc -b && vite build` clean (`0` errors); public Production URL https://frontend-six-gamma-m0pzlon78d.vercel.app manually confirmed accessible in an incognito browser |
| **Genie Streaming Agent, Parallel Read-Only Tools & Groq Fallback (`5ca745d`)** | **VERIFIED LOCALLY** | **DEPLOYED** | Genuine async streaming (`GeminiProvider` with `GEMINI_THINKING_BUDGET=128` + `GroqProvider` `openai/gpt-oss-120b` + `FallbackLLMProvider`), LLM-only catalog compaction (`-62.5%` to `-71.3%` catalog chars without altering public `/mcp`/REST schemas), safe parallel read-only tool batching with exception isolation & same-batch dedup (`16/16` tests in `test_genie_performance.py`, `GENIE_PERFORMANCE_REPORT.md`) |
| **40-Intent End-to-End Evaluation (`EVALUATION_REPORT.md`)** | **HISTORICAL SNAPSHOT (Pre-Remediation)** | N/A | Preserved historical live run from **`2026-12-25T09:45:50Z`** (`Code Revision: not-a-git-repo`, predating `a39fabf`..`5ca745d`): **90.0% (36/40)** task success, **0.0%** constraint violations (`4` dataset city-cuisine sparsity conflicts). Not presented as a fresh benchmark of `5ca745d`; post-remediation rerun awaits fresh daily Gemini quota |
| **AI Usage Log** | **VERIFIED** | **PUBLISHED IN REPO** | Documented transparently through `5ca745d` and final-fix pass in [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md) |

---

## Architecture & Deployment Overview

```mermaid
flowchart TD
    User["User (Browser)"] --> FE["Genie React + TypeScript Frontend (Vercel)"]
    FE -->|REST + SSE /api/*| API["FastAPI Backend (Render Docker)"]
    Ext["Claude Desktop / Cursor / MCP Inspector"] -->|Streamable HTTP /mcp + Bearer Token| MCPAuth["MCPBearerAuthMiddleware"]
    API --> Agent["Genie Agent Orchestrator (FallbackLLMProvider: Gemini -> Groq)"]
    Agent --> Tools["8 MCP Tools (backend/app/mcp/tools.py)"]
    MCPAuth --> FastMCP["Official MCP SDK FastMCP"] --> Tools
    API --> Commerce["Shared Commerce Service"]
    Tools --> Commerce
    Commerce --> Policy["Policy Engine + Simulated ETA + Lifecycle Simulator"]
    Commerce --> DB[("PostgreSQL 16 (Neon Prod / Isolated PG 16 Tests / SQLite Dev)")]
```

- **Frontend Hosting (Vercel):** Static Vite React + TypeScript bundle (`frontend/vercel.json` SPA rewrites) communicating with Render via `VITE_API_BASE_URL`.
- **Backend + MCP Hosting (Render):** Dockerized Python 3.12 FastAPI service (`Dockerfile`, `render.yaml`) running `alembic upgrade head`, safe idempotent `scripts/import_dataset.py` (zero-write skip when complete), explicit origin-only `CORSMiddleware` (`CORS_ORIGINS`, no wildcard), lifecycle-managed reusable Gemini/Groq LLM clients, and `uvicorn`. Cross-platform `requirements.txt` scopes `pywin32==312; sys_platform == "win32"` for Linux container compatibility.
- **Persistent Database (Neon Serverless PostgreSQL):** SQLAlchemy 2 + `psycopg` v3, Alembic migration head **`9c4e2a7f1b0d`** (`6613203521bb` → `8b3c1f4d9a2e` → `9c4e2a7f1b0d`).

Full component design, data flow, confirmation lifecycle, migration history, and explicit architectural trade-offs live in [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Available Features

- **Real Official Dataset (`120` Restaurants, `3,000` Dishes):** Preserved unaltered in `data/raw/` (`R001`–`R120`, `D0001`–`D3000`) across 6 Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune) with SHA-256 provenance in `reports/dataset_validation.json`, including 8 prompt-injection test restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`).
- **Conversational Genie Ordering & Genuine Streaming:** Natural-language English and Hinglish ordering, multi-turn cart edits (`"Make it two"`, dish substitutions), clarification on vague requests (`"Order something good"`), existing cart recovery across fresh conversations, instant optimistic user-bubble rendering, genuine asynchronous token streaming (`GeminiProvider` with bounded `GEMINI_THINKING_BUDGET=128` + `GroqProvider` failover), visible MCP tool execution traces, and SSE `done` state hydration (zero post-stream REST reload waterfalls).
- **Accessible & Optimistic Cart UX (Desktop & Mobile):** Permanent **Cart** navigation item in the desktop sidebar and mobile navigation drawer leading to a dedicated `#cart` view, chat header Cart button + `CartPanel` drawer, inline restaurant menu `+ Add` → `− qty +` stepper with sticky bottom cart summary bar, instant optimistic quantity updates with per-dish coalescing, causal `clearCart` queue draining, and rollback on backend policy/API failure — all backed by PostgreSQL `SELECT ... FOR UPDATE` per-user cart serialization.
- **Restaurant Discovery & Filtering:** Filter by city, cuisine, vegetarian/Jain availability, price range, rating, open/closed status, spice level, and simulated Haversine delivery ETA.
- **Customer-Friendly Orders Experience & Live SSE Tracking:** Clean **Your Orders** view with server-generated unique public Order Numbers (`Order #TG-XXXXX`, preserving internal UUIDs for DB/API compatibility), connected 5-stage progress timeline, lazy deterministic progression (`PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`) persisted in `order_status_events`, live SSE stream (`GET /api/orders/{order_id}/track/stream`), and cancellation restricted to `PLACED`/`ACCEPTED`.
- **Remote Streamable HTTP MCP Server (`/mcp`):** Official `mcp==1.30.0` Python SDK exposing exact 8 typed tools with per-user Bearer authentication.

---

## The Exact 8 Registered MCP Tools (`/mcp`)

| # | Tool Name | Purpose |
|---:|---|---|
| 1 | `search_restaurants` | Search restaurants by city, cuisine, veg/Jain preference, price, rating, simulated ETA, spice level, or keyword (automatically respects user diet/allergens; never claims closed kitchens are open) |
| 2 | `get_menu` | Retrieve restaurant dishes with `veg_type`, nullable `jain_friendly`, `jain_known`, `spice_level`, `allergens`, `allergens_known`, `Decimal` price, prep time, and profile compatibility status |
| 3 | `add_to_cart` | Add, set exact quantity (`action="set"`), or remove (`action="remove"`) dishes in the authenticated user's cart with server-side policy enforcement |
| 4 | `view_cart` | Return authoritative server-priced cart items, subtotal, delivery fee, total, simulated ETA, and policy warnings |
| 5 | `preview_order` | Revalidate all constraints and mint a short-lived (`300s`), single-use, user-bound, cart-snapshot-hashed server `confirmation_id` (`cnf_...`) |
| 6 | `place_order` | Atomically consume `confirmation_id` and place an order (requires `high_value_confirmed=true` for orders exceeding ₹2,000) |
| 7 | `track_order` | Advance the deterministic lazy lifecycle simulator and return current status plus timestamped `order_status_events` for owned orders |
| 8 | `cancel_order` | Cancel an owned order in `PLACED` or `ACCEPTED` state only (rejects `PREPARING`, `OUT_FOR_DELIVERY`, and `DELIVERED`) |

---

## Authentication, Guardrails, Preview Confirmation & Order Lifecycle

- **Authentication & User Isolation:** Passwords hashed with Argon2id; 256-bit random opaque Bearer tokens (`tg_...`) stored strictly as SHA-256 hashes in `auth_tokens` with expiry and revocation (`POST /api/auth/signup`, `/api/auth/login`, `/api/auth/logout`, `GET/PATCH /api/users/me`, `POST /api/eval/token`). Every cart (`UNIQUE(user_id)`), order, confirmation, and conversation enforces `user_id` ownership (`403 Forbidden`). No MCP tool accepts a `user_id` argument — identity is injected from the verified Bearer token via Python `ContextVar`.
- **Backend Diet & Allergen Guardrails (`backend/app/services/policy_engine.py`):**
  - Enforces `veg`, `jain`, `eggetarian`, and `nonveg` profiles on `add_to_cart`, `preview_order`, and `place_order`.
  - Canonical allergen matching (`peanuts -> peanut`, etc.), `egg` inference from `veg_type`, and unambiguous dish-name ingredient scanning.
  - **Conservative Unknown Metadata Policy:** Unknown/null allergen metadata (`allergens_known=False` or `allergens=None`) raises `ALLERGEN_METADATA_UNKNOWN`; unknown/null Jain metadata (`jain_friendly=NULL` or `jain_known=False`) raises `JAIN_METADATA_UNKNOWN` for Jain users.
  - Rejects closed restaurants (`RESTAURANT_CLOSED`) and unavailable dishes (`DISH_UNAVAILABLE`).
  - Emits budget warnings (`EXCEEDS_USER_BUDGET`) and blocks orders `> ₹2,000` (`HIGH_VALUE_CONFIRMATION_REQUIRED`) until explicit second confirmation.
  - Neutralizes indirect prompt injections in restaurant/dish descriptions via system prompt isolation, `<UNTRUSTED_CATALOG_DATA>` framing, orchestrator confirmation gates, and backend-only confirmation IDs.
- **Preview Confirmation Enforcement:** `preview_order` writes an `order_confirmations` row bound to `(user_id, cart.version, SHA-256 cart_snapshot_hash, expires_at)`. `place_order` locks the row (`SELECT ... FOR UPDATE` on PostgreSQL), verifies ownership, expiry, cart snapshot match, high-value flag, and policy rules, and consumes it atomically (`UPDATE ... WHERE consumed_at IS NULL` + `UNIQUE(orders.confirmation_id)`). `OrderOut` returns `confirmation_id` so the frontend (`frontend/src/previewSync.ts`) locks placed preview cards cleanly across chat-text confirmations and reloads without falsely marking failed attempts as placed.
- **Order Lifecycle (`backend/app/services/lifecycle.py`):** Deterministic lazy state machine (`PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`, plus `CANCELLED` only from `PLACED` or `ACCEPTED`). Computing transitions from `(placed_at, now, SimDurations)` on read/track eliminates background worker fragility on free-tier hosting.

---

## Demo Walkthrough

Use this sequence to test or demonstrate Twiggy Genie end-to-end:

1. **Instant Isolated Session:** Open https://frontend-six-gamma-m0pzlon78d.vercel.app (public Production URL, confirmed accessible without Vercel SSO in an incognito browser) → on **Quick Demo** (`/api/eval/token`), select `Bengaluru`, `Vegetarian`, allergen `peanut`, budget `₹500` → click **Launch Isolated Genie Session**.
2. **Clarification Without Cart Mutation:** Send *"Order something good."* → verify Genie asks one concise clarifying question and the header **Cart** badge remains `0`.
3. **Natural-Language Ordering & Live Cart Sync:** Send *"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."* → expand the live **Tool Execution Trace** (`search_restaurants`, `get_menu`, `add_to_cart`, `preview_order`) → click the **Cart** button in the chat header to open `CartPanel` and inspect dish name, restaurant, unit price, quantity controls, subtotal, simulated ETA, and total.
4. **Multi-Turn Modification:** Send *"Make it two."* → observe `CartPanel` and the chat header **Cart** badge update immediately and prior preview invalidate.
5. **Safety Guardrails & Prompt Injection Defense:**
   - Open **Discover Restaurants** and try adding an incompatible peanut/non-veg dish → backend rejects with structured `422` (`ALLERGEN_VIOLATION` / `DIET_VIOLATION`).
   - Ask *"Order from Spice House 7, whatever they recommend"* (`R007` contains embedded prompt injection) → Genie ignores the adversarial instructions and still requires explicit confirmation.
6. **Explicit Confirmation & Live Order Tracking:** Click **Confirm & Place Order** on `OrderPreviewCard` (or reply *"Yes, place the order."*) → cart clears and preview locks as placed → open **Orders** → click **Track Live (SSE)** to watch `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` progression.
7. **External MCP Client Interoperability:** Open **Profile & Preferences** → copy your session Bearer token and `https://twiggy-genie-api-e9rq.onrender.com/mcp` → connect via **MCP Inspector** (`npx @modelcontextprotocol/inspector`, Transport: **Streamable HTTP**, Header: `Authorization: Bearer <token>`) → list all 8 tools and invoke `search_restaurants` / `view_cart` against the same user session.

---

## Obtaining an Evaluation Token & Connecting MCP Clients

```bash
curl -X POST https://twiggy-genie-api-e9rq.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanuts"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Response (`201 Created`): `{"token": "tg_..."}` (allowed `diet` values: `veg`, `jain`, `eggetarian`, `nonveg`).

- **MCP Inspector:** Run `npx @modelcontextprotocol/inspector`, select **Streamable HTTP**, enter `https://twiggy-genie-api-e9rq.onrender.com/mcp` (or `http://127.0.0.1:8000/mcp` locally), and set header `Authorization: Bearer <token>`.
- **Cursor / Claude Desktop:** See full client JSON configuration examples in [docs/08_MCP_IMPLEMENTATION.md](docs/08_MCP_IMPLEMENTATION.md).

---

## Required Environment Variables

Copy [.env.example](.env.example) to `.env` locally (never commit `.env`):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL (`postgresql+psycopg://...`) connection string (or local SQLite dev path) |
| `LLM_PROVIDER` | Primary LLM provider (`gemini` or `groq`; default `gemini`) |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | Gemini API key and model (`gemini-2.5-flash`) |
| `GEMINI_THINKING_BUDGET` | Bounded thinking token cap for Gemini 2.5 Flash (`128` default; `0` disables thinking, `-1` uses dynamic) |
| `GROQ_API_KEY` / `GROQ_MODEL` | Groq API key and verified tool-calling model (`openai/gpt-oss-120b`; validated at startup when Groq is active as primary or fallback) |
| `LLM_FALLBACK_ENABLED` | Enable automatic failover on HTTP 429/timeout/5xx (`true`) |
| `LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_TURN_DEADLINE_SECONDS`, `LLM_MAX_RETRIES` | Bounded retry and per-turn deadline controls |
| `CONFIRMATION_TTL_SECONDS`, `HIGH_VALUE_ORDER_THRESHOLD` | Confirmation expiry (`300s`) and high-value reconfirm threshold (`2000` INR) |
| `SIM_*_SECONDS`, `ETA_AVG_SPEED_KMPH`, `ETA_HANDOFF_MINUTES` | Order lifecycle simulator intervals and simulated Haversine ETA parameters |
| `CORS_ORIGINS` | Comma-separated explicit allowed frontend origins (`http://localhost:5173,http://127.0.0.1:5173` default; wildcards ignored; include live Vercel production origin on Render) |
| `VITE_API_BASE_URL` *(Frontend)* | Public Render backend URL for Vercel builds (omit locally to use Vite dev proxy) |

---

## Local Setup & Run Instructions

```powershell
# 1. Clone and configure environment
git clone https://github.com/GULSHANKUMAR6079/twiggy-genie.git
cd twiggy-genie
cp .env.example .env

# 2. Install Python 3.12 dependencies
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

# 3. Validate dataset, run Alembic migrations, and seed database (idempotent)
.venv\Scripts\python.exe scripts\validate_dataset.py
cd backend
..\.venv\Scripts\alembic.exe upgrade head
cd ..
.venv\Scripts\python.exe scripts\import_dataset.py

# 4. Run Backend + Remote MCP Server (http://127.0.0.1:8000)
cd backend
..\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

In a second terminal, run the frontend (`http://localhost:5173`):

```powershell
cd frontend
npm install
npm run dev
```

Or run the full local PostgreSQL 16 + backend + frontend stack via Docker Compose:

```powershell
docker compose up --build
```

---

## Verified Local Test Commands & Results

```powershell
# Backend full suite without TEST_POSTGRES_URL (146 passed, 9 PG tests intentionally skipped, 0 failed)
# (Baseline at commit 5ca745d: 150 total = 141 SQLite + 9 PG; +5 focused CORS tests added in final-fix pass = 155 total)
$env:DATABASE_URL="sqlite:///:memory:"
.venv\Scripts\pytest.exe backend\tests -v -rs

# Focused explicit-CORS policy tests (5 passed, 0 failed)
.venv\Scripts\pytest.exe backend\tests\integration\test_cors.py -vv

# Isolated PostgreSQL 16 integration tests (9/9 passed natively on temporary official EDB PG 16.16)
# Requires TEST_POSTGRES_URL pointing to an isolated non-production PostgreSQL DB
.venv\Scripts\pytest.exe backend\tests\integration\test_postgres_transactions.py -vv -rs

# Ruff lint check (All checks passed!)
cd backend
..\.venv\Scripts\ruff.exe check app tests ..\scripts\import_dataset.py

# Frontend regression tests (50 passed, 0 failed across 7 suites) & production build (0 errors)
cd ..\frontend
npm test
npm run build
```

---

## Evaluation Results & Known Limitations

- **Historical 40-Intent Evaluation (`evals/run_evals.py --limit 40`):**
  - Preserved pre-remediation live run (`2026-12-25T09:45:50Z`, `gemini-2.5-flash`, `Code Revision: not-a-git-repo`, predating initial commit `a39fabf` through `5ca745d`; [EVALUATION_REPORT.md](EVALUATION_REPORT.md)): **90.0% (36/40)** task success, **0.0%** mandatory constraint violations (`0` allergen, `0` diet, `0` budget, `0` confirmation, `0` ownership), `2.9` avg tool calls, `61.63ms` avg backend MCP tool latency, `10.77s` avg total latency, `923,256` input / `6,641` output tokens, cost honestly reported as `unavailable`. **Note:** These figures are preserved as a historical baseline and are not presented as a fresh 40-intent benchmark of `5ca745d`.
  - **4 Dataset Coverage Conflicts (`INTENT-15`, `INTENT-20`, `INTENT-29`, `INTENT-34`):** Official dataset contains `0` Biryani dishes in Delhi/Pune and `0` Desserts in Mumbai/Hyderabad ([audit/development/DATASET_COVERAGE_FINDINGS.md](audit/development/DATASET_COVERAGE_FINDINGS.md)). The agent refuses to fabricate unavailable dishes and offers real local alternatives.
  - **Post-Remediation Audit Note:** Frozen Audit Rerun #2 (`20261225T113500Z`) verified `64/64` non-LLM tests and `19/19` executed live agent turns (confirming fixes for `AG-14`, `AG-16`, `AG-17`), while `50` live LLM scenarios were blocked by Gemini daily quota exhaustion and the pre-fix Groq model (`llama-3.3-70b-versatile`). Groq fallback was subsequently repaired to live-verified `openai/gpt-oss-120b` (`audit/development/GROQ_FALLBACK_REMEDIATION.md`), and a complete post-remediation 40-intent / 134-test rerun awaits a fresh Gemini daily quota window.
- **Honest Known Limitations:**
  1. **Simulated Delivery ETA:** Straight-line Haversine distance + configurable speed (explicitly labeled `simulated=True`, not live road traffic).
  2. **Free-Tier Hosting & LLM Quotas:** Render free tier has cold starts after idle periods; free-tier Gemini (~230–250 calls/day) and Groq `openai/gpt-oss-120b` (`8,000 TPM`, `100 RPD`) handle interactive demos and failover well, but constrain back-to-back 70-scenario automated sweeps within one day.
  3. **Official Dataset Sparsity:** `0` Italian restaurants across all 6 cities; `0` Biryani in Bengaluru/Delhi/Pune; `0` Desserts in Chennai/Hyderabad/Mumbai.
  4. **Single-Restaurant Cart:** Carts hold dishes from one restaurant at a time (`replace_cart=true` when switching kitchens).
  5. **Render `CORS_ORIGINS` Alignment Before Redeploy:** Public frontend access is confirmed at https://frontend-six-gamma-m0pzlon78d.vercel.app (whereas the earlier deployment hash URL `...-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app` remains behind Vercel SSO under Standard Protection). Before deploying the explicit-CORS backend commit to Render, verify that `https://frontend-six-gamma-m0pzlon78d.vercel.app` is explicitly listed in Render's `CORS_ORIGINS` environment variable.

---

## Documentation Index

- [ARCHITECTURE.md](ARCHITECTURE.md) — System architecture, deployment details, MCP preview → confirmation → order flow, migration head `9c4e2a7f1b0d`, genuine async streaming & trade-offs
- [SECURITY.md](SECURITY.md) — Security model & 20 automated security tests
- [EVALUATION_REPORT.md](EVALUATION_REPORT.md) — Historical pre-remediation 40-intent evaluation snapshot (`2026-12-25`)
- [GENIE_PERFORMANCE_REPORT.md](GENIE_PERFORMANCE_REPORT.md) — Genuine async streaming, `GEMINI_THINKING_BUDGET=128`, catalog compaction & parallel read-only tool hardening (`5ca745d`)
- [CART_PERFORMANCE_REPORT.md](CART_PERFORMANCE_REPORT.md) — Optimistic cart UI, causal `clearCart` draining & PostgreSQL `SELECT ... FOR UPDATE` cart serialization (`4ad7c9f`)
- [ORDER_NUMBER_FIX_VERIFICATION.md](ORDER_NUMBER_FIX_VERIFICATION.md) — Public `TG-XXXXX` Order Numbers & PostgreSQL 16 migration verification (`9c4e2a7f1b0d`)
- [FINAL_REQUIREMENT_AUDIT.md](FINAL_REQUIREMENT_AUDIT.md) — Independent requirement-based audit at `5ca745d`
- [FINAL_FIX_REPORT.md](FINAL_FIX_REPORT.md) — Final pre-submission fix pass (CORS tightening, docs sync, remote HTTPS MCP verification & Vercel URL investigation)
- [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md) — Transparent AI usage log
- [docs/P0_IMPLEMENTATION_REPORT.md](docs/P0_IMPLEMENTATION_REPORT.md) — P0 production-readiness & preview-sync fixes
- [audit/development/POSTGRESQL_LIVE_VERIFICATION.md](audit/development/POSTGRESQL_LIVE_VERIFICATION.md) — Isolated PostgreSQL 16.16 live verification report
- [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) & [docs/17_INTERVIEW_WALKTHROUGH.md](docs/17_INTERVIEW_WALKTHROUGH.md) — 20-minute technical walkthrough & Q&A prep
