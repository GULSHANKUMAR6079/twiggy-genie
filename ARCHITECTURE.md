# Twiggy Genie — System Architecture

## 1. Architectural Overview

Twiggy Genie is a **modular monolith** backed by a single relational database so that external MCP clients, the REST Commerce API, and the Genie AI Web Application execute the **exact same business rules, pricing engine, policy guardrails, and database transactions**.

```mermaid
flowchart TD
    User["User (Browser)"] --> FE["Genie React + TypeScript UI (Vercel: App.tsx + cartUi.ts + previewSync.ts)"]
    FE -->|REST + SSE /api/*| API["FastAPI App (Render Docker: backend/app/main.py)"]
    Ext["Claude / Cursor / MCP Inspector"] -->|Streamable HTTP /mcp + Bearer| AuthMW["MCPBearerAuthMiddleware"]
    API --> Agent["Genie Orchestrator (backend/app/agent/orchestrator.py)"]
    Agent -->|Deadline-Aware Failover| LLM["FallbackLLMProvider (Gemini 2.5 Flash -> Groq openai/gpt-oss-120b)"]
    Agent --> ToolExec["Shared MCP Tool Executor (backend/app/agent/tool_executor.py)"]
    AuthMW --> FastMCP["FastMCP Server (mcp==1.30.0)"] --> Tools["8 MCP Tools (backend/app/mcp/tools.py)"]
    ToolExec --> Tools
    API --> Commerce["Shared Commerce Service (backend/app/services/commerce_service.py)"]
    Tools --> Commerce
    Commerce --> Policy["Policy Engine (backend/app/services/policy_engine.py)"]
    Commerce --> ETA["Simulated Haversine ETA (backend/app/services/eta.py)"]
    Commerce --> Life["Lazy Order Lifecycle Simulator (backend/app/services/lifecycle.py)"]
    Commerce --> DB[("PostgreSQL 16 (Neon Prod / Isolated PG 16 Tests / SQLite Dev)")]
```

---

## 2. Deployed Endpoints & Technology Choices

| Layer | Technology Choice | Deployment / Runtime Target |
|---|---|---|
| **Frontend Web App** | React 18, TypeScript 5.7, Vite 6, Tailwind CSS 3, Lucide Icons, Fetch SSE | Vercel Public Production URL — https://frontend-six-gamma-m0pzlon78d.vercel.app (`frontend/vercel.json`; confirmed accessible in an incognito browser; earlier per-deployment hash URL `https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app` remains behind Vercel SSO and `https://twiggy-genie.vercel.app` belongs to an unrelated project) |
| **Backend API & MCP Server** | Python 3.12, FastAPI 0.168, Pydantic v2, Uvicorn, `mcp==1.30.0` (Streamable HTTP), explicit `CORSMiddleware` (`CORS_ORIGINS`, no wildcard) | Render Docker Web Service — https://twiggy-genie-api-e9rq.onrender.com (`Dockerfile`, `render.yaml`) |
| **Remote MCP Endpoint** | Official MCP Python SDK `FastMCP` (`stateless_http=True`, Bearer ASGI middleware) | `https://twiggy-genie-api-e9rq.onrender.com/mcp` *(verified live over HTTPS via official SDK read-only check)* |
| **Evaluation Token Endpoint** | Isolated fresh user + SHA-256 hashed 256-bit opaque Bearer token | `POST https://twiggy-genie-api-e9rq.onrender.com/api/eval/token` |
| **Database & Migrations** | PostgreSQL 16 (`psycopg` v3), SQLAlchemy 2.1, Alembic 1.20 (`head: 9c4e2a7f1b0d`) | Neon Serverless PostgreSQL (prod, live `/ready`: `120`/`3,000`) / isolated EDB PostgreSQL 16.16 (verification) / SQLite (unit/dev) |
| **LLM Tool-Calling Layer** | `google-genai` (`gemini-2.5-flash`, `GEMINI_THINKING_BUDGET=128`) + pooled `httpx.AsyncClient` Groq API (`openai/gpt-oss-120b`) | `FallbackLLMProvider` with lifecycle warmup/shutdown (`main.py`), genuine async streaming, and startup `validate_runtime_llm_config()` fail-fast |
| **Source Repository** | Public GitHub Repository | https://github.com/GULSHANKUMAR6079/twiggy-genie |

