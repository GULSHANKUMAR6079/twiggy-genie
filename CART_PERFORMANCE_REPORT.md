# Twiggy Genie — Cart Performance, Concurrency & Interaction Quality Report

**Date:** 2026-12-26
**Scope:**
1. Optimistic Add-to-Cart and quantity-update responsiveness across all cart surfaces (`DiscoverView` inline menu `+ Add` / `− qty +` stepper, sticky cart summary, desktop sidebar, mobile header/drawer, `CartPanel` drawer, and dedicated `#cart` view).
2. Backend per-click `auth_tokens.last_used_at` write throttling (60-second interval).
3. Production PostgreSQL 16.16 concurrency serialization (`SELECT ... FOR UPDATE` per-user cart row locking + race-free first-time cart creation) and frontend `clearCart()` causal request draining.

**Verification Environments:**
- **Latency benchmark:** Local FastAPI + Vite dev stack measured via headless Chrome DevTools Protocol (`MutationObserver` + `requestAnimationFrame`) at `0 ms` localhost RTT and `300 ms` emulated RTT.
- **PostgreSQL 16.16 concurrency & E2E verification:** Official EDB portable `PostgreSQL 16.16` (`16.16-4`, SHA-256 `0E826C1A89861D42EBD2CBBB39A98A6EE500E5A4777851B28649351813A9DD96`, Authenticode `Valid`) bound exclusively to `127.0.0.1:5433/twiggy_isolated_test` (Alembic head `9c4e2a7f1b0d`, seeded with 120 restaurants & 3,000 dishes), plus live Chrome E2E under `280 ms` RTT against FastAPI backed by isolated PostgreSQL 16.16.
- **Production Safety:** Production Neon and Render were **never accessed or modified**. No real orders were placed. Nothing was committed, pushed, or deployed.

---

## 1. Executive Summary

- **Interaction responsiveness (`300 ms` RTT):** Click-to-visible-update dropped from **`324.9–329.7 ms` → `9.1–17.8 ms`** (**−94.6% to −97.2%**, single animation frame), and rapid 3× `+` clicks dropped **`0` clicks** (down from **`2/3` clicks dropped**) while coalescing into 2 HTTP requests.
- **Backend steady-state write reduction:** Throttling `auth_tokens.last_used_at` to `60s` cut commits per steady-state cart click from **`2` → `1`** (`0` `UPDATE auth_tokens` statements inside the window), while live PostgreSQL 16.16 tests confirm immediate `TOKEN_REVOKED` and `TOKEN_EXPIRED` rejection inside the throttle window.
- **PostgreSQL 16.16 concurrency hardening:** Pre-deployment PostgreSQL probes uncovered 5 real concurrency defects under `READ COMMITTED` (lost quantity updates, `uq_cart_dish` `UniqueViolation`, `cart.version` collisions + stale snapshots, and a `clear_cart` vs `update_cart_item` `DeadlockDetected` abort) plus a frontend `clearCart()` wire-ordering race. After implementing consistent per-user `SELECT ... FOR UPDATE` cart locking (`carts -> cart_items`) + `ON CONFLICT DO NOTHING` first-time cart creation on the backend and in-flight dish request draining in `CartMutationCoordinator.clearCart()` on the frontend, **all 6 barrier-synchronized PostgreSQL 16.16 concurrency probes, all 134 backend tests (`9/9` live PostgreSQL tests), all 44 frontend tests, and live Chrome E2E under `280 ms` RTT pass with `0` failures**.

---

## 2. Root Causes Identified

### A. Interaction Latency Root Causes (Phase 1)
1. **Network-Blocked UI & Button Lockout (~93% of perceived delay at `300 ms` RTT):** `DiscoverView.tsx` (`busyDishIds`) and `CartPanel.tsx` (global `busy`) waited for HTTP responses before calling `setCart()` and disabled controls during network flight, freezing feedback for `~325 ms` and dropping `2/3` rapid `+` clicks spaced `50 ms` apart.
2. **Redundant `UPDATE auth_tokens` + Extra `COMMIT` per Click:** `authenticate_bearer_token()` wrote `last_used_at` and committed on every authenticated request, causing `2` DB commits per cart click.
3. **Ruled Out by Measurement:** Every cart endpoint already returns full `CartOut` (`0` duplicate refetches), and `carts.user_id`, `cart_items.cart_id`, `(cart_id, dish_id)`, and `auth_tokens.token_hash` are already indexed.

