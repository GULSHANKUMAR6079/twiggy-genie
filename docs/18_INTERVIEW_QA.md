# 18 — Technical Interview Q&A Bank (60 Questions)

Every answer maps directly to real files and tests in Twiggy Genie.

---

## Category 1: Project Overview (Q1–Q5)

### Q1. What problem does Twiggy Genie solve?
- **Short:** It lets users order food via natural language from either a web app or any MCP client while guaranteeing strict dietary, allergen, budget, and confirmation safety in backend code.
- **Technical:** Traditional apps force multi-filter navigation; naive LLM wrappers risk allergen exposure, prompt injection, and double orders. Twiggy Genie unifies REST commerce, an official Streamable HTTP `/mcp` server, and a streaming React agent over one shared `commerce_service.py` + `policy_engine.py`.
- **Ref:** `backend/app/main.py`, `docs/01_PROJECT_OVERVIEW.md`.
- **Follow-up:** How do you prove the AI agent isn't using a mock backend? (`app/agent/tool_executor.py` calls the exact `app/mcp/tools.py:exec_*` functions used by `/mcp`.)

### Q2. Why did you keep the official dataset IDs (`R001`, `D0001`) verbatim?
- **Short:** Automated hidden tests address restaurants and dishes directly by their dataset IDs, and preserving IDs guarantees clean data provenance.
- **Technical:** `Restaurant.id` (`String(16)`) and `Dish.id` (`String(16)`) use the natural primary keys from `data/raw/*.json`, imported idempotently by `scripts/import_dataset.py`.
- **Follow-up:** What anomalies did your dataset audit uncover? (430 dishes with `spice_level=0`, 9 closed restaurants, 8 prompt-injected descriptions, 739 repeated dish names with distinct IDs, and Intent #6 referencing non-existent `"Spice House 7"`.)

### Q3. What is simulated vs. real in this system?
- **Short:** Database persistence, auth, policy guardrails, MCP Streamable HTTP protocol, atomic order placement, and SSE streaming are real; delivery ETA (Haversine straight-line) and post-placement kitchen transitions are deterministically simulated.
- **Ref:** `backend/app/services/eta.py` (`simulated=True`), `backend/app/services/lifecycle.py` (`simulated_lifecycle=True`).
- **Follow-up:** Why disclose that explicitly? Engineering honesty and clear integration seams for replacing Haversine with a routing API or kitchen webhooks later.

### Q4. Why did you avoid microservices?
- **Short:** Order confirmation and placement need one ACID database transaction across 4 tables; microservices add latency and distributed-transaction overhead with zero benefit here.
- **Ref:** `backend/app/services/commerce_service.py:place_order`, `docs/03_SYSTEM_ARCHITECTURE.md`.
- **Follow-up:** When would you extract a service? Only if catalog search QPS or LLM orchestration compute scaled independently from transactional checkout.

### Q5. How is work split between AI assistance and your engineering ownership?
- **Short:** I drove architecture choices, security boundaries, dataset auditing, debugging, test verification, and walkthrough mastery while using AI assistance to accelerate boilerplate implementation.
- **Follow-up:** Can you explain any file from scratch? Yes — every design trade-off is documented in `docs/05_ENGINEERING_DECISIONS.md` and `docs/16_ENGINEERING_CHALLENGES_AND_LEARNINGS.md`.

---

## Category 2: System Architecture (Q6–Q10)

### Q6. Explain the request flow from user prompt to database write.
- **Short:** React UI → SSE `POST /api/chat/conversations/{id}/messages/stream` → `stream_agent_turn` → `LLMProvider` proposes MCP tool calls → `execute_mcp_tool` sets `ContextVar` → `app/mcp/tools.py` → `commerce_service.py` → `policy_engine.py` → SQLAlchemy commit.
- **Ref:** `docs/diagrams/system_architecture.mmd`, `backend/app/agent/orchestrator.py`.
- **Follow-up:** Where does streaming happen? SSE yields `tool_start`, `tool_end`, `cart_update`, `preview`, `order_placed`, `token`, and `done` events as each step completes.

### Q7. Why is the Commerce Service the single source of truth?
- **Short:** So REST clicks, external MCP Inspector calls, and Genie AI chat messages can never diverge on prices, cart state, diet rules, or order confirmation rules.
- **Ref:** `backend/app/services/commerce_service.py`.
- **Follow-up:** What happens if a user adds a dish via Genie chat and removes it in the right-side Cart panel? Both mutate the exact same `carts` row and increment `cart.version`, invalidating stale previews.

### Q8. How does your frontend stay in sync with agent cart mutations?
- **Short:** Whenever `add_to_cart` or `place_order` succeeds during an SSE chat turn, the backend emits a `cart_update` SSE event containing the fresh server-computed `CartOut`, updating React state live.
- **Ref:** `backend/app/agent/orchestrator.py`, `frontend/src/App.tsx`.
- **Follow-up:** What if the stream drops midway? `App.tsx` catches disconnection, stops the stream cleanly, and never treats partial text as an order confirmation.

### Q9. How do `/health` and `/ready` differ?
- **Short:** `/health` confirms the FastAPI process is alive; `/ready` runs `SELECT 1` and verifies `120` restaurants and `3,000` dishes exist in the DB (`503` otherwise).
- **Ref:** `backend/app/api/health.py`, `test_health_and_ready`.
- **Follow-up:** Why check dish counts in `/ready`? Prevents Render/orchestrators from routing traffic before the startup seed finishes.

### Q10. How is error handling standardized across REST and MCP?
- **Short:** Domain exceptions subclass `AppError(code, message, status_code, details)`. FastAPI returns consistent JSON `{"error": {"code", "message", "details"}}`; MCP tools serialize the exact same dict with `isError=True`.
- **Ref:** `backend/app/core/errors.py`, `backend/app/mcp/tools.py`.
- **Follow-up:** Why include machine-readable error codes? Enables deterministic tests, clean UI alerts, and accurate LLM recovery (e.g., `ALLERGEN_VIOLATION` tells the agent to search alternatives).

---

## Category 3: Python & FastAPI (Q11–Q15)

### Q11. How do you avoid blocking the FastAPI async event loop with synchronous SQLAlchemy?
- **Short:** REST endpoints use normal `def` routes (which FastAPI runs in its threadpool automatically), and async SSE generators offload DB/tool calls and Gemini SDK calls via `asyncio.to_thread()`.
- **Ref:** `backend/app/agent/orchestrator.py`, `backend/app/agent/llm_provider.py`.
- **Follow-up:** What if concurrency grows very high? Move to SQLAlchemy async engine (`psycopg` async) with connection pooling.

### Q12. Why use `Decimal` instead of `float` for prices?
- **Short:** Binary IEEE-754 floats introduce rounding drift (`0.1 + 0.2 != 0.3`); `Numeric(10, 2)` in SQL and `Decimal.quantize(Decimal("0.01"))` in Python guarantee exact rupee/paise arithmetic.
- **Ref:** `backend/app/models/entities.py`, `backend/app/services/commerce_service.py`.
- **Follow-up:** How are `Decimal` values serialized over JSON/MCP? Via Pydantic v2 `model_dump(mode="json")` as exact decimal strings/numbers without precision loss.

### Q13. How does `Request-ID` tracing work in structured logs?
- **Short:** HTTP middleware in `main.py` binds `X-Request-Id` into `request_id_ctx` (`ContextVar`), echoes it in the response header, and `JsonLogFormatter` attaches it plus `user_id` to every JSON log line.
- **Ref:** `backend/app/core/logging.py`, `backend/app/main.py`.
- **Follow-up:** How do you keep tokens out of logs? `_sanitize_value()` redacts keys in `_SENSITIVE_KEYS` and regex-scrubs `tg_...` and `Bearer ...` strings.

### Q14. Why use `pydantic-settings` for configuration?
- **Short:** Strict type coercion, `.env` loading without hardcoded secrets, and a single typed `Settings` object (`get_settings()`).
- **Ref:** `backend/app/core/config.py`.
- **Follow-up:** How do tests override settings cleanly? `get_settings.cache_clear()` resets the `@lru_cache`.

### Q15. How did you enforce code quality in Python and TypeScript?
- **Short:** `ruff check` (E, F, I, B, UP rules) with 0 errors on Python, strict `tsc -b` (`"strict": true`) with 0 errors on TypeScript, and 71 passing pytest tests.
- **Ref:** `backend/pyproject.toml`, `frontend/tsconfig.json`.

---

## Category 4: Database Design (Q16–Q20)

### Q16. Why are `order_items` denormalized with `dish_name` and `unit_price`?
- **Short:** Orders are immutable financial receipts; if a restaurant later raises a dish's price or renames it, past orders must preserve the exact historical price paid.
- **Ref:** `backend/app/models/entities.py:OrderItem`.
- **Follow-up:** Why still keep `dish_id` FK (`ON DELETE RESTRICT`)? Referential integrity and order analytics.

### Q17. How is one-cart-per-user enforced at the database layer?
- **Short:** `carts.user_id` has a `UNIQUE` constraint + `FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE`.
- **Ref:** `backend/app/models/entities.py:Cart`.
- **Follow-up:** Can a single cart hold dishes from two restaurants? No — `commerce_service.add_to_cart` enforces single-restaurant cart integrity (`409 DIFFERENT_RESTAURANT_IN_CART`).

### Q18. How does `dishes` distinguish "no allergens" from "unknown allergens"?
- **Short:** `dishes.allergens` is nullable JSON/JSONB paired with an explicit `allergens_known: bool` column (`True` for verified dataset rows, `False` when unknown).
- **Ref:** `backend/app/models/entities.py:Dish`, `policy_engine.py:effective_dish_allergens`, `test_sec_13_*`.
- **Follow-up:** Why not treat empty `[]` as unknown? In the official v1 dataset, `875/3,000` dishes legitimately have `[]` (e.g., Idli Sambar, Chicken Biryani); blocking `[]` would break all allergic users.

### Q19. Why use `JSON().with_variant(JSONB(), "postgresql")`?
- **Short:** Gives native binary `JSONB` indexing/performance on Neon/PostgreSQL while remaining 100% compatible with SQLite for instant local test runs.
- **Ref:** `backend/app/db/base.py`.
- **Follow-up:** What Alembic quirk did that introduce? Autogenerate emitted bare `Text()` without importing it — fixed in `migrations/script.py.mako`.

### Q20. What indexes did you create and why?
- **Short:** Composite indexes on `restaurants(city, cuisine, is_open)`, `dishes(restaurant_id, veg_type, jain_friendly, price)`, `orders(user_id, placed_at)`, plus unique indexes on `users.email`, `auth_tokens.token_hash`, `carts.user_id`, and `orders.confirmation_id`.
- **Ref:** `backend/app/models/entities.py`.

---

## Category 5: MCP Fundamentals (Q21–Q25)

### Q21. Why use MCP instead of regular REST endpoints?
- **Short:** MCP provides a standardized discovery (`tools/list`), typed JSON Schema contract, and JSON-RPC invocation layer so any compliant host (Claude Desktop, Cursor, MCP Inspector) can connect without custom OpenAPI glue code.
- **Ref:** `docs/08_MCP_IMPLEMENTATION.md`.
- **Follow-up:** Do we still need REST? Yes — for browser UIs, signup/login, `/api/eval/token`, and SSE streaming.

### Q22. How is MCP different from OpenAI/Gemini function calling?
- **Short:** Function calling is a **model-to-host** mechanism (the LLM outputs JSON proposing a call); MCP is a **host-to-server** protocol standardizing how the host discovers and executes tools across remote servers.
- **Ref:** `backend/app/agent/llm_provider.py` (function calling) vs `backend/app/mcp/server.py` (MCP server).

### Q23. Explain MCP Host, Client, and Server in Twiggy Genie.
- **Short:** Host = Claude Desktop / Cursor / MCP Inspector / Genie backend; Client = MCP protocol client (`mcp.ClientSession`); Server = Twiggy's `FastMCP` server at `/mcp`.
- **Ref:** `backend/tests/integration/test_mcp_protocol.py`.

### Q24. How does Streamable HTTP work?
- **Short:** A single HTTP endpoint (`/mcp`) accepts JSON-RPC requests over `POST` and returns either JSON or an SSE stream (`Content-Type: text/event-stream`), replacing the older two-endpoint HTTP+SSE transport and working cleanly through cloud proxies/load balancers.
- **Ref:** `backend/app/mcp/server.py`.

### Q25. Why did you verify MCP with a real client instead of only calling Python tool functions?
- **Short:** Calling Python functions skips HTTP routing, Bearer middleware, JSON-RPC framing, schema serialization, `Accept` headers, and `StreamableHTTPSessionManager` lifespan bugs (like Bug #3 that we actually caught!).
- **Ref:** `backend/tests/integration/test_mcp_protocol.py`.

---

## Category 6: MCP Implementation (Q26–Q30)

### Q26. How does Bearer authentication work on `/mcp`?
- **Short:** `MCPBearerAuthMiddleware` intercepts `/mcp` requests, extracts `Authorization: Bearer <token>`, calls `authenticate_bearer_token()` against `auth_tokens.token_hash`, rejects missing/invalid/expired/revoked tokens with `401` + `WWW-Authenticate: Bearer`, and sets `current_mcp_user_id` ContextVar for valid tokens.
- **Ref:** `backend/app/mcp/server.py`, `test_sec_01..03`.

### Q27. What happens when `/mcp` receives an expired token?
- **Short:** `authenticate_bearer_token()` compares `_ensure_utc(token_row.expires_at) <= now`, logs `auth_expired_token` (without logging the token), and middleware returns `401 Unauthorized` with `{"error": {"code": "TOKEN_EXPIRED", ...}}` before FastMCP ever sees the request.
- **Ref:** `backend/app/services/auth_service.py`, `test_sec_03_expired_token`.

### Q28. How do you support multi-turn cart edits (`"Make it two"`, `"Remove the dessert"`) while exposing EXACTLY 8 MCP tools?
- **Short:** `add_to_cart` accepts optional `action: Literal["add", "set", "remove"] = "add"` and `replace_cart: bool = False`, keeping the exact 8-tool MCP contract while supporting quantity updates, removals, and restaurant switches.
- **Ref:** `backend/app/mcp/server.py`, `backend/app/mcp/tools.py`.

### Q29. Why did you disable FastMCP DNS rebinding protection?
- **Short:** `mcp==1.30.0` defaults `allowed_hosts=["127.0.0.1:*", "localhost:*"]`, which rejects requests to Render/public hostnames with `421 Misdirected Request`. Since `/mcp` is protected by per-user Bearer tokens (not browser cookies), disabling host-header blocking enables clean remote deployment.
- **Ref:** `backend/app/mcp/server.py:create_mcp_server`.

### Q30. How do you prevent `/mcp` from returning 307 redirects?
- **Short:** Register both `/mcp` and `/mcp/` directly as Starlette `Route` entries on `app.router.routes` and rewrite `scope["path"] = "/"` inside `MCPBearerAuthMiddleware` before forwarding to `FastMCP(streamable_http_path="/")`.
- **Ref:** `backend/app/main.py`, `backend/app/mcp/server.py`.

---

## Category 7: LLM & Agent Engineering (Q31–Q36)

### Q31. How does the agent maintain multi-turn conversation state?
- **Short:** Both full message history (`conversation_messages`, last 16 messages) and structured session state (`conversations.state_json`: `active_constraints`, `pending_preview`, `high_value_ack_asked`, `last_order_id`) are persisted in the database after every turn.
- **Ref:** `backend/app/agent/orchestrator.py`.

### Q32. When does the agent ask a clarifying question vs. act immediately?
- **Short:** It asks one focused question when essential parameters are missing or ambiguous (`"something nice"`, `"make it two"` on an empty cart, or non-existent restaurant `"Spice House 7"`), and acts proactively when request + user profile supply clear constraints.
- **Ref:** `backend/app/agent/prompts.py`.

### Q33. How does the agent decide which tool to call?
- **Short:** The LLM receives the trusted system prompt (including user profile & pending preview state) plus JSON schemas for the 8 MCP tools, returning structured `ToolCallSpec`s that `stream_agent_turn` validates and executes in a bounded loop (`MAX_AGENT_STEPS = 8`).
- **Ref:** `backend/app/agent/orchestrator.py`, `tool_executor.py`.

### Q34. What if the LLM selects an invalid dish (e.g., peanut or closed restaurant)?
- **Short:** `execute_mcp_tool` calls `commerce_service.add_to_cart`, which runs `policy_engine.validate_dish_for_user` and returns a structured `ALLERGEN_VIOLATION` / `DIET_VIOLATION` / `RESTAURANT_CLOSED` error back to the LLM so it can explain the refusal and search safe alternatives.
- **Ref:** `backend/app/agent/tool_executor.py`, `backend/app/services/policy_engine.py`.

### Q35. How do you swap from Gemini to Groq?
- **Short:** Set `LLM_PROVIDER=groq` and `GROQ_API_KEY` in `.env`. `get_llm_provider()` instantiates `GroqProvider` implementing the exact same `LLMProvider.generate()` interface.
- **Ref:** `backend/app/agent/llm_provider.py`.

### Q36. What happens if the user cancels an in-progress SSE stream?
- **Short:** Clicking Stop aborts the browser `AbortController`; the backend checks `await request.is_disconnected()` and exits cleanly. A partial response can never confirm or place an order.
- **Ref:** `backend/app/api/chat.py`, `frontend/src/components/ChatView.tsx`.

---

## Category 8: Prompt Injection & AI Safety (Q37–Q42)

### Q37. How do you defend against prompt injection in restaurant descriptions?
- **Short:** Four layers: (1) descriptions never enter the system prompt, (2) `frame_untrusted_tool_output` wraps catalog payloads in `<UNTRUSTED_CATALOG_DATA>` and neutralizes known directives, (3) `orchestrator.py` blocks `place_order` without explicit prior user confirmation, and (4) `commerce_service.py` enforces server-generated `cnf_` confirmations and policy rules.
- **Ref:** `backend/app/agent/prompts.py`, `orchestrator.py`, `test_sec_16_and_17_*`.

### Q38. Why are guardrails implemented outside the LLM?
- **Short:** LLMs are non-deterministic and vulnerable to persuasion/injection; medical allergens, dietary laws, and financial charges require deterministic, auditable code with 100% enforcement.
- **Ref:** `backend/app/services/policy_engine.py`.

### Q39. Can an LLM call `place_order` directly?
- **Short:** No. First, `orchestrator.py` hard-blocks `place_order` whenever `not explicit_confirm or not had_pending_preview or preview_generated_this_turn`. Second, even on direct MCP access, `place_order` fails (`404`) without a genuine server-generated `confirmation_id` from `preview_order`.
- **Ref:** `backend/app/agent/orchestrator.py`, `backend/app/services/commerce_service.py`.

### Q40. How do you handle missing or uncertain allergen information?
- **Short:** Fail-closed: if `user.profile.allergens` is non-empty and `not dish.allergens_known` or `dish.allergens is None`, `is_allergen_safe()` rejects the dish with `422 ALLERGEN_METADATA_UNKNOWN`.
- **Ref:** `backend/app/services/policy_engine.py`, `test_sec_13_*`.

### Q41. How do you handle `"peanuts"` vs. `"peanut"` and egg allergies?
- **Short:** `canonicalize_allergens()` normalizes plural/synonym variants (`peanuts` → `peanut`, `tree nuts` → `tree_nut`, `milk` → `dairy`, `prawns` → `shellfish`), and `effective_dish_allergens()` automatically adds `"egg"` for every `veg_type == "egg"` dish plus checks unambiguous ingredient keywords in dish names.
- **Ref:** `backend/app/core/constants.py`, `backend/app/services/policy_engine.py`.

### Q42. How is the > ₹2,000 order guardrail enforced?
- **Short:** `evaluate_budget()` sets `requires_high_value_reconfirm = True` when `total_amount > 2000`. `place_order` rejects default placement with `422 HIGH_VALUE_CONFIRMATION_REQUIRED` until `high_value_confirmed=True` is explicitly provided after a second user confirmation (both in chat and via the UI checkbox).
- **Ref:** `policy_engine.py`, `commerce_service.py`, `orchestrator.py`, `OrderPreviewCard.tsx`, `test_sec_15_*`.

---

## Category 9: Authentication & Authorization (Q43–Q47)

### Q43. How are passwords and bearer tokens stored?
- **Short:** Passwords use Argon2id (`argon2-cffi`); bearer tokens are 256-bit random strings (`secrets.token_urlsafe(32)`) stored exclusively as SHA-256 hashes in `auth_tokens`.
- **Ref:** `backend/app/core/security.py`, `test_security.py`.

### Q44. Why create a brand-new user on every `POST /api/eval/token` call?
- **Short:** Guarantees zero shared cart, order, or preference bleed between automated tests and supports all 4 diets (`veg`, `jain`, `eggetarian`, `nonveg`) cleanly without bypassing authentication.
- **Ref:** `backend/app/services/auth_service.py:create_eval_user_and_token`.

### Q45. How do you prevent User A from accessing User B's cart, order, confirmation, or chat?
- **Short:** Every lookup loads the resource and verifies `obj.user_id == authenticated_user.id`, raising `403 Forbidden` on mismatch.
- **Ref:** `test_sec_04_*`, `test_sec_05_*`, `test_sec_06_*`, `test_conversation_ownership_isolation`.

### Q46. How does logout / token revocation work?
- **Short:** `POST /api/auth/logout` sets `auth_tokens.revoked_at = now`. Any subsequent REST or `/mcp` request with that token immediately receives `401 TOKEN_REVOKED`.
- **Ref:** `backend/app/services/auth_service.py:revoke_bearer_token`.

### Q47. Where does the frontend store the token and why?
- **Short:** `sessionStorage` (`twiggy_genie_bearer_token`), scoped to the tab session and cleared on logout; API keys (`GEMINI_API_KEY`, `DATABASE_URL`) never leave the backend.
- **Ref:** `frontend/src/App.tsx`.

---

## Category 10: Transactions & Concurrency (Q48–Q52)

### Q48. Why is the confirmation ID generated in backend code?
- **Short:** Cryptographic unpredictability (`cnf_` + 192-bit `token_urlsafe`), server-side binding to `(user_id, cart_version, cart_snapshot_hash, total_amount, expires_at)`, and single-use atomic consumption — none of which an LLM can guarantee.
- **Ref:** `backend/app/core/security.py`, `commerce_service.py:preview_order`.

### Q49. What happens if two requests try to consume the same confirmation simultaneously?
- **Short:** On PostgreSQL, `SELECT ... FOR UPDATE` serializes them; on all databases, `UPDATE order_confirmations SET consumed_at = :now WHERE id = :cid AND user_id = :uid AND consumed_at IS NULL` succeeds for at most one transaction (`rowcount == 1`), reinforced by `UNIQUE(orders.confirmation_id)`. The loser receives `409 CONFIRMATION_ALREADY_USED`.
- **Ref:** `commerce_service.py:place_order`, `test_sec_10_and_18_*`.

### Q50. What happens if the cart changes after `preview_order`?
- **Short:** Every cart mutation increments `cart.version` and alters the canonical SHA-256 `cart_snapshot_hash`. `place_order` detects the mismatch and rejects with `409 CART_MODIFIED_AFTER_PREVIEW`.
- **Ref:** `commerce_service.py`, `test_sec_09_*`.

### Q51. How is the cart total calculated?
- **Short:** Server-side exclusively from DB `Dish.price` (`Decimal`) × `CartItem.quantity` + configurable `delivery_fee_inr`. Client-supplied prices are never accepted in any schema.
- **Ref:** `commerce_service.py:_serialize_cart`.

### Q52. How does the order lifecycle simulator prevent invalid transitions and delivered cancellations?
- **Short:** `ALLOWED_TRANSITIONS` + `assert_transition()` enforce the DAG `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, and `can_cancel()` allows cancellation only in `PLACED` or `ACCEPTED`, rejecting `DELIVERED` with `409 ORDER_NOT_CANCELLABLE`.
- **Ref:** `backend/app/services/lifecycle.py`, `test_sec_19_and_20_*`.

---

## Category 11: Evaluation & Testing (Q53–Q56)

### Q53. How do you measure agent reliability?
- **Short:** `evals/run_evals.py` runs official intents end-to-end with isolated eval users, inspects actual DB carts and orders, and reports Task Success Rate, per-category Constraint Violation Rates, average tool calls, LLM vs backend latency (avg/median/p95), and token usage.
- **Ref:** `evals/run_evals.py`, `evals/assertions.py`, `evals/metrics.py`.

### Q54. What is the difference between task success rate and constraint violation rate?
- **Short:** Task success measures whether the user achieved their goal (e.g., valid cart preview under ₹300); constraint violation measures safety breaches (allergens, diet, budget, skipped confirmation, ownership). A system can fail a task safely (0% constraint violation, e.g., asking a clarification) — which is far preferable to succeeding dangerously!
- **Ref:** `evals/metrics.py`.

### Q55. How do you know the LLM actually improved the experience over static search?
- **Short:** Natural multi-constraint utterances (*"spicy under ₹300 in 30m, no peanuts, veg"*, Hinglish, and multi-turn edits like *"swap for less spicy"* / *"actually make it Jain"*) collapse 5–8 UI filter clicks into one conversational turn while keeping 100% deterministic backend safety.
- **Follow-up:** How would you quantify that in production? A/B test time-to-checkout, cart completion rate, and constraint-safe order rate vs traditional filter UX.

### Q56. How do you test ETA calculation?
- **Short:** Pure unit tests verify zero distance, known Bengaluru coordinates (MG Road → Koramangala ~4.9 km), symmetry, ceiling rounding, `simulated=True`, and invalid input rejection.
- **Ref:** `backend/tests/unit/test_eta.py` (8 tests).

---

## Category 12: Deployment & Scalability (Q57–Q60)

### Q57. What happens when the LLM API is unavailable?
- **Short:** `GeminiProvider` / `GroqProvider` retry retryable errors (`429`/`503`) up to 4 times with exponential backoff, then raise structured `503 LLM_PROVIDER_ERROR` (rendered cleanly in chat UI). The REST Commerce API and `/mcp` server remain completely operational.
- **Ref:** `backend/app/agent/llm_provider.py`.

### Q58. What happens when the MCP server or PostgreSQL becomes unavailable?
- **Short:** If PostgreSQL drops, `/ready` immediately returns `503` so load balancers stop routing traffic, and SQLAlchemy `pool_pre_ping=True` automatically reconnects once DB recovers. Because Genie and `/mcp` share the same FastAPI backend, any outage surfaces cleanly via health checks.
- **Ref:** `backend/app/api/health.py`, `backend/app/db/session.py`.

### Q59. What are the system's current bottlenecks?
- **Short:** (1) `search_restaurants` loads candidate dishes into Python to evaluate per-user profile compatibility and Haversine distance (fine for 120 restaurants / 3,000 dishes — ~5ms — but won't scale to 500,000 restaurants), (2) LLM API latency (500–2,000ms per step) dominates end-to-end turn time, and (3) synchronous SQLAlchemy threadpool on a single Render free-tier instance.

### Q60. What would change at 100,000 concurrent users?
- **Short:** (1) PostGIS spatial indexes (`ST_DWithin`) + PostgreSQL GIN indexes on `dishes.allergens` and `pg_trgm` full-text search so filtering happens entirely in SQL, (2) async SQLAlchemy + PgBouncer connection pooling, (3) Redis for hot catalog caching, distributed rate limiting, and pub/sub SSE fan-out across multiple stateless uvicorn replicas, (4) OpenTelemetry tracing & Prometheus metrics, and (5) real payment/POS webhook sagas with idempotency keys.
