# Twiggy Genie — Order Number PostgreSQL Defect Remediation & Verification Report

**Verification Date (UTC):** `2026-12-26`  
**Reference Audit:** `ORDER_NUMBER_POSTGRESQL_VERIFICATION.md`  
**PostgreSQL Engine Verified:** `PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit` (Official EDB package `16.16-4`, SHA-256 & Authenticode verified, bound exclusively to `127.0.0.1:5433/twiggy_isolated_test`)  
**Production Neon / Render Accessed:** **NO**  
**Committed / Pushed / Deployed:** **NO**

---

## Final Verdict

# **PASS**

All 3 defects identified in `ORDER_NUMBER_POSTGRESQL_VERIFICATION.md` have been remediated, verified directly against an isolated live PostgreSQL 16.16 instance, covered by automated PostgreSQL and SQLite regression tests, and validated across the full backend test suite (`131/131`), frontend test suite (`31/31`), Ruff linting, frontend production build, frozen audit artifact checks (`9/9`), and secret scan (`0` hits). The temporary PostgreSQL 16.16 cluster has been stopped and completely removed.

---

## 1. Exact Fixes Applied

### Fix 1 — Strict PostgreSQL & SQLite Order-Number Collision Detection
- **File:** `backend/app/services/commerce_service.py` (`_is_order_number_conflict`)
- **Change:** Replaced loose `"order_number" in msg` substring matching with strict database-native error discrimination:
  - **PostgreSQL (`psycopg`):** Returns `True` **only** when `exc.orig.sqlstate == "23505"` (`UniqueViolation`) **and** `exc.orig.diag.constraint_name == "uq_orders_order_number"`. Explicitly rejects `NotNullViolation` (`23502`), `ForeignKeyViolation` (`23503`), `CheckViolation` (`23514`), and unrelated unique constraints (`orders_confirmation_id_key`).
  - **SQLite:** Matches strictly `"unique constraint failed: orders.order_number"` (never matches `NOT NULL`, `FOREIGN KEY`, `CHECK`, or `orders.confirmation_id` errors).

### Fix 2 — Accurate Integrity Error Classification Without Retrying Unrelated Errors
- **File:** `backend/app/services/commerce_service.py` (`_is_confirmation_duplicate_conflict`, `_insert_order_with_unique_number`, `place_order`)
- **Change:** Added `_is_confirmation_duplicate_conflict()` checking `sqlstate == "23505" and diag.constraint_name == "orders_confirmation_id_key"` (or SQLite `"unique constraint failed: orders.confirmation_id"`). Updated both `_insert_order_with_unique_number()` and `place_order()`'s final `db.commit()` handler so:
  - `uq_orders_order_number` (`23505`): retries cleanly via the nested `SAVEPOINT` (`db.begin_nested()`).
  - `orders_confirmation_id_key` (`23505`): never retries (`attempts = 1`), rolls back, returns **`409 ConflictError(code="DUPLICATE_ORDER_PREVENTED")`**.
  - All other integrity errors (`NotNullViolation` `23502`, `ForeignKeyViolation` `23503`, `CheckViolation` `23514`, etc.): never retry (`attempts = 1`), roll back completely (preserving confirmation unconsumed state and cart contents), and return **`500 AppError(code="ORDER_PERSISTENCE_ERROR")`**.

### Fix 3 — Removal of Redundant Non-Unique Index `ix_orders_order_number`
- **Files:**
  - `backend/app/models/entities.py` (`Order.order_number`): removed `index=True` while preserving `UniqueConstraint("order_number", name="uq_orders_order_number")` in `Order.__table_args__`.
  - `backend/migrations/versions/9c4e2a7f1b0d_add_order_number.py` (`upgrade`, `downgrade`): removed the redundant `batch_op.create_index("ix_orders_order_number", ...)` and `batch_op.drop_index("ix_orders_order_number")` while keeping `NOT NULL` and `uq_orders_order_number` intact (no additional migration file created since `9c4e2a7f1b0d` has not been applied to Neon).

### Regression Tests Added
- `backend/tests/integration/test_order_numbers_and_experience.py`:
  - `test_collision_predicate_and_integrity_error_classification_never_retry_unrelated`
  - `test_sqlite_savepoint_collision_retry_and_exhaustion_rollback`
  - Updated `test_alembic_order_number_migration_backfills_existing_orders_and_preserves_uuids` to assert `ix_orders_order_number` is absent in `PRAGMA index_list('orders')`.
- `backend/tests/integration/test_postgres_transactions.py`:
  - `test_pg_single_index_genuine_collision_retry_exhaustion_and_error_classification` (live PostgreSQL 16.16 verification of single index, barrier-synchronized `uq_orders_order_number` SAVEPOINT retry, retry exhaustion rollback + recovery, real `23502` `NotNullViolation`, real `23514` `CheckViolation`, real `23503` `ForeignKeyViolation`, and real `23505` `orders_confirmation_id_key`).

---

## 2. Live PostgreSQL 16.16 Before vs. After Evidence

