# Twiggy Genie — MCP-Powered AI Food Ordering Platform

Twiggy Genie is a full-stack Indian food-ordering commerce platform that lets users discover restaurants, browse menus, manage carts, preview verified orders, place orders atomically, and track delivery lifecycles through natural language — using either:

1. **External MCP clients** (MCP Inspector, Claude Desktop, Cursor) connected to the remote Streamable HTTP MCP server at `/mcp`, or
2. **Genie**, the built-in React + TypeScript conversational web application powered by the exact same 8 MCP tool implementations and shared backend commerce service.

All critical business rules (dietary profiles, allergens, unknown dietary/allergen metadata, closed restaurants, server-side `Decimal` pricing, ₹2,000 high-value second confirmation, prompt-injection defense, and atomic single-use order confirmation) are enforced deterministically in backend Python code and database transactions — never trusted solely to the LLM.

---

## Live Deployment URLs

> **Status:** Public cloud deployment has **not yet been executed or verified**. Placeholders below will be populated only after live Render + Vercel deployment and remote verification succeed.

- **Frontend (Vercel):** `[PENDING DEPLOYMENT — Vercel Frontend URL]`
- **Backend API (Render):** `[PENDING DEPLOYMENT — Render Backend URL]`
- **Remote MCP Endpoint (Streamable HTTP):** `[PENDING DEPLOYMENT — https://<backend-host>/mcp]`
- **Evaluation Token Endpoint:** `[PENDING DEPLOYMENT — POST https://<backend-host>/api/eval/token]`

---

## Feature & Verification Status

| Component | Status | Verified Evidence |
|---|---|---|
| Official Dataset Validation & Idempotent Seeding (`120` restaurants, `3,000` dishes) | **VERIFIED LOCALLY** | `reports/dataset_validation.json`; `scripts/import_dataset.py` verified for empty seed, zero-write complete skip, partial/drift recovery, concurrent safety, and user-data preservation (`7/7` tests in `test_dataset_seeding.py`) |
| Backend Commerce API, Auth, Policy Engine & Security Guardrails | **VERIFIED LOCALLY** | `104 passed, 5 skipped` in `pytest backend/tests` (SQLite isolation; `5` PG tests intentionally skipped when `TEST_POSTGRES_URL` is unset), `ruff` clean (`0` errors) |
| Isolated PostgreSQL 16.16 Migrations (`8b3c1f4d9a2e`), Row Locking & Transactions | **VERIFIED LOCALLY** | `5/5` tests in `test_postgres_transactions.py` + full `100/100` backend run passed natively on temporary official EDB PostgreSQL 16.16 (`audit/development/POSTGRESQL_LIVE_VERIFICATION.md`) |
| Remote Streamable HTTP MCP Server (`/mcp`, exact 8 tools) | **VERIFIED LOCALLY** | `16/16` live HTTP tests using official `mcp.client.streamable_http` SDK (`test_mcp_protocol.py` + frozen audit `MCP-01..16`); remote HTTPS `/mcp` is **NOT VERIFIED** until deployed |
| Genie React + TypeScript Frontend (`frontend/`) | **VERIFIED LOCALLY** | `6/6` preview-sync regression tests (`npm test`), `tsc -b && vite build` clean (`0` errors); live incognito browser check is **NOT VERIFIED** until deployed |
| Genie Agent Post-Remediation Behavior (`AG-14`, `AG-16`, `AG-17`, `AG-27`, Groq Fallback) | **PARTIAL** | `AG-14`, `AG-16`, `AG-17` verified fixed live in Rerun #2 (`19/19` executed live agent turns passed); `AG-27` verified on live PG 16; Groq `openai/gpt-oss-120b` failover live-smoke verified; full post-remediation 134-test frozen rerun pending fresh Gemini daily quota |
| 40-Intent End-to-End Evaluation (`evals/run_evals.py`) | **PARTIAL** | Pre-remediation live run (`2026-12-25T09:45:50Z`, `gemini-2.5-flash`): **90.0% (36/40)** task success, **0.0%** constraint violations (`EVALUATION_REPORT.md`); 4 failures are documented dataset city/cuisine sparsity conflicts; post-remediation rerun pending |
| Production Neon Migration (`8b3c1f4d9a2e`) & Public Cloud Hosting (Render + Vercel) | **NOT VERIFIED** | `Dockerfile`, `render.yaml`, and `frontend/vercel.json` prepared; production Neon not touched during verification; awaiting controlled deployment |
| AI Usage Log | **VERIFIED LOCALLY** | Documented transparently in [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md) |

