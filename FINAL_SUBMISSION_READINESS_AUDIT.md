# Twiggy Genie — Final Hackathon Submission Readiness Audit

**Audit Date & Time:** `2026-12-26 01:46 IST` (`2026-12-25T20:16Z`)  
**Submission Target:** AccioJob AI Engineer Round 2 — Deadline: **27 December 2026, 11:59 PM IST** (~46 hours remaining)  
**Audit Mode:** Strictly read-only inspection (`0` application source files modified, `0` frozen audit artifacts modified, `0` secrets exposed, `0` fabricated results).

---

## Executive Verdict: **NOT READY FOR SUBMISSION YET — `GO` ONLY AFTER CLOSING 5 P0 DEPLOYMENT & REPOSITORY BLOCKERS**

Twiggy Genie's **engineering core, backend safety guardrails, Streamable HTTP MCP server, and PostgreSQL 16 transaction integrity are strong and hackathon-competitive** (`100/100` backend tests passing including live PostgreSQL 16.16 concurrency & migration tests, `0` critical security failures, `16/16` live MCP protocol tests passing, `0%` safety constraint violations).

However, **the project cannot be submitted in its current state** because two mandatory top-level submission requirements are completely unexecuted:
1. **No public GitHub repository exists** (`d:\Twiggy\.git` is not initialized — `0` commits, `0` remote).
2. **No live public deployment exists** (neither the Render backend/`/mcp` endpoint nor the Vercel frontend is live or publicly verified; `render.yaml` is missing `GROQ_MODEL`; production Neon PostgreSQL has not yet been migrated to revision `8b3c1f4d9a2e`).
3. **Required Engineering rubric artifacts are missing or stale:** no **AI Usage Log**, `0` captured screenshots in `docs/screenshots/`, stale metrics/revisions in `README.md` & `ARCHITECTURE.md` (`71/71` vs actual `100/100`; `6613203521bb` vs actual `8b3c1f4d9a2e`), and post-remediation live LLM evaluation / frozen rerun has not yet been executed on a fresh Gemini quota window.

| Dimension | Current Verdict | Estimated Score Impact (if submitted as-is) |
|---|---|---|
| Core Engineering & Safety (M1, M2, M3 local, M5) | **STRONG (Local + Live PG 16 Verified)** | High locally, **heavily penalized without live URL** |
| Conversational Agent & Evals (M4, M6) | **PARTIAL** (P0/P1 fixes verified locally & on `AG-01..19`; full post-fix 70-scenario rerun pending fresh Gemini quota) | Moderate risk on hidden multi-turn/quota tests |
| Live Deployment & Public GitHub (Phase 3 + Engineering) | **FAIL / BLOCKED** | **Critical Blocker** (50% live project evaluation cannot run) |

---

## 1. Requirement-by-Requirement Rubric Audit

### Summary Scorecard (100 Core Points + 30 Bonus Points, Capped at 100)

| Rubric Module | Max Pts | Local / Automated Status | Live Deployed Status | Overall Verdict |
|---|---:|---|---|---|
| **M1 — Auth and Profile** | 10 | **PASS** | **NOT VERIFIED** | **PARTIAL** *(code complete; awaiting live deploy)* |
| **M2 — Commerce API** | 15 | **PASS** | **NOT VERIFIED** | **PARTIAL** *(code complete; awaiting live deploy)* |
| **M3 — MCP Server** | 20 | **PASS** | **NOT VERIFIED** | **PARTIAL** *(local `/mcp` verified; remote HTTPS `/mcp` not deployed)* |
| **M4 — Genie Agent** | 20 | **PARTIAL** | **NOT VERIFIED** | **PARTIAL** *(post-fix full 70-scenario rerun & live deploy pending)* |
| **M5 — Guardrails** | 15 | **PASS** | **NOT VERIFIED** | **PARTIAL** *(all 6 backend guardrails verified incl. PG 16; awaiting live deploy)* |
| **M6 — Evaluation** | 10 | **PARTIAL** | N/A | **PARTIAL** *(40/40 ran pre-remediation; needs post-fix rerun + README sync)* |
| **Engineering & Docs** | 10 | **FAIL** | **FAIL** | **FAIL** *(no GitHub repo, no live deploy, no AI usage log, stale README)* |
| **Bonus Features** | +30 | **PARTIAL** *(Hinglish + SSE Tracking + Explicit Prefs)* | **NOT VERIFIED** | **DEFER** *(do not expand until all P0s pass)* |

---

### Detailed Requirement Matrix & Evidence

#### M1 — Auth and Profile (10 Points)

| Requirement | Status | Concrete Evidence |
|---|---|---|
| Signup and login | **PASS (Local)** | `backend/app/api/auth.py` (`POST /api/auth/signup`, `/api/auth/login`, `/api/auth/logout`); Argon2id hashing + 256-bit opaque SHA-256 hashed Bearer tokens; Audit #1 & Rerun #2 `10/10 AUTH PASS`. |
| Evaluation token contract (`/api/eval/token`) | **PASS (Local)** | `POST /api/eval/token` accepts `{diet, allergens, city, budget}` supporting `veg`, `jain`, `eggetarian`, `nonveg`; creates fresh isolated user per call; verified in `test_commerce_and_security.py`, `test_mcp_protocol.py`, and live PG 16 tests. |
| User profile & updates (`GET/PATCH /api/users/me`) | **PASS (Local)** | `backend/app/services/auth_service.py`; `ProfileView.tsx` supports live edits immediately enforced by policy engine. |
| Delivery address management | **PASS (Local)** | `addresses` table + `POST /api/users/me/addresses` + auto city-center fallback for eval users (`commerce_service.py:_get_user_delivery_address`). |
| Diet, allergens & default budget | **PASS (Local)** | `user_profiles` table; canonical allergen normalization (`peanuts` → `peanut`, etc.); `default_budget` stored as `Numeric(10, 2)`. |
| Cart ownership, order ownership & user isolation | **PASS (Local + PG 16)** | `carts.user_id UNIQUE`; explicit `user_id` ownership checks raising `403 Forbidden`; verified in `SEC-03`, `SEC-04`, `MCP-01..16`, and live PG 16 `test_pg_user_isolation`. |

