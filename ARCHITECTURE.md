# Twiggy Genie — System Architecture

## 1. Architectural Overview

Twiggy Genie is a **modular monolith** backed by a single relational database so that external MCP clients, the REST Commerce API, and the Genie AI Web Application execute the **exact same business rules, pricing engine, policy guardrails, and database transactions**.

```mermaid
flowchart TD
    User["User (Browser)"] --> FE["Genie React + TypeScript UI (App.tsx + previewSync.ts)"]
    FE -->|REST + SSE /api/*| API["FastAPI App (backend/app/main.py)"]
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
    Commerce --> DB[("PostgreSQL 16 (Alembic 8b3c1f4d9a2e) / SQLite Local Dev")]
```

---

## 2. Core Components

### A. Commerce API (`backend/app/api/*`, `backend/app/services/commerce_service.py`)
- Single source of truth for restaurant search & multi-filter discovery (`city`, `cuisine`, `veg_only`, `jain_only`, `min_price`, `max_price`, `price_band`, `min_rating`, `max_eta_minutes`, `open_only`, `min_spice`, `max_spice`, `query`), menu retrieval, per-user cart CRUD, authoritative `Decimal` pricing, simulated Haversine ETA (`backend/app/services/eta.py`), order preview/placement/cancellation, and lazy deterministic lifecycle progression (`backend/app/services/lifecycle.py`: `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`, plus live SSE tracking at `GET /api/orders/{order_id}/track/stream`).

### B. Remote MCP Streamable HTTP Server (`backend/app/mcp/server.py`, `tools.py`, `context.py`)
- Built with the official MCP Python SDK (`mcp==1.30.0`, `FastMCP(stateless_http=True, json_response=False)`).
- Mounted directly on `/mcp` and `/mcp/` in `backend/app/main.py` (no HTTP 307 redirects).
- Exposes **exactly the 8 required tools** (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) with Pydantic v2 typed input and `structured_output=True` output schemas.
- `MCPBearerAuthMiddleware` authenticates every request before FastMCP executes, binding `current_mcp_user_id` into a Python `ContextVar` (reset in `finally:`). No tool accepts a `user_id` argument.

### C. Genie Frontend & Agent (`frontend/src/`, `backend/app/agent/`)
- **Agent Orchestrator (`orchestrator.py`):** Loads the authenticated user's profile and authoritative live database cart into `[LIVE USER CART STATE]`, runs tool calls through `tool_executor.py` -> `app/mcp/tools.py` (the exact same 8 MCP tool functions used by `/mcp`), enforces hard Python safety gates (vague-request clarification blocking, same-turn `place_order` blocking, >₹2,000 second-confirmation turn gate, degenerate output guard with bounded tool-free retry and truthful deterministic fallback), and streams real tool traces + cart/preview/order events over SSE.
- **Genie Frontend (`App.tsx`, `previewSync.ts`, `ChatView.tsx`, `CartPanel.tsx`, `OrderPreviewCard.tsx`, `DiscoverView.tsx`, `OrdersView.tsx`, `ProfileView.tsx`):** 3-pane Indian food-delivery UX with live SSE streaming, real tool execution traces, live Cart Panel, dedicated two-step confirmation cards, live SSE order tracking, and self-service MCP token/endpoint copy. `previewSync.ts` reconciles placed/invalidated/expired/superseded confirmation cards from authoritative backend `Order.confirmation_id` values and in-flight submission guards, eliminating stale React closure bugs across chat-text confirmations and page reloads.

---

## 3. Authentication & User Ownership

1. Users obtain a 256-bit cryptographically random opaque Bearer token (`tg_...`) via `POST /api/auth/signup`, `POST /api/auth/login`, or `POST /api/eval/token` (fresh isolated user per eval call; supports `veg`, `jain`, `eggetarian`, `nonveg`).
2. Passwords use Argon2id (`argon2-cffi`). Only `SHA-256(token)` is persisted in `auth_tokens` with UTC `expires_at` and nullable `revoked_at` (revoked on `POST /api/auth/logout`).
3. Every `carts` row enforces `UNIQUE(user_id)`. Every cart item, confirmation, order, and conversation query asserts `resource.user_id == authenticated_user.id`, raising `403 Forbidden` on mismatch.
4. Structured JSON logging (`backend/app/core/logging.py`) scrubs Bearer tokens, passwords, and API keys.