Cross-platform packaging note: `requirements.txt` scopes `pywin32==312; sys_platform == "win32"` (required only on Windows by `mcp==1.30.0`), enabling clean Linux wheel resolution (`65/65` packages) inside Render's `python:3.12-slim` container.

---

## 3. Core Components & Data Flow

### A. Commerce API (`backend/app/api/*`, `backend/app/services/commerce_service.py`)
- Single source of truth for restaurant search & multi-filter discovery (`city`, `cuisine`, `veg_only`, `jain_only`, `min_price`, `max_price`, `price_band`, `min_rating`, `max_eta_minutes`, `open_only`, `min_spice`, `max_spice`, `query`), consolidated single-query menu retrieval, eager-loaded `list_orders`, per-user cart CRUD serialized on PostgreSQL via `SELECT ... FOR UPDATE` (`carts -> cart_items`) + `ON CONFLICT DO NOTHING` first-cart creation, authoritative `Decimal` pricing, simulated Haversine ETA (`backend/app/services/eta.py`), server-generated unique public Order Numbers (`TG-XXXXX`, `SAVEPOINT`-retried strictly on PostgreSQL `23505` `uq_orders_order_number`, preserving internal UUID primary keys), order preview/placement/cancellation, and lazy deterministic lifecycle progression (`backend/app/services/lifecycle.py`: `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`, plus live SSE tracking at `GET /api/orders/{order_id}/track/stream`).

### B. Remote MCP Streamable HTTP Server (`backend/app/mcp/server.py`, `tools.py`, `context.py`)
- Built with the official MCP Python SDK (`mcp==1.30.0`, `FastMCP(stateless_http=True, json_response=False)`).
- Mounted directly on `/mcp` and `/mcp/` in `backend/app/main.py` (no HTTP 307 redirects).
- Exposes **exactly the 8 required tools** (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) with Pydantic v2 typed input and `structured_output=True` output schemas.
- `MCPBearerAuthMiddleware` authenticates every request before FastMCP executes (using lightweight `authenticate_bearer_token_user_id` with 60s `last_used_at` write throttling and immediate revocation/expiry enforcement), binding `current_mcp_user_id` into a Python `ContextVar` (reset in `finally:`). No tool accepts a `user_id` argument.

### C. Genie Agent & React Frontend (`backend/app/agent/`, `frontend/src/`)
- **Agent Orchestrator (`orchestrator.py`):** Loads the authenticated user's profile and authoritative live database cart into `[LIVE USER CART STATE]`, runs tool calls through `tool_executor.py` -> `app/mcp/tools.py` (the exact same 8 MCP tool functions used by `/mcp`), executes read-only multi-tool batches concurrently via `asyncio.gather(..., return_exceptions=True)` with sibling exception isolation, `CancelledError` propagation, and same-batch read-only deduplication (never executing mutations concurrently), compacts LLM-only catalog outputs (`search_restaurants`, `get_menu`) inside `frame_untrusted_tool_output()` without altering public REST/MCP contracts, enforces hard Python safety gates (vague-request clarification blocking, same-turn `place_order` blocking, >₹2,000 second-confirmation turn gate, pre-token degenerate output guard with bounded tool-free retry and mid-stream fallback corruption protection), and forwards genuine asynchronous token streams + real tool traces + `cart_update` / `preview` / `order_placed` / `done` events over SSE.
- **Genie Frontend (`App.tsx`, `AppNavigation.tsx`, `cartUi.ts`, `cartOptimistic.ts`, `chatSync.ts`, `orderUi.ts`, `previewSync.ts`, `ChatView.tsx`, `CartPanel.tsx`, `OrderPreviewCard.tsx`, `DiscoverView.tsx`, `OrdersView.tsx`, `ProfileView.tsx`):**
  - Single authoritative `cart` state coordinated by `CartMutationCoordinator` (`cartOptimistic.ts`) providing instant optimistic menu `+ Add` / `− qty +` stepper and `CartPanel` updates, per-dish request coalescing, causal `clearCart()` draining of in-flight dish mutations, failure rollback, and live synchronization with MCP `add_to_cart` / `view_cart` (`cart_update` SSE events).
  - Permanent **Cart** destination in the desktop sidebar and mobile navigation drawer (`AppNavigation.tsx`, `#cart` dedicated view), plus chat header Cart button, `CartPanel` drawer, and sticky bottom cart bar inside restaurant menus.
  - Instant optimistic user message paint before `createConversation` + full SSE `meta`/`order_placed`/`done` state hydration (`chatSync.ts`), eliminating 4 redundant post-stream REST reloads.
  - Redesigned **Your Orders** view (`OrdersView.tsx`, `orderUi.ts`) displaying `Order #TG-XXXXX` numbers and a connected 5-stage progress timeline without exposing developer terminology.
  - `previewSync.ts` reconciles placed, invalidated, expired, and superseded `OrderPreviewCard` states from authoritative backend `Order.confirmation_id` values and in-flight submission guards, eliminating stale React closure bugs across chat-text confirmations and reloads.