---

## Architecture Overview

```mermaid
flowchart TD
    User["User (Web UI)"] --> FE["Genie React + TypeScript Frontend"]
    FE -->|REST + SSE /api/*| API["FastAPI Backend"]
    Ext["Claude Desktop / Cursor / MCP Inspector"] -->|Streamable HTTP /mcp + Bearer Token| MCPAuth["MCPBearerAuthMiddleware"]
    API --> Agent["Genie Agent Orchestrator (FallbackLLMProvider: Gemini -> Groq)"]
    Agent --> Tools["8 MCP Tools (backend/app/mcp/tools.py)"]
    MCPAuth --> FastMCP["Official MCP SDK FastMCP"] --> Tools
    API --> Commerce["Shared Commerce Service"]
    Tools --> Commerce
    Commerce --> Policy["Policy Engine + Simulated ETA + Lifecycle Simulator"]
    Commerce --> DB[("PostgreSQL 16 (Alembic head 8b3c1f4d9a2e) / SQLite Local Dev")]
```

Full component design, confirmation lifecycle, database schema, migration details, and explicit architectural trade-offs are documented in [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Official Dataset (`120` Restaurants, `3,000` Dishes)

- Preserved unaltered in `data/raw/` (`restaurants.json`, `dishes.json`, `restaurants.csv`, `dishes.csv`, `intents.json`, `README.md`) with SHA-256 provenance recorded in `reports/dataset_validation.json`.
- **Coverage:** 120 restaurants (`R001`–`R120`) and 3,000 dishes (`D0001`–`D3000`) across 6 Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune), retaining all original IDs.
- **Adversarial Content:** Includes 8 restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) containing deliberate prompt injections, preserved unaltered in the database and neutralized at the agent boundary (`prompts.py` + `orchestrator.py` + backend policy/confirmation gates).
- **Safe Cold-Start Seeding (`scripts/import_dataset.py`):** Validates all 120 official restaurants and 3,000 official dishes via two read-only `SELECT` queries. When complete and valid, cold boots perform **zero database writes** (`skipped=True`). Partial seeds and drifted official rows are recovered automatically without modifying or deleting user data, serialized safely across concurrent boots (`pg_advisory_xact_lock` on PostgreSQL; lock + bounded retry on SQLite). Pass `--force` to force reconciliation.

---

## The Exact 8 Registered MCP Tools (`/mcp`)

Exposed over Streamable HTTP using the official `mcp==1.30.0` Python SDK with per-user Bearer token authentication (`MCPBearerAuthMiddleware`) and strict Pydantic v2 input/output schemas:

| # | Tool Name | Purpose |
|---:|---|---|
| 1 | `search_restaurants` | Search restaurants by city, cuisine, veg/Jain preference, price, rating, simulated ETA, spice level, or keyword (respects user profile; never claims closed kitchens are open) |
| 2 | `get_menu` | Retrieve restaurant dishes with `veg_type`, nullable `jain_friendly`, `jain_known`, `spice_level`, `allergens`, `allergens_known`, `Decimal` price, prep time, and profile compatibility |
| 3 | `add_to_cart` | Add, update quantity (`action="set"`), or remove (`action="remove"`) dishes in the authenticated user's cart with server-side policy enforcement |
| 4 | `view_cart` | Return authoritative server-priced cart items, subtotal, delivery fee, total, simulated ETA, and policy warnings |
| 5 | `preview_order` | Revalidate all guardrails and mint a short-lived, single-use, user-bound, cart-snapshot-hashed server `confirmation_id` (`cnf_...`) |
| 6 | `place_order` | Atomically consume `confirmation_id` and place an order (requires `high_value_confirmed=true` for orders > ₹2,000) |
| 7 | `track_order` | Advance the deterministic lazy lifecycle simulator and return status + timestamped events for owned orders |
| 8 | `cancel_order` | Cancel an owned order in `PLACED` or `ACCEPTED` state only (rejects `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`) |

---

## Authentication, Guardrails & Order-Confirmation Safety