### B. Concurrency Root Causes (Live PostgreSQL 16.16 Pre-Deployment Audit)
1. **Unlocked Per-User Cart Writes in `commerce_service.py`:** `add_to_cart`, `update_cart_item`, `set_cart_dish_quantity`, and `clear_cart` read `carts` without `SELECT ... FOR UPDATE` under PostgreSQL `READ COMMITTED`. Concurrent requests operated on stale snapshots, causing lost quantity increments (`3` instead of `7`), duplicate `INSERT` `UniqueViolation` on `uq_cart_dish`, duplicate `cart.version` values with partial item lists (breaking client monotonic reconciliation), and opposite lock acquisition order (`clear_cart`: `cart_items -> carts` vs `update_cart_item`: `carts -> cart_items`) producing PostgreSQL `40P01 DeadlockDetected`.
2. **Frontend `clearCart()` Wire-Ordering Race in `cartOptimistic.ts`:** `CartMutationCoordinator.clearCart()` previously dispatched `DELETE /api/cart` immediately without waiting for already-in-flight `POST`/`PATCH` requests. If `DELETE /api/cart` reached PostgreSQL before an older in-flight `POST`, the older `POST` could execute second on PostgreSQL and repopulate the server cart while the client displayed empty.

---

## 3. Before vs After Measurements

### A. Browser Click-to-Visible-Update Latency (Realistic `300 ms` Emulated RTT)

| Action (Dish `D0751`) | BEFORE Click→Paint | AFTER Click→Paint | Improvement | BEFORE API Latency | AFTER API Latency | Network Requests (Before → After) |
|---|---:|---:|---:|---:|---:|---:|
| `+ Add` (`0 → 1`, show stepper + sticky bar) | `329.7 ms` | **`17.8 ms`** | **−94.6% (18.5× faster)** | `307.76 ms` | `289.94 ms` | `1 → 1` |
| `+` increment (`1 → 2`) | `324.9 ms` | **`10.8 ms`** | **−96.7% (30.1× faster)** | `300.54 ms` | `300.52 ms` | `1 → 1` |
| Rapid 3× `+` clicks (`50 ms` apart, `2 → 5`) | **2/3 clicks DROPPED** (`settled=3`) | **0 clicks dropped** (`immediate="5"`, `settled=5`) | **100% input fidelity** | `[319.83 ms]` (1 req) | `[308.30, 310.45 ms]` (2 coalesced reqs) | `1 (broken) → 2` (coalesced from 3 clicks) |
| `−` decrement to `0` (restore `+ Add`) | `326.2 ms` | **`9.1 ms`** | **−97.2% (35.8× faster)** | `307.20 ms` | `323.99 ms` | `1 → 1` |

### B. Browser Click-to-Visible-Update Latency (Localhost `0 ms` RTT)

| Action (Dish `D0751`) | BEFORE Click→Paint | AFTER Click→Paint | Improvement | BEFORE API Latency | AFTER API Latency |
|---|---:|---:|---:|---:|---:|
| `+ Add` (`0 → 1`) | `56.2 ms` | **`14.0 ms`** | **−75.1%** | `27.98 ms` | `7.34 ms` |
| `+` increment (`1 → 2`) | `60.5 ms` | **`17.6 ms`** | **−70.9%** | `27.97 ms` | `19.65 ms` |
| Rapid 3× `+` (`50 ms` apart, `2 → 5`) | `0` dropped (immediate `"4"`, settled `5`) | `0` dropped (immediate `"5"`, settled `5`) | Immediate sync on 3rd click | `[24.74, 21.58, 24.61 ms]` | `[9.86, 11.69, 14.16 ms]` |
| `−` decrement to `0` (restore `+ Add`) | `40.1 ms` | **`11.4 ms`** | **−71.6%** | `23.11 ms` | `13.73 ms` |

### C. Backend Steady-State SQL & Commits (Auth Throttle Impact)

