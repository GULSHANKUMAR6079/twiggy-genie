# Twiggy Genie â€” Performance Optimization Phase 1 Report

**Date (UTC):** `2026-12-26`
**Phase Objective:** Reduce sequential PostgreSQL network round-trips, eliminate N+1 and duplicate queries, eliminate redundant connection checkouts (`pool_pre_ping`), and stop holding DB sessions/transactions open across SSE streaming & LLM waits â€” with zero schema, API, MCP, or guardrail regressions.
**Benchmark Environment:** Isolated local portable PostgreSQL `16.16` (official EDB Windows x64 ZIP, SHA-256 verified) bound strictly to `127.0.0.1:5433/twiggy_isolated_test`, seeded with the official `120` restaurants / `3,000` dishes dataset. Production Neon was **never accessed**. Temporary PG 16 cluster was stopped and destroyed after verification.

---

## 1. Files Changed

### Application Code Modified (7 files)
1. `backend/app/services/commerce_service.py`
2. `backend/app/services/auth_service.py`
3. `backend/app/mcp/tools.py`
4. `backend/app/mcp/server.py`
5. `backend/app/agent/orchestrator.py`
6. `backend/app/api/chat.py`
7. `backend/app/db/session.py`

### Tests Added (1 file)
8. `backend/tests/integration/test_phase1_db_optimizations.py`

### Documentation Added (1 file)
9. `PERFORMANCE_PHASE1_REPORT.md`

*(Zero frontend source files, zero database migrations, zero API/MCP response schemas, and zero frozen audit artifacts were modified.)*

---

## 2. Exact Changes Made

