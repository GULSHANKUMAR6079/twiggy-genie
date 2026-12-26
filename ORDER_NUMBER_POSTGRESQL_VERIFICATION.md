# Twiggy Genie — Order Number PostgreSQL Migration & Transaction Safety Audit

**Audit Date (UTC):** `2026-12-26`  
**Target Migration:** `backend/migrations/versions/9c4e2a7f1b0d_add_order_number.py` (`8b3c1f4d9a2e → 9c4e2a7f1b0d`)  
**PostgreSQL Engine Audited:** `PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit` (Official EDB package `16.16-4`)  
**Production Neon / Render Touched:** **NO** (100% isolated disposable local cluster on `127.0.0.1:5433/twiggy_isolated_test`, stopped and deleted after audit)  
**Repository Code / Migrations / Frozen Artifacts Modified During Audit:** **NO** (read-only audit; zero fixes implemented)

---

## Final Verdict

# **PASS WITH LIMITATIONS**

### Verdict Rationale
The migration (`9c4e2a7f1b0d_add_order_number.py`), pre-existing order backfill, UUID/FK/item/event/confirmation preservation, downgrade/re-upgrade path, concurrent multi-user order placement, genuine PostgreSQL `uq_orders_order_number` `SAVEPOINT` collision retry, retry-exhaustion rollback atomicity, `SELECT ... FOR UPDATE` confirmation replay protection, REST/MCP public-number & UUID lookup, cross-user access denial, and pre-stream SSE ownership validation **all passed cleanly on live PostgreSQL 16.16** (`128/128` backend pytest tests passed with `0` skipped, plus `6/6` live-client order-number tests executed natively against PostgreSQL 16.16).

However, live PostgreSQL 16.16 diagnostic probing uncovered **3 concrete, narrowly scoped hardening defects** that prevent an unqualified `PASS`:
1. **Medium (Defect — Loose Collision Predicate):** `_is_order_number_conflict()` in `backend/app/services/commerce_service.py` checks substring `"order_number"` without checking PostgreSQL `sqlstate == "23505"` or `diag.constraint_name == "uq_orders_order_number"`, causing a PostgreSQL `NotNullViolation` (`SQLSTATE 23502`) on column `order_number` to return `True` (misclassified as a retryable unique collision).
2. **Low-Medium (Defect — Unrelated `IntegrityError` Misreporting):** `_insert_order_with_unique_number()` in `backend/app/services/commerce_service.py` catches non-order-number `IntegrityError`s (including real PostgreSQL `ForeignKeyViolation`, `SQLSTATE 23503`, `orders_confirmation_id_fkey`) and unconditionally maps them to `409 ConflictError(code="DUPLICATE_ORDER_PREVENTED")` instead of distinguishing confirmation uniqueness (`23505`) from referential/constraint errors.
3. **Low (Schema Hygiene — Redundant PostgreSQL B-tree Index):** `9c4e2a7f1b0d_add_order_number.py` (and `Order.order_number` `index=True`) creates both `uq_orders_order_number` (unique B-tree index) and `ix_orders_order_number` (non-unique B-tree index) on the exact same single column `(order_number)`.

All three findings are documented with exact file locations, live PostgreSQL 16.16 evidence, and minimal fixes in **Section 8**. None were modified during this audit.

---

## 1. PostgreSQL 16.16 Provisioning & Isolation Verification

Provisioned a fresh, non-elevated, disposable PostgreSQL 16.16 cluster from the official EnterpriseDB (EDB) Windows x64 portable binaries ZIP (zero Windows services installed; zero registry changes).