---

## 4. Authentication & User Ownership

1. Users obtain a 256-bit cryptographically random opaque Bearer token (`tg_...`) via `POST /api/auth/signup`, `POST /api/auth/login`, or `POST /api/eval/token` (fresh isolated user per eval call; supports `veg`, `jain`, `eggetarian`, `nonveg`).
2. Passwords use Argon2id (`argon2-cffi`). Only `SHA-256(token)` is persisted in `auth_tokens` with UTC `expires_at` and nullable `revoked_at` (revoked on `POST /api/auth/logout`). `last_used_at` writes are throttled to a 60-second interval while `revoked_at` and `expires_at` are validated on every request.
3. Every `carts` row enforces `UNIQUE(user_id)`. Every cart item, confirmation, order, and conversation query asserts `resource.user_id == authenticated_user.id`, raising `403 Forbidden` on mismatch.
4. `CORSMiddleware` (`backend/app/main.py`) enforces explicitly configured origins from `CORS_ORIGINS` (`allow_origins=settings.cors_origin_list`, `allow_credentials=True`, wildcard `"*"` stripped and disallowed).
5. Structured JSON logging (`backend/app/core/logging.py`) scrubs Bearer tokens, passwords, and API keys.

---

## 5. MCP `preview_order` → Confirmation → `place_order` Flow

```mermaid
sequenceDiagram
    participant U as User / Genie UI / External MCP Client
    participant M as MCP Tools / REST API
    participant C as Commerce Service + Policy Engine
    participant DB as PostgreSQL

    U->>M: add_to_cart(dish_id, quantity)
    M->>C: Validate open restaurant, availability, diet, allergens
    C->>DB: Upsert cart_item, increment cart.version, COMMIT
    C-->>U: CartOut (emitted via SSE cart_update to ChatView & CartPanel)

    U->>M: preview_order()
    M->>C: Revalidate all guardrails, compute Decimal totals, simulated ETA & >₹2,000 flag
    C->>DB: INSERT order_confirmations (cnf_<rand>, user_id, cart_version, cart_snapshot_hash, expires_at=now+300s)
    C-->>U: OrderPreviewOut(confirmation_id, items, total, eta, requires_high_value_reconfirm)

    Note over U,M: Explicit user confirmation required (plus 2nd explicit confirmation if total > ₹2,000).<br/>Genie orchestrator blocks same-turn or ambiguous place_order calls in Python code.

    U->>M: place_order(confirmation_id, high_value_confirmed)
    M->>C: Validate confirmation_id
    C->>DB: SELECT ... FOR UPDATE order_confirmations WHERE id = :cid
    C->>C: Verify ownership, unconsumed, unexpired, >₹2,000 flag, cart_version + SHA-256 snapshot hash, re-run Policy Engine
    C->>DB: UPDATE order_confirmations SET consumed_at=:now WHERE id=:cid AND user_id=:uid AND consumed_at IS NULL
    C->>DB: INSERT orders (UNIQUE confirmation_id), order_items, PLACED event; clear cart; COMMIT
    C-->>U: OrderOut(id, confirmation_id, status="PLACED", items, events)
```