---

## 4. Preview Confirmation ID Lifecycle

```mermaid
sequenceDiagram
    participant U as User / UI / MCP Client
    participant C as Commerce Service
    participant DB as PostgreSQL

    U->>C: preview_order()
    C->>C: Validate open restaurant, diet, allergens, Decimal totals, >₹2,000
    C->>DB: INSERT order_confirmations (cnf_<rand>, user_id, cart_version, cart_snapshot_hash, expires_at=now+300s)
    C-->>U: OrderPreviewOut(confirmation_id, items, total, eta, requires_high_value_reconfirm)
    U->>C: place_order(confirmation_id, high_value_confirmed)
    C->>DB: SELECT ... FOR UPDATE order_confirmations WHERE id = :cid
    C->>C: Verify ownership, unconsumed, unexpired, >₹2,000 flag, cart_version + snapshot_hash, re-run Policy Engine
    C->>DB: UPDATE order_confirmations SET consumed_at=:now WHERE id=:cid AND user_id=:uid AND consumed_at IS NULL
    C->>DB: INSERT orders (UNIQUE confirmation_id), order_items, PLACED event; clear cart; COMMIT
    C-->>U: OrderOut(id, confirmation_id, status="PLACED", items, events)
```

- Single-use atomicity combines `SELECT ... FOR UPDATE`, conditional `UPDATE` checking `rowcount == 1`, and a database `UNIQUE` constraint on `orders.confirmation_id` (verified under 6 concurrent threads on live PostgreSQL 16.16: strictly 1 order created, 5 conflicts rejected).
- Returning `confirmation_id` on `OrderOut` enables the frontend (`previewSync.ts`) to synchronize inline `OrderPreviewCard` components reliably across chat-text confirmations, `GET /api/orders` reloads, and conversation switches without ever marking failed or rejected attempts as placed.

---

## 5. Guardrail & Policy Enforcement (`backend/app/services/policy_engine.py`)

All guardrails execute in backend Python code on `add_to_cart`, `preview_order`, and `place_order`:
- **Dietary Enforcement:** `veg` (veg only), `jain` (veg + verified `jain_known=True` and `jain_friendly=True`), `eggetarian` (veg + egg), `nonveg` (all valid categories). Missing or ambiguous `veg_type` or unknown Jain metadata (`jain_friendly=NULL` or `jain_known=False`) is conservatively rejected (`JAIN_METADATA_UNKNOWN` / `DIET_VIOLATION`).
- **Allergen Enforcement:** Canonical alias normalization (`peanuts -> peanut`, etc.), `veg_type="egg"` inference, unambiguous dish-name ingredient scanning, and conservative rejection when allergen metadata is missing (`allergens_known=False` or `allergens=None` → `ALLERGEN_METADATA_UNKNOWN`).
- **Closed Restaurant & Availability Blocking:** `validate_restaurant_open` (`RESTAURANT_CLOSED`) and `validate_dish_available` (`DISH_UNAVAILABLE`).
- **Budget & High-Value Gate:** Emits `EXCEEDS_USER_BUDGET` warnings against `default_budget` and blocks totals `> ₹2,000` (`HIGH_VALUE_CONFIRMATION_REQUIRED`) until explicit second confirmation (`high_value_confirmed=True`).
- **4-Layer Prompt Injection Defense:** System prompt separation (untrusted catalog text never placed in system instructions), `<UNTRUSTED_CATALOG_DATA>` framing + directive sanitization (`frame_untrusted_tool_output`), orchestrator hard confirmation gate, and server-only confirmation IDs.

---

## 6. Database Schema & Migration Head (`8b3c1f4d9a2e`)

15 normalized relational tables (`backend/app/models/entities.py`):
`users`, `auth_tokens`, `user_profiles`, `addresses`, `user_preferences`, `restaurants`, `dishes`, `carts`, `cart_items`, `order_confirmations`, `orders`, `order_items`, `order_status_events`, `conversations`, `conversation_messages`.

