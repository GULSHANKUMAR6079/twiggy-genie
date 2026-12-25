# Twiggy Genie — Post-Audit Defect Remediation Report

**Date (UTC):** `2026-12-25`  
**Audit Baseline Referenced (Untouched):** `audit/reports/FINAL_AUDIT_REPORT.md`  
**Frozen Specification Integrity Verified:**
- `audit/expected_results.json` SHA-256: `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` (**UNMODIFIED**)
- `audit/test_manifest.json` SHA-256: `D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1` (**UNMODIFIED**)
- `audit/evidence/*` and `audit/reports/*`: **UNMODIFIED**
- Production Neon PostgreSQL database: **UNTOUCHED**
- Frozen third-party audit (`audit/run_audit.py`): **NOT RE-EXECUTED** (ready for an independent unchanged rerun)

---

## 1. Executive Summary of Remediated Defects

All **5** confirmed application defects (`3 P0`, `2 P1`) identified by the independent third-party audit have been remediated with defense-in-depth backend logic (not prompt-only fixes) and covered by **20 new automated tests** (bringing the backend test suite from `71` passing tests to **`91` passing tests**, plus **`5` isolated PostgreSQL transaction tests** ready to execute once a non-production PostgreSQL instance is provisioned).

| Priority | Defect | Original Audit ID(s) | Remediation Layer(s) | Verification Status |
|---|---|---|---|---|
| **P0-1** | Vague requests mutated cart instead of clarifying | `AG-14` (`FAIL`), `INTENT-04` (`FAIL`) | Prompt policy + deterministic `CLARIFICATION_REQUIRED` orchestrator gate | Verified via unit & orchestrator integration tests (`pytest`) |
| **P0-2** | Existing DB cart ignored on `"I'm ready to order."` in a new thread | `AG-17` (`FAIL`) | Live DB cart injection into system prompt + deterministic checkout-readiness `preview_order` guardrail | Verified via unit & orchestrator integration tests (`pytest`) |
| **P0-3** | Degenerate/empty model text (`"_"`) returned verbatim after tool success | `AG-16` (`FAIL`) | `is_degenerate_response()` detector + 1 bounded tool-free retry + truthful `build_deterministic_tool_fallback()` | Verified via unit & orchestrator integration tests (`pytest`) |
| **P1-4** | Unknown Jain metadata could not be stored (`NOT NULL` column) | `AG-27` (`BLOCKED`) | Nullable `jain_friendly` + `jain_known` flag, Alembic migration `8b3c1f4d9a2e`, conservative `JAIN_METADATA_UNKNOWN` policy rejection, schema/import/frontend updates | Verified via unit, API, DB, agent, SQLite Alembic round-trip, offline PG DDL, and frontend `tsc + vite build` |
| **P1-5** | Gemini 429/timeout exceeded client deadline (150s timeout on `INTENT-39`) | `INTENT-39` (`BLOCKED`) | Hard per-call timeouts, deadline-aware bounded retries, `Retry-After` handling, non-retryable 4xx detection, `FallbackLLMProvider` (Gemini → Groq), turn deadline enforcement | Verified via 8 resilience unit tests + 2 orchestrator failover integration tests (`pytest`) |

---

## 2. Detailed Engineering Walkthrough per Defect

### P0-1 — Vague Requests Must Not Mutate the Cart (`AG-14`, `INTENT-04`)