| Endpoint | BEFORE SQL / Commits / `UPDATE auth_tokens` | AFTER SQL / Commits / `UPDATE auth_tokens` | BEFORE Server Time | AFTER Server Time |
|---|---|---|---:|---:|
| `POST /api/cart/items` (`201`) | `6` SQL / `2` commits / `1` token update | **`5` SQL / `1` commit / `0` token updates** | `42.34 ms` | **`37.62 ms`** (−11.1%) |
| `PATCH /api/cart/items/{id}` (`qty=2`) | `5` SQL / `2` commits / `1` token update | **`4` SQL / `1` commit / `0` token updates** | `30.91 ms` | **`20.21 ms`** (−34.6%) |
| `PATCH /api/cart/items/{id}` (`qty=3`) | `5` SQL / `2` commits / `1` token update | **`4` SQL / `1` commit / `0` token updates** | `28.23 ms` | **`15.77 ms`** (−44.1%) |
| `DELETE /api/cart/items/{id}` (`200`) | `5` SQL / `2` commits / `1` token update | **`4` SQL / `1` commit / `0` token updates** | `26.95 ms` | **`18.53 ms`** (−31.2%) |

*(On PostgreSQL, steady-state `add_to_cart` and `update_cart_item` execute strictly **`1` commit** each with `0` `UPDATE auth_tokens` statements inside the 60s window.)*

### D. Barrier-Synchronized PostgreSQL 16.16 Concurrency Results (Before vs After Fix)

| Live PostgreSQL 16.16 Probe | BEFORE Concurrency Fix | AFTER Concurrency Fix | Status |
|---|---|---|---|
| **6 simultaneous `+1` `add_to_cart` onto `qty=1`** | **FAIL:** `actual_qty = 3` (4 updates lost), `versions = [3,4,4,4,4,4]` (`unique = 2`) | **PASS:** `actual_qty = 7`, `versions = [3,4,5,6,7,8]` (`unique = 6`), `errors = []` | **FIXED** |
| **2 simultaneous inserts of `D0001` into empty cart** | **FAIL:** `UniqueViolation (uq_cart_dish)` crash, `actual_qty = 1` | **PASS:** `actual_qty = 2`, `versions = [2, 3]`, `0` errors | **FIXED** |
| **2 concurrent distinct-dish adds (`D0001` + `D0005`)** | **FAIL:** both returned `version = 2` with partial snapshots (`["D0001"]` / `["D0005"]`) | **PASS:** `version = 2 (["D0005"])`, `version = 3 (["D0001","D0005"])`, strictly distinct versions & coherent snapshot | **FIXED** |
| **Concurrent `PATCH (D0001→3)` + `ADD (D0005)`** | **FAIL:** both returned `version = 3` (`add` had stale `D0001: 1`) | **PASS:** `version = 3 ({D0001: 3})`, `version = 4 ({D0001: 3, D0005: 1})`, coherent highest-version snapshot | **FIXED** |
| **Concurrent `clear_cart` vs `update_cart_item`** | **FAIL:** `40P01 DeadlockDetected` aborted `clear_cart`; DB left with `item_count = 4` | **PASS:** `0` deadlocks across probe + 3 repeated trials; `patch v3` → `clear v4` (or clean `404 CART_ITEM_NOT_FOUND`), DB always empty (`item_count = 0`) | **FIXED** |
| **6 concurrent first-time cart creations (no `carts` row)** | Unprotected `INSERT` race (`carts_user_id_key`) | **PASS:** `0` `UniqueViolation`, strictly `1` `Cart` row in PostgreSQL, all 4 concurrent `add_to_cart` calls preserved (`qty = 4`) | **VERIFIED** |
| **Auth throttle + immediate revocation/expiry on PG 16** | — | **PASS:** `1` first-use `UPDATE`, `0` inside 60s (REST + MCP), `1` after 65s; immediate `TOKEN_REVOKED` & `TOKEN_EXPIRED` inside 60s window | **VERIFIED** |

---

## 4. Exact Changes Made

