# 05 — Engineering Decisions (Architecture Decision Records)

Every ADR below reflects an actual decision implemented in this repository, citing the exact files and tests that realize it.

---

### ADR-01: Python 3.12 + FastAPI + Pydantic v2

- **Decision:** Build the backend commerce API, MCP server, and AI agent orchestrator in Python 3.12 using FastAPI and Pydantic v2.
- **Context:** We need strict schema validation, async SSE streaming, official MCP SDK support, and native Gemini SDK support within a single deployable backend.
- **Alternatives Considered:** Node.js/TypeScript (Express/Fastify) or splitting Node frontend/MCP from a Python AI service.
- **Trade-offs:** Python gives first-class access to the official `mcp` Python SDK, SQLAlchemy 2, Alembic, Pydantic v2, and `google-genai` in one codebase, while avoiding cross-service serialization overhead. The trade-off is running synchronous SQLAlchemy calls in `asyncio.to_thread` inside async SSE generators.
- **Evidence:** `backend/app/main.py`, `backend/app/schemas/*.py`, `requirements.txt`.

### ADR-02: PostgreSQL Primary Schema with SQLAlchemy 2 + Alembic (and SQLite Local Dev Fallback)

- **Decision:** Design all 15 tables, `Numeric(10, 2)` pricing, `JSONB` variants, foreign keys, check constraints, and `FOR UPDATE` locking for PostgreSQL (Neon / Docker), while permitting SQLite for zero-install local testing when `DATABASE_URL` is unconfigured.
- **Context:** Production deployment targets Neon Serverless PostgreSQL; local Windows development without Docker/psql installed still requires running migrations, seeding 3,000 dishes, and running 71 automated tests immediately.
- **Alternatives Considered:** Requiring local Docker PostgreSQL before writing any code (blocked by Docker not being installed locally).
- **Trade-offs:** Small dialect compatibility work (`JSONType.with_variant(JSONB(), "postgresql")`, `_ensure_utc()` for SQLite naive timestamps, `render_as_batch=True` in Alembic) in exchange for instant reproducible local CI and seamless PostgreSQL cutover.
- **Evidence:** `backend/app/db/base.py`, `backend/app/db/session.py`, `backend/migrations/env.py`, `docker-compose.yml`.

### ADR-03: Opaque 256-Bit SHA-256 Hashed Bearer Tokens over Stateless JWTs

- **Decision:** Issue cryptographically random opaque Bearer tokens (`tg_` + `secrets.token_urlsafe(32)`) and store only `SHA-256(token)` in `auth_tokens` with `expires_at` and `revoked_at`.
- **Context:** Both REST clients and remote MCP clients need Bearer authentication with immediate revocation on logout and strict expiration checks.
- **Alternatives Considered:** Stateless HS256/RS256 JWTs.
- **Trade-offs:** Requires one indexed DB lookup per request (`ix_auth_tokens_token_hash`), which adds <1ms, in exchange for instant revocation (`POST /api/auth/logout`), zero JWT secret-rotation/algorithm-confusion attack surface, and zero risk of token payload tampering.
- **Evidence:** `backend/app/core/security.py`, `backend/app/services/auth_service.py`, `test_sec_01..03`.

### ADR-04: Official MCP Python SDK (`mcp==1.30.0`) with Stateless Streamable HTTP & Custom ASGI Auth Middleware

- **Decision:** Mount `FastMCP(stateless_http=True, streamable_http_path="/")` at `/mcp` wrapped in `MCPBearerAuthMiddleware`, with DNS rebinding protection disabled for remote hosting compatibility.
- **Context:** External MCP clients (MCP Inspector, Claude Desktop via `mcp-remote`, Cursor) and hidden automated test runners connect remotely over Streamable HTTP with a Bearer token.
- **Alternatives Considered:** (a) Custom JSON-RPC route (rejected: violates real MCP protocol requirement), (b) Stateful in-memory MCP sessions (risks session loss on Render restarts or horizontal scaling), (c) OAuth2 RS metadata flow (unnecessary complexity given the direct `/api/eval/token` Bearer contract).
- **Trade-offs:** Stateless Streamable HTTP works across restarts and single-shot HTTP clients while passing full `mcp.client.streamable_http.ClientSession` handshakes; the trade-off is that server-initiated push notifications over long-lived MCP GET streams are not used (order tracking SSE is provided directly via REST).
- **Evidence:** `backend/app/mcp/server.py`, `backend/tests/integration/test_mcp_protocol.py`.