- **Root Cause:** `backend/app/agent/prompts.py` instructed the model to proactively search, add dishes, and call `preview_order` whenever the request plus profile provided constraints. On underspecified prompts like `"Order something good."` and `"something nice"`, Gemini treated the user's `veg`/`Bengaluru`/`₹500` profile as enough to pick an arbitrary dish (`D1804` / `D0210`) and mutate the DB cart.
- **Architectural Decision (Defense in Depth):**
  - A user's dietary/city profile is a **safety boundary**, never permission to select and add an arbitrary item.
  - **Prompt layer (`backend/app/agent/prompts.py`):** Rule 5 now explicitly prohibits calling `add_to_cart` or `preview_order` on vague or unresolved prompts lacking a concrete dish, cuisine, meal category, spice/flavor preference, or explicit cart/checkout signal.
  - **Deterministic code guardrail (`backend/app/agent/orchestrator.py`):** Added `is_underspecified_vague_request(user_text, has_prior_assistant_turns, cart_has_items)`. On a fresh thread with an empty cart, vague requests (`"Order something good."`, `"something nice"`, `"Get me food from that restaurant."`, `"make it two"` with empty cart) activate a hard orchestrator gate that blocks `add_to_cart` and `preview_order` with structured error `CLARIFICATION_REQUIRED`, forcing the model to ask one concise clarifying question without mutating DB state. Requests with concrete signals (e.g., `"Add a vegetarian dish to my cart."`, `"Order something spicy under ₹300..."`) or active cart/history context are never impeded.
- **Regression Tests:** `test_vague_request_and_checkout_readiness_classifiers`, `test_p0_1_vague_request_blocks_cart_mutation_and_preview` in `backend/tests/integration/test_agent_orchestrator.py`.

---

### P0-2 — Respect Existing Cart When User Signals Checkout Readiness (`AG-17`)

- **Root Cause:** `stream_agent_turn()` initialized a fresh conversation with `conversation.state_json == {}` and never loaded the user's persistent database cart before calling the LLM. Consequently, when a user who already had `D0001` in their DB cart opened a new chat and said `"I'm ready to order."`, the model assumed the cart was empty and called 0 tools.
- **Architectural Decision:**
  - **Authoritative Context Loading (`backend/app/agent/orchestrator.py` & `prompts.py`):** Every agent turn now reads `commerce_service.get_cart(db, user)` up front and injects a structured `[LIVE USER CART STATE]` summary into `build_system_prompt()` (marking restaurant/dish names as untrusted data and refreshing the snapshot after every `add_to_cart`, `view_cart`, or `place_order` tool call).
  - **Deterministic Checkout-Readiness Guardrail (`backend/app/agent/orchestrator.py`):** Added `is_checkout_readiness_signal(user_text)`. If the authenticated user has a non-empty DB cart, has no pending preview yet, signals checkout readiness (`"I'm ready to order."`, `"Checkout"`, `"Proceed to order"`), and the model still emits 0 tool calls on step 0, the orchestrator executes the real MCP `preview_order` tool (emitting authentic `tool_start`, `tool_end`, and `preview` SSE events), persists the server `OrderConfirmation`, feeds the tool output back to the model, and requires explicit confirmation on a subsequent turn — NEVER auto-placing the order.
- **Regression Tests:** `test_vague_request_and_checkout_readiness_classifiers`, `test_p0_2_existing_cart_respected_on_checkout_readiness_in_new_conversation` in `backend/tests/integration/test_agent_orchestrator.py`.

---

### P0-3 — Guard Against Empty or Degenerate Model Responses (`AG-16`)

- **Root Cause:** During `AG-16` (`"Show me my cart."`), `view_cart` succeeded (`Cart: 1 item(s), total ₹343.00`), but Gemini emitted `"_"` (12 tokens) as its final response. Because `"_"` is truthy in Python, `resp.text or "..."` returned `"_"` directly to the user.
- **Architectural Decision:**
  - **Detector (`is_degenerate_response` in `backend/app/agent/orchestrator.py`):** Strips all non-alphanumeric characters (explicitly excluding `_`, since Python `\w` matches underscores, while preserving ASCII + Devanagari alphanumerics) and flags any response with fewer than 2 alphanumeric characters (`None`, `""`, whitespace, `"_"`, `"..."`, `"?"`).
  - **1 Bounded Tool-Free Retry:** When a degenerate response occurs and turn deadline permits, the orchestrator runs at most one retry with `tool_schemas=[]`. Passing empty tool schemas guarantees the retry can **never** re-execute tools or duplicate cart mutations.
  - **Truthful Deterministic Fallback (`build_deterministic_tool_fallback`):** If the retry still returns degenerate text (or raises an error), the orchestrator constructs a structured, truthful summary strictly from actual server tool payloads (`latest_order`, `latest_preview`, `latest_cart`, `track_order`, `cancel_order`, `get_menu`, `search_restaurants`, or tool error summaries) — never inventing dishes, prices, or order statuses.