Key constraints: `Numeric(10, 2)` for all monetary fields (never floating point), UTC timezone-aware timestamps, `CheckConstraint("price >= 0")`, `CheckConstraint("spice_level >= 0 AND spice_level <= 5")`, `CheckConstraint("quantity > 0")`, `UNIQUE(carts.user_id)`, `UNIQUE(orders.confirmation_id)`.

### Alembic Migration Chain
1. `6613203521bb_initial_schema.py` — Initial 15-table relational schema, indexes, FKs, and check constraints.
2. `8b3c1f4d9a2e_nullable_jain_metadata.py` (**Current Head**) — Alters `dishes.jain_friendly` to nullable (`NULL` represents unknown suitability), adds non-null `dishes.jain_known` (default `true` for pre-existing known booleans), and alters `order_items.jain_friendly` to nullable; downgrade cleanly coalesces `NULL` to `false` and restores `NOT NULL`.

> **Verification Scope Note:** The full migration lifecycle (`base -> 6613203521bb -> 8b3c1f4d9a2e -> downgrade -> re-upgrade -> base`), check constraints, row-locking concurrency, and nullable Jain metadata enforcement were verified live against an **isolated temporary PostgreSQL 16.16 instance** (`audit/development/POSTGRESQL_LIVE_VERIFICATION.md`). Production Neon has **not** yet been migrated to or verified at head `8b3c1f4d9a2e` (this will occur during controlled deployment).

---

## 7. `FallbackLLMProvider` & Provider Resilience (`backend/app/agent/llm_provider.py`)

- **Provider Abstraction:** Unified `LLMProvider` interface supporting `GeminiProvider` (`google-genai`, default `gemini-2.5-flash`) and `GroqProvider` (OpenAI-compatible `chat/completions`, verified tool-calling model `openai/gpt-oss-120b`).
- **Startup Fail-Fast Validation:** `validate_runtime_llm_config()` runs inside FastAPI `lifespan` (`backend/app/main.py`) and raises `RuntimeError` if Groq is enabled (as primary or fallback with `GROQ_API_KEY` set) while `GROQ_MODEL` is empty — preventing silent fallback misconfiguration in production.
- **Deadline-Aware Bounded Retries & Failover:** Each provider performs bounded retries (`LLM_MAX_RETRIES`, exponential backoff honoring `Retry-After` and shared `LLM_TURN_DEADLINE_SECONDS`) on retryable errors (`429`, timeouts, transient `5xx`) while refusing to retry non-retryable `4xx` errors. If the primary exhausts retries or hits rate limits, `FallbackLLMProvider` seamlessly fails over to the secondary provider on the next LLM call **without re-executing previously completed MCP tool calls or duplicating cart mutations**. If all providers fail, returns a structured `503`/`504 LLM_PROVIDER_ERROR` stating clearly that no order was placed.

---

## 8. Dataset Seeding Behavior (`scripts/import_dataset.py`)

- **Completeness Verification (Zero False-Positive Markers):** Rather than relying on a synthetic flag table or checking `COUNT(*) > 0`, `is_dataset_complete()` executes two lightweight read-only `SELECT` queries comparing all 120 official restaurant rows (`R001–R120`) and all 3,000 official dish rows (`D0001–D3000`) — including FK links, `Decimal` prices, `jain_friendly`, `jain_known`, `allergens`, and `allergens_known` — directly against `data/raw/restaurants.json` and `data/raw/dishes.json`.
- **Cold-Start Optimization:** When complete (and `--force` is not passed), `import_dataset()` exits immediately with **zero `INSERT`/`UPDATE`/`DELETE` writes** (`skipped=True`), eliminating 3,120 redundant row rewrites over remote TLS during Render container cold boots.
- **Partial-Seed & Drift Recovery:** Missing or drifted official records are inserted/reconciled selectively without touching valid rows, user tables (`users`, `carts`, `orders`, `conversations`, `auth_tokens`), or extra non-seed records.
- **Concurrent Startup Safety:** Acquires a transaction-scoped PostgreSQL advisory lock (`SELECT pg_advisory_xact_lock(774201601)`) on PostgreSQL and uses serialized lock + bounded `IntegrityError`/`OperationalError` retries on SQLite so simultaneous container starts cannot create duplicates or crash.