### Backend
1. **`backend/app/services/commerce_service.py` (Fix 1 — PostgreSQL Cart Serialization):**
   - Added `_is_postgresql(db)` and `_ensure_cart_row_exists(db, user_id)` using dialect-native `INSERT ... ON CONFLICT (user_id) DO NOTHING` (`pg_insert` / `sqlite_insert`) + `db.flush()` without introducing an extra `db.commit()` inside the lock.
   - Upgraded `_load_or_create_cart(db, user, *, for_update=False, load_item_restaurants=False)`: when `for_update=True` on PostgreSQL, acquires `SELECT carts.id FROM carts WHERE user_id = :uid FOR UPDATE` **FIRST** (before reading `cart_items`), then loads the eager cart graph in a fresh post-lock `READ COMMITTED` snapshot with `.execution_options(populate_existing=True)` so PostgreSQL `EvalPlanQual` can never return stale `cart_items`.
   - Applied consistent `for_update=True` lock acquisition (`carts -> cart_items` strict lock order) across `add_to_cart`, `update_cart_item`, `set_cart_dish_quantity`, `clear_cart`, and `place_order` (locking `order_confirmations -> carts -> cart_items` — strictly acyclic, deadlock-free).
   - Preserved `403 CART_OWNERSHIP_VIOLATION` vs `404 CART_ITEM_NOT_FOUND` distinction in `update_cart_item` and preserved SQLite compatibility for unit tests.
2. **`backend/app/services/auth_service.py` (Auth Write Throttling):**
   - Added `TOKEN_LAST_USED_UPDATE_INTERVAL_SECONDS = 60` and `_should_refresh_last_used()`.
   - Both `authenticate_bearer_token()` and `authenticate_bearer_token_user_id()` write `last_used_at` immediately on first use and throttle repeat writes to 60s while checking `revoked_at` and `expires_at` on every single request.

### Frontend
3. **`frontend/src/cartOptimistic.ts` (Optimistic UI + Fix 2 — Causal Clear Cart Draining):**
   - Pure integer-paise optimistic cart projection (`deriveDisplayCart`), `canOptimisticallyAddDish` guardrail gate, per-dish coalescing `CartMutationCoordinator`, and monotonic `cart.version` guard.
   - Tracks every actual dispatched dish HTTP promise via `trackDishRequest()` (`inFlightDishRequests`).
   - `clearCart()` immediately emits optimistic empty cart, snapshots all prior `inFlightDishRequests` and `prevClear`, cancels queued follow-up dish loops from earlier generations, coalesces rapid duplicate clear clicks (when no dish mutation intervened), waits for all earlier in-flight requests to settle **before** dispatching `DELETE /api/cart`, and reconciles cleanly to the true authoritative `confirmedCart` if `DELETE` fails (even when an earlier in-flight `POST` succeeded right before `DELETE` failed).
   - `drainDishQueue()` and `addDishDirect()` wait behind `activeClearCount > 0 && clearTail` so newer dish mutations can never overtake a pending `clearCart()`.
   - Tracks `resetGeneration` on logout so late responses never corrupt post-logout state or counters.
4. **`frontend/src/App.tsx`, `frontend/src/components/DiscoverView.tsx`, `frontend/src/components/CartPanel.tsx`:**
   - Wired single ref-backed `CartMutationCoordinator` across all surfaces, removed blocking `busyDishIds`/`busy` lockouts for optimistic clicks, keyed `CartPanel` rows by `item.dish_id`, and disabled `Preview & Confirm Checkout` (`Syncing cart…`) while `isCartSyncing` is true.

### Regression Tests Added
5. **`backend/tests/integration/test_postgres_transactions.py` (+2 live PostgreSQL tests; 9 total):**
   - `test_pg_auth_token_throttling_revocation_and_expiration`
   - `test_pg_concurrent_cart_mutations_serialized_no_lost_updates_or_deadlocks` (covers all 6 PostgreSQL concurrency scenarios: 6× `+1`, 2× empty-cart same dish, distinct dishes, `PATCH`+`ADD`, 3× `clear` vs `update`, and 6× concurrent first-time cart creation).
6. **`backend/tests/integration/test_phase1_db_optimizations.py` (+1 test; 6 total):**
   - `test_auth_throttles_last_used_at_writes_without_weakening_revocation`