| Audit Item | Before Fix (`ORDER_NUMBER_POSTGRESQL_VERIFICATION.md`) | After Fix (Live PostgreSQL 16.16) | Status |
|---|---|---|---|
| **Indexes on `orders(order_number)` (`pg_indexes`)** | `2` indexes (`ix_orders_order_number`, `uq_orders_order_number`) | **`1` index (`["uq_orders_order_number"]`)** — `CREATE UNIQUE INDEX uq_orders_order_number ON public.orders USING btree (order_number)` | **PASS** |
| **`NotNullViolation` (`23502`) on `orders.order_number`** | `_is_order_number_conflict() == True` *(false retry)* | `_is_order_number_conflict() == False`, `attempts = 1`, **`500 ORDER_PERSISTENCE_ERROR`** | **PASS** |
| **`ForeignKeyViolation` (`23503`, `orders_confirmation_id_fkey`)** | `attempts = 1`, `409 DUPLICATE_ORDER_PREVENTED` *(misclassified)* | `attempts = 1`, **`500 ORDER_PERSISTENCE_ERROR`** | **PASS** |
| **`CheckViolation` (`23514`, `ck_dishes_price_nonneg`)** | Unverified | `_is_order_number_conflict() == False`, `attempts = 1`, **`500 ORDER_PERSISTENCE_ERROR`** | **PASS** |
| **Confirmation Duplicate (`23505`, `orders_confirmation_id_key`)** | `attempts = 1`, `409 DUPLICATE_ORDER_PREVENTED` | `attempts = 1`, **`409 DUPLICATE_ORDER_PREVENTED`** | **PASS** |
| **Genuine `uq_orders_order_number` (`23505`) Concurrent Race** | Barrier race on `TG-55551` retried via SAVEPOINT | Barrier races on `TG-55551` & `TG-54321` retried cleanly via SAVEPOINT; each confirmation consumed strictly once | **PASS** |
| **Retry Exhaustion (`12` collisions)** | Rolled back (`consumed_at IS NULL`, cart intact, `0` orders) | Rolled back cleanly (`503 ORDER_NUMBER_ALLOCATION_FAILED`, `consumed_at IS NULL`, cart intact, `0` orders); subsequent retry succeeded | **PASS** |
| **Alembic Lifecycle (`8b3c1f4d9a2e → 9c4e2a7f1b0d → 8b3c1f4d9a2e → 9c4e2a7f1b0d`)** | 6 pre-existing multi-user orders preserved & backfilled | 6 pre-existing orders preserved (`TG-27102`, `TG-73496`, `TG-32732`, `TG-41622`, `TG-51282`, `TG-55639`), clean downgrade & re-upgrade, strictly 1 index on `(order_number)` | **PASS** |
| **REST, Pre-Stream SSE & Live MCP Authorization** | All passed | All passed (`403 ORDER_OWNERSHIP_VIOLATION` JSON before SSE streaming for public number & UUID; `404` for unknown order; live MCP `track_order`/`cancel_order` verified) | **PASS** |

---

## 3. Complete Verification Matrix

| Check | Exact Command / Scope | Observed Result | Exit Code |
|---|---|---|---:|
| **Ruff Linting** | `ruff check backend/app backend/tests backend/migrations/versions/9c4e2a7f1b0d_add_order_number.py` | `All checks passed!` | `0` |
| **Live PG 16.16 Migration, Concurrency, FK & MCP Audit Probes** | Isolated PG 16.16 (`127.0.0.1:5433/twiggy_isolated_test`) | `E1=0`, `E2=0`, `6/6` live-client `test_order_numbers_and_experience.py` functions passed directly on PG 16.16 | `0` |
| **Full Backend Suite (with Live PG 16.16)** | `$env:DATABASE_URL='sqlite:///:memory:'; $env:TEST_POSTGRES_URL=<isolated_pg16>; pytest backend/tests -vv -rs` | **`131 passed, 0 failed, 0 skipped`** in `46.48s` (includes `7/7` live PG 16.16 tests in `test_postgres_transactions.py` and `9/9` tests in `test_order_numbers_and_experience.py`) | `0` |
| **Frontend Test Suite** | `cd frontend; npm test` | **`31 passed, 0 failed, 0 skipped`** across `5` suites (`789.7 ms`) | `0` |
| **Frontend Production Build** | `cd frontend; npm run build` (`tsc -b && vite build`) | **`✓ built in 5.54s`** (`1591` modules) | `0` |
| **Git Diff Whitespace Check** | `git diff --check` | Clean (no whitespace/EOF errors) | `0` |
| **Frozen Audit Artifact Integrity (9 / 9)** | SHA-256 check against frozen baselines | **`frozen_9_match=true` (`0` mismatches)** | `0` |
| **Secret & Local Path Scan** | Regex + in-memory `.env` secret check across all 6 touched backend/report files | **`secret_scan_hits=[]` (`0` hits)** | `0` |

---

## 4. Temporary PostgreSQL 16.16 Cleanup Verification

After executing all PostgreSQL probes and the full 131-test suite, PostgreSQL 16.16 was stopped gracefully (`pg_ctl.exe -m fast stop`, server log confirmed `LOG: database system is shut down`) and the entire temporary cluster/binaries/credential directory was recursively removed:

| Cleanup Invariant | Observed Value | Status |
|---|---|---|
| Running `postgres` processes (`Get-Process -Name postgres`) | `POSTGRES_PROCS=0` | **PASS** |
| Active listeners on temporary port `5433` | `PORT_5433=0` | **PASS** |
| Temporary PG directory & credential file present | `TEMP_DIR_EXISTS=False` | **PASS** |
| TCP connect attempt to `127.0.0.1:5433` | `PORT_5433_CONNECT_REFUSED=True` | **PASS** |
| Production Neon / Render untouched | Verified (`DATABASE_URL != TEST_POSTGRES_URL`, zero Neon/Render connections) | **PASS** |