### ADR-05: Centralized Deterministic Policy Engine Outside the LLM

- **Decision:** Enforce all dietary, allergen, missing-metadata, closed-restaurant, and >₹2,000 checks inside `backend/app/services/policy_engine.py`, called on `add_to_cart`, `preview_order`, and `place_order`.
- **Context:** LLMs are probabilistic and vulnerable to indirect prompt injection (8 official dataset restaurants contain deliberate injection strings).
- **Alternatives Considered:** System prompt rules alone.
- **Trade-offs:** Slightly stricter rejections (e.g., missing allergen metadata blocks allergic users immediately) in exchange for mathematical certainty that unsafe dishes never enter an order.
- **Evidence:** `backend/app/services/policy_engine.py`, `backend/tests/unit/test_policy_engine.py`, `test_sec_11..17`.

### ADR-06: Backend-Generated Confirmation IDs + Atomic Conditional `UPDATE`

- **Decision:** Require `preview_order` to persist a server-generated `cnf_<random>` confirmation bound to `(user_id, cart_version, cart_snapshot_hash, total_amount, expires_at)` and consume it in `place_order` via conditional `UPDATE ... WHERE consumed_at IS NULL` + `UNIQUE(confirmation_id)` on `orders`.
- **Context:** Prevent forged confirmations, stale cart checkouts, replay attacks, and duplicate orders under concurrent retries.
- **Alternatives Considered:** Passing cart items directly to `place_order`, or trusting an LLM boolean `confirmed=true`.
- **Trade-offs:** Requires a two-step preview → place flow (which also satisfies the UX requirement of showing an authoritative preview before ordering) and guarantees exactly-once placement under 8-thread concurrency tests.
- **Evidence:** `backend/app/services/commerce_service.py`, `test_sec_06..10`.

### ADR-07: Lazy Time-Based Deterministic Order Lifecycle Simulator

- **Decision:** Compute expected order state as a pure function of `(placed_at, now, SimDurations)` and materialize missing `order_status_events` whenever an order is read, tracked, or cancelled.
- **Context:** Free-tier hosts like Render sleep idle instances, killing background worker threads/Celery workers, and real-time sleeps make automated tests slow and flaky.
- **Alternatives Considered:** Background asyncio task or Celery/Redis worker.
- **Trade-offs:** Zero extra infrastructure (no Redis/Celery), deterministic timestamped events at exact scheduled transition times, and instant unit/integration tests via injected `now` timestamps.
- **Evidence:** `backend/app/services/lifecycle.py`, `backend/tests/unit/test_lifecycle.py`.

### ADR-08: Gemini Primary LLM Provider with Groq Fallback via Provider Abstraction

- **Decision:** Implement `LLMProvider` ABC with `GeminiProvider` (`google-genai`, `gemini-2.5-flash`) as default and `GroqProvider` (OpenAI-compatible `httpx`) selectable via `LLM_PROVIDER=groq`.
- **Context:** Multi-step agent loops send all 8 tool schemas plus catalog payloads on each turn. Gemini's large context window and higher free-tier TPM budget fit multi-turn tool calling better than Groq's tight free-tier TPM/RPD caps, while Groq provides fast fallback if Gemini quotas exhaust.
- **Trade-offs:** Small schema-cleaning adapter (`_clean_json_schema_for_gemini`) needed for Gemini's OpenAPI subset; swapping providers requires zero changes to orchestration or commerce code.
- **Evidence:** `backend/app/agent/llm_provider.py`, `.env.example`.

### ADR-09: `delivery_fee_inr = 0.00` Default (Configurable)

- **Decision:** Make `delivery_fee_inr` configurable via `.env` defaulting to `Decimal("0.00")`, transparently itemized in cart, preview, and order schemas.
- **Context:** Official intents specify tight dish-level budgets such as *"a dessert under 150"* and *"spicy under 300"*; hidden fixed fees would fail legitimate dataset dishes priced at ₹140–₹295.
- **Evidence:** `backend/app/core/config.py`, `backend/app/services/commerce_service.py`.
