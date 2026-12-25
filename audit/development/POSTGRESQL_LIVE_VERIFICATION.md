# PostgreSQL 16 Live Verification Report — Twiggy Genie

**Verification Date & Time (UTC):** `2026-12-25T20:13:14Z`  
**Overall Verification Status:** **`PASS` (All 5 PostgreSQL Integration Tests + Full 100-Test Backend Regression Suite Executed & Passed on Live PostgreSQL 16.16)**  
**Operating System:** `Microsoft Windows 11 Home Single Language`, Version `10.0.26300`, `64-bit`  
**PostgreSQL Engine Version:** `PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit` (EDB package `16.16-4`)  
**Production Neon PostgreSQL Accessed:** **`NO` (Verified — zero connections, distinct URL enforced, `DATABASE_URL` overridden to `sqlite:///:memory:` for non-Alembic test subprocesses)**  
**SQLite Substituted for PostgreSQL Verification:** **`NO` (All 5 PostgreSQL tests, Alembic CLI checks, CheckConstraint rollback probes, and Jain triad probes ran natively on live PostgreSQL 16.16)**

---

## 1. Official Package Source & Cryptographic Integrity Verification

Provisioning used **Option B: Official EnterpriseDB (EDB) Portable PostgreSQL 16 Windows x64 Binaries ZIP** (zero Administrator UAC required, zero Windows services installed, zero registry changes).

| Integrity Check | Value / Result | Status |
|---|---|---|
| **Official Index Source** | `https://www.enterprisedb.com/download-postgresql-binaries` | Official EDB distribution |
| **Package URL** | `https://get.enterprisedb.com/postgresql/postgresql-16.16-4-windows-x64-binaries.zip` | Official |
| **Published Checksum URL** | `https://get.enterprisedb.com/postgresql/postgresql-16.16-4-windows-x64-binaries.zip.sha256` | Official |
| **Published SHA-256** | `0E826C1A89861D42EBD2CBBB39A98A6EE500E5A4777851B28649351813A9DD96` | Verified |
| **Computed Local SHA-256** | `0E826C1A89861D42EBD2CBBB39A98A6EE500E5A4777851B28649351813A9DD96` | **`SHA256_MATCH=True`** |
| **Authenticode Signature (`postgres.exe`)** | `Status=Valid`, `CN=EnterpriseDB Corporation, O=EnterpriseDB Corporation, L=Wilmington, S=Delaware, C=US` | **PASS** |
| **Authenticode Signature (`initdb.exe`)** | `Status=Valid`, `CN=EnterpriseDB Corporation, O=EnterpriseDB Corporation, L=Wilmington, S=Delaware, C=US` | **PASS** |
| **Authenticode Signature (`pg_ctl.exe`)** | `Status=Valid`, `CN=EnterpriseDB Corporation, O=EnterpriseDB Corporation, L=Wilmington, S=Delaware, C=US` | **PASS** |
| **Authenticode Signature (`psql.exe`)** | `Status=Valid`, `CN=EnterpriseDB Corporation, O=EnterpriseDB Corporation, L=Wilmington, S=Delaware, C=US` | **PASS** |
| **Extracted Binary Version** | `postgres (PostgreSQL) 16.16` | **PASS** |

---

## 2. Temporary Provisioning Procedure

1. Verified host had no existing PostgreSQL binaries, no running `postgres` process, and TCP port `5433` was unused.
2. Downloaded the official EDB ZIP and `.sha256` file into disposable directory `%TEMP%\twiggy_pg16_verify`.
3. Verified exact SHA-256 checksum match and Windows Authenticode signatures (`Get-AuthenticodeSignature`) on `postgres.exe`, `initdb.exe`, `pg_ctl.exe`, and `psql.exe`.
4. Extracted `2,989` runtime files via Python `zipfile` (`5.43s`, skipping optional `pgAdmin 4/` and `doc/` folders) to `%TEMP%\twiggy_pg16_verify\pgsql`.
5. Initialized a fresh disposable cluster in `%TEMP%\twiggy_pg16_verify\pgdata` with `initdb.exe` (`UTF8`, `scram-sha-256`).
6. Configured `postgresql.conf` exclusively for local loopback isolation:
   - `listen_addresses = '127.0.0.1'`
   - `port = 5433`
