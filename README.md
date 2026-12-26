![Twiggy Genie — AI-Powered Food Ordering Platform](docs/assets/banner.svg)

# Twiggy Genie

An AI-powered food ordering platform that combines conversational AI, secure transactional workflows, and Model Context Protocol (MCP) tools.

Natural-language food ordering often fails in production when language models hallucinate menu items, ignore dietary or allergen restrictions, or submit unconfirmed orders. Twiggy Genie separates conversational intent from deterministic commerce enforcement: the React web assistant (**Genie**) and external MCP clients (MCP Inspector, Claude Desktop, Cursor) execute the exact same eight typed MCP tools backed by a single FastAPI commerce service, policy engine, and PostgreSQL database.

- **Live Web Application (Vercel):** https://frontend-six-gamma-m0pzlon78d.vercel.app
- **Live Backend API (Render):** https://twiggy-genie-api-e9rq.onrender.com
- **Remote MCP Server (Streamable HTTP):** `https://twiggy-genie-api-e9rq.onrender.com/mcp`
- **Repository Navigation:** [Visual Preview](#visual-preview) · [Features](#feature-overview) · [Architecture](#architecture) · [MCP Integration](#mcp-integration) · [Security](#security-and-reliability) · [Testing](#testing-and-verification) · [Local Setup](#project-setup) · [Deployment](#deployment) · [Documentation](#documentation-index)

> **Render Free-Tier Note:** The hosted Render backend sleeps after idle periods; the initial wake-up request can take 30–60 seconds before normal warm latency resumes.

---

## Visual Preview

Actual application screenshots captured from the built production frontend bundle (desktop `1280×900` and mobile `390×844` viewports; screenshots for views not yet captured are intentionally omitted rather than fabricated):

### Active Order Tracking & Twiggy Moments (Desktop)
Shows the persistent navigation sidebar (`Genie Assistant`, `Discover Restaurants`, `Cart`, `Orders`, `Profile & Preferences`), customer-friendly public order number (`Order #TG-10482`), live updates indicator, **Twiggy Moments** active milestone visual above the horizontal green progress rail, item & payment breakdown, isolated cancelled-order presentation (`Order #TG-10419`), and right-side Cart panel.

![Twiggy Genie Desktop Active Order Tracking and Twiggy Moments](docs/screenshots/twiggy-moments-desktop.png)

### Completed 5-Stage Delivery & Mobile Responsive View

| Desktop Completed Delivery (`1280×900`) | Mobile Vertical Timeline (`390×844`) |
|---|---|
| ![Twiggy Genie Desktop Delivered Order Timeline](docs/screenshots/twiggy-moments-delivered-desktop.png) | ![Twiggy Genie Mobile Order Tracking](docs/screenshots/twiggy-moments-mobile.png) |

---

## Feature Overview

- **Conversational Food Ordering (Genie):** Natural-language ordering (English and Hinglish), multi-turn cart edits (such as *"Make it two"* or dish substitutions), clarifying questions on ambiguous prompts (*"Order something good"*) without mutating the cart, and recovery of an authenticated user's persisted cart in fresh conversations.
- **Restaurant & Menu Discovery:** Seeded from the official dataset (`120` restaurants, `3,000` dishes across Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune) with filters for city, cuisine, vegetarian/Jain suitability, price range, rating, spice level, open status, keyword search, and simulated Haversine delivery ETA.
- **Dietary Preference Handling:** Enforces `veg`, `jain`, `eggetarian`, and `nonveg` user profiles deterministically in backend code, including conservative rejection of unknown Jain suitability (`jain_friendly=NULL` / `jain_known=False`).
- **Allergen Safety:** Canonical allergen alias normalization (`peanuts` → `peanut`, `milk` → `dairy`, `prawns` → `shellfish`, etc.), implicit egg detection from `veg_type`, unambiguous dish-name ingredient scanning, and conservative rejection when allergen metadata is missing (`allergens_known=False`).
- **Authentication & Per-User Isolation:** Argon2id password hashing, 256-bit opaque Bearer tokens stored strictly as SHA-256 hashes with expiry and logout revocation, isolated evaluation sessions via `POST /api/eval/token`, and strict `user_id` ownership enforcement across carts, previews, orders, and conversations.
- **Cart Management & Concurrency Safety:** Single-restaurant server-priced carts (`Decimal` arithmetic), PostgreSQL `SELECT ... FOR UPDATE` per-user cart serialization with `ON CONFLICT DO NOTHING` first-cart creation, plus responsive optimistic UI updates, per-dish request coalescing, causal `clearCart()` queue draining, permanent sidebar/mobile Cart navigation (`#cart`), and inline restaurant menu `+ Add` → `− qty +` steppers.
- **Order Preview & Explicit Confirmation:** `preview_order` revalidates all guardrails and issues a short-lived (`300s`), single-use, user-bound, cart-version and SHA-256 snapshot-bound `confirmation_id` (`cnf_...`) without placing an order.
- **High-Value Order Protection:** Orders strictly exceeding ₹2,000 set `requires_high_value_reconfirm=true` and are rejected by `place_order` unless an explicit second confirmation (`high_value_confirmed=true`) is supplied.
- **Transactional Order Placement & Order Numbers:** Atomically locks and consumes the confirmation ID, clears the cart, and assigns a unique non-sequential server-generated public Order Number (`Order #TG-XXXXX` via PostgreSQL `SAVEPOINT` collision retry on `uq_orders_order_number`) while preserving internal UUID primary keys.
- **Order Tracking & Delivery Lifecycle Simulation:** Deterministic lazy progression (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) persisted in `order_status_events`, live Server-Sent Events (SSE) tracking (`/api/orders/{order_id}/track/stream`), lookup by either `TG-XXXXX` or UUID, and cancellation restricted strictly to `PLACED` or `ACCEPTED`.
- **Streaming AI Responses & Resilience:** Genuine asynchronous token streaming over SSE (`meta`, `tool_start`, `tool_end`, `cart_update`, `preview`, `order_placed`, incremental `token`, `done`), reusable lifecycle-managed Gemini 2.5 Flash (`GEMINI_THINKING_BUDGET=128`) and Groq (`openai/gpt-oss-120b`) clients with pre-token-only failover, LLM-only catalog payload compaction, and safe parallel read-only tool batching with exception isolation and same-batch deduplication.
- **MCP Integration:** Remote Streamable HTTP MCP server at `/mcp` built with the official MCP Python SDK (`mcp==1.30.0`), exposing the exact eight tools used by the web agent.
- **Prompt-Injection Protection:** Four-layer defense isolating untrusted catalog text (`<UNTRUSTED_CATALOG_DATA>` framing, directive sanitization, orchestrator confirmation gates, and backend-only confirmation IDs), verified against all eight dataset trap restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`).
- **Twiggy Moments:** Dedicated visual milestone strip above the horizontal green delivery timeline (and compact inline visuals on mobile) using five `256×256` studio-shaded SVG illustrations (`5.1–6.8 KB` each) and GPU-only `600ms` CSS animations that play once per genuine status transition, persist seen state in `sessionStorage`, respect `prefers-reduced-motion`, and add zero extra API calls or SSE streams.

---

## Architecture

Twiggy Genie is structured as a **modular monolith** backed by a single PostgreSQL database so external MCP clients, the REST API, and the Genie web agent execute identical business rules, pricing logic, and transactional guarantees.

```mermaid
flowchart TD
    Browser["User Browser (React + TypeScript SPA)"] -->|REST + SSE /api/*| FastAPI["FastAPI Application (Render Docker)"]
    MCPClients["MCP Inspector / Claude Desktop / Cursor"] -->|Streamable HTTP /mcp + Bearer Token| MCPAuth["MCPBearerAuthMiddleware (ContextVar Auth)"]

    FastAPI --> CORS["Explicit-Origin CORSMiddleware"]
    FastAPI --> AuthSvc["Auth Service (Argon2id + SHA-256 Tokens)"]
    FastAPI --> Orchestrator["Genie Streaming Orchestrator (SSE + Tool Loop)"]

    Orchestrator --> LLM["FallbackLLMProvider (Gemini 2.5 Flash -> Groq)"]
    Orchestrator --> ToolExec["Shared MCP Tool Executor"]
    MCPAuth --> FastMCP["Official MCP SDK FastMCP (/mcp)"]
    FastMCP --> Tools["8 Typed MCP Tools (backend/app/mcp/tools.py)"]
    ToolExec --> Tools

    FastAPI --> Commerce["Commerce Service (Cart, Preview, Orders, Tracking)"]
    Tools --> Commerce

    Commerce --> Policy["Deterministic Policy Engine (Diet, Allergens, Budget, Injection)"]
    Commerce --> ETA["Simulated Haversine ETA"]
    Commerce --> Lifecycle["Lazy Order Lifecycle Simulator"]
    Commerce --> DB[("PostgreSQL 16 · Neon Prod / Isolated PG 16 / SQLite")]
    AuthSvc --> DB
```

### Request Flow
1. **Genie Web UI (`POST /api/chat/conversations/{id}/messages/stream`):** FastAPI authenticates the Bearer token, loads the user's profile and live database cart, and streams SSE events as the orchestrator invokes `FallbackLLMProvider` (Gemini primary, Groq fallback) and executes tool calls in-process through `backend/app/mcp/tools.py` under the user's `ContextVar`.
2. **External MCP Clients (`POST /mcp`):** `MCPBearerAuthMiddleware` validates the Bearer token before `FastMCP` runs, binds `current_mcp_user_id` into a request-scoped `ContextVar`, and executes the exact same eight tool functions and `commerce_service` transactions.
3. **Checkout & Order Tracking:** `preview_order` snapshots the validated cart into `order_confirmations` (`300s` TTL). `place_order` locks the confirmation and cart rows (`SELECT ... FOR UPDATE`), re-runs `policy_engine`, atomically consumes the confirmation once, inserts the order with a unique `TG-XXXXX` number, clears the cart, and exposes live progress via `track_order` and `/api/orders/{order_id}/track/stream`.

For deeper component, data-model, and trade-off documentation, see [ARCHITECTURE.md](ARCHITECTURE.md) and the Mermaid diagrams under `docs/diagrams/`.

---

## Technology Stack

| Layer | Technologies Confirmed in Repository |
|---|---|
| **Frontend** | React 18, TypeScript 5.7, Vite 6, Tailwind CSS 3, Lucide React (`lucide-react`), Fetch SSE |
| **Backend** | Python 3.12, FastAPI 0.168, Pydantic v2 / `pydantic-settings`, Uvicorn, `sse-starlette`, `httpx` |
| **Database** | PostgreSQL 16 (`psycopg` v3), SQLAlchemy 2.1, Alembic 1.20 (head `9c4e2a7f1b0d`), SQLite for unit isolation |
| **AI & Agent Orchestration** | `google-genai` (`gemini-2.5-flash`, `GEMINI_THINKING_BUDGET=128`), Groq OpenAI-compatible API (`openai/gpt-oss-120b`), custom `FallbackLLMProvider` & SSE orchestrator |
| **MCP** | Official MCP Python SDK (`mcp==1.30.0`, `FastMCP` with Streamable HTTP transport) |
| **Authentication & Security** | `argon2-cffi` (Argon2id), `hashlib` SHA-256 opaque Bearer tokens, explicit `CORSMiddleware`, deterministic `policy_engine.py` |
| **Testing & Evaluation** | `pytest`, `pytest-asyncio`, `ruff`, Node.js built-in test runner (`node --test`) + `esbuild`, official MCP SDK client, headless Chrome CDP verification, `evals/run_evals.py` |
| **Deployment & Infrastructure** | Vercel (static SPA, `frontend/vercel.json`), Render Docker (`Dockerfile`, `render.yaml`), Neon Serverless PostgreSQL, Docker Compose (local stack) |

---

## MCP Integration

### Why MCP Is Used
Exposing commerce operations over the **Model Context Protocol** allows any MCP-compatible host (MCP Inspector, Claude Desktop, Cursor) to discover and invoke Twiggy Genie's typed food-ordering tools directly, while keeping the web assistant (**Genie**) bound to the exact same tool contract and validation boundaries.

### Server Exposure & Transport
- **Official SDK & Endpoint:** Built with `mcp==1.30.0` (`FastMCP(stateless_http=True, json_response=False)`) and mounted directly on `/mcp` and `/mcp/` in [backend/app/main.py](backend/app/main.py) so Streamable HTTP clients never encounter HTTP `307` trailing-slash redirects.
- **Streamable HTTP:** Selected for remote HTTP deployment on Render, enabling standard stateless HTTP requests and SSE-framed MCP responses without requiring local stdio pipes.
- **Authentication & Context Binding:** `MCPBearerAuthMiddleware` ([backend/app/mcp/server.py](backend/app/mcp/server.py)) verifies the `Authorization: Bearer <token>` header against `auth_tokens` before any MCP handler executes and binds `current_mcp_user_id` into a Python `ContextVar` (always reset in `finally:`). **No MCP tool accepts a `user_id` argument.**
- **Shared Service Execution:** Every tool in [backend/app/mcp/tools.py](backend/app/mcp/tools.py) opens a transactional SQLAlchemy session, loads the authenticated user, and calls [backend/app/services/commerce_service.py](backend/app/services/commerce_service.py). Structured `AppError` exceptions are surfaced cleanly with `isError=True`.

### The Eight Registered MCP Tools

| Tool | Purpose |
|---|---|
| `search_restaurants` | Discover restaurants with city, cuisine, veg/Jain, price, rating, spice, ETA, open-status, and keyword filters while respecting the user's dietary and allergen profile |
| `get_menu` | Retrieve a restaurant's menu with `Decimal` prices, prep times, spice levels, `veg_type`, nullable `jain_friendly`/`jain_known`, `allergens`/`allergens_known`, and profile compatibility flags |
| `add_to_cart` | Add dishes, set exact quantities (`action="set"`), or remove items (`action="remove"`) with server-side dietary, allergen, availability, and single-restaurant enforcement |
| `view_cart` | Inspect the authenticated user's server-priced cart items, subtotal, delivery fee, total, simulated ETA, and policy warnings |
| `preview_order` | Revalidate all constraints and mint a short-lived (`300s`), single-use, user- and cart-snapshot-bound `confirmation_id` (`cnf_...`) without placing an order |
| `place_order` | Atomically consume a valid `confirmation_id`, re-run all policy checks, create the order with a unique `TG-XXXXX` number, and clear the cart |
| `track_order` | Advance the lazy delivery lifecycle simulator and return current status plus timestamped `order_status_events` for owned orders (lookup by `TG-XXXXX` or UUID) |
| `cancel_order` | Cancel an owned order strictly while in `PLACED` or `ACCEPTED` status (rejects `PREPARING`, `OUT_FOR_DELIVERY`, and `DELIVERED`) |

### Order Preview vs. Placement & High-Value Protection
`preview_order` is read-safe with respect to order creation: it writes only a temporary `order_confirmations` record bound to `(user_id, cart.version, SHA-256 cart_snapshot_hash, expires_at)`. Any subsequent cart edit invalidates the preview. Calling `place_order` requires that exact `confirmation_id`; if the authoritative total exceeds **₹2,000**, `preview_order` flags `requires_high_value_reconfirm=true` and `place_order` rejects the call (`HIGH_VALUE_CONFIRMATION_REQUIRED`) unless `high_value_confirmed=true` is explicitly passed after a second confirmation.

### Connecting an External MCP Client
Mint an isolated evaluation session token without creating a permanent account (**Bash / macOS / Linux**):

```bash
curl -X POST https://twiggy-genie-api-e9rq.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

> **Windows PowerShell note:** In Windows PowerShell, `curl` aliases `Invoke-WebRequest` and `\` is not a line continuation. Use `curl.exe` explicitly instead of the `curl` alias, or use `Invoke-RestMethod`.

Then launch **MCP Inspector** (`npx @modelcontextprotocol/inspector`), choose **Streamable HTTP**, set URL to `https://twiggy-genie-api-e9rq.onrender.com/mcp` (or `http://127.0.0.1:8000/mcp` locally), and pass header `Authorization: Bearer <token>`. For MCP Streamable HTTP transport architecture, ASGI Bearer authentication, and the typed tool schemas, see [docs/08_MCP_IMPLEMENTATION.md](docs/08_MCP_IMPLEMENTATION.md).

---

## Security and Reliability

All critical business and security rules are enforced in deterministic Python code and database transactions rather than relying solely on LLM prompts. See [SECURITY.md](SECURITY.md) for the full 20-scenario automated security test matrix.

- **Password & Token Security:** Passwords hashed with Argon2id (`argon2-cffi`); 256-bit random opaque Bearer tokens (`tg_...`) stored strictly as SHA-256 digests in `auth_tokens` with UTC expiry and server-side revocation on `/api/auth/logout`. Activity timestamp (`last_used_at`) updates are throttled to 60s while expiry and revocation are checked on every request.
- **Per-User Isolation & Ownership:** Every `carts` row enforces `UNIQUE(user_id)`. Cart items, confirmations, orders, SSE tracking streams, and conversations assert `resource.user_id == authenticated_user.id` (`403 Forbidden` on mismatch).
- **Single-Use Confirmation & Snapshot Binding:** `order_confirmations` rows expire after `300s`, store `cart_version` and a SHA-256 `cart_snapshot_hash`, and are consumed atomically inside `place_order` via `SELECT ... FOR UPDATE`, conditional `UPDATE ... WHERE consumed_at IS NULL`, and `UNIQUE(orders.confirmation_id)`.
- **High-Value Order Gate:** Orders strictly above ₹2,000 require explicit second confirmation (`high_value_confirmed=true`) at both the orchestrator and backend service layers.
- **Concurrency-Safe Cart & Order Placement:** Per-user cart mutations acquire PostgreSQL `SELECT ... FOR UPDATE` locks in strict `carts → cart_items` order (eliminating lost updates, duplicate-dish `UniqueViolation`, and `40P01` deadlocks), and public `TG-XXXXX` order-number collisions retry inside PostgreSQL `SAVEPOINT`s strictly on `SQLSTATE 23505` / `uq_orders_order_number`.
- **Allergen & Conservative Dietary Guardrails:** Enforced on `add_to_cart`, `preview_order`, and `place_order`. Missing/unknown allergen metadata (`ALLERGEN_METADATA_UNKNOWN`) and unknown Jain metadata (`JAIN_METADATA_UNKNOWN`) are conservatively rejected. Closed restaurants (`RESTAURANT_CLOSED`) and unavailable dishes (`DISH_UNAVAILABLE`) are blocked.
- **4-Layer Prompt-Injection Defense:** Strict system/user prompt separation, `<UNTRUSTED_CATALOG_DATA>` framing and directive neutralization (`frame_untrusted_tool_output`), orchestrator hard confirmation blocking on same-turn or ambiguous replies, and server-only confirmation IDs.
- **Explicit-Origin CORS Hardening:** [backend/app/main.py](backend/app/main.py) enforces `allow_origins=settings.cors_origin_list` with `allow_credentials=True` (no wildcard `"*"`, trailing slashes normalized, any `"*"` token stripped in [backend/app/core/config.py](backend/app/core/config.py)).
- **Database Migration Discipline:** Versioned Alembic migration chain (`6613203521bb` initial schema → `8b3c1f4d9a2e` nullable Jain metadata → `9c4e2a7f1b0d` unique `orders.order_number`), with zero-write idempotent dataset completeness checks on startup (`scripts/import_dataset.py`).

---

## Testing and Verification

The table below reports actual historical verification results recorded in repository reports. Automated test suites, PostgreSQL 16 concurrency tests, MCP SDK evaluations, Genie evaluations, and browser E2E checks were executed against **isolated local test databases** (zero production Neon writes and zero real customer orders placed).

| Verification Category | Scope & Context | Recorded Result | Source Report |
|---|---|---|---|
| **Backend Unit & Integration Tests (Isolated PG 16.16)** | Full `pytest backend/tests` (`17` modules) against temporary official EDB PostgreSQL 16.16 (`127.0.0.1:5433`, including `9/9` live PG migration/concurrency tests, `20/20` required security scenarios, `5/5` explicit CORS tests, `16/16` Genie streaming tests) + `ruff` lint | **`155 passed, 0 failed, 0 skipped`** (`77.62s`); Ruff `0` errors | [FINAL_FUNCTIONAL_VERIFICATION.md](FINAL_FUNCTIONAL_VERIFICATION.md) |
| **Frontend Tests & Production Build** | Full `node --test tests/*.test.ts` (`8` suites: cart access, permanent cart nav, optimistic cart & causal clear, SSE chat sync, menu stepper, Orders redesign, preview sync, Twiggy Moments) + `tsc -b && vite build` | **`59 passed, 0 failed`**; clean Vite production build (`0` errors) | [FINAL_FUNCTIONAL_VERIFICATION.md](FINAL_FUNCTIONAL_VERIFICATION.md), [TWIGGY_MOMENTS_IMPLEMENTATION_REPORT.md](TWIGGY_MOMENTS_IMPLEMENTATION_REPORT.md) |
| **Official MCP SDK Evaluation** | Real `mcp.client.streamable_http` + `ClientSession` against isolated PG 16.16 HTTP `/mcp` covering exact 8 tools, invalid args/unknown tools, full order lifecycle, cross-user denial, `₹2,000` / `300s` / simulator / ETA boundaries | **`8/8` check groups passed** (`13.09s`); prior live HTTPS read-only check on Render `/mcp` also verified `8/8` tools + `TOKEN_REVOKED` | [FINAL_FUNCTIONAL_VERIFICATION.md](FINAL_FUNCTIONAL_VERIFICATION.md), [FINAL_FIX_REPORT.md](FINAL_FIX_REPORT.md) |
| **AI Natural-Language Evaluation (Genie)** | Live `gemini-2.5-flash` SSE turns on isolated PG 16.16: (1) vague clarification without cart mutation, (2) constrained Bengaluru veg/no-peanut `<₹300` cart+preview, (3) `R007` prompt-injection resistance | **`3/3` scenarios passed** (`streamed_live: true`, `0` unauthorized orders). *Note:* Historical 40-intent pre-remediation sweep (`90.0%` / `36/40`, `0.0%` violations) is preserved separately | [FINAL_FUNCTIONAL_VERIFICATION.md](FINAL_FUNCTIONAL_VERIFICATION.md), [EVALUATION_REPORT.md](EVALUATION_REPORT.md) |
| **Browser Workflow & Twiggy Moments Verification** | Live headless Chrome against built `frontend/dist`: (a) end-to-end checkout (`Quick Demo → Discover → Menu + Add → Cart → Preview → Place Order #TG-59512 → Orders`) against isolated FastAPI; (b) Twiggy Moments live SSE timing, alignment, reload, reduced-motion, and mobile checks | Checkout E2E **passed**; **`15/15` Twiggy Moments checks passed** (`0.00 px` alignment, `603.3–607.2 ms` live durations, `0.0 px` rail shift, `0` reload replays, `390/390 px` mobile) | [FINAL_FUNCTIONAL_VERIFICATION.md](FINAL_FUNCTIONAL_VERIFICATION.md), [TWIGGY_MOMENTS_IMPLEMENTATION_REPORT.md](TWIGGY_MOMENTS_IMPLEMENTATION_REPORT.md) |
| **Production Deployment Observations (Zero-Write)** | Read-only HTTP probes against live Vercel & Render prior to pushing commits `e1d7e32` and `2998a7e` | Vercel public URL **`200 OK`** (`324.9 ms`, no SSO); Render `/health` **`200`**, `/ready` **`200`** (`120`/`3,000` Neon), `/mcp` unauth **`401`**; live re-verification after deploying `e1d7e32` & `2998a7e` remains an owner check | [FINAL_FUNCTIONAL_VERIFICATION.md](FINAL_FUNCTIONAL_VERIFICATION.md) |

---

## Project Setup

### Prerequisites
- **Python 3.12+** (with `uv` or standard `venv` + `pip`)
- **Node.js 22.18+ or Node.js 24+** and `npm` (required to run the native TypeScript test command `node --test tests/*.test.ts` without additional flags)
- **PostgreSQL 16** (recommended; or SQLite for quick local development)
- **Gemini API key** (and optionally a **Groq API key** for automatic failover)

### Local Setup (Windows PowerShell — Primary Environment)

```powershell
# 1. Clone the repository and create your local .env from .env.example
git clone https://github.com/GULSHANKUMAR6079/twiggy-genie.git
cd twiggy-genie
Copy-Item .env.example .env
# Edit .env with your DATABASE_URL and GEMINI_API_KEY (never commit .env)

# 2. Create Python 3.12 virtual environment and install pinned dependencies
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt

# 3. Validate the official dataset, apply Alembic migrations, and seed the database
.\.venv\Scripts\python.exe scripts\validate_dataset.py
Push-Location backend
..\.venv\Scripts\alembic.exe upgrade head
Pop-Location
.\.venv\Scripts\python.exe scripts\import_dataset.py

# 4. Start FastAPI + Remote MCP Server (http://127.0.0.1:8000 and /mcp)
Push-Location backend
..\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

In a second PowerShell terminal, start the React + TypeScript frontend (`http://localhost:5173`):

```powershell
cd frontend
npm install
npm run dev
```

<details>
<summary>Optional: macOS / Linux Setup & Docker Compose</summary>

```bash
git clone https://github.com/GULSHANKUMAR6079/twiggy-genie.git
cd twiggy-genie
cp .env.example .env

python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python scripts/validate_dataset.py
(cd backend && alembic upgrade head)
python scripts/import_dataset.py
(cd backend && uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload)
```

In a second terminal:
```bash
cd frontend && npm install && npm run dev
```

Or run PostgreSQL 16 + backend + frontend together with Docker Compose:
```bash
docker compose up --build
```

</details>

### Running Tests Locally (PowerShell)

> **Session environment note:** Setting `$env:DATABASE_URL = "sqlite:///:memory:"` persists for the current PowerShell terminal session and overrides `.env`. Use a dedicated test terminal, or run `Remove-Item Env:DATABASE_URL` immediately after the test commands before running `uvicorn` or `alembic` in the same shell.

```powershell
# Backend tests (SQLite isolation; 9 PostgreSQL-specific tests skip unless TEST_POSTGRES_URL is set)
$env:DATABASE_URL = "sqlite:///:memory:"
.\.venv\Scripts\pytest.exe backend\tests -v -rs
Remove-Item Env:DATABASE_URL

# Optional: run PostgreSQL integration tests against a dedicated isolated non-production DB
# $env:TEST_POSTGRES_URL = "postgresql+psycopg://USER:PASS@127.0.0.1:5433/twiggy_isolated_test"
# .\.venv\Scripts\pytest.exe backend\tests\integration\test_postgres_transactions.py -vv -rs

# Backend lint (Ruff)
Push-Location backend
..\.venv\Scripts\ruff.exe check app tests ..\scripts\import_dataset.py
Pop-Location

# Frontend tests & production build
Push-Location frontend
npm test
npm run build
Pop-Location
```

---

## Environment Variables

Reference [.env.example](.env.example) and [backend/app/core/config.py](backend/app/core/config.py). Never commit `.env` or real secret values.

| Variable | Scope | Required | Secret | Purpose & Default |
|---|---|---|---|---|
| `DATABASE_URL` | Backend | **Required** | Yes (in prod) | SQLAlchemy PostgreSQL (`postgresql+psycopg://...`) or local SQLite URL |
| `LLM_PROVIDER` | Backend | Optional | No | Primary LLM provider: `gemini` (default) or `groq` |
| `GEMINI_API_KEY` | Backend | Required if using Gemini | **Yes** | Google Gemini API key |
| `GEMINI_MODEL` | Backend | Optional | No | Gemini model name (default: `gemini-2.5-flash`) |
| `GEMINI_THINKING_BUDGET` | Backend | Optional | No | Bounded thinking token cap for Gemini 2.5 Flash (default: `128`; `0` disables, `-1` dynamic) |
| `GROQ_API_KEY` | Backend | Required if Groq primary/fallback | **Yes** | Groq API key for primary or fallback inference |
| `GROQ_MODEL` | Backend | Required when Groq is enabled | No | Verified tool-calling Groq model (code default: empty `""`; `.env.example` and `render.yaml` configure `openai/gpt-oss-120b`; validated fail-fast at startup when Groq is enabled) |
| `LLM_FALLBACK_ENABLED` | Backend | Optional | No | Enable automatic Gemini ↔ Groq failover on `429`/timeout/`5xx` (default: `true`) |
| `LLM_REQUEST_TIMEOUT_SECONDS` | Backend | Optional | No | Per-provider-call timeout in seconds (default: `25.0`) |
| `LLM_TURN_DEADLINE_SECONDS` | Backend | Optional | No | Shared wall-clock budget per agent turn in seconds (default: `75.0`) |
| `LLM_MAX_RETRIES` | Backend | Optional | No | Bounded retries per provider call before failover (default: `2`) |
| `LLM_RETRY_BASE_DELAY_SECONDS` | Backend | Optional | No | Base backoff delay in seconds (default: `0.75`) |
| `LLM_RETRY_MAX_DELAY_SECONDS` | Backend | Optional | No | Maximum backoff delay in seconds (default: `4.0`) |
| `ACCESS_TOKEN_TTL_MINUTES` | Backend | Optional | No | Standard login token lifetime in minutes (default: `1440`) |
| `EVAL_TOKEN_TTL_MINUTES` | Backend | Optional | No | Evaluation token lifetime in minutes (default: `1440`) |
| `CONFIRMATION_TTL_SECONDS` | Backend | Optional | No | Preview `confirmation_id` expiry window in seconds (default: `300`) |
| `HIGH_VALUE_ORDER_THRESHOLD` | Backend | Optional | No | INR threshold requiring second confirmation (default: `2000`) |
| `DELIVERY_FEE_INR` | Backend | Optional | No | Optional flat delivery fee override in INR (default: `0.00`; supported in `backend/app/core/config.py` and `commerce_service.py`, not listed in `.env.example`) |
| `SIM_PLACED_SECONDS` | Backend | Optional | No | Simulated duration in `PLACED` state (default: `30`) |
| `SIM_ACCEPTED_SECONDS` | Backend | Optional | No | Simulated duration in `ACCEPTED` state (default: `60`) |
| `SIM_PREPARING_SECONDS` | Backend | Optional | No | Simulated duration in `PREPARING` state (default: `300`) |
| `SIM_OUT_FOR_DELIVERY_SECONDS` | Backend | Optional | No | Simulated duration in `OUT_FOR_DELIVERY` state (default: `600`) |
| `ETA_AVG_SPEED_KMPH` | Backend | Optional | No | Simulated travel speed for Haversine ETA (default: `20.0`) |
| `ETA_HANDOFF_MINUTES` | Backend | Optional | No | Fixed handoff buffer added to ETA (default: `5`) |
| `CORS_ORIGINS` | Backend | **Required in prod** | No | Comma-separated explicit allowed frontend origins (default: `http://localhost:5173,http://127.0.0.1:5173`; wildcards ignored) |
| `VITE_API_BASE_URL` | Frontend | **Required in prod** | No | Public Render backend base URL baked into Vercel builds (omit locally to use Vite's `/api` proxy) |

---

## Deployment

| Component | Platform | Configuration | Canonical Public URL |
|---|---|---|---|
| **Frontend SPA** | Vercel | `frontend/vercel.json` (SPA rewrite) | https://frontend-six-gamma-m0pzlon78d.vercel.app |
| **Backend API & MCP Server** | Render (Docker) | `Dockerfile`, `render.yaml`, Linux-safe `requirements.txt` (`pywin32` scoped to `win32`) | https://twiggy-genie-api-e9rq.onrender.com (`/mcp` for Streamable HTTP) |
| **PostgreSQL 16 Database** | Neon Serverless PostgreSQL | `DATABASE_URL` (`sync: false` in `render.yaml`), auto-migrated via `Dockerfile` (`alembic upgrade head && python scripts/import_dataset.py`) | Managed private connection (never committed) |

**Production Operations Notes:**
- **CORS Configuration:** Because commit `e1d7e32` removed the unconditional CORS wildcard, ensure Render Dashboard → Environment sets `CORS_ORIGINS` to include `https://frontend-six-gamma-m0pzlon78d.vercel.app` (plus any local/MCP Inspector origin you wish to allow).
- **Vercel URL Hygiene:** Always use the public Production Domain `https://frontend-six-gamma-m0pzlon78d.vercel.app`. Earlier immutable deployment-hash URLs remain protected behind Vercel Authentication (SSO) under Standard Protection, and `twiggy-genie.vercel.app` belongs to an unrelated Vercel account.
- **Post-Push Confirmation:** Commits `e1d7e32` (CORS hardening) and `2998a7e` (Twiggy Moments) are pushed to `origin/main`; confirm your Render and Vercel deployments reflect `2998a7e` before sharing live demos.

---

## Documentation Index

| Document | Purpose |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | System architecture, data flow, confirmation sequence, migration chain (`9c4e2a7f1b0d`), and trade-offs |
| [SECURITY.md](SECURITY.md) | Defense-in-depth security architecture, CORS enforcement, and 20-scenario security test matrix |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Local development workflow, test/lint expectations, and safety guardrails for contributors |
| [FINAL_FUNCTIONAL_VERIFICATION.md](FINAL_FUNCTIONAL_VERIFICATION.md) | End-to-end 16-requirement functional verification report (`155` backend + `59` frontend + MCP + Genie + Chrome) |
| [FINAL_REQUIREMENT_AUDIT.md](FINAL_REQUIREMENT_AUDIT.md) | Independent 45-requirement audit report at baseline `5ca745d` |
| [FINAL_FIX_REPORT.md](FINAL_FIX_REPORT.md) | CORS tightening, remote HTTPS `/mcp` verification, and documentation synchronization report |
| [TWIGGY_MOMENTS_IMPLEMENTATION_REPORT.md](TWIGGY_MOMENTS_IMPLEMENTATION_REPORT.md) | Twiggy Moments milestone assets, `600ms` timing measurements, bundle delta, and visual verification |
| [EVALUATION_REPORT.md](EVALUATION_REPORT.md) | Historical pre-remediation 40-intent evaluation snapshot (`2026-12-25`, preserved verbatim) |
| [GENIE_PERFORMANCE_REPORT.md](GENIE_PERFORMANCE_REPORT.md) | Genuine async streaming, `GEMINI_THINKING_BUDGET=128`, catalog compaction, and parallel read-only tool hardening |
| [FULL_APP_PERFORMANCE_AUDIT.md](FULL_APP_PERFORMANCE_AUDIT.md) | End-to-end customer-journey latency audit across startup, discovery, menu, Genie, checkout, and orders |
| [CART_PERFORMANCE_REPORT.md](CART_PERFORMANCE_REPORT.md) | Optimistic cart responsiveness, causal `clearCart()` draining, and PostgreSQL `SELECT ... FOR UPDATE` verification |
| [ORDER_NUMBER_FIX_VERIFICATION.md](ORDER_NUMBER_FIX_VERIFICATION.md) | Server-generated unique `TG-XXXXX` order numbers and PostgreSQL 16 migration verification |
| [ORDER_NUMBER_POSTGRESQL_VERIFICATION.md](ORDER_NUMBER_POSTGRESQL_VERIFICATION.md) | PostgreSQL 16.16 migration and collision-retry audit |
| [PERFORMANCE_AUDIT.md](PERFORMANCE_AUDIT.md) | Initial backend/LLM/database bottleneck audit and optimization roadmap |
| [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md) | Transparent record of AI-assisted development, models, and human verification |
| [docs/08_MCP_IMPLEMENTATION.md](docs/08_MCP_IMPLEMENTATION.md) | MCP Streamable HTTP transport architecture, ASGI Bearer auth, and typed tool schemas |
| [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) | Structured technical walkthrough guide |

---

## Roadmap

*The items below represent planned future work and are **not** currently implemented:*

- Execute a fresh 40-intent live evaluation sweep against commit `2998a7e` under a clean daily LLM quota window to complement the historical `2026-12-25` baseline.
- Offload synchronous database polling inside `stream_order_tracking` to `asyncio.to_thread` and add a `UNIQUE(order_id, to_status)` constraint for concurrent simulator event writes.
- Convert Discover restaurant cards from clickable `<div>` elements to native keyboard-focusable `<button>` controls and add inline error feedback on secondary profile actions.
- Capture additional live screenshots for Genie conversational ordering, tool traces, and Restaurant Discovery in `docs/screenshots/`.
- Explore optional voice input, real payment-gateway webhooks, live road-routing ETA providers, and multi-restaurant/group carts.

---

## Acknowledgements and Responsible AI Usage

Twiggy Genie was developed by **Gulshan Kumar** (`@GULSHANKUMAR6079`) using AI-assisted engineering workflows alongside human architectural ownership, environment provisioning, manual deployment testing, and verification gates.

- **Development Transparency:** AI coding assistance (Antigravity) assisted with scaffolding, iterative hardening, test authoring, and documentation, while runtime conversational capabilities use Google Gemini (`gemini-2.5-flash`) with Groq (`openai/gpt-oss-120b`) failover. Every verifiable milestone, model, and human review boundary is documented in [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md).
- **Safety Principle:** AI output is never trusted as the sole enforcement mechanism for pricing, dietary/allergen safety, user isolation, or order placement — all invariants are enforced deterministically in Python services and PostgreSQL transactions.
- **License Notice:** No open-source license file is currently committed in this repository; licensing terms remain pending owner selection.