| Check | Live Observed Evidence | Status |
|---|---|---|
| **Official Package Source** | `https://get.enterprisedb.com/postgresql/postgresql-16.16-4-windows-x64-binaries.zip` | **PASS** |
| **Published vs. Computed SHA-256** | `0E826C1A89861D42EBD2CBBB39A98A6EE500E5A4777851B28649351813A9DD96` (`sha256_match=True`) | **PASS** |
| **Authenticode Signatures (`postgres.exe`, `initdb.exe`, `pg_ctl.exe`, `psql.exe`)** | All 4 `Status=Valid`, `CN=EnterpriseDB Corporation, O=EnterpriseDB Corporation, L=Wilmington, S=Delaware, C=US` | **PASS** |
| **PostgreSQL Version** | `PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit` (`is_pg16=True`) | **PASS** |
| **Loopback-Only Bind** | `SHOW listen_addresses` = `127.0.0.1`, `inet_server_addr()` = `127.0.0.1` | **PASS** |
| **Temporary Port** | `inet_server_port()` = `5433` | **PASS** |
| **Disposable Database & Role** | `current_database()` = `twiggy_isolated_test`, `current_user` = `twiggy_test_usr` (random 40-hex password) | **PASS** |
| **Production Neon / Render Isolation** | `test_url != .env DATABASE_URL`, `"neon.tech" not in test_url`, `"render.com" not in test_url`, `test_url.startswith("postgresql+psycopg://")` | **PASS** |

---

## 2. Migration Lifecycle & Existing Data Preservation (`8b3c1f4d9a2e → 9c4e2a7f1b0d`)

### Procedure Executed on Live PostgreSQL 16.16 (`Context impl PostgresqlImpl`)
1. Started from `alembic downgrade base`, upgraded to `8b3c1f4d9a2e`, and seeded all `120` official restaurants and `3,000` dishes.
2. Seeded **6 pre-existing orders across 3 distinct users** (`2` per user: `ACCEPTED` and `DELIVERED`), each with linked rows in `order_confirmations` (`order_id` back-reference + FK), `order_items` (`6` total), and `order_status_events` (`12` total, including legacy `"Simulated transition to ..."` notes). Confirmed `orders.order_number` did not exist before upgrade.
3. Ran `alembic upgrade 9c4e2a7f1b0d`.
4. Verified PostgreSQL `information_schema.columns`, `pg_constraint`, `pg_indexes`, and row-level foreign-key/data integrity.
5. Ran `alembic downgrade 8b3c1f4d9a2e`, verified clean column/constraint/index removal and `0` lost orders/items/events.
6. Ran `alembic upgrade 9c4e2a7f1b0d` (re-upgrade) and verified clean re-backfill with identical preserved UUIDs.

