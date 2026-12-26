# Twiggy Genie — Final Pre-Submission Fix Report

- **Date:** `2026-12-26`
- **Repository:** `D:\Twiggy` (`https://github.com/GULSHANKUMAR6079/twiggy-genie`)
- **Baseline:** Branch `main`, starting commit `5ca745d` (`Optimize Genie streaming and harden tool execution`)
- **Scope:** Strictly the 6 approved final-fix items (plus the follow-up production-domain sync across `test_cors.py`, `README.md`, `ARCHITECTURE.md`, and this report). No unrelated P2/P3 refactors, no migration edits, no schema/guardrail changes, no frontend source changes, no production configuration changes, no commits, no pushes, and no deployments were performed. Existing untracked `FINAL_REQUIREMENT_AUDIT.md` was preserved untouched.

---

## 1. Changes Made

### 1.1 CORS Wildcard Removal & Explicit Origin Enforcement (`P2-1` / `REQ-T2`)
- **`backend/app/main.py`:** Removed the unconditional `+ ["*"]` wildcard origin from `CORSMiddleware` and enabled spec-compliant credentialed cross-origin requests strictly for explicitly configured origins:
  - `allow_origins=settings.cors_origin_list` (no wildcard, no permissive `allow_origin_regex`).
  - `allow_credentials=True` (works cleanly with explicit `Origin` matching and preserves `Authorization: Bearer ...` and credentialed browser requests).
  - Preserved `allow_methods=["*"]`, `allow_headers=["*"]`, and `expose_headers=["Mcp-Session-Id", "X-Request-Id"]`.
- **`backend/app/core/config.py`:**
  - Updated default `cors_origins` to `"http://localhost:5173,http://127.0.0.1:5173"` so both standard local Vite dev origins are supported out of the box (consistent with `docker-compose.yml`).
  - Hardened `cors_origin_list` to strip whitespace and accidental trailing slashes (`/`), deduplicate entries, and explicitly discard any `"*"` wildcard token so misconfiguration cannot re-enable arbitrary-origin reflection under `allow_credentials=True`.
- **`.env.example`:** Updated `CORS_ORIGINS` default and comment to document explicit comma-separated origins (including setting the live Vercel production origin on Render).
- **`backend/tests/integration/test_cors.py` *(new — 5 focused tests)*:** Added deterministic integration/unit tests covering default local dev origins without wildcards, allowed production (`https://frontend-six-gamma-m0pzlon78d.vercel.app`, including trailing-slash normalization from `https://frontend-six-gamma-m0pzlon78d.vercel.app/`) + local origins with `Access-Control-Allow-Credentials: true` and `Vary: Origin`, preflight (`400 Disallowed CORS origin`) and simple-request rejection of disallowed and lookalike domains (`https://frontend-six-gamma-m0pzlon78d.vercel.app.evil.com`), stripping of `"*"` if passed in `CORS_ORIGINS`, and authenticated `GET /api/users/me` origin enforcement.

### 1.2 Optional `render.yaml` Configuration (`P3-1`)
- **`render.yaml`:** Added explicit `GEMINI_THINKING_BUDGET` with value `"128"` immediately after `GEMINI_MODEL`. This matches `backend/app/core/config.py:21` (`gemini_thinking_budget: int | None = 128`), `.env.example:10` (`GEMINI_THINKING_BUDGET=128`), and the existing `render.yaml` convention for non-secret LLM defaults (`LLM_PROVIDER`, `GEMINI_MODEL`, `GROQ_MODEL`, `LLM_FALLBACK_ENABLED`). Secret and per-environment keys (`DATABASE_URL`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `CORS_ORIGINS`) remain `sync: false` and live Render settings were not modified.