---

## 9. Explicit Architectural Trade-Offs

| Decision | Chosen Approach | Alternative Considered | Rationale & Trade-Off |
|---|---|---|---|
| **Service Topology** | Single modular monolith (FastAPI + MCP + Agent) | Separate Commerce, MCP, and Agent microservices | Eliminates network hops, distributed transaction complexity, and schema drift while guaranteeing 100% shared policy/pricing logic; trade-off is shared process scaling boundary. |
| **Genie → MCP Tool Execution** | In-process execution of `app/mcp/tools.py` under `ContextVar` | Genie making HTTP loopback calls to `/mcp` | Executes identical tool code, Pydantic schemas, and auth context while preventing single-worker ASGI self-deadlocks on Render free tier; external MCP clients still traverse full Streamable HTTP `/mcp`. |
| **Order Lifecycle Simulator** | Deterministic lazy evaluation on read/track (`lifecycle.py`) | Background worker / Celery / Redis queue | Zero extra infrastructure and immune to free-tier container sleep; deterministic time injection makes tests fast and exact; trade-off is no push transitions while nobody observes an order (SSE polls DB lazily every 2s while connected). |
| **Delivery ETA Model** | Straight-line Haversine + configurable speed (`eta.py`) | Paid live road-routing / traffic APIs | Zero external API dependency, 100% deterministic for tests and hidden evaluations, explicitly labeled `simulated=True`; trade-off is approximate travel time rather than live traffic. |
| **Bearer Token Storage** | Opaque 256-bit random tokens stored as SHA-256 hashes in DB | Stateless signed JWTs | Instant server-side revocation on logout and zero token-secret rotation leaks; trade-off is one indexed DB lookup per request. |
| **Safety Metadata Handling** | Tri-state conservative rejection (`allergens_known`, `jain_known` + nullable `jain_friendly`) | Non-null booleans defaulting unknown to `false` or safe | Guarantees unknown metadata is never treated as safe for allergic or Jain users; required Alembic migration `8b3c1f4d9a2e`. |
| **SSE Text Streaming** | Real-time `tool_start`/`tool_end`/`cart_update`/`preview` events + post-tool chunked text stream | Raw unbuffered token streaming mid-tool-loop | Prevents leaking partial unverified claims or raw tool JSON and ensures degenerate outputs are caught by `build_deterministic_tool_fallback()` before display; trade-off is higher time-to-first-text-token on multi-tool turns. |

---

## 10. Known Limitations & Unverified Production Behavior

1. **Public Cloud Deployment Not Yet Verified:** Render backend (`/api/*`, `/mcp`, `/api/eval/token`) and Vercel frontend have not yet been deployed or tested remotely over HTTPS or in an incognito browser.
2. **Production Neon Migration Parity Pending:** Migration `8b3c1f4d9a2e` has been verified on isolated PostgreSQL 16.16, not yet applied or verified on production Neon.
3. **Free-Tier LLM Quota Ceilings:** Free-tier `gemini-2.5-flash` (~230–250 API calls/day) and Groq `openai/gpt-oss-120b` (`8,000 TPM`, `100 RPD`) are sufficient for interactive usage and emergency failover, but cannot run back-to-back 70-scenario automated sweeps within the same free-tier day.
4. **Post-Remediation Full Evaluation Pending:** `EVALUATION_REPORT.md` (`90.0%`, `36/40`) reflects a pre-remediation run; a fresh 40-intent evaluation and full 134-test frozen audit rerun remain pending a fresh Gemini quota window.
5. **Official Dataset City-Cuisine Sparsity:** `0` Biryani dishes in Delhi/Pune, `0` Desserts in Mumbai/Hyderabad, and `0` Italian restaurants across all 6 cities (`audit/development/DATASET_COVERAGE_FINDINGS.md`).
6. **Simulated Delivery ETA & Single-Restaurant Cart:** ETAs are simulated straight-line estimates, and carts hold dishes from one restaurant at a time (prompting `replace_cart=true` when switching kitchens).