### Observed Live Results
| Verification Item | Live PostgreSQL 16.16 Evidence | Result |
|---|---|---|
| **Alembic Revision Transition** | `8b3c1f4d9a2e` → `9c4e2a7f1b0d` → `8b3c1f4d9a2e` → `9c4e2a7f1b0d` | **PASS** |
| **Column Metadata** | `order_number`, `character varying(16)`, `is_nullable = 'NO'` | **PASS** |
| **Backfilled Public Numbers (6 existing orders)** | `TG-87494`, `TG-35606`, `TG-27142`, `TG-52418`, `TG-87213`, `TG-38594` (all unique, non-null, non-sequential `^TG-\d{5}$`) | **PASS** |
| **Data & Relationship Preservation** | All `6/6` internal UUIDs (`orders.id`), `user_id`, `confirmation_id`, `order_confirmations.order_id`, `6/6` `order_items`, and `12/12` `order_status_events` preserved intact across upgrade, downgrade, and re-upgrade | **PASS** |
| **PostgreSQL Constraints (`pg_constraint`)** | `orders_pkey` (`PRIMARY KEY (id)`), `orders_user_id_fkey`, `orders_restaurant_id_fkey`, `orders_confirmation_id_fkey`, `orders_confirmation_id_key` (`UNIQUE (confirmation_id)`), **`uq_orders_order_number` (`UNIQUE (order_number)`)** | **PASS** |
| **PostgreSQL Indexes (`pg_indexes`)** | Both `uq_orders_order_number` (`CREATE UNIQUE INDEX ... (order_number)`) **and** `ix_orders_order_number` (`CREATE INDEX ... (order_number)`) exist | **PASS** *(see Finding #3)* |

*(Note on downgrade semantics: downgrading drops `order_number`, so re-upgrading backfills fresh random `TG-XXXXX` numbers while preserving every internal UUID and relational row. This is expected for a drop-column downgrade.)*

---

## 3. Concurrency, Collision Retries, Exhaustion & Unrelated Integrity Errors

| Scenario Audited on Live PostgreSQL 16.16 | Observed Evidence | Result |
|---|---|---|
| **Concurrent Multi-User Placement (12 threads)** | 12 distinct users placed orders simultaneously via `ThreadPoolExecutor(max_workers=12)`: strictly `12` unique `orders.id` and `12` unique `TG-XXXXX` numbers allocated | **PASS** |
| **True Concurrent PG `uq_orders_order_number` Collision (SAVEPOINT Retry)** | 2 threads synchronized with `threading.Barrier(2)` bypassed pre-check simultaneously with candidate `TG-55551`. PostgreSQL server log confirmed real `ERROR: duplicate key value violates unique constraint "uq_orders_order_number" / DETAIL: Key (order_number)=(TG-55551) already exists.` Winner committed `TG-55551`; colliding thread rolled back only its `SAVEPOINT`, retried, and committed `TG-45691`. Both confirmations consumed strictly once | **PASS** |
| **Pre-Check Collision Retry** | Generator forced to emit an already-taken `TG-XXXXX` 3 times before `TG-66661`: completed in `4` attempts with `TG-66661`, `1` order created, cart emptied, confirmation consumed once | **PASS** |
| **Retry Exhaustion Rollback Atomicity** | All `12` (`MAX_ORDER_NUMBER_ATTEMPTS`) candidates forced to collide: returned `503 AppError(code="ORDER_NUMBER_ALLOCATION_FAILED")` after `12` attempts; outer transaction rolled back completely (`OrderConfirmation.consumed_at IS NULL`, `order_id IS NULL`, `0` orders created, cart item intact). Subsequent retry with healthy generator succeeded (`TG-71711`) | **PASS** |
| **Duplicate `confirmation_id` (`orders_confirmation_id_key`)** | Real PostgreSQL `UniqueViolation` (`SQLSTATE 23505`, `constraint_name="orders_confirmation_id_key"`): `_is_order_number_conflict()` returned **`False`**, did NOT retry (`attempts=1`), rolled back, raised `409 ConflictError(code="DUPLICATE_ORDER_PREVENTED")` | **PASS** |
| **PostgreSQL `ForeignKeyViolation` (`orders_confirmation_id_fkey`)** | Real PostgreSQL `ForeignKeyViolation` (`SQLSTATE 23503`, `constraint_name="orders_confirmation_id_fkey"`): did NOT retry (`attempts=1`), rolled back cleanly — **but** was raised as `409 ConflictError(code="DUPLICATE_ORDER_PREVENTED")` | **LIMITATION** *(Finding #2)* |
| **PostgreSQL `NotNullViolation` on `orders.order_number`** | Real PostgreSQL `NotNullViolation` (`SQLSTATE 23502`, `constraint_name=None`, `column_name="order_number"`): `_is_order_number_conflict()` **erroneously returned `True`** | **DEFECT** *(Finding #1)* |

---

## 4. Checkout Transaction Integrity Verification

Verified directly against live PostgreSQL 16.16:
- **No Premature Confirmation Consumption on Collision Retry or Exhaustion:** `place_order()` updates `order_confirmations.consumed_at` and runs `_insert_order_with_unique_number()` inside the **same database transaction**. On a `SAVEPOINT` collision retry, `consumed_at` stays pending until final `db.commit()`; on retry exhaustion (`ORDER_NUMBER_ALLOCATION_FAILED`) or any fatal error, `db.rollback()` reverts `consumed_at` back to `NULL` and keeps the user's cart intact.
- **Exactly-Once Consumption & Replay Protection:** Verified via `test_pg_confirmation_consumption_replay_and_expiry` (expired confirmation → `CONFIRMATION_EXPIRED`, first use → `PLACED`, second use → `CONFIRMATION_ALREADY_USED`) and an 8-thread `SELECT ... FOR UPDATE` race on one `confirmation_id` (strictly `1` order created with 1 unique `TG-XXXXX` and `7` rejected with `ConflictError`).
- **Cart Snapshot Atomicity:** Verified via `test_pg_cart_snapshot_validation_and_rollback_atomicity` (post-preview cart mutation raises `CART_MODIFIED_AFTER_PREVIEW`, confirmation remains unconsumed, `0` orders created).

---

## 5. REST, SSE & MCP Public-Number Authorization Audit (Live PostgreSQL 16.16)

Executed against a real Uvicorn server backed by `127.0.0.1:5433/twiggy_isolated_test` using `httpx.AsyncClient` and the official MCP Python SDK `streamable_http_client` + `ClientSession`:

| Channel & Check | Observed Live Evidence | Result |
|---|---|---|
| **REST Public-Number & UUID Lookup** | Owner fetched & tracked `Order #TG-40170` via all 5 reference formats: `TG-40170`, `tg-40170`, `#TG-40170` (URL-encoded), `Order #TG-40170`, and internal UUID (`200 OK` on all 5) | **PASS** |
| **REST Cross-User Denial (Public Number & UUID)** | Second authenticated user received `403 ORDER_OWNERSHIP_VIOLATION` on `GET /api/orders/{ref}`, `GET /api/orders/{ref}/track`, and `POST /api/orders/{ref}/cancel` for both `TG-40170` and internal UUID | **PASS** |
| **SSE Pre-Stream Ownership & 404 Check** | Cross-user `GET /api/orders/{TG-40170}/track/stream` and `GET /api/orders/{uuid}/track/stream` returned **`403 application/json` (`ORDER_OWNERSHIP_VIOLATION`)** — NOT `200 text/event-stream`. Non-existent `TG-999999` returned **`404 application/json` (`ORDER_NOT_FOUND`)**. Owner stream returned `200 text/event-stream` and emitted `order_number="TG-40170"`, `status_label="Order Placed"` | **PASS** |
| **Live MCP Streamable HTTP (`place_order`, `track_order`, `cancel_order`)** | Owner placed `Order #TG-27880` (`status_label="Order Placed"`), tracked it via `TG-27880`, `#TG-27880`, and internal UUID, and cancelled it via `TG-27880` (`status="CANCELLED"`, `status_label="Cancelled"`) | **PASS** |
| **Live MCP Cross-User Denial** | Second user calling MCP `track_order` and `cancel_order` with `TG-27880`, `#TG-27880`, and internal UUID received `isError=True` with `ORDER_OWNERSHIP_VIOLATION` on all 6 attempts | **PASS** |

---

## 6. Test Execution Summary (Live PostgreSQL 16.16)

| Suite / Execution | Command / Runner | Passed | Failed | Skipped | Exit Code |
|---|---|---:|---:|---:|---:|
| **PostgreSQL Transaction Integration Suite** | `pytest backend/tests/integration/test_postgres_transactions.py -vv -rs` (`TEST_POSTGRES_URL` → PG 16.16) | **6** | **0** | **0** | `0` |
| **Order-Number Integration Tests Directly on PG 16.16** | All 6 live-client test functions in `test_order_numbers_and_experience.py` executed against `TestClient` bound to PG 16.16 | **6** | **0** | **0** | `0` |
| **Complete Backend Regression Suite (with Live PG 16.16)** | `pytest backend/tests -q -rs` (`DATABASE_URL=sqlite:///:memory:`, `TEST_POSTGRES_URL` → PG 16.16) | **128** | **0** | **0** | `0` |
| **Frozen Audit Artifact Integrity (9 / 9)** | SHA-256 verification of all 9 frozen audit/report/intent files | **9/9 match** | **0** | — | `0` |

---

## 7. Temporary PostgreSQL Shutdown & Cleanup Verification

Executed graceful shutdown (`pg_ctl.exe -m fast stop`, server log confirmed `LOG: database system is shut down`) followed by recursive deletion of the temporary cluster, binaries, ZIP, and `.pg_audit_url` credential file:

| Cleanup Verification Check | Observed Value | Status |
|---|---|---|
| Running `postgres` processes (`Get-Process -Name postgres`) | `POSTGRES_PROCS=0` | **PASS** |
| Listeners on port `5433` (`Get-NetTCPConnection -LocalPort 5433`) | `PORT_5433=0` | **PASS** |
| Temporary PG directory & credential file existence | `TEMP_DIR_EXISTS=False` | **PASS** |
| TCP connect probe to `127.0.0.1:5433` | `PORT_5433_CONNECT_REFUSED=True` | **PASS** |
| Production Neon / Render accessed | **NEVER** | **VERIFIED** |

---

## 8. Audit Findings & Minimal Recommended Fixes (Not Implemented)

### Finding 1 (Medium) — `_is_order_number_conflict()` Retries Non-Unique Violations Mentioning `order_number`
- **File & Function:** `backend/app/services/commerce_service.py` → `_is_order_number_conflict(exc: IntegrityError) -> bool` (lines 944–947).
- **Evidence (Live PostgreSQL 16.16):**
  - `NotNullViolation` (`SQLSTATE 23502`, `diag.constraint_name=None`, `diag.column_name="order_number"`) returned `_is_order_number_conflict(exc) == True` because the predicate only checks `"order_number" in str(exc.orig).lower()`.
  - Any non-unique PostgreSQL constraint failure mentioning `order_number` (`23502` NotNullViolation, `23514` CheckViolation) will spuriously enter the 12-attempt retry loop instead of failing immediately.
- **Minimal Recommended Fix:**
  ```python
  def _is_order_number_conflict(exc: IntegrityError) -> bool:
      orig = exc.orig
      sqlstate = getattr(orig, "sqlstate", None)
      if sqlstate is not None:
          constraint_name = getattr(getattr(orig, "diag", None), "constraint_name", None)
          return sqlstate == "23505" and constraint_name == "uq_orders_order_number"
      msg = str(orig or exc).lower()
      return "unique constraint failed: orders.order_number" in msg
  ```

### Finding 2 (Low-Medium) — Unrelated `IntegrityError`s (e.g. `ForeignKeyViolation`) Are Mapped to `409 DUPLICATE_ORDER_PREVENTED`
- **File & Function:** `backend/app/services/commerce_service.py` → `_insert_order_with_unique_number()` (lines 988–994).
- **Evidence (Live PostgreSQL 16.16):**
  - Real `ForeignKeyViolation` (`SQLSTATE 23503`, `constraint_name="orders_confirmation_id_fkey"`) properly avoided retrying (`attempts=1`) and rolled back cleanly, but was returned as `409 ConflictError(code="DUPLICATE_ORDER_PREVENTED")` instead of distinguishing `orders_confirmation_id_key` (`SQLSTATE 23505`) from non-duplicate integrity errors.
- **Minimal Recommended Fix:**
  Add a companion `_is_confirmation_duplicate(exc: IntegrityError) -> bool` checking `sqlstate == "23505" and constraint_name == "orders_confirmation_id_key"` (or SQLite `"unique constraint failed: orders.confirmation_id"`). Raise `ConflictError(code="DUPLICATE_ORDER_PREVENTED")` only for confirmation uniqueness conflicts; for unrelated `IntegrityError`s (FK/check/not-null), roll back and raise `AppError(code="ORDER_PERSISTENCE_ERROR", message="Unable to persist order due to a data integrity error.", status_code=500)`.

### Finding 3 (Low) — Redundant Non-Unique Index `ix_orders_order_number` Alongside `uq_orders_order_number`
- **Files & Locations:**
  - `backend/migrations/versions/9c4e2a7f1b0d_add_order_number.py` (`upgrade()` line 60 & `downgrade()` line 66)
  - `backend/app/models/entities.py` (`Order.order_number` line 294: `index=True` combined with `UniqueConstraint("order_number", name="uq_orders_order_number")`)
- **Evidence (Live PostgreSQL 16.16 `pg_indexes`):**
  - `uq_orders_order_number`: `CREATE UNIQUE INDEX uq_orders_order_number ON public.orders USING btree (order_number)`
  - `ix_orders_order_number`: `CREATE INDEX ix_orders_order_number ON public.orders USING btree (order_number)`
- **Minimal Recommended Fix:**
  Because `uq_orders_order_number` already creates an identical unique B-tree index on `orders(order_number)` in both PostgreSQL and SQLite, remove `index=True` on `Order.order_number` and remove the redundant `create_index("ix_orders_order_number", ...)` / `drop_index("ix_orders_order_number")` calls from `9c4e2a7f1b0d_add_order_number.py` (since the migration has not yet been applied to production Neon).