### 1.3 Historical Evaluation Report Clarification (`P1-3`)
- **`EVALUATION_REPORT.md`:** Added a prominent **Historical Status Notice** at the top clearly identifying the execution timestamp (`2026-12-25T09:45:50Z`), code revision (`not-a-git-repo`, pre-initial-commit `a39fabf`), and historical pre-remediation status so the archived `90.0% (36/40)` / `0.0%` violation results are preserved verbatim without being represented as fresh evidence for `5ca745d`. Zero historical numbers, table rows, or diagnostics were altered or fabricated.

### 1.4 Documentation Synchronization (`P1-2` / `REQ-S3`)
- **`README.md`:** Synchronized the confirmed public Vercel Production Domain (`https://frontend-six-gamma-m0pzlon78d.vercel.app`), historical Vercel SSO note, feature/verification matrix, Alembic migration head (`9c4e2a7f1b0d`), exact backend test count (`150` at `5ca745d` + `5` new CORS tests = `155` total: `146` SQLite-isolated + `9` live PG 16), exact frontend test count (`50/50` across 7 suites), genuine asynchronous streaming (`GeminiProvider` + `GEMINI_THINKING_BUDGET=128` + `GroqProvider` + `FallbackLLMProvider`), permanent Cart navigation, optimistic cart & PostgreSQL locking, customer-friendly `Order #TG-XXXXX` Orders view, explicit `CORS_ORIGINS` behavior, live read-only remote HTTPS `/mcp` verification results, historical status of `EVALUATION_REPORT.md`, and updated documentation index links.
- **`ARCHITECTURE.md`:** Synchronized deployment/technology table with the confirmed public Vercel Production Domain (`https://frontend-six-gamma-m0pzlon78d.vercel.app`), Commerce API (consolidated queries, PostgreSQL `SELECT ... FOR UPDATE` cart locking, `TG-XXXXX` order numbers), MCP lightweight auth + 60s `last_used_at` throttling, Genie genuine async streaming + LLM-only catalog compaction + parallel read-only tool hardening, React frontend architecture (`AppNavigation.tsx`, `cartOptimistic.ts`, `chatSync.ts`, `orderUi.ts`), explicit `CORSMiddleware` policy, Alembic migration chain through head `9c4e2a7f1b0d`, replaced the outdated *"post-tool chunked text stream"* trade-off entry with the actual `5ca745d` genuine streaming architecture, and updated Section 11 limitations.
- **`docs/AI_USAGE_LOG.md`:** Extended the verifiable timeline from commit `8580178` through commits `c369c53`, `9ea38fd`, `4be2840`, `715c871`, `ce9aaee`, `4ad7c9f`, `5ca745d`, the read-only final requirement audit (`FINAL_REQUIREMENT_AUDIT.md`), and this final-fix pass (`FINAL_FIX_REPORT.md`), citing only verifiable commits, reports, and executed test counts.

---

## 2. Files Modified & Added

| File | Action | Purpose |
|---|---|---|
| `backend/app/main.py` | Modified | Remove `+ ["*"]` wildcard from `CORSMiddleware`; enable `allow_credentials=True` for explicit `settings.cors_origin_list` |
| `backend/app/core/config.py` | Modified | Default `cors_origins` to `http://localhost:5173,http://127.0.0.1:5173`; normalize trailing `/` and exclude `"*"` in `cors_origin_list` |
| `backend/tests/integration/test_cors.py` | Added | 5 focused regression tests for explicit allowed/disallowed origins, wildcard stripping, and credentialed requests |
| `.env.example` | Modified | Document explicit comma-separated `CORS_ORIGINS` (local dev defaults + Render Vercel origin guidance) |
| `render.yaml` | Modified | Explicitly declare `GEMINI_THINKING_BUDGET: "128"` consistent with `config.py` and `.env.example` |
| `EVALUATION_REPORT.md` | Modified | Add historical pre-remediation snapshot notice while preserving all original data verbatim |
| `README.md` | Modified | Synchronize with `5ca745d` + final-fix pass (`9c4e2a7f1b0d`, `150`/`155` backend, `50` frontend, genuine streaming, `GEMINI_THINKING_BUDGET`, remote MCP, Vercel SSO note) |
| `ARCHITECTURE.md` | Modified | Synchronize architecture, migration chain (`9c4e2a7f1b0d`), genuine async streaming, CORS policy, and limitations |
| `docs/AI_USAGE_LOG.md` | Modified | Extend verifiable timeline and engineering summary through `5ca745d` and final-fix pass |
| `FINAL_FIX_REPORT.md` | Added | This final-fix verification report |