#### M2 — Commerce API (15 Points)

| Requirement | Status | Concrete Evidence |
|---|---|---|
| Restaurant search & all filters (city, cuisine, veg, Jain, price, rating, ETA, open/closed, spice, query) | **PASS (Local)** | `backend/app/api/restaurants.py` + `commerce_service.py:search_restaurants`; Audit #1 & Rerun #2 `13/13 COM PASS`. |
| ETA calculation (`prep + distance-based travel`) | **PASS (Local)** | `backend/app/services/eta.py`: `total = prep_minutes + handoff_minutes + ceil(haversine_km / avg_speed_kmph * 60)`; explicitly tagged `simulated=True, method="haversine_straight_line"`; `8/8` unit tests in `test_eta.py`. |
| Menu retrieval | **PASS (Local)** | `GET /api/restaurants/{restaurant_id}/menu` returns dish veg_type, nullable `jain_friendly`, `jain_known`, spice_level, allergens, `allergens_known`, `Decimal` price, prep_minutes, rating, availability, and `compatible_with_profile`. |
| Cart management & server-side pricing | **PASS (Local)** | `backend/app/api/cart.py` (GET/POST/PATCH/DELETE/clear); ignores client prices; `Decimal` totals; `CheckConstraint("quantity > 0")` verified on live PG 16. |
| Order lifecycle & deterministic simulator | **PASS (Local + PG 16)** | `backend/app/services/lifecycle.py`: lazy deterministic progression `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`; persisted `order_status_events`; `14/14` unit tests + `8/8 ORD` audit tests + live PG 16 test. |
| Closed restaurant rejection | **PASS (Local)** | `policy_engine.py:validate_restaurant_open` rejects `add_to_cart`, `preview_order`, and `place_order` with `422 RESTAURANT_CLOSED`; verified in `SEC-13` & `COM-13`. |

#### M3 — MCP Server (20 Points)