- **Regression Tests:** `test_is_degenerate_response_classifier`, `test_p0_3_degenerate_model_response_falls_back_to_truthful_cart_summary`, `test_p0_3_degenerate_retry_recovers_cleanly_without_reexecuting_tools` in `backend/tests/integration/test_agent_orchestrator.py`.

---

### P1-4 — Support Unknown Jain Metadata Conservatively (`AG-27`)

- **Root Cause:** `dishes.jain_friendly` was defined as `BOOLEAN NOT NULL` with no `jain_known` flag (unlike `allergens` + `allergens_known`), making it impossible at the database layer to represent dishes whose Jain compatibility is unknown/unverified.
- **Architectural Decision (Mirroring Proven Allergen Safety Pattern):**
  - **Data Model (`backend/app/models/entities.py`):**
    - Changed `Dish.jain_friendly` to `Mapped[bool | None]` (`nullable=True`).
    - Added `Dish.jain_known: Mapped[bool]` (`nullable=False, default=True, server_default=true()`).
    - Changed `OrderItem.jain_friendly` to `Mapped[bool | None]` (`nullable=True`) so non-Jain users (`veg`/`eggetarian`/`nonveg`) can still safely place orders for dishes whose Jain status is unverified without triggering an `IntegrityError` when snapshotting `order_items`.
  - **Policy Engine (`backend/app/services/policy_engine.py`):**
    - Added `is_jain_metadata_known(dish)` (`bool(dish.jain_known) and dish.jain_friendly is not None`).
    - For `diet == "jain"`, any dish where `not is_jain_metadata_known(dish)` is conservatively rejected with structured error `PolicyViolationError(code="JAIN_METADATA_UNKNOWN", status_code=422)`. Known `jain_friendly=False` continues to raise `DIET_VIOLATION`, and all existing allergen safeguards (`ALLERGEN_VIOLATION`, `ALLERGEN_METADATA_UNKNOWN`) are preserved untouched.
  - **Service, Schemas, Importer & Frontend:** Updated `commerce_service.py` (`jain_only` filter and `jain_dish_count` require `is_jain_metadata_known(d) and d.jain_friendly is True`), `schemas/commerce.py` (`DishOut`, `CartItemOut`, `OrderItemOut`), `scripts/import_dataset.py` (handles nullable inputs while preserving all 3,000 known dataset rows as `jain_known=True`), `tool_executor.py`, and `frontend/src/types.ts`.
- **Regression Tests:**
  - Unit: `test_jain_conservatively_rejects_unknown_or_null_jain_metadata` (`backend/tests/unit/test_policy_engine.py`)
  - API + DB: `test_p1_4_unknown_jain_metadata_api_db_and_menu` (`backend/tests/integration/test_commerce_and_security.py`)
  - Migration round-trip: `test_p1_4_alembic_migration_upgrade_and_downgrade` (`backend/tests/integration/test_commerce_and_security.py`)
  - Agent/MCP: `test_p1_4_agent_rejects_unknown_jain_dish_conservatively` (`backend/tests/integration/test_agent_orchestrator.py`)
  - Frontend types: `npm run build` (`tsc -b && vite build`) passed with 0 errors.

---

### P1-5 — Improve LLM Timeout and Rate-Limit Resilience (`INTENT-39`)