*Preserved untouched:* `FINAL_REQUIREMENT_AUDIT.md`, all `9/9` frozen audit artifacts (`0` SHA-256 mismatches), all Alembic migrations, all frontend source files, all policy/guardrail/simulator/ETA/SSE/concurrency implementations.

---

## 3. Public Vercel Access Findings (`P1-1`)

### Root Cause of Vercel SSO on the Documented URL
Read-only HTTP probes (`follow_redirects=False`) across Vercel candidate URLs revealed:

| URL Probed | HTTP Status | Redirect / Observed Behavior | Ownership / Analysis |
|---|---:|---|---|
| `https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app` *(previously in `README.md`)* | **`302`** | Redirects to `https://vercel.com/sso-api` | **This project's immutable deployment-hash URL (`k6v24hroi`)**, protected by Vercel Authentication under Deployment Protection |
| `https://twiggy-genie-gulshan-kumars-projects-fc28828f.vercel.app` | **`302`** | Redirects to `https://vercel.com/sso-api` | Team-scoped project alias — also protected by Vercel Authentication |
| `https://twiggy-genie-git-main-gulshan-kumars-projects-fc28828f.vercel.app` | **`302`** | Redirects to `https://vercel.com/sso-api` | Git-branch preview URL — protected by Vercel Authentication |
| `https://twiggy-genie.vercel.app` | **`200`** | `<title>Twiggy Genie · What sounds good?</title>`, `/style.css` + `/app.js`, wordmark `✦ twiggy.` | **NOT THIS PROJECT** — belongs to an unrelated Vercel account (our `frontend/index.html` uses `<title>Twiggy Genie — AI Food Ordering</title>` and Vite `/assets/*.js`) |

### Confirmed Public Production Domain Resolution
1. **Manually Verified Public Production Domain:** **`https://frontend-six-gamma-m0pzlon78d.vercel.app`** — manually confirmed by the project owner to load publicly in an incognito browser without a Vercel Authentication (SSO) prompt.
2. **Historical Root Cause Preserved:** The earlier documented URL (`https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app`) is a **per-deployment hash URL** on the team-scoped `*-gulshan-kumars-projects-fc28828f.vercel.app` domain. Under Vercel's **Standard Protection**, deployment-hash, branch, and team-scoped URLs remain protected behind Vercel Authentication (`302` → `vercel.com/sso-api`), while the assigned Production Domain (`https://frontend-six-gamma-m0pzlon78d.vercel.app`) serves public traffic without disabling authentication globally.
3. **Unrelated Short Alias Warning Preserved:** `https://twiggy-genie.vercel.app` belongs to an unrelated Vercel account (`<title>Twiggy Genie · What sounds good?</title>`) and must **not** be used for this project.
4. **Documentation & Test Alignment:** `README.md`, `ARCHITECTURE.md`, `FINAL_FIX_REPORT.md`, and `backend/tests/integration/test_cors.py` have been synchronized to reference `https://frontend-six-gamma-m0pzlon78d.vercel.app`.

---

## 4. Safe Remote HTTPS MCP Verification Results (`P2-5` / `REQ-L3`)

Executed directly against live Render (`https://twiggy-genie-api-e9rq.onrender.com`) using the official MCP Python SDK (`mcp.client.streamable_http` + `ClientSession`) with an isolated evaluation identity and strictly read-only tool invocation (zero cart or order mutations; zero tokens or secrets printed):