7. Started PostgreSQL strictly as a non-elevated user-space process (`pg_ctl.exe -D ...\pgdata -l ...\pg_session.log -w start` with `stdin/stdout/stderr=DEVNULL` to avoid Windows pipe inheritance deadlocks).
8. Created a dedicated test role `twiggy_test_usr` with a cryptographically random 40-hex password and dedicated disposable database `twiggy_isolated_test` owned by `twiggy_test_usr`.

---

## 3. Database Isolation Verification (10 / 10 Passed)

Verified live against the running server before executing migrations or tests:

| # | Isolation Invariant | Observed Live Evidence | Result |
|---:|---|---|---|
| 1 | PostgreSQL running | `1_PG_RUNNING=True` | **PASS** |
| 2 | Version is 16.x | `PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit` (`is_pg16=True`) | **PASS** |
| 3 | Bound strictly to loopback | `listen_addresses=127.0.0.1`, `inet_server_addr()=127.0.0.1/32` | **PASS** |
| 4 | Listening on port `5433` | `inet_server_port()=5433` | **PASS** |
| 5 | Dedicated disposable database exists | `current_database()=twiggy_isolated_test` | **PASS** |
| 6 | Dedicated test user connected | `current_user=twiggy_test_usr` | **PASS** |
| 7 | `TEST_POSTGRES_URL` points to disposable DB | `postgresql+psycopg://twiggy_test_usr:<REDACTED>@127.0.0.1:5433/twiggy_isolated_test` | **PASS** |
| 8 | `TEST_POSTGRES_URL != .env DATABASE_URL` | `8_TEST_URL_NEQ_DATABASE_URL=True` (verified without printing `.env`) | **PASS** |
| 9 | Zero reference to production Neon | `9_NO_NEON_REFERENCE=True` (`"neon.tech" not in test_url.lower()`) | **PASS** |
| 10 | No silent SQLite fallback | `10_NO_SQLITE_FALLBACK=True` (`postgresql+psycopg://`, enforced in `_get_isolated_pg_url()`) | **PASS** |

---

## 4. Migration Lifecycle Verification (Live PostgreSQL 16.16)

Both Alembic CLI (`d:\Twiggy\.venv\Scripts\alembic.exe` with `Context impl PostgresqlImpl` and transactional DDL) and the `pg_session_factory` fixture verified the complete migration graph:

| Revision / Step | Description | Actual Outcome | Exit Code |
|---|---|---|---:|
| `base` → `6613203521bb` | Initial schema (`initial_schema`) | All base tables, FKs, indexes, `JSONB`, and `CheckConstraint`s created | `0` |
| `alembic current` (initial) | Verify initial revision | `6613203521bb` | `0` |
| Pre-migration probe rows | Seed `D_MIG_T` (`jain_friendly=true`), `D_MIG_F` (`jain_friendly=false`) | Preserved across upgrade as `(True, True)` and `(False, True)` | `0` |
| `6613203521bb` → `8b3c1f4d9a2e` | Nullable Jain metadata (`nullable_jain_metadata`) | `dishes.jain_friendly` altered to `NULL` (`is_nullable='YES'`); `dishes.jain_known` added `NOT NULL` (`is_nullable='NO'`) | `0` |
| `alembic current` & `alembic heads` | Verify head alignment | `8b3c1f4d9a2e (head)` | `0` |
| `NULL` Jain insert at head | Insert `D_MIG_N` (`jain_friendly=NULL, jain_known=false`) | Accepted natively by PostgreSQL 16.16 | `0` |
| `8b3c1f4d9a2e` → `6613203521bb` | Downgrade rollback | `NULL` values cleanly coalesced to `false`; `jain_friendly` restored to `NOT NULL`; `jain_known` dropped | `0` |
| `6613203521bb` → `8b3c1f4d9a2e` | Re-upgrade after downgrade | Succeeded cleanly (`alembic current` = `8b3c1f4d9a2e (head)`) | `0` |
| Official dataset import | `import_dataset(db, raw_dir=data/raw)` | `restaurants_inserted=120`, `dishes_inserted=3000`, `updated=0` | `0` |
| Teardown `downgrade base` | Full schema teardown on disposable DB | Cleanly dropped all revisions back to empty base | `0` |

