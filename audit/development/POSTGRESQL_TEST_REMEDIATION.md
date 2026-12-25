# PostgreSQL Integration Test Remediation Report

**Date (UTC):** `2026-12-25`  
**Target File:** `backend/tests/integration/test_postgres_transactions.py`  
**Production Neon PostgreSQL Touched:** `No` (strictly forbidden and guarded in code)  
**SQLite Substituted for PostgreSQL Verification:** `No`

---

## 1. Defect Identified During Audit Rerun `20261225T113500Z`

In `backend/tests/integration/test_postgres_transactions.py`, all 5 PostgreSQL integration tests previously called `auth_service.create_eval_user(...)`, which does **not** exist in `app.services.auth_service`. Because no local PostgreSQL server was available during the earlier phase, those tests skipped before running and the `AttributeError` was not caught until the third-party audit rerun flagged it.

---

## 2. Code Remediation Applied (Real Application API Only)

No fake compatibility shim was added to `auth_service.py`. Instead, `backend/tests/integration/test_postgres_transactions.py` was updated to call the real application authentication API directly:

- Added test helper `_create_isolated_eval_user(db, diet=..., allergens=..., city=..., budget=...)` calling:
  1. `auth_service.create_eval_user_and_token(db, EvalTokenRequest(...))`
  2. `auth_service.authenticate_bearer_token(db, raw_token)`
- Strengthened the `pg_session_factory` fixture to verify the complete Alembic migration lifecycle on isolated PostgreSQL:
  1. `alembic downgrade base` → `alembic upgrade 6613203521bb` (initial schema)
  2. Insert pre-migration probe dishes (`jain_friendly=true` and `jain_friendly=false`)
  3. `alembic upgrade head` (`8b3c1f4d9a2e`) → verify existing boolean values preserved with `jain_known=true`, and verify `NULL` `jain_friendly` insertion succeeds
  4. `alembic downgrade 6613203521bb` → verify `NULL` is coalesced to `false`, `jain_known` is dropped, and `NOT NULL` is restored
  5. `alembic upgrade head` → seed full official dataset (`120` restaurants, `3,000` dishes)
  6. Teardown (`finally:`): run `alembic downgrade base` so the isolated test PostgreSQL database is cleanly reset after execution.
- Expanded `test_pg_cart_snapshot_validation_and_rollback_atomicity` to assert that a rejected `place_order` (`CART_MODIFIED_AFTER_PREVIEW`) leaves `OrderConfirmation.consumed_at IS NULL`, `0` partial rows in `orders`, and the cart completely intact.
- Expanded `test_pg_order_lifecycle_and_nullable_jain_metadata` to verify BOTH conservative `422 JAIN_METADATA_UNKNOWN` rejection for Jain users AND successful order creation with nullable `OrderItem.jain_friendly = None` for non-Jain veg users on PostgreSQL.
- Preserved strict safety guards in `_get_isolated_pg_url()`:
  - Reads **only** `TEST_POSTGRES_URL` (never `DATABASE_URL`).
  - Fails with `SAFETY ABORT` if `TEST_POSTGRES_URL == DATABASE_URL` or if `neon.tech` appears without explicit `ALLOW_ISOLATED_TEST_NEON_BRANCH=1`.

---

## 3. Classification of Verification Results (Honest Evidence Separation)

### A. Static / Lint / Collection Checks — **VERIFIED**
- **Command:** `d:\Twiggy\.venv\Scripts\ruff.exe check d:\Twiggy\backend\app d:\Twiggy\backend\tests`
  - **Exit Code:** `0` (`All checks passed!`)
- **Command:** `d:\Twiggy\.venv\Scripts\pytest.exe d:\Twiggy\backend\tests\integration\test_postgres_transactions.py -v`
  - **Exit Code:** `0`
  - **Actual Output:**
    ```text
    collected 5 items

    backend\tests\integration\test_postgres_transactions.py sssss            [100%]
    ======================== 5 skipped, 1 warning in 0.45s ========================
    ```
  - All 5 tests were collected cleanly with valid imports (`EvalTokenRequest`, `auth_service.create_eval_user_and_token`, `authenticate_bearer_token`) and skipped cleanly solely because `TEST_POSTGRES_URL` is unset.

### B. Live Execution Against Isolated PostgreSQL — **`BLOCKED` (Host Prerequisite Unavailable)**
- **Host Environment Check Command:**
  ```powershell
  Get-Command docker,podman,psql,pg_ctl,initdb,wsl -ErrorAction SilentlyContinue | Select-Object Name,Source
  Get-Service *postgres*,*docker* -ErrorAction SilentlyContinue | Select-Object Name,Status
  wsl --list --quiet
  ```
- **Exact Blocker Found:**
  - `docker`: **Not installed**
  - `podman`: **Not installed**
  - `psql` / `pg_ctl` / `initdb`: **Not installed** (`C:\Program Files\PostgreSQL` absent)
  - Windows services (`*postgres*`, `*docker*`): **None installed**
  - `wsl`: `wsl.exe` binary exists (`Default Version: 2`), but **`0` Linux distributions are installed** (`wsl --list --quiet` returned empty)
  - Production Neon PostgreSQL was **intentionally NOT accessed** per strict isolation rules.
- **SQLite Non-Substitution Statement:** Although the backend SQLite suite passed `95/95` (including SQLite Alembic upgrade/downgrade round-trip and `OrderItem.jain_friendly=None` tests), SQLite results are **NOT** counted as PostgreSQL verification. Real PostgreSQL `SELECT ... FOR UPDATE` row locking, `JSONB` schema behavior, and live PostgreSQL DDL execution remain **`BLOCKED / NOT VERIFIED`** until an isolated PostgreSQL instance is provisioned.

---

## 4. Exact Runbook Once an Isolated PostgreSQL Instance Is Available

```powershell
# Option 1 — Local Docker PostgreSQL container (recommended)
docker run --rm --name twiggy-pg-test `
  -e POSTGRES_USER=twiggy_test `
  -e POSTGRES_PASSWORD=twiggy_test `
  -e POSTGRES_DB=twiggy_test `
  -p 5433:5432 -d postgres:16-alpine

$env:TEST_POSTGRES_URL = "postgresql+psycopg://twiggy_test:twiggy_test@localhost:5433/twiggy_test"
d:\Twiggy\.venv\Scripts\pytest.exe d:\Twiggy\backend\tests\integration\test_postgres_transactions.py -v
docker stop twiggy-pg-test

# Option 2 — Dedicated local PostgreSQL 16 database (non-production)
$env:TEST_POSTGRES_URL = "postgresql+psycopg://postgres:PASSWORD@localhost:5432/twiggy_isolated_test"
d:\Twiggy\.venv\Scripts\pytest.exe d:\Twiggy\backend\tests\integration\test_postgres_transactions.py -v
```