| Step | Remote Endpoint / Action | Result | Observed Evidence |
|---|---|---|---|
| **1. Unauthenticated rejection** | `POST /mcp` (no `Authorization` header) | **PASS** | `HTTP 401`, `error.code = "MISSING_TOKEN"` |
| **2. Isolated test identity** | `POST /api/eval/token` (`diet="veg"`, `allergens=["peanuts"]`, `city="Bengaluru"`, `budget=500`) | **PASS** | `HTTP 201` (`5,274.2 ms`), isolated eval token minted (`tg__REDACTED`) |
| **3. Remote Streamable HTTP init & discovery** | `streamable_http_client("https://twiggy-genie-api-e9rq.onrender.com/mcp")` → `session.initialize()` + `session.list_tools()` | **PASS** | `server_name = "Twiggy Genie MCP Server"`, `protocol_version = "2025-11-25"`, **exact `8/8` tools**: `add_to_cart`, `cancel_order`, `get_menu`, `place_order`, `preview_order`, `search_restaurants`, `track_order`, `view_cart` (`12,978.4 ms`) |
| **4. Read-only tool invocation** | `session.call_tool("search_restaurants", {"city": "Bengaluru", "veg_only": True, "limit": 2})` | **PASS** | `is_error = False`, `result_count = 2`, `sample_ids = ["R031", "R001"]`, `sample_cities = ["Bengaluru"]` (`3,170.9 ms`) |
| **5. Immediate cleanup & revocation proof** | `POST /api/auth/logout` → retry `POST /mcp` with revoked token | **PASS** | Logout `HTTP 204`; subsequent `POST /mcp` rejected with `HTTP 401`, `error.code = "TOKEN_REVOKED"` |

*Note on live Render CORS preflight observed before deploying our CORS fix:* Live Render (still running `5ca745d`) currently returns `Access-Control-Allow-Origin: *` for every origin (`https://evil.example.com` included), confirming why deploying our `main.py` fix after setting `CORS_ORIGINS` on Render is valuable.

---

## 5. Tests & Verification Commands Actually Executed

| Check | Exact Command / Scope | Result |
|---|---|---|
| **Focused CORS Regression Suite** | `.venv\Scripts\pytest.exe backend\tests\integration\test_cors.py -vv` *(re-run after updating domain to `https://frontend-six-gamma-m0pzlon78d.vercel.app`)* | **PASS** — `5 passed, 0 failed` (`4.31s`) |
| **Full Backend Suite (SQLite isolation)** | `$env:DATABASE_URL="sqlite:///:memory:"; .venv\Scripts\pytest.exe backend\tests -q -rs` | **PASS** — **`146 passed, 9 skipped, 0 failed`** (`exit 0`; the `9` skipped tests are `test_postgres_transactions.py` awaiting `TEST_POSTGRES_URL`, previously verified `9/9 PASS` on live isolated PG 16.16 at `5ca745d` with zero DB/migration/commerce/concurrency changes since) |
| **Ruff Linter (with `backend/pyproject.toml`)** | `cd backend; ..\.venv\Scripts\ruff.exe check app tests ..\scripts\import_dataset.py` | **PASS** — `All checks passed!` (`exit 0`) |
| **Ruff Linter (`backend/app` + `backend/tests`)** | `.venv\Scripts\ruff.exe check backend\app backend\tests` | **PASS** — `All checks passed!` (`exit 0`) |
| **Alembic Head Verification** | `cd backend; ..\.venv\Scripts\alembic.exe heads` | **PASS** — `9c4e2a7f1b0d (head)` |
| **Frontend Tests & Build** | *(No frontend source files modified in this pass; verified `50/50 passed` + clean `tsc -b && vite build` at baseline `5ca745d`)* | **UNCHANGED / NOT RE-RUN** |
| **Git Diff Hygiene (`git diff --check`)** | `git diff --check` | **PASS** — `exit 0` (`0` whitespace errors or conflict markers) |
| **Frozen Audit Artifact Integrity (`9/9`)** | SHA-256 check across all 9 frozen files in `audit/` & `data/raw/intents.json` | **PASS** — `9/9` exact match (`0` mismatches) |
| **Documentation Local Link Check** | Verified all relative Markdown links in `README.md`, `ARCHITECTURE.md`, `docs/AI_USAGE_LOG.md`, `EVALUATION_REPORT.md` | **PASS** — `0` broken local links |
| **Modified-File Secret Scan** | Regex scan across all 9 modified/added code & doc files | **PASS** — `0` real secrets (only pre-existing `.env.example:4` / `config.py:15` local placeholder connection strings) |