- **Root Cause:** `GeminiProvider` invoked `google.genai.Client` with no per-call timeout, retried up to 4 times with unbounded backoff (`2s + 4s + 8s` on top of slow calls), had no turn-level wall-clock deadline, and never failed over to `GroqProvider` even when `GROQ_API_KEY` was configured.
- **Architectural Decision:**
  - **Per-Call & Turn-Level Deadlines (`backend/app/core/config.py`, `llm_provider.py`, `orchestrator.py`):**
    - `LLM_REQUEST_TIMEOUT_SECONDS=25` enforced at BOTH transport level (`types.HttpOptions(timeout=...)` for Gemini, `httpx.AsyncClient(timeout=...)` for Groq) AND Python coroutine level (`asyncio.wait_for`).
    - `LLM_TURN_DEADLINE_SECONDS=75` shared across the entire agent turn so multi-step loops and retries can never stall past client deadlines.
  - **Bounded Retries Without Retry Storms:**
    - `LLM_MAX_RETRIES=2` (max 3 attempts per provider) with capped exponential backoff (`0.75s` → `1.5s`, max `4.0s`) and `Retry-After` header support.
    - `_compute_retry_delay()` aborts retries immediately if sleeping would leave `< 1.0s` before the turn deadline.
    - Non-retryable `4xx` client errors (`400`/`401`/`403`) fail fast on attempt 1.
  - **Cross-Provider Fallback Without Duplicate Tool Execution (`FallbackLLMProvider`):**
    - When `LLM_FALLBACK_ENABLED=true` and both `GEMINI_API_KEY` and `GROQ_API_KEY` are configured, `get_llm_provider()` wraps primary + secondary in `FallbackLLMProvider`.
    - Because tool execution happens strictly **outside** `llm.generate()` in `orchestrator.py`, and `GroqProvider` reads provider-neutral `llm_messages` (`role`, `content`, `tool_calls`, `tool_call_id`, `name`), a mid-turn failover from Gemini to Groq after step 1's `add_to_cart` **never** re-runs `add_to_cart` or duplicates cart mutations.
    - `AgentTurnResultOut.provider` and `.model` report the actual provider that answered.
    - If all providers fail, raises structured `AppError(code="LLM_PROVIDER_ERROR", status_code=503|504)` with sanitized `details.category` (`rate_limit` / `timeout` / `upstream_5xx` / `deadline_exceeded`) and `details.provider_failures` — explicitly stating `"No order was placed."`
- **Regression Tests:**
  - 8 unit tests in `backend/tests/unit/test_llm_resilience.py`
  - 2 orchestrator failover tests in `backend/tests/integration/test_agent_orchestrator.py` (`test_p1_5_fallback_mid_turn_does_not_duplicate_cart_mutation`, `test_p1_5_all_providers_failed_raises_clear_error_and_places_no_order`).

---

## 3. Database Migration & Rollback Instructions (`8b3c1f4d9a2e`)

### Revision Details
- **File:** `backend/migrations/versions/8b3c1f4d9a2e_nullable_jain_metadata.py`
- **Parent Revision:** `6613203521bb` (`initial_schema`)
- **Verified PostgreSQL Offline DDL (`alembic upgrade 6613203521bb:8b3c1f4d9a2e --sql`):**
  ```sql
  BEGIN;
  ALTER TABLE dishes ALTER COLUMN jain_friendly DROP NOT NULL;
  ALTER TABLE dishes ADD COLUMN jain_known BOOLEAN DEFAULT true NOT NULL;
  ALTER TABLE order_items ALTER COLUMN jain_friendly DROP NOT NULL;
  UPDATE alembic_version SET version_num='8b3c1f4d9a2e' WHERE alembic_version.version_num = '6613203521bb';
  COMMIT;
  ```
- **Verified PostgreSQL Rollback DDL (`alembic downgrade 8b3c1f4d9a2e:6613203521bb --sql`):**
  ```sql
  BEGIN;
  UPDATE dishes SET jain_friendly=false WHERE dishes.jain_friendly IS NULL;
  UPDATE order_items SET jain_friendly=false WHERE order_items.jain_friendly IS NULL;
  ALTER TABLE order_items ALTER COLUMN jain_friendly SET NOT NULL;
  ALTER TABLE dishes DROP COLUMN jain_known;
  ALTER TABLE dishes ALTER COLUMN jain_friendly SET NOT NULL;
  UPDATE alembic_version SET version_num='6613203521bb' WHERE alembic_version.version_num = '8b3c1f4d9a2e';
  COMMIT;
  ```