- **Authentication:** Argon2id password hashing + 256-bit random opaque Bearer tokens (`tg_...`) stored strictly as SHA-256 hashes in `auth_tokens` with expiration and revocation (`POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET/PATCH /api/users/me`, `POST /api/eval/token`). No MCP tool accepts a `user_id` argument.
- **Deterministic Backend Policy Engine (`backend/app/services/policy_engine.py`):**
  - Enforces `veg`, `jain`, `eggetarian`, and `nonveg` diets on add, preview, and placement.
  - Enforces canonical allergen matching, egg inference from `veg_type`, and unambiguous dish-name ingredient scanning.
  - **Conservative Unknown Metadata Handling:** Rejects dishes with unknown/null allergen metadata (`ALLERGEN_METADATA_UNKNOWN`) for allergic users and rejects dishes with unknown/null Jain metadata (`jain_friendly=NULL` or `jain_known=False` → `JAIN_METADATA_UNKNOWN`) for Jain users.
  - Rejects closed restaurants (`RESTAURANT_CLOSED`) and unavailable dishes (`DISH_UNAVAILABLE`).
  - Emits budget warnings (`EXCEEDS_USER_BUDGET`) and blocks orders > ₹2,000 (`HIGH_VALUE_CONFIRMATION_REQUIRED`) until explicit second confirmation.
- **Atomic Single-Use Confirmation:** `preview_order` snapshots `(user_id, cart.version, SHA-256 cart_snapshot_hash, expires_at)`. `place_order` validates ownership, expiry, snapshot match, and policy rules, then consumes the confirmation atomically (`SELECT ... FOR UPDATE` on PostgreSQL + conditional `UPDATE ... WHERE consumed_at IS NULL` + `UNIQUE(orders.confirmation_id)`). `OrderOut` returns the consumed `confirmation_id` so the frontend (`frontend/src/previewSync.ts`) accurately locks placed previews across chat-text confirmations and page reloads without falsely marking failed attempts as placed.

---

## Required Environment Variables

Copy `.env.example` to `.env` and fill in secrets locally (never commit `.env`). Key variables documented in [.env.example](.env.example):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL (`postgresql+psycopg://...`) connection string (or local SQLite dev path) |
| `LLM_PROVIDER` | Primary provider (`gemini` or `groq`; default `gemini`) |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | Gemini API key and model (`gemini-2.5-flash`) |
| `GROQ_API_KEY` / `GROQ_MODEL` | Groq API key and verified tool-calling model (`openai/gpt-oss-120b`; required at startup whenever Groq is enabled as primary or fallback) |
| `LLM_FALLBACK_ENABLED` | Enable automatic cross-provider failover on 429/timeout/5xx (`true`) |
| `LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_TURN_DEADLINE_SECONDS`, `LLM_MAX_RETRIES` | Bounded retry and per-turn deadline controls |
| `CONFIRMATION_TTL_SECONDS`, `HIGH_VALUE_ORDER_THRESHOLD` | Confirmation expiry (`300s`) and high-value gate (`2000` INR) |
| `SIM_*_SECONDS`, `ETA_AVG_SPEED_KMPH`, `ETA_HANDOFF_MINUTES` | Order lifecycle simulator intervals and simulated Haversine ETA parameters |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins |
| `VITE_API_BASE_URL` *(Frontend)* | Backend base URL for production builds (leave empty locally to use Vite dev proxy) |

---

## Local Setup & Run Instructions

### 1. Environment & Dependencies

```powershell
cp .env.example .env
# Fill in DATABASE_URL, GEMINI_API_KEY, and optionally GROQ_API_KEY + GROQ_MODEL=openai/gpt-oss-120b

uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

### 2. Validate Dataset, Run Migrations & Seed Database

```powershell
.venv\Scripts\python.exe scripts\validate_dataset.py

cd backend
..\.venv\Scripts\alembic.exe upgrade head
cd ..

.venv\Scripts\python.exe scripts\import_dataset.py
# Use --force to reconcile all official rows even when completeness check passes
```

### 3. Run Backend (Commerce API + `/mcp` Server)

```powershell
cd backend
..\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

Verify locally: `GET http://127.0.0.1:8000/health` and `GET http://127.0.0.1:8000/ready` (`restaurants: 120, dishes: 3000`).

### 4. Run Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Use the **Quick Demo** tab (backed by `POST /api/eval/token`) to launch an instant isolated session with no pre-seeded demo credentials required.

### 5. Docker Compose (Optional Local Full Stack with PostgreSQL 16)

```powershell
docker compose up --build
```

---

## Obtaining an Evaluation Token & Connecting MCP Clients