---

## 6. Remaining Unresolved Findings (Intentionally Out of Scope)

The following lower-severity items from `FINAL_REQUIREMENT_AUDIT.md` were intentionally left untouched per the strict approved scope:
- **P1-3 (Fresh 40-Intent Eval Run on `5ca745d`):** `EVALUATION_REPORT.md` is now clearly marked as a historical pre-remediation snapshot; running a fresh 40-intent sweep against `5ca745d` awaits a fresh daily Gemini quota window.
- **P2-2 (`REQ-P1`):** Concurrent `track_order` simulator transition event race (`commerce_service.py:1141-1166`).
- **P2-3 (`REQ-J2`):** Synchronous `SessionLocal()` inside `async def stream_order_tracking` (`api/orders.py:84-108`) and multi-order initial SSE refresh fan-out (`OrdersView.tsx:487-527`).
- **P2-4 (`REQ-P1`):** `Order.estimated_delivery_at` using simulator completion (`+990s`) rather than Haversine `eta_minutes`.
- **P3-2 / P3-3 / P3-4:** Dish-name sanitization inside `_compact_dish_for_llm`, Discover card keyboard focus + 3 secondary UI error banners, and UI/MCP Inspector screenshots in `docs/screenshots/`.

---

## 7. Production Actions Still Requiring User Approval

Before committing, pushing, deploying, or submitting to the AccioJob portal:

1. **Public Vercel Production Domain (`P1-1`) — CONFIRMED (Manually Verified in Incognito):**
   - Confirmed Production URL: **`https://frontend-six-gamma-m0pzlon78d.vercel.app`** (manually confirmed accessible in an incognito browser under Standard Protection; earlier deployment hash URL `...-k6v24hroi-...` remains behind Vercel SSO and `https://twiggy-genie.vercel.app` belongs to an unrelated account).
2. **Verify Render `CORS_ORIGINS` BEFORE Deploying the CORS Fix (Critical!):**
   - Because `backend/app/main.py` now enforces `allow_origins=settings.cors_origin_list` without `+ ["*"]`, verify in **Render Dashboard → `twiggy-genie-api` → Environment** that `CORS_ORIGINS` explicitly contains `https://frontend-six-gamma-m0pzlon78d.vercel.app` (for example: `https://frontend-six-gamma-m0pzlon78d.vercel.app,http://localhost:5173,http://127.0.0.1:5173`, plus `http://localhost:6274` if connecting browser-based MCP Inspector to Render).
   - If `CORS_ORIGINS` on Render is missing `https://frontend-six-gamma-m0pzlon78d.vercel.app`, browser requests from Vercel will be blocked once this commit is deployed.
3. **Review, Commit, Push & Deploy:**
   - `README.md`, `ARCHITECTURE.md`, `FINAL_FIX_REPORT.md`, and `backend/tests/integration/test_cors.py` are now synchronized with `https://frontend-six-gamma-m0pzlon78d.vercel.app`. Review `git diff`, then commit, push to `main`, and redeploy Render (after confirming `CORS_ORIGINS`) when ready.