---

## 5. PostgreSQL Integration Test Results (5 / 5 Passed, 0 Failed, 0 Skipped)

Command executed against live PostgreSQL 16.16 (`twiggy_isolated_test`):
```powershell
d:\Twiggy\.venv\Scripts\pytest.exe d:\Twiggy\backend\tests\integration\test_postgres_transactions.py -vv -rs
```

| # | Test Name | Status | Scope Verified on Live PostgreSQL 16.16 |
|---:|---|---|---|
| 1 | `test_pg_confirmation_consumption_replay_and_expiry` | **`PASSED`** | Confirmation expiry (`CONFIRMATION_EXPIRED`), single-use consumption, replay rejection (`CONFIRMATION_ALREADY_USED`) |
| 2 | `test_pg_concurrent_order_placement_row_locking` | **`PASSED`** | 6 concurrent threads racing on one `confirmation_id` with PostgreSQL `SELECT ... FOR UPDATE`; strictly `1` order created and `5` rejected with `ConflictError` |
| 3 | `test_pg_cart_snapshot_validation_and_rollback_atomicity` | **`PASSED`** | Post-preview cart mutation rejected (`CART_MODIFIED_AFTER_PREVIEW`), confirmation stays unconsumed (`consumed_at IS NULL`), `0` orders created, cart intact |
| 4 | `test_pg_user_isolation` | **`PASSED`** | Cross-user cart item mutation, confirmation use, order tracking, and order cancellation all raise `ForbiddenError` |
| 5 | `test_pg_order_lifecycle_and_nullable_jain_metadata` | **`PASSED`** | `information_schema.columns` verifies `jain_friendly=YES`, `jain_known=NO`; `JAIN_METADATA_UNKNOWN` rejection for Jain user; nullable `OrderItem.jain_friendly` persisted for non-Jain veg user; full `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED` lifecycle, invalid transition rejection, delivered cancellation rejection (`ORDER_NOT_CANCELLABLE`) |

**Isolated PostgreSQL Suite Summary:** `5 passed, 7 warnings in 3.23s` (`0` failed, `0` skipped, exit code `0`).

---

## 6. Direct Transaction Integrity & Jain Metadata Triad Verification

Executed directly against live PostgreSQL 16.16 seeded with all 120 restaurants and 3,000 dishes:

### Transaction & Database Constraint Integrity
- **Committed Write Persistence:** Valid restaurant `R_TX_OK` persisted across independent sessions (`TX_COMMIT_PERSISTED=True`).
- **Multi-Statement Rollback Atomicity (`ck_dishes_price_nonneg`):** Inserting valid restaurant `R_TX_RB` followed by dish `D_TX_BAD` (`price=-10.00`) raised PostgreSQL `CheckViolation`; rollback verified `0` partial writes (`R_TX_RB` and `D_TX_BAD` both absent in a new session, `TX_ROLLBACK_ZERO_PARTIAL_WRITES=True`).
- **Spice Range Constraint (`ck_dishes_spice_range`):** Dish with `spice_level=9` rejected by PostgreSQL `CheckViolation` (`CK_SPICE_RANGE_REJECTED=True`).
- **Cart Quantity Constraint (`ck_cart_item_qty_pos`):** Cart item update to `quantity=0` rejected by PostgreSQL `CheckViolation` (`CK_CART_QTY_POS_REJECTED=True`).