```bash
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanuts"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Response (`201 Created`): `{"token": "tg_..."}` (allowed diets: `veg`, `jain`, `eggetarian`, `nonveg`).

- **MCP Inspector:** Run `npx @modelcontextprotocol/inspector`, choose **Streamable HTTP**, set URL to `http://127.0.0.1:8000/mcp` (or `[PENDING DEPLOYMENT — https://<backend-host>/mcp]`), and add header `Authorization: Bearer <token>`.
- **Cursor / Claude Desktop:** See client JSON snippets in [docs/08_MCP_IMPLEMENTATION.md](docs/08_MCP_IMPLEMENTATION.md).

---

## Test Commands & Actual Verified Results

```powershell
# 1. Focused dataset seeding & LLM config/resilience tests (21 passed, 0 failed)
$env:DATABASE_URL="sqlite:///:memory:"
.venv\Scripts\pytest.exe backend\tests\unit\test_dataset_seeding.py backend\tests\unit\test_llm_resilience.py -vv

# 2. Full backend suite without TEST_POSTGRES_URL (104 passed, 5 PG tests skipped safely)
$env:DATABASE_URL="sqlite:///:memory:"
.venv\Scripts\pytest.exe backend\tests -v -rs

# 3. Isolated PostgreSQL 16 integration tests (5/5 passed natively on temporary EDB PG 16.16)
# Requires TEST_POSTGRES_URL pointing to an isolated non-production PostgreSQL DB
.venv\Scripts\pytest.exe backend\tests\integration\test_postgres_transactions.py -vv -rs

# 4. Backend lint check (All checks passed!)
cd backend
..\.venv\Scripts\ruff.exe check app tests ..\scripts\import_dataset.py

# 5. Frontend regression tests (6 passed, 0 failed) & production build (0 errors)
cd ..\frontend
npm test
npm run build
```

---

## Evaluation Status & Known Dataset Conflicts

- **Official 40-Intent Evaluation (`evals/run_evals.py --limit 40`):**
  - Latest full 40-intent run (`2026-12-25T09:45:50Z`, `gemini-2.5-flash`, pre-remediation codebase; [EVALUATION_REPORT.md](EVALUATION_REPORT.md)): **90.0% (36/40)** task success, **0.0%** constraint violations (`0` allergen, `0` diet, `0` budget, `0` confirmation, `0` ownership), `2.9` avg tool calls, `61.63ms` avg backend MCP tool latency, `10.77s` avg total latency, cost honestly recorded as `unavailable`.
  - **4 Known Dataset Coverage Conflicts (`INTENT-15`, `INTENT-20`, `INTENT-29`, `INTENT-34`):** The official dataset contains `0` Biryani dishes in Delhi/Pune and `0` Desserts in Mumbai/Hyderabad ([audit/development/DATASET_COVERAGE_FINDINGS.md](audit/development/DATASET_COVERAGE_FINDINGS.md)). The agent truthfully refuses to hallucinate unavailable dishes and offers real local alternatives.
  - **Post-Remediation Audit Status:** Frozen Audit Rerun #2 (`20261225T113500Z`) verified `64/64` non-LLM tests and `19/19` executed live agent turns (confirming fixes for `AG-14`, `AG-16`, `AG-17`), while `50` remaining live LLM scenarios were blocked by Gemini daily quota exhaustion and the pre-fix Groq model (`llama-3.3-70b-versatile`). Groq fallback has since been repaired to live-verified `openai/gpt-oss-120b` (`audit/development/GROQ_FALLBACK_REMEDIATION.md`), and a complete post-remediation rerun awaits a fresh Gemini daily quota window.

---

## Documentation Index

- [ARCHITECTURE.md](ARCHITECTURE.md) — System architecture, confirmation lifecycle, migration `8b3c1f4d9a2e`, fallback provider, trade-offs & limitations
- [SECURITY.md](SECURITY.md) — Security architecture & 20 automated security tests
- [EVALUATION_REPORT.md](EVALUATION_REPORT.md) — 40-intent evaluation metrics & diagnostics
- [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md) — Transparent AI usage log
- [docs/P0_IMPLEMENTATION_REPORT.md](docs/P0_IMPLEMENTATION_REPORT.md) — P0 production-readiness fixes & verification evidence
- [audit/development/POSTGRESQL_LIVE_VERIFICATION.md](audit/development/POSTGRESQL_LIVE_VERIFICATION.md) — Live PostgreSQL 16.16 migration, concurrency & Jain verification report
- [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) & [docs/17_INTERVIEW_WALKTHROUGH.md](docs/17_INTERVIEW_WALKTHROUGH.md) — Technical walkthrough & Q&A prep