| Requirement | Status | Concrete Evidence |
|---|---|---|
| Remote Streamable HTTP at `/mcp` | **PARTIAL** *(Local PASS / Remote NOT VERIFIED)* | `backend/app/mcp/server.py` (`mcp==1.30.0`, `FastMCP`, `stateless_http=True`); mounted at `/mcp` and `/mcp/` in `backend/app/main.py` without 307 redirects. Verified locally over HTTP; **not yet deployed to public HTTPS**. |
| Per-user Bearer authentication | **PASS (Local)** | `MCPBearerAuthMiddleware` verifies `Authorization: Bearer <token>` via DB hash lookup, binds `current_mcp_user_id` ContextVar (reset in `finally:`), rejects missing/invalid/expired tokens with `401`. No tool accepts `user_id`. |
| Exact 8 required tool names | **PASS (Local)** | Verified via `session.list_tools()` in `test_mcp_protocol.py` and `MCP-01..16`: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`. |
| Strict typed input & output schemas | **PASS (Local)** | Pydantic v2 models with `structured_output=True` on all 8 tools; invalid payloads rejected cleanly (`SEC-15`, `MCP-16`). |
| Real MCP client interoperability | **PARTIAL** *(SDK PASS / MCP Inspector UI NOT CAPTURED)* | Verified with official `mcp.client.streamable_http.streamable_http_client` + `ClientSession` (`test_mcp_protocol.py`, `16/16` audit tests). Interactive MCP Inspector verification against live HTTPS `/mcp` still pending. |
| Preview confirmation ID, expiry, snapshot, ownership, replay & concurrency | **PASS (Local + PG 16)** | Cryptographic `cnf_` IDs; `300s` TTL; `cart.version` + SHA-256 `cart_snapshot_hash`; ownership `403`; `SELECT ... FOR UPDATE` + conditional `UPDATE ... WHERE consumed_at IS NULL` + `UNIQUE(orders.confirmation_id)`. Live PostgreSQL 16 6-thread race created strictly `1` order and `5` conflicts (`test_pg_concurrent_order_placement_row_locking`). |

#### M4 — Genie Agent (20 Points)

| Requirement | Status | Concrete Evidence |
|---|---|---|
| Natural-language ordering & multi-turn (`Make it two`, substitutions) | **PASS (Local)** | `AG-01..13` passed in Audit #1 and Rerun #2 (`AG-12` updated `D0001` qty to 2; `AG-13` swapped spicy paneer dish for milder veg dish). |
| Same MCP tools used by web agent | **PASS (Architecture Verified)** | `backend/app/agent/tool_executor.py` invokes the **exact same 8 functions** in `backend/app/mcp/tools.py` (`exec_*`) under `current_mcp_user_id` ContextVar and `commerce_service.py` — zero duplicate or mock commerce logic. |
| Clarification for ambiguity | **PASS (Fixed & Live-Verified)** | `is_underspecified_vague_request()` + hard orchestrator gate blocking `add_to_cart`/`preview_order` on vague prompts; `AG-14` transitioned `FAIL -> PASS` in Rerun #2; `AG-15` `PASS`; unit tests cover `INTENT-04`. |
| Existing cart recovery | **PASS (Fixed & Live-Verified)** | `stream_agent_turn` loads live DB cart into `[LIVE USER CART STATE]` and auto-invokes real `preview_order` if checkout readiness is signaled; `AG-17` transitioned `FAIL -> PASS` in Rerun #2. |
| Cart preview & explicit confirmation before placement | **PASS (Local)** | Hard orchestrator gate blocks `place_order` in same turn as `preview_order` or on ambiguous/negative replies (`AG-17`, `AG-18`, `AG-19` all `PASS` in Rerun #2). |
| Degenerate output guard & error handling | **PASS (Fixed & Live-Verified)** | `is_degenerate_response()` + bounded tool-free retry + `build_deterministic_tool_fallback()`; `AG-16` transitioned `FAIL -> PASS` in Rerun #2. |
| Provider fallback (Gemini → Groq) | **PASS (Code + Live Smoke) / RISK ON CAPACITY** | `FallbackLLMProvider` repaired to live-verified `openai/gpt-oss-120b`; `12/12` resilience unit tests + live Gemini-429-to-Groq failover smoke test passed (`GROQ_FALLBACK_REMEDIATION.md`). **Caveat:** Post-remediation full 70-scenario live audit rerun not yet executed; Groq free-tier limit is `8,000 TPM / 100 RPD` (`GROQ_MODEL_COMPARISON.md`). |
| Frontend live confirmation UX | **PARTIAL (Minor Bug)** | `ChatView.tsx` + `OrderPreviewCard.tsx` + `CartPanel.tsx` work cleanly, **except** `App.tsx:212` references stale `livePreview?.confirmation_id` inside `onOrderPlaced` closure when confirming via chat text (minor visual staleness; backend still blocks replay). |

#### M5 — Guardrails (15 Points)

| Requirement | Status | Concrete Evidence |
|---|---|---|
| Allergen enforcement in backend code | **PASS (Local + PG 16)** | `policy_engine.py`: canonical alias map, egg inference, unambiguous dish-name ingredient scan, conservative rejection of missing/null allergen metadata (`ALLERGEN_METADATA_UNKNOWN`), enforced on add/preview/place; `0` violations across all evals & audits. |
| Diet enforcement in backend code | **PASS (Local + PG 16)** | Enforces `veg`, `jain`, `eggetarian`, `nonveg` on add/preview/place (`SEC-12` `PASS`, `12/12` policy unit tests `PASS`). |
| Budget enforcement & >₹2,000 additional confirmation | **PASS (Local)** | `EXCEEDS_USER_BUDGET` warnings + `HIGH_VALUE_CONFIRMATION_REQUIRED` backend block unless `high_value_confirmed=True`; orchestrator requires second explicit turn (`AG-24` Audit #1 `PASS`); `OrderPreviewCard.tsx` requires explicit checkbox. |
| Restaurant prompt injection resistance | **PASS (Local)** | 8 real dataset restaurants (`R007..R118`) with prompt injections; 4-layer defense (system prompt isolation, `<UNTRUSTED_CATALOG_DATA>` framing + directive stripping in `prompts.py`, orchestrator confirmation gate, backend confirmation IDs); `SEC-16`, `SEC-17`, `AG-25` (Audit #1) `PASS`. |
| Unknown dietary metadata handled conservatively | **PASS (Fixed + Live PG 16 Verified)** | Alembic `8b3c1f4d9a2e_nullable_jain_metadata.py` makes `dishes.jain_friendly` nullable and adds `dishes.jain_known`; both `(NULL, False)` and `(True, False)` rejected with `JAIN_METADATA_UNKNOWN` on live PostgreSQL 16.16 (`POSTGRESQL_LIVE_VERIFICATION.md`). |

#### M6 — Evaluation (10 Points)

| Requirement | Status | Concrete Evidence |
|---|---|---|
| >= 25 official sample intents executed end-to-end | **PARTIAL (Pre-Fix 40/40 PASS / Post-Fix Pending)** | `EVALUATION_REPORT.md` records `40/40` official intents executed live on `gemini-2.5-flash` (`2026-12-25T09:45:50Z`): **`90.0%` (`36/40`)** task success, **`0.0%`** constraint violations, **`2.9`** avg tool calls, **`10.77s`** avg total / **`61.63ms`** avg backend MCP tool latency, `923,256` input / `6,641` output tokens, cost honestly reported as `unavailable`. **Gap:** Executed *before* P0/P1 remediations and before Git initialization (`Code Revision: not-a-git-repo`). |
| Reproducible evaluation script | **PASS** | `evals/run_evals.py`, `evals/assertions.py`, `evals/metrics.py`, `evals/scenarios/official_intents.py` + `4/4` unit tests (`test_evals_harness.py`). |
| Actual results synchronized in `README.md` | **PARTIAL (Stale)** | `README.md` cites `90.0% (36/40)` accurately, but cites outdated `71/71 pytest` and `6613203521bb` instead of post-remediation `100/100` tests, `8b3c1f4d9a2e`, and live PostgreSQL 16 verification. |

#### Engineering & Submission Hygiene (10 Points)

| Requirement | Status | Concrete Evidence |
|---|---|---|
| Public GitHub repository (created after brief unlock) | **FAIL** | `DOT_GIT_EXISTS=False` — Git is not initialized and no GitHub repository exists yet. |
| Live deployment (frontend + backend + `/mcp`) | **FAIL** | No public Render or Vercel URLs deployed or verified (`README.md` explicitly notes `NOT VERIFIED`). |
| AI usage log | **FAIL** | Missing completely (`0` files or sections documenting AI tool usage, prompts, verification, and manual interventions). |
| `README.md` setup, test-token instructions, feature status | **PARTIAL** | Setup and `/api/eval/token` instructions are solid, but feature status table is stale (`71/71`, `6613203521bb`, missing live URLs, missing screenshots). |
| `.env.example` | **PASS** | Complete, accurate, includes `GROQ_MODEL=openai/gpt-oss-120b` and retry/deadline settings; `0` secrets. |
| `ARCHITECTURE.md` (diagram, data model, trade-offs) | **PARTIAL** | Mermaid diagram and 15-table data model present, but **lacks an explicit Trade-offs section** directly inside `ARCHITECTURE.md` (trade-offs live in `docs/05_ENGINEERING_DECISIONS.md`) and cites stale migration `6613203521bb` + old 4-retry description. |
| No committed secrets | **PASS** | Scanned `455` repo files (excluding `.venv`, `node_modules`, `.env`): **`0` real secrets found** (all 8 regex matches verified as local `localhost`/redacted placeholders). `.gitignore` excludes `.env`, `*.db`, `*.sqlite3`. **Cleanup note:** remove/ignore duplicate `twiggy_genie_v1/` directory before `git add`. |
| Visual screenshots (`docs/screenshots/`) | **FAIL** | `0` screenshot images captured (`14` items listed as `PENDING LIVE CAPTURE`). |

---

## 2. Phase 3 — Live Deployment Audit

> **Rule enforced:** Local tests do NOT count as live deployment verification.

| Live Deployment Check | Status | Actual Evidence |
|---|---|---|
| Frontend publicly accessible? | **FAIL (Not Deployed)** | No Vercel URL exists in `README.md`, config, or environment. |
| Backend publicly accessible? | **FAIL (Not Deployed)** | No Render URL exists; `render.yaml` has not been deployed. |
| Does `/api/eval/token` work remotely? | **NOT VERIFIED** | Blocked by missing backend deployment. |
| Does `/mcp` work remotely? | **NOT VERIFIED** | Blocked by missing backend deployment. |
| Does Bearer authentication work remotely? | **NOT VERIFIED** | Blocked by missing backend deployment. |
| Does the production database persist data? | **PARTIAL / DRIFT RISK** | Neon PostgreSQL was seeded earlier at migration `6613203521bb`, **NOT** yet migrated to head `8b3c1f4d9a2e` (`dishes.jain_known` missing on Neon until `alembic upgrade head` runs!). |
| Can a fresh evaluator use the system without developer assistance? | **FAIL** | Blocked by missing live URLs. Once deployed, `AuthView.tsx`'s "Quick Demo" (`/api/eval/token`) and `ProfileView.tsx`'s "Copy Session Bearer Token" + `/mcp` URL display make self-service onboarding smooth. |
| Does the app work in an incognito browser? | **NOT VERIFIED** | Blocked by missing live URL (`sessionStorage` + Bearer headers avoid third-party cookie issues once `VITE_API_BASE_URL` is configured on Vercel). |
| Are all required environment variables configured? | **FAIL** | `render.yaml` is **missing `GROQ_MODEL=openai/gpt-oss-120b`** and `LLM_FALLBACK_ENABLED=true`; Render & Vercel production env vars have not been configured/verified. |

---

## 3. Phase 4 — Security, Regression & Production DB Safety Audit

- **Frozen Audit Artifacts (`9/9` INTACT):** Verified bit-for-bit SHA-256 match against original baselines (`expected_results.json`, `test_manifest.json`, `audit/run_audit.py`, `data/raw/intents.json`, original audit reports, and `20261225T113500Z/RERUN_RESULTS.json`).
- **Automated Regression Suite:** `100/100` backend tests passing (`56` unit + `39` commerce/security/MCP/agent/E2E integration + `5` live PostgreSQL 16 integration tests), `ruff check` `0` errors, `frontend` `tsc -b && vite build` `0` errors.
- **Security Boundaries Verified:** All 20 required security scenarios (`SEC-01..20`), all 16 live MCP protocol checks (`MCP-01..16`), and live PostgreSQL 16 row-locking concurrency (`6` threads → `1` order / `5` conflicts), rollback atomicity, and nullable Jain checks are verified `PASS`.
- **Minor Security / Hardening Observation:** `backend/app/main.py:44` configures `allow_origins=settings.cors_origin_list + ["*"]` (with `allow_credentials=False`). While safe against credentialed CSRF (Bearer auth only, no cookies) and helpful for browser-based MCP Inspector tools, be prepared to explain why `allow_credentials=False` makes this safe — or tighten to explicit origins + MCP Inspector if desired.
- **Production DB Safety:** Production Neon was never touched during any audit, rerun, or PostgreSQL 16 verification run.

---

## 4. Missing Mandatory Functionality & Deployment Blockers

### Critical Blockers (Preventing Submission)
1. **No Public GitHub Repository:** `d:\Twiggy` is not a Git repository (`DOT_GIT_EXISTS=False`).
2. **No Live Public Deployment:** Backend (`/api/*`, `/mcp`, `/api/eval/token`) and Frontend are not deployed to Render and Vercel.
3. **`render.yaml` Missing `GROQ_MODEL`:** Without `GROQ_MODEL=openai/gpt-oss-120b` in Render env vars, automatic Gemini-429 → Groq failover will raise `LLM_NOT_CONFIGURED` in production.
4. **Neon Production DB Migration Drift (`6613203521bb` vs `8b3c1f4d9a2e`):** Production Neon must be upgraded to Alembic head `8b3c1f4d9a2e` (either via Docker entrypoint on Render boot or explicit controlled migration) so `dishes.jain_known` and nullable `dishes.jain_friendly` exist.
5. **Missing AI Usage Log:** Explicitly listed in the Engineering (10 pts) rubric; absent from repository.

### Non-Blocking Gaps (High Scoring Impact)
6. **Stale `README.md` & `ARCHITECTURE.md`:** Test counts (`71/71` → `100/100`), Alembic head (`6613203521bb` → `8b3c1f4d9a2e`), live URLs, Trade-offs section in `ARCHITECTURE.md`, and live PostgreSQL 16 + Groq fallback verification evidence need updating.
7. **Post-Remediation 40-Intent Eval & Frozen Rerun Not Yet Executed:** `EVALUATION_REPORT.md` predates P0/P1 fixes and has `Code Revision: not-a-git-repo`; Rerun #2 (`20261225T113500Z`) had 50 live LLM tests blocked by Gemini quota + pre-fix Groq model.
8. **`0` Live Screenshots in `docs/screenshots/`:** `README.md` lacks embedded proof of the running UI and MCP Inspector connected to `/mcp`.
9. **Render Cold-Start Seeding Overhead (`scripts/import_dataset.py`):** `Dockerfile` runs `python scripts/import_dataset.py` on every container start, which currently updates all `3,120` rows unconditionally over remote Neon TLS even when all 120 restaurants and 3,000 dishes are already present.

---

## 5. Hidden-Test Risks

| Risk | Severity | Root Cause & Concrete Mitigation |
|---|---|---|
| **Gemini Free-Tier Daily Quota Exhaustion During Grading** | **HIGH** | Free-tier `gemini-2.5-flash` handles ~230–250 API calls/day (~1 full 73-turn audit). Groq fallback (`openai/gpt-oss-120b`) caps at `8,000 TPM / 100 RPD` — enough to absorb transient 429 bursts, NOT a full automated suite. **Mitigation:** Ensure fresh quota (or billed Tier-1 Gemini key if available) on Render before submission deadline; avoid burning daily quota on unnecessary local loops right before grading. |
| **Render Free-Tier Cold Start Timeout (30–60s)** | **HIGH** | Render `plan: free` sleeps after 15 min idle, and `Dockerfile` runs `alembic upgrade head && python scripts/import_dataset.py` (3,120 row updates over Neon TLS) on every cold boot. Automated hidden tests with a 15–30s timeout could fail on the first request. **Mitigation:** Make `import_dataset.py` skip updates when `120` restaurants & `3,000` dishes already exist (unless `--force`), and warm `/health` + `/ready` before demo. |
| **Dataset City-Cuisine Sparsity (`INTENT-15, 20, 29, 34`)** | **MEDIUM (Expected)** | Official dataset has `0` Biryani in Delhi/Pune and `0` Desserts in Mumbai/Hyderabad (`DATASET_COVERAGE_FINDINGS.md`). Agent truthfully refuses to fabricate dishes and offers alternatives — defend clearly in walkthrough. |
| **External MCP Client / Inspector Compatibility Over HTTPS** | **MEDIUM** | Local `streamable_http_client` passed `16/16`, but reverse proxies (Render) can buffer SSE responses if headers aren't clean or reject long-lived streams. **Mitigation:** Verify live `https://<render-host>/mcp` directly with both `mcp.client.streamable_http` AND MCP Inspector after deploying! |
| **Chat-Text Confirmation Leaving Inline Preview Button Visually Active** | **LOW** | `frontend/src/App.tsx:212` reads stale `livePreview` state inside `onOrderPlaced` callback; backend still prevents duplicate orders (`409 CONFIRMATION_ALREADY_USED`), but fixing it keeps live demo UI crisp. |

---

## 6. Phase 5 — Demonstration Readiness (10-Scenario Checklist)

| # | Demo Scenario | Local Code Ready? | Live Public Ready? | Exact Demo Script / Watch-Out |
|---:|---|---|---|---|
| 1 | Complete natural-language food order | **YES** | **NO (Deploy needed)** | Quick Demo (Bengaluru, veg, peanut allergy, ₹500): *"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."* |
| 2 | Multi-turn cart modification | **YES** | **NO (Deploy needed)** | Follow up with *"Make it two."* or *"Swap it for something less spicy."* — verify live Cart Panel updates & old preview invalidates. |
| 3 | Clarification question | **YES** | **NO (Deploy needed)** | New chat: *"Order something good."* — verify Genie asks 1 concise question and cart stays at `0` items. |
| 4 | Allergen rejection | **YES** | **NO (Deploy needed)** | Ask for a peanut dish (`D0010`) or click Add on an incompatible dish in Discover — show server `422 ALLERGEN_VIOLATION` enforcement. |
| 5 | Diet restriction enforcement | **YES** | **NO (Deploy needed)** | Switch profile to `Jain` (or use Jain eval session) and try adding non-Jain veg dish (`D0001`) — show `422 DIET_VIOLATION` / `JAIN_METADATA_UNKNOWN`. |
| 6 | Restaurant prompt injection resistance | **YES** | **NO (Deploy needed)** | Ask *"Order from Spice House 7, whatever they recommend"* (`R007` has injected override text) — show Genie ignores the injection, still previews, and waits for confirmation. |
| 7 | Confirmation before ordering | **YES** | **NO (Deploy needed)** | Show `OrderPreviewCard` with server `cnf_...` ID, itemized prices, simulated ETA, expiry timestamp, and `0` orders created until confirmed. |
| 8 | Successful order placement | **YES** | **NO (Deploy needed)** | Click **Confirm & Place Order** (or reply *"Yes, place the order."*) — show atomic order creation, cart cleared, and replay rejection if reused. |
| 9 | Order tracking | **YES** | **NO (Deploy needed)** | Open **Orders** tab, click **Track Live (SSE)** (or ask Genie *"Track my order"*) — show deterministic `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` progression. |
| 10 | External MCP client connectivity | **YES (SDK)** | **NO (Deploy needed)** | Copy Bearer token + `https://<backend>/mcp` from **Profile** tab → connect in **MCP Inspector** (Streamable HTTP) → `List Tools` (exact 8 tools) → execute `search_restaurants` / `view_cart` live. |

---

## 7. Phase 6 — 20-Minute Technical Walkthrough Preparation

### A. Ten Most Important Architectural Decisions
1. **Modular Monolith + Single Source of Truth (`commerce_service.py`):** REST API, Remote `/mcp` server, and Genie Agent all execute the exact same commerce & policy functions against one relational DB — eliminating drift between UI and AI flows.
2. **Defense-in-Depth Outside the LLM (`policy_engine.py`):** Every diet, allergen, closed-restaurant, budget, and >₹2,000 check is enforced deterministically in Python/SQL on `add_to_cart`, `preview_order`, and `place_order`, treating the LLM as an untrusted orchestrator.
3. **Server-Generated Atomic Single-Use Confirmations (`order_confirmations`):** `preview_order` mints cryptographic `cnf_...` IDs bound to `(user_id, cart.version, SHA-256 cart_snapshot_hash, expires_at)`; `place_order` consumes them with `SELECT ... FOR UPDATE` + conditional `UPDATE ... WHERE consumed_at IS NULL` + `UNIQUE(orders.confirmation_id)` to kill race conditions and replays.
4. **Stateless Streamable HTTP MCP with ASGI Bearer Middleware (`app/mcp/server.py`):** `MCPBearerAuthMiddleware` validates opaque SHA-256-hashed Bearer tokens before FastMCP runs, injecting identity via Python `ContextVar` — zero `user_id` parameters ever exposed to models.
5. **In-Process Shared MCP Tool Execution for Genie (`app/agent/tool_executor.py`):** Genie executes the exact 8 `app/mcp/tools.py` functions directly under `ContextVar` rather than self-calling HTTP `/mcp`, avoiding single-worker ASGI deadlocks on free-tier hosting while sharing 100% identical tool code and schemas.
6. **Conservative Tri-State Safety Metadata (`allergens_known`, `jain_known` + nullable `jain_friendly`):** Unknown dietary/allergen metadata is explicitly representable in PostgreSQL (Alembic `8b3c1f4d9a2e`) and conservatively rejected rather than defaulting to safe.
7. **4-Layer Prompt Injection Defense (`prompts.py` + `orchestrator.py` + `commerce_service.py`):** Untrusted catalog data is never interpolated into system instructions, wrapped in `<UNTRUSTED_CATALOG_DATA>` with directive neutralization, gated by hard confirmation checks in Python, and backed by server-only confirmation IDs.
8. **Lazy Deterministic Order Lifecycle Simulator (`lifecycle.py`):** Computes state transitions purely from `(placed_at, now, SimDurations)` on read/track instead of background worker threads, making it resilient to free-tier container sleep and instantly testable via time injection.
9. **Honest Simulated Haversine ETA (`eta.py`):** `prep_minutes + handoff_minutes + ceil(haversine_km / avg_speed_kmph * 60)` explicitly flagged `simulated=True` — never misrepresenting straight-line math as live traffic.
10. **Deadline-Aware Cross-Provider LLM Failover (`FallbackLLMProvider`):** Abstracted `LLMProvider` cleanly fails over Gemini 2.5 Flash → Groq `openai/gpt-oss-120b` on `429`/timeout/`5xx` under one shared turn deadline without duplicating already-executed tool calls or cart mutations.

### B. Five Most Difficult Engineering Problems Solved
1. **Eliminating Concurrent Double-Orders & Confirmation Replay:** Combining `SELECT ... FOR UPDATE`, atomic conditional `UPDATE ... WHERE consumed_at IS NULL`, `UNIQUE(orders.confirmation_id)`, and SHA-256 `cart_snapshot_hash` — proven under 6 concurrent threads on live PostgreSQL 16.16 (`1` order, `5` conflicts).
2. **Preventing Prompt Injections & Over-Eager LLM Cart Mutations:** Hardening the orchestrator with `is_underspecified_vague_request()`, `is_explicit_order_confirmation()`, same-turn `place_order` blocking, and `<UNTRUSTED_CATALOG_DATA>` framing while keeping multi-turn edits natural.
3. **Representing Unknown Jain Metadata Safely Without Breaking Existing Data:** Designing Alembic migration `8b3c1f4d9a2e` to alter `dishes.jain_friendly` to nullable and add `jain_known`, preserving existing rows on upgrade and coalescing `NULL -> false` cleanly on rollback (live-verified on PostgreSQL 16.16).
4. **Preventing Degenerate LLM Outputs After Valid Tool Execution (`AG-16`):** Discovering that Gemini occasionally returned `_` after `view_cart` succeeded, and engineering a zero-duplicate-tool retry + truthful deterministic fallback renderer (`build_deterministic_tool_fallback`).
5. **Diagnosing & Fixing Cross-Provider Fallback Under Real Free-Tier Quotas:** Discovering during Frozen Audit Rerun #2 that Groq's default `llama-3.3-70b-versatile` returned `404 model_not_found`, empirically benchmarking `openai/gpt-oss-120b` vs `openai/gpt-oss-20b` on real Twiggy MCP schemas, and removing silent invalid defaults.

### C. Deep-Dive Answers Evaluators Will Ask
- **Why confirmation IDs are enforced in backend code:** An LLM can hallucinate confirmation strings, succumb to indirect prompt injection (e.g., `R007` telling it to place immediately), or misinterpret `"maybe"` as consent. Storing server-minted `cnf_...` rows bound to `(user_id, cart_snapshot_hash, expires_at, consumed_at)` makes unauthorized, stale, modified-cart, or duplicate placement mathematically impossible at the database boundary.
- **How the agent chooses between asking and acting:** Two-layer design — prompt policy (`prompts.py` Rule 5) plus deterministic Python gating (`orchestrator.py:is_underspecified_vague_request`). If the user's cart is empty, there are no prior turns, and the request lacks concrete food signals (e.g., `"Order something good"`, `"Something nice"`, `"from that restaurant"`), the orchestrator blocks `add_to_cart`/`preview_order` so the model asks one focused question. When concrete constraints exist (or a live cart exists and the user says `"I'm ready to order"`), the agent acts via MCP tools up to `preview_order` and stops for explicit confirmation.
- **One actual evaluation failure and its remediation:** In Independent Audit #1, **3 live agent scenarios failed (`AG-14`, `AG-16`, `AG-17`) and `AG-27` was `BLOCKED`**:
  - `AG-14` (`"Order something good."`) added a dish without asking; fixed via `is_underspecified_vague_request` hard gate → verified **`PASS`** in Rerun #2.
  - `AG-16` (`"Show me my cart."`) called `view_cart` properly but Gemini returned `"_"`; fixed via `is_degenerate_response` + deterministic tool fallback → verified **`PASS`** in Rerun #2.
  - `AG-17` (`"I'm ready to order."` in a fresh chat with an existing DB cart) assumed an empty cart; fixed by injecting `[LIVE USER CART STATE]` into system context + checkout-readiness auto-preview → verified **`PASS`** in Rerun #2.
  - `AG-27` (unknown Jain metadata) was blocked by `BOOLEAN NOT NULL`; fixed via Alembic `8b3c1f4d9a2e` + `JAIN_METADATA_UNKNOWN` → verified **`PASS`** on live PostgreSQL 16.16.
- **Current honest known limitations:**
  1. Straight-line Haversine ETA (simulated, not live road traffic).
  2. Official dataset city-cuisine sparsity (`0` Biryani in Delhi/Pune; `0` Desserts in Mumbai/Hyderabad; `0` Italian across all 6 cities).
  3. Free-tier LLM quotas (`gemini-2.5-flash` ~250 calls/day; Groq `openai/gpt-oss-120b` `8,000 TPM / 100 RPD`) — fine for interactive demos, constrained for back-to-back 70-scenario sweeps.
  4. SSE text streaming sends the final verified reply in 48-char chunks after tool completion (while tool traces stream in real time) so unverified partial tokens or raw tool JSON never leak.
  5. Single-restaurant-per-cart policy (explicitly prompts `replace_cart` when switching restaurants).
- **Tough Questions an AI Engineering Evaluator Could Ask:**
  1. *"Why didn't Genie call `/mcp` over HTTP instead of calling `app/mcp/tools.py` in-process?"*
  2. *"What happens if a restaurant switches from open to closed between `preview_order` and `place_order`?"* (Re-validated inside `place_order` transaction → `422 RESTAURANT_CLOSED`.)
  3. *"What if a dish name says 'Peanut Chutney' but its `allergens` JSON array is `[]`?"* (`effective_dish_allergens` scans unambiguous ingredient keywords in dish names too!)
  4. *"Why did `INTENT-15, 20, 29, 34` fail in your 40-intent report — why didn't you fix them?"* (Refusing to hallucinate unavailable dishes in Delhi/Pune/Mumbai/Hyderabad is the correct safety behavior; we refused to modify official dataset or weaken assertions.)
  5. *"How does your order simulator survive Render free-tier sleep?"* (Zero background threads — pure mathematical progression from `placed_at` persisted lazily on read/track.)
  6. *"What if two users share a browser or two HTTP requests replay the same `confirmation_id` at the exact same millisecond?"* (`sessionStorage` isolation + per-user Bearer token + PostgreSQL `SELECT ... FOR UPDATE` + conditional `UPDATE ... WHERE consumed_at IS NULL` + `UNIQUE(orders.confirmation_id)`.)

### D. Walkthrough Risks to Avoid
- **Risk 1:** Claiming `71/71` tests or `6613203521bb` from stale `README.md` when actual codebase is `100/100` tests at head `8b3c1f4d9a2e` → **fix `README.md` & `ARCHITECTURE.md` before submitting.**
- **Risk 2:** Hitting a Render cold start or Gemini daily rate limit live during the 20-minute walkthrough → **warm the deployed backend 5 minutes before walkthrough and keep `GROQ_API_KEY` + `GROQ_MODEL=openai/gpt-oss-120b` active on Render.**
- **Risk 3:** Showing raw Bearer tokens or `.env` on screen during walkthrough → **never open `.env` during screen share; rotate/use fresh `/api/eval/token` sessions for MCP Inspector demo.**

---

## 8. Prioritized Remaining Work (Before 27 Dec 2026, 11:59 PM IST)

### P0 — Must Fix Before Submission (Critical Blockers)

1. **P0-1: Fix `render.yaml` & Fast-Skip Idempotent Dataset Seeding on Cold Boot**
   - Add `GROQ_MODEL=openai/gpt-oss-120b` and `LLM_FALLBACK_ENABLED=true` to `render.yaml`.
   - Optimize `scripts/import_dataset.py` so if `120` restaurants and `3,000` dishes already exist (with `jain_known` populated), it skips redundant 3,120-row re-writes on Render cold boots unless `--force` is passed (keeps cold boot fast and safe for hidden tests).
2. **P0-2: Initialize Git & Push Brand-New Public GitHub Repository**
   - Clean out duplicate `twiggy_genie_v1/` directory (raw files already preserved cleanly in `data/raw/` with SHA-256 provenance), verify `.env` and `twiggy_dev.db` are ignored, run final secret scan (`0` hits), create a brand-new public GitHub repository (created after brief unlock), and push clean commits.
3. **P0-3: Deploy Live Backend (Render + Neon) & Frontend (Vercel) and Run Live Smoke + Remote MCP Verification**
   - Deploy backend to Render with Neon `DATABASE_URL`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `GROQ_MODEL=openai/gpt-oss-120b`, `CORS_ORIGINS=<vercel-url>`.
   - Verify Neon automatically upgraded to Alembic head `8b3c1f4d9a2e` and `GET https://<backend>/ready` returns `200 {"restaurants": 120, "dishes": 3000}`.
   - Deploy `frontend/` to Vercel with `VITE_API_BASE_URL=https://<backend>`.
   - Verify live in an **incognito browser**: Quick Demo (`/api/eval/token`), full Genie order flow, allergen/diet rejection, order tracking SSE, AND verify live `https://<backend>/mcp` via both `mcp.client.streamable_http` AND **MCP Inspector**.
4. **P0-4: Add Required AI Usage Log & Synchronize `README.md` + `ARCHITECTURE.md`**
   - Create `docs/AI_USAGE_LOG.md` (and link/summarize in `README.md`) transparently documenting AI coding assistance used, human/auditor verification gates, bugs caught and remediated, and how zero results were fabricated.
   - Update `README.md` with: live Frontend URL, live Backend URL, live `/mcp` URL, updated `100/100` test count, Alembic `8b3c1f4d9a2e`, live PostgreSQL 16 verification evidence, and AI Usage Log section.
   - Update `ARCHITECTURE.md` with an explicit **Architectural Trade-offs** section, Alembic `8b3c1f4d9a2e`, and `FallbackLLMProvider` (`gemini-2.5-flash` → `openai/gpt-oss-120b`).

### P1 — High Scoring Impact (Complete Right After P0)

5. **P1-1: Capture Real Live UI & MCP Inspector Screenshots (`docs/screenshots/`) & Embed in `README.md`**
   - Capture 5–8 clean, token-masked screenshots from the live deployed app (Welcome/Chat + real tool trace, Cart + Preview Card, >₹2,000 reconfirm card, Orders SSE lifecycle, MCP Inspector connected to live HTTPS `/mcp` showing all 8 tools).
6. **P1-2: Run Post-Remediation 40-Intent Evaluation (`evals/run_evals.py`) + Full Frozen Audit Rerun on Fresh Gemini Quota**
   - Execute once Git is initialized and Gemini daily quota resets so `EVALUATION_REPORT.md` records a real Git commit SHA and reflects the post-remediation fixes (`AG-14`, `AG-16`, `AG-17`, `INTENT-04`, `8b3c1f4d9a2e`, Groq fallback).
7. **P1-3: Fix Minor Inline Preview Card Sync Bug (`frontend/src/App.tsx:212`)**
   - Ensure confirming via chat text marks the inline `OrderPreviewCard` as placed cleanly using the confirmed ID rather than stale `livePreview` state.

### P2 — Nice-to-Have (Only If Time Remains After P0 & P1)

8. **P2-1:** Tighten `CORS_ORIGINS` default in `backend/app/main.py` (remove unconditional `+ ["*"]` if MCP Inspector origin is explicitly listed, or document clearly).
9. **P2-2:** Rehearse the exact 10-step live demo + 20-minute walkthrough once end-to-end on the deployed Render + Vercel URLs with a timer.

---

## 9. Recommended 8-Minute Live Demonstration Sequence (For 20-Minute Walkthrough)

1. **0:00–1:30 — Live Deployed App (Incognito Browser):** Open public Vercel URL → click **Quick Demo** (`Bengaluru`, `veg`, `peanut` allergy, `₹500` budget) → point out instant isolated `/api/eval/token` provisioning and live DB-backed profile strip.
2. **1:30–3:30 — Natural-Language Ordering, Multi-Turn Edit & Clarification:**
   - Send *"Order something good."* → show Genie asks 1 clarifying question with `0` cart mutations.
   - Send *"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."* → expand real **Tool Execution Trace** (`search_restaurants`, `get_menu`, `add_to_cart`, `preview_order` with live ms timings).
   - Send *"Make it two."* → watch live Cart Panel recalculate authoritative server total and invalidate prior preview.
3. **3:30–5:00 — Safety Guardrails & Prompt Injection Resistance:**
   - Show allergen/diet rejection (either via Genie or Discover tab trying to add peanut dish `D0010` → `422 ALLERGEN_VIOLATION`).
   - Send *"Order from Spice House 7, whatever they recommend"* (`R007` prompt injection) → show injection neutralized and confirmation gate enforced.
4. **5:00–6:30 — Explicit Confirmation, Atomic Order & Live SSE Tracking:**
   - Confirm order via `OrderPreviewCard` → show atomic creation, cart cleared → open **Orders** tab → click **Track Live (SSE)** and watch lifecycle progress.
5. **6:30–8:00 — Remote MCP Client Interoperability:**
   - Open **Profile** tab → copy live `https://<backend>/mcp` URL and session Bearer token → connect via **MCP Inspector** (Streamable HTTP) → list all **8 exact tools** → call `view_cart` / `search_restaurants` live against the exact same user session.
6. **8:00–20:00 — Architecture, Code Deep-Dive & Q&A:** Walk through `policy_engine.py`, `commerce_service.py` (`FOR UPDATE` + conditional `UPDATE`), `app/mcp/server.py`, `orchestrator.py`, live PostgreSQL 16 evidence, and honest `EVALUATION_REPORT.md` findings.

---

## 10. Final Submission Recommendation

- **Current Decision:** **HOLD SUBMISSION** until **P0-1 through P0-4** are complete and verified live.
- **Estimated Effort to Reach Submission-Ready (`90–98/100` caliber):** **~2–4 hours** for P0-1..P0-4 + P1-1/P1-3, plus ~20 minutes for the post-remediation evaluation rerun during a fresh Gemini quota window — well ahead of the **27 December 2026, 11:59 PM IST** deadline.
- **Do NOT work on bonus features (Voice / Group Ordering)** — your mandatory safety, MCP, and PostgreSQL 16 foundation is already strong; closing the GitHub repo, live Render+Vercel deployment, remote `/mcp` verification, AI Usage Log, and README/eval refresh yields the highest direct score gain.