7. **`frontend/tests/cartOptimistic.test.ts` (New — 13 tests total):**
   - Covers immediate optimistic updates, server reconciliation, failure rollback, rapid `+` coalescing, double-click `+ Add` duplicate prevention, `+ Add`→`−` cancellation, concurrent multi-dish out-of-order responses, guardrail non-optimistic enforcement, multi-surface sync, `POST`-in-flight + `clearCart` draining, strict `POST1 → DELETE → POST2` causal ordering, failed `DELETE` reconciliation after earlier `POST` succeeded, and rapid multiple `clearCart` safety.

---

## 5. Complete Verification Results

| Verification Check | Exact Command / Scope | Exact Result |
|---|---|---|
| **Barrier-Synchronized PG 16.16 Concurrency Probes** | `verify_pg16_cart_and_auth.py` on isolated PG 16.16 (`127.0.0.1:5433/twiggy_isolated_test`) | **`ALL_PROBES_PASSED=True`** (`6/6` probe suites passed, exit `0`) |
| **Complete Backend Suite (Live PG 16.16)** | `TEST_POSTGRES_URL=<isolated_pg16> pytest backend/tests -vv -rs` | **`134 passed, 0 failed, 0 skipped`** (`35.99s`; includes `9/9` live PG 16.16 tests in `test_postgres_transactions.py`) |
| **Backend Ruff Lint** | `ruff check backend/app backend/tests` | **`All checks passed!`** (exit `0`) |
| **Frontend Test Suite** | `cd frontend; npm test` | **`44 passed, 0 failed, 0 skipped`** (6 suites, `612 ms`) |
| **Frontend Production Build** | `cd frontend; npm run build` (`tsc -b && vite build`) | **PASS** (`1592` modules, built in `3.27s`, exit `0`) |
| **Live Chrome E2E on Isolated PG 16.16 (`280 ms` RTT)** | Allergen rejection (`R031`/`D0751`), `+ Add` (`19.5 ms`) + rapid 3× `+` (`pg16_settled_qty: 4`), live HTTP `500` rollback (`5 → 4`, `previewDisabledWhileSyncing: true`), paused `POST` + `Clear Cart` (`premature_delete_count: 0`, `delete_method_after_post_settled: "DELETE"`, `pg16_final_item_count: 0`) | **PASS** (exit `0`) |
| **Frozen Audit & Dataset Integrity (`9 / 9`)** | SHA-256 verification of `audit/*` and `data/raw/*` | **UNCHANGED (`0` mismatches)** |
| **Secret & Local Path Scan** | Regex scan across all modified/new files | **`0` hits** |
| **Temporary Cluster & Dev Server Cleanup** | Stopped `postgres.exe`, `uvicorn`, `vite`; deleted `%TEMP%\twiggy_pg16_order_audit` | **VERIFIED CLEAN** (`0` processes, ports `5433`/`8000`/`5173` closed) |

---

## 6. Remaining Limitations

1. **Initial Menu Fetch & Restaurant Search RTT:** Cold starts on Render free tier and Render ↔ Neon geographic RTT still govern `GET /api/restaurants` and `GET /api/restaurants/{id}/menu`; cart mutations once a menu is open are now instant (`~9–19.5 ms`) independent of RTT.
2. **Checkout Preview & Order Placement:** Intentionally remain strictly synchronous and server-authoritative; `Preview & Confirm Checkout` waits briefly (`Syncing cart…`) while optimistic cart mutations finish synchronizing so preview snapshots always match committed PostgreSQL state.
3. **Cross-Tab / Multi-Device Concurrent Edits:** Backend PostgreSQL serialization (`SELECT ... FOR UPDATE`) prevents database corruption, lost updates, and deadlocks even across multiple browser tabs or concurrent MCP + web sessions. Within a single tab, state updates immediately via `CartMutationCoordinator` and SSE `cart_update`; a separate idle tab refreshes on focus/reload or next mutation response.
4. **Test Harness Split:** In `pytest`, the 9 tests in `test_postgres_transactions.py` run directly on live PostgreSQL 16.16 (covering migrations, row locking, order numbers, auth throttling/revocation/expiry, and all 6 concurrent cart mutation scenarios), while the remaining 125 tests run on isolated per-module SQLite fixtures (`conftest.py`).