### Apply / Rollback Commands (Against a Target Non-Production or Approved Maintenance DB)
```powershell
cd d:\Twiggy\backend
# Apply migration (preserves all 3,000 existing dish boolean values with jain_known=true):
d:\Twiggy\.venv\Scripts\alembic.exe upgrade head

# Verify current revision:
d:\Twiggy\.venv\Scripts\alembic.exe current

# Roll back migration safely (coalesces NULL jain_friendly to FALSE before restoring NOT NULL):
d:\Twiggy\.venv\Scripts\alembic.exe downgrade 6613203521bb
```
*(Note: Production Neon DB was NOT migrated during this remediation task per Rule 5. Apply `alembic upgrade head` against Neon during your approved deployment window.)*

---

## 4. PostgreSQL Verification Status & Isolated Runbook

- **Current Execution Status:** **`BLOCKED (Environment Prerequisite Missing — Production Neon Intentionally Untouched)`**
  - Host inspection confirmed neither Docker (`docker`) nor local PostgreSQL (`psql` / `pg_isready` / `C:\Program Files\PostgreSQL`) is installed on this Windows machine.
  - Per Critical Rule 5, the production Neon database configured in `.env` was **not** accessed or modified.
  - SQLite test results are **not** claimed as PostgreSQL verification.
- **Prepared Verification Artifacts:**
  1. Verified PostgreSQL DDL compilation offline via `alembic upgrade/downgrade --sql` (0 errors, clean `PostgresqlImpl` transactional DDL above).
  2. Created dedicated isolated PostgreSQL verification suite `backend/tests/integration/test_postgres_transactions.py` covering all 5 required transactional workflows (`FOR UPDATE` confirmation consumption, 6-thread concurrent placement, cart snapshot tamper rejection, per-user isolation, order lifecycle transitions + nullable Jain metadata). It strictly requires `TEST_POSTGRES_URL`, aborts if `TEST_POSTGRES_URL == DATABASE_URL` or points to `neon.tech` without an explicit isolated test-branch flag, and tests full Alembic upgrade + downgrade + re-upgrade.
- **Exact Command to Execute Once an Isolated Local/Docker PostgreSQL Database Is Available:**
  ```powershell
  # Option A: Local Docker PostgreSQL container
  docker run --rm --name twiggy-pg-test -e POSTGRES_USER=twiggy_test -e POSTGRES_PASSWORD=twiggy_test -e POSTGRES_DB=twiggy_test -p 5433:5432 -d postgres:16-alpine
  $env:TEST_POSTGRES_URL = "postgresql+psycopg://twiggy_test:twiggy_test@localhost:5433/twiggy_test"
  d:\Twiggy\.venv\Scripts\pytest.exe d:\Twiggy\backend\tests\integration\test_postgres_transactions.py -v
  docker stop twiggy-pg-test
  ```

---

## 5. Exact Verification Commands & Actual Outputs

### Command 1 — Backend Static Analysis (`ruff`) & Full Test Suite (`pytest`)
```powershell
d:\Twiggy\.venv\Scripts\ruff.exe check d:\Twiggy\backend\app d:\Twiggy\backend\tests
d:\Twiggy\.venv\Scripts\pytest.exe d:\Twiggy\backend\tests -v
```
**Actual Output:**
```text
All checks passed!
RUFF_BACKEND_EXIT=0
============================= test session starts =============================
platform win32 -- Python 3.12.4, pytest-9.2.0, pluggy-1.7.0
rootdir: d:\Twiggy\backend
collected 96 items

backend\tests\integration\test_agent_orchestrator.py ..............      [ 14%]
backend\tests\integration\test_commerce_and_security.py ................ [ 31%]
.......                                                                  [ 38%]
backend\tests\integration\test_e2e_sse_and_lifecycle.py .                [ 39%]
backend\tests\integration\test_mcp_protocol.py .                         [ 40%]
backend\tests\integration\test_postgres_transactions.py sssss            [ 45%]
backend\tests\unit\test_eta.py ........                                  [ 54%]
backend\tests\unit\test_evals_harness.py ....                            [ 58%]
backend\tests\unit\test_lifecycle.py ..............                      [ 72%]
backend\tests\unit\test_llm_resilience.py ........                       [ 81%]
backend\tests\unit\test_policy_engine.py ............                    [ 93%]
backend\tests\unit\test_security.py ......                               [100%]

================= 91 passed, 5 skipped, 5 warnings in 14.56s ==================
```
*(All 5 skipped tests are strictly `test_postgres_transactions.py`, which skips cleanly when `TEST_POSTGRES_URL` is unset.)*