- Single-use atomicity combines `SELECT ... FOR UPDATE`, conditional `UPDATE` checking `rowcount == 1`, and a database `UNIQUE` constraint on `orders.confirmation_id` (verified under 6 concurrent threads on isolated PostgreSQL 16.16: strictly `1` order created, `5` conflicts rejected).
- Returning `confirmation_id` on `OrderOut` enables `frontend/src/previewSync.ts` to lock placed `OrderPreviewCard` components immediately across chat-text confirmations and `GET /api/orders` reloads without ever falsely marking failed attempts as placed.

---

## 6. Guardrail & Policy Enforcement (`backend/app/services/policy_engine.py`)

All guardrails execute deterministically in backend Python code on `add_to_cart`, `preview_order`, and `place_order`:
- **Dietary Enforcement:** `veg` (veg only), `jain` (veg + verified `jain_known=True` and `jain_friendly=True`), `eggetarian` (veg + egg), `nonveg` (all valid categories). Missing or ambiguous `veg_type` or unknown Jain metadata (`jain_friendly=NULL` or `jain_known=False`) is conservatively rejected (`JAIN_METADATA_UNKNOWN` / `DIET_VIOLATION`).
- **Allergen Enforcement:** Canonical alias normalization (`peanuts -> peanut`, etc.), `veg_type="egg"` inference, unambiguous dish-name ingredient scanning, and conservative rejection when allergen metadata is missing (`allergens_known=False` or `allergens=None` → `ALLERGEN_METADATA_UNKNOWN`).
- **Closed Restaurant & Availability Blocking:** `validate_restaurant_open` (`RESTAURANT_CLOSED`) and `validate_dish_available` (`DISH_UNAVAILABLE`).
- **Budget & High-Value Gate:** Emits `EXCEEDS_USER_BUDGET` warnings against `default_budget` and blocks totals `> ₹2,000` (`HIGH_VALUE_CONFIRMATION_REQUIRED`) until explicit second confirmation (`high_value_confirmed=True`).
- **4-Layer Prompt Injection Defense:** System prompt separation (untrusted catalog text never placed in system instructions), `<UNTRUSTED_CATALOG_DATA>` framing + directive sanitization (`frame_untrusted_tool_output`), orchestrator hard confirmation gate, and server-only confirmation IDs.

---

## 7. Database Schema & Migration Head (`9c4e2a7f1b0d`)

15 normalized relational tables (`backend/app/models/entities.py`):
`users`, `auth_tokens`, `user_profiles`, `addresses`, `user_preferences`, `restaurants`, `dishes`, `carts`, `cart_items`, `order_confirmations`, `orders`, `order_items`, `order_status_events`, `conversations`, `conversation_messages`.

Key constraints: `Numeric(10, 2)` for all monetary fields (never floating point), UTC timezone-aware timestamps, `CheckConstraint("price >= 0")`, `CheckConstraint("spice_level >= 0 AND spice_level <= 5")`, `CheckConstraint("quantity > 0")`, `UNIQUE(carts.user_id)`, `UNIQUE(orders.confirmation_id)`, `UNIQUE(orders.order_number)` (`uq_orders_order_number`).