| Area | File(s) & Function(s) | Exact Optimization Implemented |
|---|---|---|
| **1. Duplicate `get_menu` query removed** | `backend/app/services/commerce_service.py` (`_restaurant_to_summary`, `get_restaurant`, `get_menu`) | Extracted pure helper `_restaurant_to_summary(rest, user)`. `get_menu()` now loads `Restaurant + joinedload(Restaurant.dishes)` **once** and passes the already-loaded `rest` to `_restaurant_to_summary()` instead of calling `get_restaurant()` and re-running the identical joined query. |
| **2. `list_orders` N+1 & redundant order reloads eliminated** | `backend/app/services/commerce_service.py` (`_apply_pending_transitions`, `advance_order_lifecycle`, `list_orders`, `get_order`, `place_order`, `cancel_order`) | Extracted `_apply_pending_transitions(order, current_time) -> bool` that stages validated transitions and appends `OrderStatusEvent` instances directly to the already-loaded `order.events`. `list_orders()` now runs **1** eager `SELECT` across all user orders, performs at most **1 batched `db.commit()`** if any order transitioned, and runs **0** per-order `_load_order_owned()` re-queries (`N+1` eliminated). `get_order()`, `place_order()`, and `cancel_order()` likewise serialize directly from the in-memory graph when `expire_on_commit=False` (falling back safely if `expire_on_commit=True`). |
| **3. `stream_message` & `send_message` consolidated & zero-open-connection SSE** | `backend/app/agent/orchestrator.py` (`PreparedAgentTurn`, `prepare_agent_turn`, `persist_agent_turn_result`, `stream_agent_turn_prepared`, `run_agent_turn_prepared`) & `backend/app/api/chat.py` (`stream_message`, `send_message`) | Converted `stream_message` pre-stream setup to execute off the asyncio event loop on FastAPI's worker threadpool, reusing the already-authenticated `user` and request `db` from `Depends(get_current_user)` / `Depends(get_db)` (removing 2 redundant `load_user_full()` calls, 1 redundant `load_conversation_owned()` call, `check_db`, and `db.refresh()`). Reads `live_cart` inside the same pre-LLM transaction before `db.commit()`, then calls **`db.close()` immediately before returning `EventSourceResponse`**, releasing the pooled connection so **zero DB connections or transactions stay open during LLM/SSE waits**. Persists `assistant_msg` + `conversation.state_json` in a short-lived `SessionLocal()` via `asyncio.to_thread` using a direct `INSERT` + `UPDATE` (no `SELECT conversations` or `db.refresh`). Preserves 100% backward compatibility for direct `stream_agent_turn` / `run_agent_turn` callers. |
| **4. Cart mutations: eliminated `db.expire_all()` & post-commit reloads** | `backend/app/services/commerce_service.py` (`add_to_cart`, `update_cart_item`, `set_cart_dish_quantity`, `clear_cart`) & `backend/app/mcp/tools.py` (`exec_add_to_cart`) | Attached `cart.restaurant` and newly added `CartItem(id=new_uuid(), dish=dish)` directly to `cart.items`, used `set_committed_value(cart, "items", [])` on bulk clear, eagerly loaded `Cart.restaurant` and `Cart.items` inside `update_cart_item` (removing the redundant `remaining` SELECT), and added `set_cart_dish_quantity` so MCP `action="set"` / `"remove"` loads the cart once instead of calling `get_cart` + `update_cart_item`. Removed `db.expire_all()` + post-commit `_load_or_create_cart()` reload (saving a 2nd `pool_pre_ping` checkout + `SELECT users` + `SELECT carts` on every cart write). `add_to_cart(..., replace_cart=True)` now validates dish safety *before* clearing the cart atomically inside the same transaction. |
| **5. Auth & `/mcp` checkout reduction (preserving `last_used_at` semantics)** | `backend/app/services/auth_service.py` (`authenticate_bearer_token`, `authenticate_bearer_token_user_id`) & `backend/app/mcp/server.py` (`MCPBearerAuthMiddleware`) | `authenticate_bearer_token` now eager-loads `AuthToken.user` (`profile`, `addresses`, `preferences`) in the same `SELECT` before updating `last_used_at` and committing â€” eliminating a 2nd connection checkout (`pool_pre_ping` `SELECT 1`) and 2nd `SELECT users` while preserving **100% identical `last_used_at` update behavior**. `MCPBearerAuthMiddleware` now runs lightweight `authenticate_bearer_token_user_id` (1 `SELECT` outerjoin + `UPDATE last_used_at` + `COMMIT`) inside `asyncio.to_thread` so `/mcp` auth never blocks the async event loop or needlessly hydrates 4 tables before `_run_tool`. |
| **6. Safe PostgreSQL pool recycling** | `backend/app/db/session.py` (`build_engine`) | Kept `pool_pre_ping=True` fully enabled (never blindly disabled); added `pool_recycle=240` for PostgreSQL connections (proactively recycling connections below Neon's 5-minute scale-to-zero idle close window). |

---

## 3. Before / After SQL, Checkout, Pre-Ping & PostgreSQL Round-Trip Counts

All counts were captured directly on live **PostgreSQL 16.16** (`127.0.0.1:5433/twiggy_isolated_test`, 120 restaurants / 3,000 dishes) using SQLAlchemy `before_cursor_execute`, `commit`, `checkout`, and instrumented `dialect.do_ping` (`SELECT 1`) hooks (`N = 10` warm iterations after `2` warmups; `N = 5` for full HTTP SSE):

| Operation | SQL Stmts (Before â†’ After) | Pool Checkouts (Before â†’ After) | `pool_pre_ping` `SELECT 1` (Before â†’ After) | Commits (Before â†’ After) | **Total PG Round-Trips** (`SQL + pre_ping + COMMIT`) | **RTT Delta** |
|---|---:|---:|---:|---:|---:|---:|
| **`api_stream_message_0tool_sse`** *(full FastAPI SSE)* | `13 â†’ 7` | **`6 â†’ 3`** | **`6 â†’ 3`** | `3 â†’ 3` | **`22 â†’ 13`** | **`-40.9%` (`-9`)** |
| **`rest_list_orders_5`** *(5 orders, 0 due transitions)* | **`7 â†’ 2`** | `1 â†’ 1` | `1 â†’ 1` | `0 â†’ 0` | **`8 â†’ 3`** | **`-62.5%` (`-5`)** |
| **`mcp_add_to_cart_remove`** | **`9 â†’ 4`** | **`2 â†’ 1`** | **`2 â†’ 1`** | `1 â†’ 1` | **`12 â†’ 6`** | **`-50.0%` (`-6`)** |
| **`mcp_add_to_cart_set`** | **`8 â†’ 4`** | **`2 â†’ 1`** | **`2 â†’ 1`** | `1 â†’ 1` | **`11 â†’ 6`** | **`-45.5%` (`-5`)** |
| **`rest_update_cart_item`** | **`7 â†’ 4`** | **`2 â†’ 1`** | **`2 â†’ 1`** | `1 â†’ 1` | **`10 â†’ 6`** | **`-40.0%` (`-4`)** |
| **`mcp_add_to_cart_add`** | **`7 â†’ 5`** | **`2 â†’ 1`** | **`2 â†’ 1`** | `1 â†’ 1` | **`10 â†’ 7`** | **`-30.0%` (`-3`)** |
| **`auth_bearer_token`** *â€ * | `2 â†’ 1` *(3 â†’ 2)* | **`2 â†’ 1`** | **`2 â†’ 1`** | `1 â†’ 1` | **`5 â†’ 3`** *(6 â†’ 4)* | **`-40.0%` (`-33.3%`)** |
| **`mcp_get_menu`** | **`3 â†’ 2`** | `1 â†’ 1` | `1 â†’ 1` | `0 â†’ 0` | **`4 â†’ 3`** | **`-25.0%` (`-1`)** |
| **`rest_get_order_no_transition`** | **`3 â†’ 2`** | `1 â†’ 1` | `1 â†’ 1` | `0 â†’ 0` | **`4 â†’ 3`** | **`-25.0%` (`-1`)** |
| **`mcp_5tool_chain`** *(searchâ†’menuâ†’addâ†’viewâ†’preview)* | **`17 â†’ 14`** | **`6 â†’ 5`** | **`6 â†’ 5`** | `2 â†’ 2` | **`25 â†’ 21`** | **`-16.0%` (`-4`)** |
| **`mcp_search_restaurants`** | `2 â†’ 2` | `1 â†’ 1` | `1 â†’ 1` | `0 â†’ 0` | `3 â†’ 3` | `0.0%` |
| **`mcp_view_cart`** | `2 â†’ 2` | `1 â†’ 1` | `1 â†’ 1` | `0 â†’ 0` | `3 â†’ 3` | `0.0%` |
| **`mcp_preview_order`** | `3 â†’ 3` | `1 â†’ 1` | `1 â†’ 1` | `1 â†’ 1` | `5 â†’ 5` | `0.0%` |

*\*â€  Note on `auth_bearer_token` tight-loop count:* In rapid `2 ms` iterations on Windows (~15.6 ms clock tick), consecutive calls share the same `datetime.now(UTC)` value so SQLAlchemy dirty-checking skips the no-op `UPDATE` (`2â†’1` SQL, `5â†’3` RTTs). On distinct wall-clock requests (`>16 ms` apart, as observed inside `api_stream_message_0tool_sse`), `UPDATE auth_tokens SET last_used_at` runs normally (`3â†’2` SQL, `6â†’4` RTTs, **`-33.3%`**).

### Live SSE Pool-Pinning Proof (`engine.pool.checkedout()` During LLM Wait)
- **Before Phase 1:** `pool_checkedout_during_llm_wait = [2]` (BOTH the FastAPI `get_db` session AND `event_generator`'s `SessionLocal()` were held checked out during the entire multi-second LLM wait!).
- **After Phase 1:** **`pool_checkedout_during_llm_wait = [0]`** (**zero** pooled connections and **zero** database transactions held open during LLM/SSE streaming!).

---

## 4. Before / After Benchmark Results (Live Local PG 16.16 + Modeled Remote Render â†’ Neon Impact)

| Operation | Local PG16 Wall `p50` (Before â†’ After) | Local PG16 DB Exec Avg (Before â†’ After) | Modeled Render â†’ Neon Wait @ `150 ms` RTT (Before â†’ After) |
|---|---:|---:|---:|
| **`api_stream_message_0tool_sse`** | `21.24 ms â†’ 12.48 ms` (**`-41.2%`**) | `7.50 ms â†’ 3.46 ms` (**`-53.9%`**) | `3,300 ms â†’ 1,950 ms` (**`-1,350 ms`**) |
| **`rest_list_orders_5`** | `7.09 ms â†’ 2.35 ms` (**`-66.9%`**) | `3.81 ms â†’ 1.11 ms` (**`-70.9%`**) | `1,200 ms â†’ 450 ms` (**`-750 ms`**) |
| **`mcp_add_to_cart_remove`** | `7.54 ms â†’ 2.60 ms` (**`-65.5%`**) | `3.78 ms â†’ 0.85 ms` (**`-77.5%`**) | `1,800 ms â†’ 900 ms` (**`-900 ms`**) |
| **`mcp_add_to_cart_set`** | `7.63 ms â†’ 3.23 ms` (**`-57.7%`**) | `3.57 ms â†’ 1.07 ms` (**`-70.0%`**) | `1,650 ms â†’ 900 ms` (**`-750 ms`**) |
| **`mcp_add_to_cart_add`** | `6.25 ms â†’ 3.70 ms` (**`-40.8%`**) | `3.00 ms â†’ 1.41 ms` (**`-53.0%`**) | `1,500 ms â†’ 1,050 ms` (**`-450 ms`**) |
| **`rest_update_cart_item`** | `5.89 ms â†’ 3.99 ms` (**`-32.3%`**) | `2.77 ms â†’ 1.75 ms` (**`-36.8%`**) | `1,500 ms â†’ 900 ms` (**`-600 ms`**) |
| **`mcp_get_menu`** | `5.21 ms â†’ 4.12 ms` (**`-20.9%`**) | `1.59 ms â†’ 1.12 ms` (**`-29.6%`**) | `600 ms â†’ 450 ms` (**`-150 ms`**) |
| **`rest_get_order_no_transition`** | `3.21 ms â†’ 2.11 ms` (**`-34.3%`**) | `1.73 ms â†’ 1.09 ms` (**`-37.0%`**) | `600 ms â†’ 450 ms` (**`-150 ms`**) |
| **`mcp_5tool_chain`** | `49.16 ms â†’ 45.76 ms` (**`-6.9%`**) | `9.66 ms â†’ 8.21 ms` (**`-15.0%`**) | `3,750 ms â†’ 3,150 ms` (**`-600 ms`**) |
| **Composite SSE Turn + 5 MCP Tools** | `70.40 ms â†’ 58.24 ms` (**`-17.3%`**) | `17.16 ms â†’ 11.67 ms` (**`-32.0%`**) | **`7,050 ms â†’ 5,100 ms` (`-1,950 ms`, `-27.7%`)** |

*(Note: On local loopback PG 16, network RTT is `< 0.3 ms`, so `mcp_5tool_chain` wall time is dominated by Python ORM hydration of 20 restaurants / 500 dishes inside `search_restaurants` (`~30 ms`). Over remote Render â†’ Neon TLS (`~150â€“200 ms` RTT), every eliminated round-trip saves `150â€“200 ms`, giving **`-1,950 to -2,600 ms`** saved on a 5-tool SSE turn and **`-750 to -1,000 ms`** saved on `list_orders` and cart updates!)*

---

## 5. Verification & Test Results

| Verification Check | Exact Command | Result | Exit Code |
|---|---|---|---:|
| **Ruff Linting** | `d:\Twiggy\.venv\Scripts\ruff.exe check d:\Twiggy\backend\app d:\Twiggy\backend\tests` | `All checks passed!` | `0` |
| **Complete Backend Regression Suite (incl. Live PG 16)** | `$env:DATABASE_URL='sqlite:///:memory:'; $env:TEST_POSTGRES_URL=<isolated_pg16>; pytest backend/tests -v -rs` | **`114 passed, 0 failed, 0 skipped`** in `24.99s` (includes 5 new Phase 1 regression tests + 5 live PG 16 tests) | `0` |
| **Standalone PostgreSQL 16 Integration Suite** | `$env:DATABASE_URL='sqlite:///:memory:'; $env:TEST_POSTGRES_URL=<isolated_pg16>; pytest backend/tests/integration/test_postgres_transactions.py -vv -rs` | **`5 passed, 0 failed, 0 skipped`** in **`1.98s`** (down from `3.23s` pre-Phase 1) | `0` |
| **Frontend Regression Tests** | `cd frontend; npm test` | **`12 passed, 0 failed`** (`790.4 ms`) | `0` |
| **Frontend TypeScript + Production Build** | `cd frontend; npm run build` (`tsc -b && vite build`) | **`âœ“ built in 4.68s`** (`1589 modules transformed`) | `0` |
| **Frozen Audit Artifact Integrity (9 / 9)** | SHA-256 comparison against frozen baseline | **`ALL_9_FROZEN_MATCH=True`** | `0` |
| **Temporary PG 16 Cleanup** | `pg_ctl -m fast stop` + `Remove-Item -Recurse -Force` | `POSTGRES_PROCS=0`, `PORT_5433=0`, `DIR_EXISTS=False` | `0` |

---

## 6. Remaining Bottlenecks & Deferred Architectural Items

The following items were **intentionally not implemented in Phase 1** (either outside Phase 1 scope or requiring separate carefully tested phases):

1. **Per-Step LLM Client Re-Instantiation (`~245 ms/step` locally; `1â€“2.5s/turn`):** `GeminiProvider._call_sdk()` and `GroqProvider.generate()` still construct fresh clients per LLM step (Phase 2: singleton `genai.Client` with `client.aio` + shared `httpx.AsyncClient`).
2. **LLM Tool Payload Bloat & Zero-Result Search Loops (`23k` avg input tokens, `13/40` multi-search turns):** `search_restaurants` (`~24.7 KB` / `~6.2k tok`) and `get_menu` (`~11 KB` / `~2.7k tok`) still dominate LLM prefill latency and trigger Groq's `8,000 TPM` limit (Phase 2).
3. **Fake Post-Hoc SSE Chunking & Frontend 4â€“6 REST Post-Stream Fan-Out:** `orchestrator.py` still awaits the full final LLM response before emitting 48-char chunks, and `frontend/src/App.tsx:251-269` still fires 4â€“6 REST reloads after every turn (`33+` PG RTTs) even though `done` already returns canonical data (Phase 2).
4. **Per-Tool `load_user_full()` & `pool_pre_ping` Across 5 Separate MCP Tool Calls (`21` RTTs remaining in `mcp_5tool_chain`):**
   - *Why NOT collapsed in Phase 1:* Sharing one SQLAlchemy `Session` across LLM awaits would hold connections open for 10â€“75s (violating connection-release safety); caching `UserProfile` across LLM steps inside a turn risks serving stale allergen/diet constraints if the user calls `PATCH /api/users/me` mid-conversation; disabling `pool_pre_ping` blindly risks stale-socket errors after Neon's 5-minute scale-to-zero drop.
   - *Safe future option:* Render â†” Neon region co-location (`150â€“200 ms â†’ 10â€“30 ms` per RTT) reduces those remaining `21` RTTs from `~3,150 ms` to **`~210â€“630 ms`** with zero correctness risk!
5. **`auth_tokens.last_used_at` Write Debouncing:** Preserved exact per-request `last_used_at` updates in Phase 1 per requirements. A future separately-tested phase could throttle `last_used_at` writes (e.g., update only if `NULL` or `> 5 min` stale), saving 1 `UPDATE` + 1 `COMMIT` (`-2` PG RTTs) on every read-only request while keeping `revoked_at` and `expires_at` checks 100% real-time.
6. **SQL Pushdown for `search_restaurants`:** Currently hydrates all dishes of city restaurants (`~500` dishes/city, `30 ms` local CPU) and filters in Python; pushing veg/Jain/price/spice filters into SQL belongs to a dedicated phase with strict parity tests against `policy_engine.py`.

---

## 7. Security & Correctness Verification

- **No shared Sessions across async tasks:** Verified â€” `stream_message` closes its request `db` before `event_generator` starts; each MCP tool runs in its own `SessionLocal()` inside `asyncio.to_thread`; post-turn assistant persistence runs in its own short-lived `SessionLocal()` inside `asyncio.to_thread`.
- **Zero open transactions across SSE streaming:** Verified live on PostgreSQL 16.16 (`pool_checkedout_during_llm_wait = [0]`) and enforced by regression test `test_stream_message_releases_db_connection_before_llm_and_checks_ownership`.
- **Transaction atomicity, `SELECT ... FOR UPDATE`, & confirmation invariants:** Verified live on PostgreSQL 16.16 via all 5 tests in `test_postgres_transactions.py` (`6`-thread concurrent race on one `confirmation_id` â†’ strictly `1` order + `5` conflicts; expired/replayed/cross-user/cart-modified confirmations rejected cleanly).
- **`replace_cart=True` safety strengthened:** Validated dish/diet/allergen compatibility *before* clearing the cart; regression test confirms a policy-violating dish with `replace_cart=True` leaves the existing cart intact.
- **Authentication & per-user isolation:** `last_used_at` update semantics preserved; cross-user cart item updates (`403`), cross-user confirmation usage (`403`), cross-user order track/cancel (`403`), and cross-user SSE stream attempts (`403` before streaming begins) all verified passing.
- **`pool_pre_ping` preserved:** Kept `pool_pre_ping=True`; added `pool_recycle=240` for PostgreSQL only.
- **Zero schema changes & zero guardrail weakening:** All REST & MCP Pydantic schemas unchanged; all `114` backend tests and `12` frontend tests pass.
- **Zero production Neon access, zero real orders placed, zero commits/pushes.**