### Jain Metadata Triad Verification (Conservative Policy on Live PostgreSQL)
- **Known Jain-compatible dish (`jain_friendly=True, jain_known=True`):** Real dataset dish `D0003` (`Rava Upma`) **ACCEPTED** for Jain user (`JAIN_KNOWN_TRUE_ACCEPTED=True`, `cart_items=1`).
- **Known non-Jain veg dish (`jain_friendly=False, jain_known=True`):** Real dataset dish `D0001` **REJECTED** with `PolicyViolationError(code="DIET_VIOLATION")` (`JAIN_KNOWN_FALSE_REJECTED=True`).
- **Unknown Jain metadata (`jain_friendly=NULL, jain_known=False`):** Probe dish `D_JAIN_UNK1` **REJECTED** with `PolicyViolationError(code="JAIN_METADATA_UNKNOWN")` (`JAIN_NULL_UNKNOWN_REJECTED=True`).
- **Unverified Jain flag (`jain_friendly=True, jain_known=False`):** Probe dish `D_JAIN_UNK2` **REJECTED** with `PolicyViolationError(code="JAIN_METADATA_UNKNOWN")` (`JAIN_KNOWN_FLAG_FALSE_REJECTED=True`), confirming `jain_known=False` conservatively blocks even if `jain_friendly` is non-null.

---

## 7. Failures, Root Causes & Source Files Modified

- **Failures Observed:** **`0`** (all PostgreSQL migrations, constraints, concurrency locks, Jain checks, and regressions passed on the first live run).
- **Application / Migration / Test Source Files Modified:** **`0`** (no defects found requiring source code changes).
- **Documentation Files Created / Updated:**
  - Updated: `audit/development/POSTGRESQL_LIVE_VERIFICATION.md`
  - Created: `audit/development/POSTGRESQL_TEST_EVIDENCE.txt`

---

## 8. Phase 6 Regression & Frozen Audit Integrity Verification

| Check | Command | Actual Outcome | Exit Code |
|---|---|---|---:|
| **Ruff Linting** | `ruff check backend/app backend/tests` | `All checks passed!` | `0` |
| **Backend Unit Suite** | `pytest backend/tests/unit -v` | **`56 passed, 1 warning in 4.33s`** (`0` failed, `0` skipped) | `0` |
| **PostgreSQL Integration Suite** | `pytest backend/tests/integration/test_postgres_transactions.py -vv -rs` | **`5 passed, 7 warnings in 3.23s`** (`0` failed, `0` skipped) | `0` |
| **Complete Backend Suite (with Live PG 16.16)** | `pytest backend/tests -v -rs` (with `TEST_POSTGRES_URL`) | **`100 passed, 11 warnings in 34.16s`** (`0` failed, `0` skipped) | `0` |
| **Frontend Production Build** | `cd frontend; npm run build` (`tsc -b && vite build`) | **`✓ built in 2.20s`** (`1587 modules transformed`) | `0` |
| **Alembic Revisions (Live PG)** | `alembic current` & `alembic heads` | `8b3c1f4d9a2e (head)` | `0` |

### Frozen Audit Artifact SHA-256 Verification (Baseline vs. Post-Verification)

Baseline hashes taken verbatim from `audit/reruns/20261225T113500Z/RERUN_INTEGRITY_REPORT.md` and `audit/reports/FINAL_AUDIT_REPORT.md`:

| Artifact | Original Frozen Baseline SHA-256 | Current SHA-256 | Match? |
|---|---|---|---|
| `audit/expected_results.json` | `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` | `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` | **EXACT MATCH** |
| `audit/test_manifest.json` | `D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1` | `D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1` | **EXACT MATCH** |
| `audit/run_audit.py` | `906107C130D0F4AE161264F82BCCD2FF98F33DA0B2CCD4FD5F5B4E0A558D2488` | `906107C130D0F4AE161264F82BCCD2FF98F33DA0B2CCD4FD5F5B4E0A558D2488` | **EXACT MATCH** |
| `data/raw/intents.json` | `9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC` | `9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC` | **EXACT MATCH** |
| `audit/reports/FINAL_AUDIT_REPORT.md` | `FEFC792636C0F7296D7647A1247E5AC0092D522DC9EDD969009AE8E61E6477EC` | `FEFC792636C0F7296D7647A1247E5AC0092D522DC9EDD969009AE8E61E6477EC` | **EXACT MATCH** |
| `audit/reports/FINAL_AUDIT_RESULTS.json` | `F69EFD719FA700EFBF143E6AA3BB48A1F05F719FF3A72F7A04322713E5B1B426` | `F69EFD719FA700EFBF143E6AA3BB48A1F05F719FF3A72F7A04322713E5B1B426` | **EXACT MATCH** |
| `audit/reports/FAILURES_AND_EVIDENCE.md` | `5FB26A8FA002CE40DEE477A32E9B46D271655E1CD0DCA27AC34F61A8539BD021` | `5FB26A8FA002CE40DEE477A32E9B46D271655E1CD0DCA27AC34F61A8539BD021` | **EXACT MATCH** |
| `audit/reports/REQUIREMENT_COVERAGE.md` | `23237A67239247AD34730EF7B5B3CE257936F326E0D89DF1DEE3E95707F72100` | `23237A67239247AD34730EF7B5B3CE257936F326E0D89DF1DEE3E95707F72100` | **EXACT MATCH** |
| `audit/reruns/20261225T113500Z/RERUN_RESULTS.json` | `B6AE37018598A579E1E7AC08C9242BC6FDD5B262FA833C5390CD98D58DE53BFF` | `B6AE37018598A579E1E7AC08C9242BC6FDD5B262FA833C5390CD98D58DE53BFF` | **EXACT MATCH** |

---

## 9. Temporary Environment Cleanup Verification (PASS)

| Cleanup Verification Step | Actual Observed Result | Status |
|---|---|---|
| Stop temporary PostgreSQL (`pg_ctl -m fast stop`) | `PG_CTL_STOP_EXIT_CODE=0` | **PASS** |
| Active `postgres.exe` processes | `POSTGRES_PROCS_COUNT=0` | **PASS** |
| TCP listeners on port `5433` | `PORT_5433_CONNECTIONS=0` | **PASS** |
| Delete `%TEMP%\twiggy_pg16_verify` (cluster, binaries, ZIP, logs) | `TMP_DIR_EXISTS_AFTER_DELETE=False` | **PASS** |
| Delete temporary credentials file (`.test_cred`) | `CRED_FILE_EXISTS_AFTER_DELETE=False` | **PASS** |
| `TEST_POSTGRES_URL` environment variable cleared | `ENV_TEST_POSTGRES_URL_SET=False` | **PASS** |
| Direct TCP connection attempt to `127.0.0.1:5433` | `TEMP_DB_INACCESSIBLE=True` (`OperationalError: Connection refused (0x0000274D/10061)`) | **PASS** |

---

## 10. Explicit Production Neon Non-Access Confirmation

Production Neon PostgreSQL (configured in `.env`) was **never contacted, queried, migrated, seeded, or modified** at any point during this verification:
- Every PostgreSQL connection strictly targeted `127.0.0.1:5433/twiggy_isolated_test` as `twiggy_test_usr`.
- `TEST_POSTGRES_URL != .env DATABASE_URL` and `"neon.tech" not in test_url.lower()` were verified programmatically before any DDL or query ran.
- All pytest subprocesses were explicitly invoked with `DATABASE_URL=sqlite:///:memory:` alongside `TEST_POSTGRES_URL=postgresql+psycopg://twiggy_test_usr:<REDACTED>@127.0.0.1:5433/twiggy_isolated_test`, eliminating any possibility of accidental fallback to `.env`.
- Full verbatim redacted command outputs are recorded in `audit/development/POSTGRESQL_TEST_EVIDENCE.txt`.