### Alembic Migration Chain
1. `6613203521bb_initial_schema.py` — Initial 15-table relational schema, indexes, FKs, and check constraints.
2. `8b3c1f4d9a2e_nullable_jain_metadata.py` — Alters `dishes.jain_friendly` to nullable (`NULL` represents unknown suitability), adds non-null `dishes.jain_known` (default `true` for pre-existing known booleans), and alters `order_items.jain_friendly` to nullable; downgrade cleanly coalesces `NULL` to `false` and restores `NOT NULL`.
3. `9c4e2a7f1b0d_add_order_number.py` (**Current Head**) — Adds nullable `orders.order_number`, backfills every existing order with a unique non-sequential `TG-XXXXX` public Order Number while preserving internal UUIDs (`orders.id`), and enforces `NOT NULL` plus `UNIQUE (uq_orders_order_number)` (using the unique constraint's backing B-tree index without a redundant secondary index).

> **Verification Scope Note:** The full migration lifecycle (`base -> 6613203521bb -> 8b3c1f4d9a2e -> 9c4e2a7f1b0d -> downgrade -> re-upgrade -> base`), check constraints, per-user cart `SELECT ... FOR UPDATE` serialization, `SAVEPOINT` order-number collision retries, confirmation row locking, and nullable Jain metadata enforcement were verified live against an **isolated temporary official EDB PostgreSQL 16.16 instance** (`9/9` tests in `test_postgres_transactions.py` + `ORDER_NUMBER_FIX_VERIFICATION.md` + `CART_PERFORMANCE_REPORT.md`). In production on Render, `Dockerfile` executes `alembic upgrade head` automatically at container boot; production Neon was never mutated from local test tooling.

---

## 8. `FallbackLLMProvider` & Genuine Async Streaming (`backend/app/agent/llm_provider.py`)

- **Provider Abstraction & Reusable Lifecycle Clients:** Unified `LLMProvider` interface (`generate` and `generate_stream`) supporting `GeminiProvider` (reusable `google-genai` SDK client, `gemini-2.5-flash` with bounded `GEMINI_THINKING_BUDGET=128`) and `GroqProvider` (pooled `httpx.AsyncClient` against OpenAI-compatible `chat/completions`, verified tool-calling model `openai/gpt-oss-120b`). Clients are warmed up and cleanly closed inside FastAPI `lifespan` (`backend/app/main.py`), keyed by configuration fingerprint so changed credentials/models/budgets never share stale clients.
- **Startup Fail-Fast Validation:** `validate_runtime_llm_config()` runs inside FastAPI `lifespan` and raises `RuntimeError` if Groq is enabled (as primary or fallback with `GROQ_API_KEY` set) while `GROQ_MODEL` is empty — preventing silent fallback misconfiguration in production.
- **Genuine Async Streaming & Pre-Token-Only Failover:** Both `GeminiProvider.generate_stream()` and `GroqProvider.generate_stream()` stream live incremental deltas (`token` SSE events) with async iterator `aclose()` cleanup in `finally:` blocks, backoff sleep moved outside HTTP stream context managers, and Groq premature EOF / truncated tool-call JSON detection (`_GroqStreamTruncatedError`). Retries and Gemini → Groq failover are allowed **only before the first content token is emitted** (`not emitted_any_token`), preventing duplicate/corrupted mid-stream text or re-execution of completed MCP tool calls. If all providers fail, returns structured `503`/`504 LLM_PROVIDER_ERROR` confirming no order was placed.

---

## 9. Dataset Seeding Behavior (`scripts/import_dataset.py`)

- **Completeness Verification (Zero False-Positive Markers):** `is_dataset_complete()` executes two lightweight read-only `SELECT` queries comparing all 120 official restaurant rows (`R001–R120`) and all 3,000 official dish rows (`D0001–D3000`) — including FK links, `Decimal` prices, `jain_friendly`, `jain_known`, `allergens`, and `allergens_known` — directly against `data/raw/restaurants.json` and `data/raw/dishes.json`.
- **Cold-Start Optimization:** When complete (and `--force` is not passed), `import_dataset()` exits immediately with **zero `INSERT`/`UPDATE`/`DELETE` writes** (`skipped=True`), eliminating 3,120 redundant row rewrites over remote TLS during Render container cold boots.
- **Partial-Seed & Drift Recovery:** Missing or drifted official records are inserted/reconciled selectively without touching valid rows, user tables (`users`, `carts`, `orders`, `conversations`, `auth_tokens`), or extra non-seed records.
- **Concurrent Startup Safety:** Acquires a transaction-scoped PostgreSQL advisory lock (`SELECT pg_advisory_xact_lock(774201601)`) on PostgreSQL and uses serialized locking + bounded `IntegrityError`/`OperationalError` retries on SQLite.

---

## 10. Explicit Architectural Trade-Offs

| Decision | Chosen Approach | Alternative Considered | Rationale & Trade-Off |
|---|---|---|---|
| **Service Topology** | Single modular monolith (FastAPI + MCP + Agent) | Separate Commerce, MCP, and Agent microservices | Eliminates network hops, distributed transaction complexity, and schema drift while guaranteeing 100% shared policy/pricing logic; trade-off is shared process scaling boundary. |
| **Genie → MCP Tool Execution** | In-process execution of `app/mcp/tools.py` under `ContextVar` | Genie making HTTP loopback calls to `/mcp` | Executes identical tool code, Pydantic schemas, and auth context while preventing single-worker ASGI self-deadlocks on Render free tier; external MCP clients traverse full Streamable HTTP `/mcp`. |
| **Order Lifecycle Simulator** | Deterministic lazy evaluation on read/track (`lifecycle.py`) | Background worker / Celery / Redis queue | Zero extra infrastructure and immune to Render free-tier sleep; deterministic time injection makes tests exact; trade-off is lazy progression on read/SSE poll. |
| **Delivery ETA Model** | Straight-line Haversine + configurable speed (`eta.py`) | Paid live road-routing / traffic APIs | Zero external API dependency, deterministic for hidden tests, explicitly labeled `simulated=True`; trade-off is approximate travel time rather than live traffic. |
| **Bearer Token Storage** | Opaque 256-bit random tokens stored as SHA-256 hashes in DB | Stateless signed JWTs | Instant server-side revocation on logout and zero signing-key rotation leaks; trade-off is one indexed DB lookup per request. |
| **Safety Metadata Handling** | Tri-state conservative rejection (`allergens_known`, `jain_known` + nullable `jain_friendly`) | Non-null booleans defaulting unknown to `false` or safe | Guarantees unknown metadata is never treated as safe for allergic or Jain users; required Alembic migration `8b3c1f4d9a2e`. |
| **SSE Text Streaming** | Genuine async provider token streaming (`generate_stream`) + real-time `tool_start`/`tool_end`/`cart_update`/`preview`/`done` SSE hydration | Post-tool fake chunking or unguarded mid-stream failover | Delivers true progressive TTFT (`-64.1%` in live Chrome @ 250 ms RTT, `GENIE_PERFORMANCE_REPORT.md`) while restricting retries/failover/deterministic fallback strictly to pre-first-token failures so already-emitted text is never duplicated or corrupted. |

---

## 11. Known Limitations & Verification Status

1. **Render `CORS_ORIGINS` Alignment Before Deploying Explicit CORS:** Remote Render backend (`/health`, `/ready`, `/api/eval/token`), remote HTTPS Streamable HTTP `/mcp` (exact 8 tools, read-only `search_restaurants`, post-logout `TOKEN_REVOKED`), and the public Vercel Production Domain (https://frontend-six-gamma-m0pzlon78d.vercel.app, manually confirmed accessible in an incognito browser; replacing the earlier SSO-protected deployment hash URL `...-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app`) are verified. Before deploying the explicit-CORS backend commit to Render, verify that `https://frontend-six-gamma-m0pzlon78d.vercel.app` is explicitly configured in Render's `CORS_ORIGINS`.
2. **Render Free-Tier Cold Starts:** First request after idle sleep incurs container wake latency (`alembic upgrade head` + zero-write `import_dataset.py` completeness check + Uvicorn startup).
3. **Free-Tier LLM Quota Ceilings:** Free-tier `gemini-2.5-flash` (~230–250 calls/day) and Groq `openai/gpt-oss-120b` (`8,000 TPM`, `100 RPD`) handle interactive demos and transient failover well, but constrain back-to-back 70-scenario automated sweeps within one day.
4. **Historical 40-Intent Evaluation Report:** `EVALUATION_REPORT.md` (`90.0%`, `36/40`) is preserved as a historical pre-remediation snapshot (`2026-12-25T09:45:50Z`, `Code Revision: not-a-git-repo`); a fresh 40-intent evaluation on `5ca745d` awaits a fresh Gemini daily quota window.
5. **Official Dataset City-Cuisine Sparsity:** `0` Biryani dishes in Delhi/Pune, `0` Desserts in Mumbai/Hyderabad, and `0` Italian restaurants across all 6 cities (`audit/development/DATASET_COVERAGE_FINDINGS.md`).
6. **Simulated Delivery ETA & Single-Restaurant Cart:** ETAs are simulated straight-line estimates, and carts hold dishes from one restaurant at a time (`replace_cart=true` when switching kitchens).