### Command 2 — Frontend TypeScript Type-Check & Production Build
```powershell
cd d:\Twiggy\frontend; npm run build
```
**Actual Output:**
```text
> twiggy-genie-frontend@1.0.0 build
> tsc -b && vite build

vite v6.4.6 building for production...
✓ 1587 modules transformed.
dist/index.html                   0.76 kB │ gzip:  0.45 kB
dist/assets/index-DXfkyl6n.css   22.74 kB │ gzip:  4.81 kB
dist/assets/index-TP1wIQ9n.js   219.88 kB │ gzip: 64.22 kB
✓ built in 2.79s
```

### Command 3 — Offline PostgreSQL Migration SQL Compilation Check
```powershell
$env:DATABASE_URL="postgresql+psycopg://offline_check:offline_check@localhost:5432/offline_check"
cd d:\Twiggy\backend
d:\Twiggy\.venv\Scripts\alembic.exe upgrade 6613203521bb:8b3c1f4d9a2e --sql
d:\Twiggy\.venv\Scripts\alembic.exe downgrade 8b3c1f4d9a2e:6613203521bb --sql
```
**Actual Output:** Exit code `0`; generated valid PostgreSQL transactional DDL for both upgrade and downgrade (reproduced in Section 3).

### Command 4 — Frozen Audit Specification Integrity Verification
```powershell
Get-FileHash -Algorithm SHA256 d:\Twiggy\audit\expected_results.json,d:\Twiggy\audit\test_manifest.json
```
**Actual Output:**
- `audit/expected_results.json`: `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` (unchanged)
- `audit/test_manifest.json`: `D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1` (unchanged)

---

## 6. Remaining Unresolved Issues & Scope Boundaries

1. **Live Isolated PostgreSQL Execution (`BLOCKED` locally):** Requires a local/Docker PostgreSQL instance or isolated Neon test branch (`TEST_POSTGRES_URL`) to run the 5 prepared tests in `backend/tests/integration/test_postgres_transactions.py`.
2. **Production Neon Migration Pending:** Revision `8b3c1f4d9a2e` has not been applied to the production Neon DB (deliberately untouched during remediation); run `alembic upgrade head` during deployment.
3. **Dataset City-Cuisine Coverage Gaps (Not an App Bug):** Four official intents (`INTENT-15`, `INTENT-20`, `INTENT-29`, `INTENT-34`) request dish categories absent in the target city (`0` biryani dishes in Delhi/Pune; `0` desserts in Mumbai/Hyderabad). Documented in `audit/development/DATASET_COVERAGE_FINDINGS.md`.
4. **Live Unchanged Third-Party Audit Rerun (`PENDING`):** Per remediation instructions, `audit/run_audit.py` was **not** re-run automatically. Note that in the existing frozen `audit/run_audit.py` script, `AG-27` specifically tests inserting `NULL` into `dishes.jain_friendly` — with migration `8b3c1f4d9a2e`, `NULL` insertion now succeeds on the DB schema; to evaluate `AG-27` end-to-end against a live LLM in a future audit cycle, the auditor will observe the schema accepting `NULL` and backend policy rejecting it with `JAIN_METADATA_UNKNOWN`.
5. **Interactive Frontend Browser E2E & Public Cloud Deployment (`NOT VERIFIED`):** Live browser UI verification and public Render/Vercel deployment remain separate pre-submission milestones.

---

## 7. Readiness Statement

All confirmed P0 and P1 application defects are fixed, linted (`ruff`: 0 errors), type-checked (`tsc -b`: 0 errors), and regression-tested (`91/91` non-PG backend tests passing, `0` frozen audit artifacts altered, production Neon DB untouched). The codebase is ready for an **independent, unchanged rerun of the frozen third-party audit**.
