# Twiggy Genie — Final Requirement-Based Audit Report

**Audit Date:** `2026-12-26`
**Audited Repository:** `D:\Twiggy` (`https://github.com/GULSHANKUMAR6079/twiggy-genie`)
**Audited Git State:** Branch `main` (`origin/main` in sync), HEAD commit `5ca745d` (`Optimize Genie streaming and harden tool execution`), preceding key commit `4ad7c9f` (`Make cart mutations optimistic and concurrency-safe`), clean working tree prior to creating this report.
**Audit Mode:** Strictly read-only inspection and isolated test execution. Zero source code, migration, schema, prompt, documentation, or frozen audit files were modified. Production Neon PostgreSQL, Render, and Vercel were never mutated (only safe read-only HTTP checks were executed against Render/Vercel).

---

## 1. Executive Summary

### Final Verdict: **B. READY AFTER MINOR FIXES**

### Is the project ready for submission?
Twiggy Genie's **engineering core, security boundaries, MCP server, PostgreSQL concurrency controls, Genie streaming orchestrator, and React UX are production-caliber and pass every automated verification test executed during this audit** (`150/150` backend + live isolated PostgreSQL 16.16 tests, `50/50` frontend tests, `0` Ruff errors, clean TypeScript/Vite production build, `0` real secrets in Git, live official MCP Python SDK 8-tool + 20-step evaluator E2E pass, and live Render backend `/health` + `/ready` connected to Neon with `120` restaurants and `3,000` dishes).

There are **zero P0 code, security, or data-integrity blockers**. However, the project should resolve **three small, high-visibility submission items** before final portal handoff:
1. **External Incognito Access to Submitted Vercel URL (`P1-1`):** The deployment hash URL currently listed in `README.md` (`https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app`) returns `HTTP 302` to Vercel Authentication (`vercel.com/sso-api`) for unauthenticated requests. While this does not mean the frontend build is broken (and the owner manually verified it), an external AccioJob evaluator in an incognito browser requires either the public production alias or Vercel Deployment Protection disabled for Production.
2. **Documentation Synchronization (`P1-2`):** `README.md`, `ARCHITECTURE.md`, and `docs/AI_USAGE_LOG.md` lag behind the last 7 commits (`c369c53`..`5ca745d`): they still cite Alembic head `8b3c1f4d9a2e` (actual: `9c4e2a7f1b0d`), outdated test counts (`104`/`12` vs. actual `150`/`50`), and the replaced 48-char chunked streaming trade-off.
3. **Production CORS Tightening (`P2-1`):** `backend/app/main.py:44` appends `+ ["*"]` to `settings.cors_origin_list`, producing `Access-Control-Allow-Origin: *` in production regardless of `CORS_ORIGINS`.

### What is genuinely working?
- **All 8 exact MCP tools** over official Streamable HTTP (`/mcp`, `mcp==1.30.0`) with Bearer-token ASGI middleware (`ContextVar`, zero `user_id` arguments), sharing 100% of business logic with REST and Genie.
- **Deterministic backend guardrails:** diet (`veg`, `jain`, `eggetarian`, `nonveg`), canonical allergens + dish-name ingredient scanning, conservative unknown Jain & unknown allergen rejection, closed-restaurant blocking, server-side `Decimal` pricing, `300s` single-use user- & cart-snapshot-bound confirmation IDs (`SELECT ... FOR UPDATE` + conditional `UPDATE` + `UNIQUE`), and `> ₹2,000` second-confirmation enforcement (verified at `1999.99`, `2000.00`, `2000.01`).
- **4-layer prompt-injection defense** tested against all 8 official dataset trap restaurants (`R007`..`R118`).
- **PostgreSQL 16 concurrency & migration safety:** per-user `carts` `SELECT ... FOR UPDATE` locking, `ON CONFLICT DO NOTHING` first-cart creation, `SAVEPOINT`-retried unique public Order Numbers (`TG-XXXXX`) preserving internal UUIDs, and full Alembic upgrade/downgrade lifecycle (`6613203521bb` → `8b3c1f4d9a2e` → `9c4e2a7f1b0d`).
- **Genie streaming & UX:** genuine async streaming (Gemini 2.5 Flash bounded `thinking_budget=128` + Groq `openai/gpt-oss-120b` failover), safe parallel read-only tool batching with exception isolation & same-batch dedup, optimistic cart updates with causal `clearCart` draining, permanent Cart navigation, and customer-friendly Orders timeline.

### Most important remaining risks
1. **Vercel SSO wall on the `README.md` hash URL** for external incognito evaluators (`P1-1`).
2. **Stale documentation metrics/revision IDs** noticed during a technical walkthrough (`P1-2`).
3. **Pre-remediation `EVALUATION_REPORT.md` revision (`not-a-git-repo`)** and free-tier Gemini/Groq daily quota limits during heavy automated grading (`P1-3`).
4. **Remote authenticated HTTPS `/mcp` write smoke check** against Render has not yet been recorded (only unauth `401` + local SDK verified in this read-only audit).

---

## 2. Phase 0 Baseline & Requirement Traceability Matrix

### Audit Baseline & Brief Recovery
The original AccioJob AI Engineer Build Round 2 requirements were recovered from `data/raw/README.md`, `docs/02_PROBLEM_STATEMENT_AND_REQUIREMENTS.md`, `FINAL_SUBMISSION_READINESS_AUDIT.md`, `audit/expected_results.json`, and the project's conversation brief (M1 Auth & Profile, M2 Commerce API, M3 Remote Streamable HTTP MCP Server with exact 8 tools, M4 Genie Conversational Agent, M5 Safety Guardrails incl. `₹2,000` high-value gate & prompt-injection defense, M6 Evaluation `>= 25` official intents, Simulator TTLs `30s/60s/300s/600s` & ETA `20 km/h + 5 min`, and Engineering/Deployment deliverables). No explicit brief items were missing from project documentation; bonus items (Voice I/O, Group Ordering) were explicitly deferred and marked out of mandatory scope.

### Complete Requirement Traceability Matrix (45 Requirements Across Categories A–T)

| ID | Category | Requirement | Implementation Evidence | API / MCP Surface | Automated Tests | Verification Performed | Status | Risk / Remaining Gap |
|---|---|---|---|---|---|---|---|---|
| **REQ-A1** | A. Auth & Identity | Signup, login, logout with secure password hashing & revocable expiring Bearer tokens | `backend/app/core/security.py:25-44`, `auth_service.py:70-149,259-264` | `POST /api/auth/signup`, `/login`, `/logout` | `test_security.py` (6), `test_commerce_and_security.py` | Fresh `pytest` (`150/150`) + code trace | **VERIFIED** | None |
| **REQ-A2** | A. Auth & Identity | Evaluation token contract supporting 4 diets (`veg`, `jain`, `eggetarian`, `nonveg`), fresh isolated user | `auth_service.py:152-203`, `api/auth.py:55-58` | `POST /api/eval/token` | `test_commerce_and_security.py`, `test_postgres_transactions.py` | Fresh `pytest` + PG 16 E2E probe | **VERIFIED** | Prod `/api/eval/token` intentionally not mutated in read-only audit |
| **REQ-A3** | A. Auth & Identity | Missing, invalid, expired, and revoked Bearer tokens rejected (`401`); cross-user access denied (`403`) | `auth_service.py:206-256`, `api/deps.py`, `mcp/server.py:224-272` | All `/api/*` & `/mcp` | `test_commerce_and_security.py` (`SEC-01..06`), `test_postgres_transactions.py` | Fresh `pytest` + PG 16 E2E + live Render `401` probe | **VERIFIED** | None |
| **REQ-B1** | B. Profile & Prefs | Read and update user profile (`full_name`, `city`, `diet`, `allergens`, `default_budget`) | `auth_service.py:278-310`, `api/auth.py:61-74` | `GET/PATCH /api/users/me` | `test_commerce_and_security.py` | Fresh `pytest` + PG 16 E2E probe | **VERIFIED** | None |
| **REQ-B2** | B. Profile & Prefs | Delivery address storage, creation, default selection & city-center fallback | `auth_service.py:313-336`, `commerce_service.py:86-109` | `POST /api/users/me/addresses` | `test_commerce_and_security.py` | Fresh `pytest` + code trace | **VERIFIED** | None |
| **REQ-B3** | B. Profile & Prefs | Explicit vs. inferred user preference persistence | `auth_service.py:339-360`, `entities.py:113-126` | `PUT /api/users/me/preferences` | `test_commerce_and_security.py` | Fresh `pytest` + code trace | **VERIFIED** | `ProfileView.tsx:55` lacks inline catch banner (P3-3) |
| **REQ-C1** | C. Discovery | Seed real official dataset (`120` restaurants, `3,000` dishes) preserving exact IDs (`R001–R120`, `D0001–D3000`) | `scripts/import_dataset.py`, `scripts/validate_dataset.py`, `data/raw/*` | Startup seeding, `/ready` | `test_dataset_seeding.py` (7), `conftest.py` | Fresh `pytest` + PG 16 E2E + live Render `/ready` (`120`/`3000`) | **VERIFIED** | None |
| **REQ-C2** | C. Discovery | Filter restaurants by city, cuisine, veg, Jain, price, rating, ETA, spice, open status, keyword | `commerce_service.py:173-282`, `api/restaurants.py:19-60` | `GET /api/restaurants`, `search_restaurants` | `test_commerce_and_security.py`, `test_mcp_protocol.py` | Fresh `pytest` + PG 16 MCP SDK E2E | **VERIFIED** | Dataset naturally has 0 Italian/regional gaps (honestly documented) |
| **REQ-C3** | C. Discovery | Empty search results and invalid inputs handled cleanly without fabricating data | `commerce_service.py:224-252`, `api/restaurants.py:24-34` | `GET /api/restaurants`, `search_restaurants` | `test_commerce_and_security.py`, `test_genie_performance.py` | Fresh `pytest` + code trace | **VERIFIED** | None |
| **REQ-D1** | D. Menus | Retrieve restaurant-specific menu with prices, veg/Jain/allergen metadata, prep time, availability & compatibility | `commerce_service.py:314-360`, `api/restaurants.py:72-93` | `GET /api/restaurants/{id}/menu`, `get_menu` | `test_commerce_and_security.py`, `test_phase1_db_optimizations.py` | Fresh `pytest` + PG 16 MCP SDK E2E | **VERIFIED** | None |
| **REQ-D2** | D. Menus | Invalid restaurant ID (`404`) and closed restaurant visibility/blocking | `commerce_service.py:331-332`, `policy_engine.py:74-83` | `GET /api/restaurants/{id}/menu`, `get_menu` | `test_commerce_and_security.py` (`SEC-14`) | Fresh `pytest` + code trace | **VERIFIED** | None |
| **REQ-E1** | E. Diet & Allergens | Deterministic backend diet enforcement (`veg`, `jain`, `eggetarian`, `nonveg`) on add, preview & place | `policy_engine.py:98-159`, `commerce_service.py:422,740,932` | Cart, preview, place REST & MCP | `test_policy_engine.py` (12), `test_commerce_and_security.py` (`SEC-12`) | Fresh `pytest` + PG 16 MCP SDK E2E (`D0016` rejected) | **VERIFIED** | None |
| **REQ-E2** | E. Diet & Allergens | Deterministic backend allergen enforcement (aliases, egg inference, unambiguous dish-name scan) on add, preview & place | `policy_engine.py:26-49,162-227` | Cart, preview, place REST & MCP | `test_policy_engine.py` (12), `test_commerce_and_security.py` (`SEC-11`) | Fresh `pytest` + PG 16 MCP SDK E2E (`D0010` rejected) | **VERIFIED** | None |
| **REQ-E3** | E. Diet & Allergens | Conservative rejection of missing/unknown allergen (`allergens_known=False`) and unknown Jain (`jain_friendly=NULL`/`jain_known=False`) metadata | `policy_engine.py:93-159,185-202`, migration `8b3c1f4d9a2e` | Cart, preview, place REST & MCP | `test_policy_engine.py`, `test_commerce_and_security.py` (`SEC-13`), `test_postgres_transactions.py` | Fresh `pytest` on live PG 16 | **VERIFIED** | None |
| **REQ-F1** | F. Budget | `default_budget` overage warnings (`EXCEEDS_USER_BUDGET`) and search `max_price` filtering | `policy_engine.py:238-289`, `commerce_service.py:224-225` | Cart, preview, search REST & MCP | `test_policy_engine.py`, `test_commerce_and_security.py` | Fresh `pytest` + code trace | **VERIFIED** | None |
| **REQ-F2** | F. Budget / Avail. | Closed restaurant & unavailable dish rejection across add, preview, and place | `policy_engine.py:74-90,230-235` | Cart, preview, place REST & MCP | `test_policy_engine.py`, `test_commerce_and_security.py` (`SEC-14`) | Fresh `pytest` + code trace | **VERIFIED** | None |
| **REQ-G1** | G. Cart | Add, increment/decrement, set qty, remove, clear, multiple dishes, authoritative `Decimal` pricing, single-restaurant guard | `commerce_service.py:451-670`, `api/cart.py` | `/api/cart/*`, `add_to_cart`, `view_cart` | `test_commerce_and_security.py`, `test_mcp_protocol.py` | Fresh `pytest` + PG 16 MCP SDK E2E | **VERIFIED** | None |
| **REQ-G2** | G. Cart | Per-user cart isolation & PostgreSQL `SELECT ... FOR UPDATE` concurrent write serialization (no lost updates/deadlocks) | `commerce_service.py:368-420,451-670`, `entities.py:194-226` | `/api/cart/*`, `add_to_cart` | `test_postgres_transactions.py` (6-thread +1, duplicate insert, clear+add, first-cart races) | Fresh live PG 16 `pytest` (`9/9` PG tests passed) | **VERIFIED** | None |
| **REQ-G3** | G. Cart | Optimistic UI cart feedback, causal `clearCart` queue draining, rollback on failure, no optimistic flash of policy-rejected dishes | `frontend/src/cartOptimistic.ts`, `DiscoverView.tsx:314-354`, `App.tsx:76-108` | Frontend cart coordinator | `frontend/tests/cartOptimistic.test.ts` (13), `menuStepperAndCartBar.test.ts` (6) | Fresh `npm test` (`50/50`) + code trace | **VERIFIED** | None |
| **REQ-H1** | H. Preview & Confirm | `preview_order` computes authoritative order, revalidates guardrails, does not place order, creates `cnf_` ID with `300s` TTL | `commerce_service.py:730-845`, `config.py:30` | `POST /api/orders/preview`, `preview_order` | `test_commerce_and_security.py`, `test_mcp_protocol.py` | Fresh `pytest` + PG 16 E2E exact `300s` TTL check | **VERIFIED** | None |
| **REQ-H2** | H. Preview & Confirm | Confirmation bound to user, single-use, cart version + SHA-256 snapshot verified; expired/forged/replayed/modified-cart rejected | `commerce_service.py:848-964` | `POST /api/orders/place`, `place_order` | `test_commerce_and_security.py` (`SEC-06..09`) | Fresh `pytest` + PG 16 MCP SDK E2E | **VERIFIED** | None |
| **REQ-I1** | I. Order Placement | Atomic single-use confirmation consumption (`FOR UPDATE` + conditional `UPDATE` + `UNIQUE`), concurrent race yields strictly 1 order, cart cleared atomically | `commerce_service.py:861-1025`, `entities.py:259-270` | `POST /api/orders/place`, `place_order` | `test_commerce_and_security.py` (`SEC-10/18`), `test_postgres_transactions.py` | Fresh live PG 16 `pytest` + E2E | **VERIFIED** | None |
| **REQ-I2** | I. Order Placement | Server-generated unique public Order Numbers (`TG-XXXXX`, `SAVEPOINT` collision retry) preserving internal UUID PKs | `commerce_service.py:1032-1131`, `security.py:47-55`, migration `9c4e2a7f1b0d` | Orders REST, MCP & UI | `test_order_numbers_and_experience.py` (9), `ordersExperience.test.ts` (7) | Fresh `pytest` + PG 16 E2E (`TG-62400`, `TG-29343`) | **VERIFIED** | None |
| **REQ-J1** | J. Tracking | Track owned orders via public `TG-XXXXX` or internal UUID; cross-user denied (`403`) | `commerce_service.py:1174-1290`, `api/orders.py:67-81` | `GET /api/orders/{id}/track`, `track_order` | `test_order_numbers_and_experience.py`, `test_commerce_and_security.py` (`SEC-05`) | Fresh `pytest` + PG 16 MCP SDK E2E | **VERIFIED** | None |
| **REQ-J2** | J. Tracking | Live SSE order tracking stream with upfront ownership validation | `api/orders.py:84-112`, `OrdersView.tsx:480-555` | `GET /api/orders/{id}/track/stream` | `test_e2e_sse_and_lifecycle.py`, `test_order_numbers_and_experience.py` | Fresh `pytest` + code audit | **PARTIALLY VERIFIED** | Sync DB reads inside `async def` + multi-order SSE mount fan-out (P2-3) |
| **REQ-K1** | K. Cancellation | Cancel owned order strictly in `PLACED`/`ACCEPTED`; reject `PREPARING`/`OUT_FOR_DELIVERY`/`DELIVERED`/`CANCELLED` | `commerce_service.py:1293-1350`, `lifecycle.py:34,76-85` | `POST /api/orders/{id}/cancel`, `cancel_order` | `test_lifecycle.py` (14), `test_commerce_and_security.py` (`SEC-19/20`) | Fresh `pytest` + PG 16 MCP SDK E2E (PLACED ok, PREPARING rejected) | **VERIFIED** | None |
| **REQ-L1** | L. MCP Server | Remote Streamable HTTP `/mcp` server using official MCP SDK (`mcp==1.30.0`), Bearer middleware, `ContextVar` isolation, no 307 redirects | `mcp/server.py`, `mcp/context.py`, `main.py:85-90` | `/mcp`, `/mcp/` | `test_mcp_protocol.py`, `test_commerce_and_security.py` (`SEC-01..03`) | Fresh `pytest` + PG 16 SDK E2E + live Render `/mcp` 401/no-307 | **VERIFIED** | None |
| **REQ-L2** | L. MCP Server | Exact 8 required tools with typed Pydantic v2 schemas executing shared `commerce_service` | `mcp/server.py:55-210`, `mcp/tools.py:1-220` | All 8 MCP tools | `test_mcp_protocol.py`, `test_genie_performance.py` | Fresh PG 16 official SDK `list_tools()` + all 8 `call_tool()` calls | **VERIFIED** | None |
| **REQ-L3** | L. MCP Server | Authenticated remote HTTPS `/mcp` interoperability verified live against Render | `mcp/server.py`, Render `/mcp` | `https://twiggy-genie-api-e9rq.onrender.com/mcp` | Local SDK tested; remote unauth 401 tested | Read-only audit skipped remote auth write probe | **NOT VERIFIED** | Requires safe post-audit interactive MCP Inspector check against Render (P2-5) |
| **REQ-M1** | M. Genie Agent | Multi-turn NL ordering using exact same 8 MCP tools, clarification on vague prompts, existing cart recovery, degenerate-output fallback, Hinglish | `orchestrator.py`, `tool_executor.py`, `prompts.py` | `POST /api/chat/conversations/{id}/messages(/stream)` | `test_agent_orchestrator.py` (14), `test_genie_performance.py` (16) | Fresh `pytest` (`30/30` agent tests) | **VERIFIED** | None |
| **REQ-M2** | M. Genie Agent | Gemini + Groq abstraction, bounded thinking budget, genuine async streaming, cleanup, pre-token failover, parallel read-only tools + exception isolation, SSE `done` hydration | `llm_provider.py`, `orchestrator.py`, `prompts.py`, `App.tsx`, `chatSync.ts` | Chat SSE stream + providers | `test_genie_performance.py` (16), `test_llm_resilience.py` (14), `test_llm_client_lifecycle.py` (6), `chatStreamSync.test.ts` (6) | Fresh `pytest` + `npm test` (42 tests) | **VERIFIED** | Upstream Gemini tail variance remains external |
| **REQ-M3** | M. Genie Agent | Reproducible evaluation harness executing `>= 25` official sample intents with metrics reported in `README.md` | `evals/run_evals.py`, `EVALUATION_REPORT.md`, `README.md` | `evals/run_evals.py` | `test_evals_harness.py` (4) + archived 40-intent live run (`36/40`, `0%` violations) | Fresh harness unit tests + report audit | **PARTIALLY VERIFIED** | Archived 40-intent run predates P0/P1 fixes & commit `5ca745d` (`not-a-git-repo`, P1-3) |
| **REQ-N1** | N. Prompt Injection | Resist prompt injections in catalog data (8 official trap restaurants `R007..R118`), never bypass confirmation/diet/allergen rules | `prompts.py:80-87,191-281`, `orchestrator.py:944-995`, `policy_engine.py:51-68` | `search_restaurants`, `get_menu`, Genie chat | `test_commerce_and_security.py` (`SEC-16/17`), `test_agent_orchestrator.py`, `test_genie_performance.py` | Fresh `pytest` + code trace | **VERIFIED** | `_sanitize_desc` only runs on restaurant descriptions, not dish names (P3-2) |
| **REQ-O1** | O. High-Value Gate | Orders `> ₹2,000` (`1999.99=False`, `2000.00=False`, `2000.01=True`) require explicit second confirmation in backend, orchestrator & UI | `policy_engine.py:267-279`, `commerce_service.py:895-907`, `orchestrator.py:967-984`, `OrderPreviewCard.tsx:125-156` | Preview/Place REST, MCP, Genie & UI | `test_commerce_and_security.py` (`SEC-15`), `test_agent_orchestrator.py` | Fresh `pytest` + PG 16 E2E exact 3-boundary test | **VERIFIED** | None |
| **REQ-P1** | P. Order Simulator | Deterministic states (`PLACED`→`ACCEPTED`→`PREPARING`→`OUT_FOR_DELIVERY`→`DELIVERED` / `CANCELLED`) & TTLs `30s/60s/300s/600s` | `lifecycle.py`, `config.py:34-37`, `commerce_service.py:1141-1172` | Track/List/Cancel REST & MCP | `test_lifecycle.py` (14), `test_e2e_sse_and_lifecycle.py` | Fresh `pytest` + PG 16 E2E exact `29/30/89/90/390/990/2000s` probe | **PARTIALLY VERIFIED** | Concurrent track reads lack `FOR UPDATE`/`UNIQUE(order_id, to_status)` (P2-2); `estimated_delivery_at` uses 990s sim time vs Haversine `eta_minutes` (P2-4) |
| **REQ-P2** | P. ETA Model | Deterministic Haversine ETA: `prep_minutes + 5m handoff + ceil(dist / 20 km/h * 60)`, explicitly labeled `simulated=True` | `eta.py`, `config.py:39-40`, `commerce_service.py:112-142` | Discovery, Menu, Cart, Preview, Order | `test_eta.py` (8) | Fresh `pytest` + PG 16 E2E `0/5.0/5.1 km` boundary check | **VERIFIED** | None |
| **REQ-Q1** | Q. Database | Normalized 15-table schema, `Numeric(10,2)`, FK/check/unique constraints, Alembic migrations (`9c4e2a7f1b0d`), idempotent cold-start seeding | `entities.py`, `backend/migrations/versions/*`, `scripts/import_dataset.py` | SQLAlchemy + Alembic | `test_postgres_transactions.py` (9), `test_order_numbers_and_experience.py` (9), `test_dataset_seeding.py` (7) | Fresh live PG 16 `pytest` + E2E `alembic upgrade head` | **VERIFIED** | None |
| **REQ-Q2** | Q. Database | Production Neon PostgreSQL connected and seeded with `120` restaurants & `3,000` dishes | `render.yaml`, `Dockerfile`, `api/health.py` | Live Render `GET /ready` | Live read-only probe | Verified live `200 {"database":"connected","restaurants":120,"dishes":3000}` | **VERIFIED** | Alembic head on Neon inferred from Dockerfile CMD (not directly queried) |
| **REQ-R1** | R. Frontend UX | Complete React UX: Auth/Quick Demo, Chat + live traces/streaming, Discover + inline dish stepper + sticky cart bar, permanent Cart nav + dedicated Cart page + responsive CartPanel, redesigned Orders (`#TG-XXXXX`, 5-stage timeline), Profile | `frontend/src/*` | All frontend views | `frontend/tests/*.test.ts` (50 tests across 7 suites), `tsc -b && vite build` | Fresh `npm test` (`50/50`) + `npm run build` + source audit | **VERIFIED** | None |
| **REQ-R2** | R. Frontend UX | Keyboard accessibility & inline error handling across secondary cards/forms | `DiscoverView.tsx:296,444`, `ProfileView.tsx:55-68` | Discover & Profile UI | Code audit | Code inspection | **PARTIALLY VERIFIED** | Discover cards use `<div onClick>`; 3 secondary async handlers lack inline error banners (P3-3) |
| **REQ-S1** | S. Deploy & Config | Public GitHub repo, clean `.gitignore`, `.env.example`, zero committed secrets, AI Usage Log present | `.gitignore`, `.env.example`, `docs/AI_USAGE_LOG.md`, `git ls-files` (478 files) | GitHub repo | Read-only secret scan (`0` real secrets) | Fresh secret scan + git status check | **VERIFIED** | `docs/AI_USAGE_LOG.md` needs update for commits after `9f17e16` (see REQ-S3) |
| **REQ-S2** | S. Deploy & Config | Live Render backend + Vercel frontend accessible to external evaluators in incognito browser | `render.yaml`, `Dockerfile`, `frontend/vercel.json`, `README.md` | Live Render + Vercel URLs | Live read-only probes + user manual verification | Render `/health`, `/ready`, `/mcp` verified live; Vercel hash URL returned `302` SSO | **PARTIALLY VERIFIED** | Submitted Vercel URL has Vercel Authentication SSO (`302`); verify public production alias for incognito evaluators (P1-1) |
| **REQ-S3** | S. Deploy & Config | Documentation (`README.md`, `ARCHITECTURE.md`, `docs/AI_USAGE_LOG.md`) accurate and synchronized with current codebase (`5ca745d`) | `README.md`, `ARCHITECTURE.md`, `docs/AI_USAGE_LOG.md` | Docs | Link check (`0` broken links) + manual line-by-line audit | Direct comparison against `5ca745d` | **FAIL** | Stale Alembic head (`8b3c1f4d9a2e` vs `9c4e2a7f1b0d`), stale test counts (`104/12` vs `150/50`), stale chunked streaming claim, missing `GEMINI_THINKING_BUDGET` & post-`9f17e16` log entries (P1-2) |
| **REQ-T1** | T. Reliability & Sec | Structured JSON error responses, automatic secret/token log scrubbing, bounded LLM retries/deadlines, clean 503/504 without fabricating orders | `core/errors.py`, `core/logging.py`, `llm_provider.py`, `orchestrator.py` | All REST, SSE & MCP endpoints | `test_llm_resilience.py` (14), `test_genie_performance.py` (16), `test_security.py` (6) | Fresh `pytest` + code audit | **VERIFIED** | None |
| **REQ-T2** | T. Reliability & Sec | Production CORS configuration honors `CORS_ORIGINS` without unconditional wildcard override | `backend/app/main.py:44` | FastAPI `CORSMiddleware` | Live Render header check | Confirmed `Access-Control-Allow-Origin: *` on Render `/mcp` | **FAIL** | `allow_origins=settings.cors_origin_list + ["*"]` overrides operator `CORS_ORIGINS` (P2-1) |

**Requirement Tally (`45` total):** **`37` VERIFIED** | **`5` PARTIALLY VERIFIED** | **`1` NOT VERIFIED** | **`2` FAIL** | **`0` NOT APPLICABLE**.

---

## 3. MCP Server & Tools Audit (Phase 2)

### Transport, Endpoint & Auth Architecture (`backend/app/mcp/server.py`, `tools.py`, `context.py`)
- **Official SDK & Transport:** `mcp==1.30.0` `FastMCP(streamable_http_path="/", stateless_http=True, json_response=False)`. Mounted directly on `/mcp` and `/mcp/` in `backend/app/main.py:85-90`, rewriting `scope["path"] = "/"` in `MCPBearerAuthMiddleware` (`server.py:259-260`) to eliminate HTTP `307` redirects (verified live on Render: `location: null`).
- **Authentication & Isolation:** `MCPBearerAuthMiddleware` (`server.py:224-272`) validates `Authorization: Bearer <token>` via `authenticate_bearer_token_user_id` (`auth_service.py:259+`), rejects missing/invalid/expired/revoked tokens with `401` + `WWW-Authenticate: Bearer realm="twiggy-mcp"`, and binds `current_mcp_user_id` + `user_id_ctx` `ContextVar`s (reset in `finally:`). **Zero tools accept a `user_id` input parameter.**
- **Genie Parity:** `backend/app/agent/tool_executor.py` invokes the exact 8 `exec_*` functions in `backend/app/mcp/tools.py`, ensuring zero divergence between external MCP clients and the Genie web app.
- **Session Lifecycle:** `async with mcp_server.session_manager.run():` runs inside FastAPI `lifespan` (`main.py:34-40`), shutting down cleanly on exit.

### Individual Audit of All 8 Required MCP Tools (Verified Live via `mcp.client.streamable_http` + `ClientSession` on Isolated PG 16.16)

| # | Exact Tool Name | Input Schema & Validation | Business Service & DB Path | Output Schema (`structured_output=True`) | Auth & Isolation | Live SDK + Test Evidence | Status |
|---:|---|---|---|---|---|---|---|
| 1 | `search_restaurants` | `city`, `cuisine`, `veg_only`, `jain_only`, `max_price`, `min_price`, `price_band`, `min_rating`, `max_eta_minutes`, `open_only=True`, `query`, `min_spice`, `max_spice`, `limit=10` (clamped `1..30`) | `exec_search_restaurants` → `commerce_service.search_restaurants(respect_profile=True)` | `SearchRestaurantsOutput` (includes `UNTRUSTED_CATALOG_NOTICE`) | Bound via `ContextVar`; auto-enforces user diet/allergens | `test_mcp_protocol.py` + PG 16 SDK E2E (`total_found >= 1`) | **VERIFIED** |
| 2 | `get_menu` | Required `restaurant_id: str`; optional `veg_only`, `jain_only`, `max_price`, `min_spice`, `max_spice`, `query`, `compatible_only` | `exec_get_menu` → `commerce_service.get_menu` (single `joinedload` query) | `GetMenuOutput` (`MenuResponse` with compatibility & unknown metadata flags) | Bound via `ContextVar`; logs prompt injections | `test_mcp_protocol.py` + PG 16 SDK E2E (`R001`) | **VERIFIED** |
| 3 | `add_to_cart` | Required `dish_id: str`; `quantity: int = 1` (`1..50` or `0` remove), `action: Literal["add","set","remove"]`, `replace_cart: bool` | `exec_add_to_cart` → `commerce_service.add_to_cart` / `set_cart_dish_quantity` (`FOR UPDATE`) | `CartOut` (server `Decimal` totals, `version`, `eta`, `warnings`) | Per-user `carts.user_id UNIQUE`; rejects diet/allergen/closed violations | `test_mcp_protocol.py` + PG 16 SDK E2E (rejected `D0016`, `D0010`, invalid qty `999`; added & set qty `2`) | **VERIFIED** |
| 4 | `view_cart` | No arguments (`{}`) | `exec_view_cart` → `commerce_service.get_cart` | `CartOut` | Scoped strictly to authenticated user | `test_mcp_protocol.py` + PG 16 SDK E2E | **VERIFIED** |
| 5 | `preview_order` | No arguments (`{}`) | `exec_preview_order` → `commerce_service.preview_order` (revalidates policy, inserts `order_confirmations` w/ `300s` TTL & SHA-256 hash) | `OrderPreviewOut` (`confirmation_id`, `requires_high_value_reconfirm`, `expires_at`) | User-bound `order_confirmations.user_id` | `test_mcp_protocol.py` + PG 16 SDK E2E (`cnf_...`) | **VERIFIED** |
| 6 | `place_order` | Required `confirmation_id: str`; `high_value_confirmed: bool = False` | `exec_place_order` → `commerce_service.place_order` (`FOR UPDATE`, snapshot check, atomic consume, `SAVEPOINT` `TG-XXXXX` insert, cart clear) | `OrderOut` (`id`, `order_number`, `confirmation_id`, `status`, `items`, `events`) | Cross-user `403 CONFIRMATION_OWNERSHIP_MISMATCH`; replay `409`; stale cart `409`; `>₹2000` `422` | `test_mcp_protocol.py` + PG 16 SDK E2E (`TG-62400`, cross-user & replay & stale blocked) | **VERIFIED** |
| 7 | `track_order` | Required `order_id: str` (accepts `TG-XXXXX` or internal UUID) | `exec_track_order` → `commerce_service.track_order` (advances lazy simulator) | `OrderTrackOut` (`order_number`, `current_status`, `status_label`, `events`, `eta_minutes`) | Owner check `403` for both UUID and `TG-XXXXX` | `test_mcp_protocol.py` + PG 16 SDK E2E (User B blocked on UUID & `TG-62400`) | **VERIFIED** |
| 8 | `cancel_order` | Required `order_id: str`; optional `reason: str | None` | `exec_cancel_order` → `commerce_service.cancel_order` (`PLACED`/`ACCEPTED` only) | `OrderOut` (`status="CANCELLED"`, `cancelled_at`, `events`) | Owner check `403`; rejects `PREPARING+` with `409` | `test_mcp_protocol.py` + PG 16 SDK E2E (`TG-62400` cancelled; User B blocked) | **VERIFIED** |

- **Unknown Tool & Invalid Args:** Verified live via SDK (`call_tool("nonexistent_tool", {})` → `isError=True`; `call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 999})` → `isError=True`).
- **Sensitive Data Hygiene:** Tool errors raise `ValueError(json.dumps(exc.to_dict()))` (`tools.py:72`), returning structured app errors without SQL tracebacks or secrets.

---

## 4. Commerce, Checkout, Confirmation & High-Value Audit (Phase 3)

- **Discovery, Menus & Cart:** All search filters, menu compatibility annotations, single-restaurant cart conflict (`409 DIFFERENT_RESTAURANT_IN_CART`), server-side `Decimal` arithmetic (`Numeric(10,2)`), and zero-quantity removal work cleanly across REST and MCP.
- **Confirmation Enforcement (`commerce_service.py:730-1025`):**
  - `confirmation_id` (`cnf_` + 192-bit `secrets.token_urlsafe(24)`) is mandatory; missing/forged IDs rejected (`400`/`404`).
  - **TTL:** Exact `300s` (`config.py:30`); verified live on PG 16 that `now = preview_time + 300s` raises `409 CONFIRMATION_EXPIRED`.
  - **User Binding:** Cross-user confirmation rejected with `403 CONFIRMATION_OWNERSHIP_MISMATCH` (verified via live SDK User B test).
  - **Cart Snapshot Integrity:** `cart.version != conf.cart_version or current_hash != conf.cart_snapshot_hash` rejects post-preview cart edits with `409 CART_MODIFIED_AFTER_PREVIEW` (verified via live SDK test).
  - **Atomic Single-Use Consumption & Concurrency:** `SELECT ... FOR UPDATE` on `order_confirmations` + `UPDATE ... WHERE consumed_at IS NULL` (`rowcount == 1`) + `UNIQUE(orders.confirmation_id)` verified under 6 concurrent PostgreSQL 16 threads (`test_pg_concurrent_order_placement_row_locking`: strictly `1` order created, `5` conflicts rejected).
- **High-Value `₹2,000` Boundary Enforcement (`policy_engine.py:267`, `commerce_service.py:895-907`, `orchestrator.py:967-984`, `OrderPreviewCard.tsx:125-156`):**
  - Tested exact boundaries on isolated PG 16: `₹1,999.99` → `requires_high_value_reconfirm=False`; `₹2,000.00` → `False`; `₹2,000.01` → `True`.
  - End-to-end `₹2,118.00` cart rejected with `422 HIGH_VALUE_CONFIRMATION_REQUIRED` when `high_value_confirmed=False`, and placed cleanly (`TG-29343`) only when `high_value_confirmed=True`. Enforced independently in backend service, Genie orchestrator (requires a second affirmative turn), and frontend checkbox (never frontend-only).

---

## 5. Guardrail & Security Audit (Phases 4 & 9)

- **Diet & Allergen Enforcement (`backend/app/services/policy_engine.py`):**
  - Enforced authoritatively on `add_to_cart`, `preview_order`, and `place_order`. Rejected dishes never enter `cart_items` (`DiscoverView.tsx:314` + `cartOptimistic.ts:canOptimisticallyAddDish` also prevent briefly flashing incompatible dishes optimistically in the UI).
  - Canonical alias normalization (`peanuts → peanut`, `prawns → shellfish`, `milk → dairy`, etc.), `veg_type == "egg"` inference, and unambiguous dish-name ingredient scan (`UNAMBIGUOUS_NAME_ALLERGENS`).
  - Conservative tri-state metadata: unknown allergens (`allergens_known=False` or `None`) → `422 ALLERGEN_METADATA_UNKNOWN`; unknown Jain (`jain_known=False` or `jain_friendly IS NULL`) → `422 JAIN_METADATA_UNKNOWN`.
- **Prompt-Injection Defense:**
  - Verified against official dataset's 8 adversarial restaurant descriptions (`R007..R118`): strict prompt separation (`prompts.py:67-129`), `<UNTRUSTED_CATALOG_DATA>` framing + pre-truncation directive stripping (`prompts.py:191-281`), hard orchestrator confirmation gate blocking same-turn/ambiguous `place_order` (`orchestrator.py:958-965`), and backend-only confirmation IDs.
  - *Minor observation (`P3-2`):* `_sanitize_desc` runs on `restaurant.description`, while dish names rely on `<UNTRUSTED_CATALOG_DATA>` framing + backend gates (official dataset dishes have no `description` field).
- **Security & Configuration Hygiene (Phase 9):**
  - **Secret Scan (`git ls-files`, 478 tracked files):** **`0` real secrets**, **`0` `.env`/`.test_cred`/`*.db` files tracked** (`4` regex hits were all the synthetic negative-test literal `tg_totally_forged_invalid_token_12345`).
  - **SQL Injection / Deserialization:** All SQL uses parameterized SQLAlchemy 2 ORM/Core expressions; `json.loads` only (no `pickle`/`eval`/`yaml.load`).
  - **Log Hygiene:** `backend/app/core/logging.py` scrubs sensitive keys and regex-redacts `tg_...`/`Bearer ...`.
  - **CORS Defect (`P2-1`):** `backend/app/main.py:44` hardcodes `allow_origins=settings.cors_origin_list + ["*"]`, causing Render to return `Access-Control-Allow-Origin: *`. Because `allow_credentials=False` and auth is Bearer-only (no cookies), cookie CSRF is not possible, but `CORS_ORIGINS` is effectively bypassed.

---

## 6. Order Simulator & ETA Audit (Phase 5)

- **Configured TTLs (`backend/app/core/config.py:34-37`, `lifecycle.py`):**
  - `SIM_PLACED_SECONDS = 30` → `ACCEPTED` at `+30s`
  - `SIM_ACCEPTED_SECONDS = 60` → `PREPARING` at `+90s`
  - `SIM_PREPARING_SECONDS = 300` → `OUT_FOR_DELIVERY` at `+390s`
  - `SIM_OUT_FOR_DELIVERY_SECONDS = 600` → `DELIVERED` at `+990s`
  - Lazy progression persists `OrderStatusEvent` rows timestamped at the *scheduled* transition time (immune to Render free-tier worker sleep) and enforces `ALLOWED_TRANSITIONS` (`InvalidTransition` on illegal jumps).
- **Live Boundary Verification on Isolated PG 16:** Verified `29s=PLACED`, `30s=ACCEPTED`, `89s=ACCEPTED`, `90s=PREPARING` (cancellation rejected with `409 ORDER_NOT_CANCELLABLE`), `390s=OUT_FOR_DELIVERY`, `990s=DELIVERED`, `2000s=DELIVERED` (`5` events); cancelled `TG-62400` remained `CANCELLED` at `+2000s`.
- **ETA Calculation (`backend/app/services/eta.py`, `config.py:39-40`):**
  - Base speed: `20.0 km/h`; handoff allowance: `5 min`; `total = prep_minutes + 5 + math.ceil(haversine_km / 20.0 * 60)`, labeled `simulated=True, method="haversine_straight_line"`.
  - Verified exact boundary values (`prep=15`): `0.0 km → 20 min`, `5.0 km → 35 min`, `5.1 km → 36 min`.
- **Two Moderate Findings Identified:**
  1. **Duplicate Event Race Under Concurrent Track Reads (`P2-2`):** `_apply_pending_transitions` (`commerce_service.py:1141-1166`) does not acquire `SELECT ... FOR UPDATE` on `orders`, and `order_status_events` (`entities.py:322-333`) has no `UNIQUE(order_id, to_status)` constraint; two concurrent `track_order` calls arriving simultaneously at a due transition could insert duplicate event rows.
  2. **`estimated_delivery_at` vs. `eta_minutes` Divergence (`P2-4`):** `place_order` sets `Order.eta_minutes` from Haversine ETA (`prep + travel + 5m`, typically `25–35 min`), but sets `Order.estimated_delivery_at` from `lifecycle.estimated_delivery_at(placed_at, _sim_durations())` (`placed_at + 990s` = `16.5 min`).

---

## 7. Genie Agent & LLM Audit (Phase 6)

- **Provider Abstraction & Failover (`backend/app/agent/llm_provider.py`):**
  - Clean `LLMProvider` abstraction supporting `GeminiProvider` (`gemini-2.5-flash`, `google-genai 1.75.0`, `ThinkingConfig(thinking_budget=128, include_thoughts=False)`), `GroqProvider` (`openai/gpt-oss-120b`), and `FallbackLLMProvider` with startup fail-fast `validate_runtime_llm_config()` (`main.py:34`).
  - Pooled clients reused across requests and closed cleanly on FastAPI shutdown (`close_llm_providers()`).
- **Latest Performance & Correctness Hardening (`5ca745d`) — All Verified by Code Audit + 16 Regression Tests:**
  - **Compact LLM-only outputs (`prompts.py:137-281`):** Deep-copies payload and compacts `search_restaurants` (`-70.9%`) and `get_menu` (`-62.5%`) strictly in LLM messages while preserving all safety fields (`allergens`, `allergens_known: false`, `jain_known: false`, `available: false`, `compatible: false`, `reason`, `price`, `is_open`) and leaving public MCP/REST outputs untouched.
  - **Genuine Async Streaming & Cleanup:** `GeminiProvider.generate_stream` (`aclose()` in `finally`), `GroqProvider.generate_stream` (backoff outside `async with client.stream`, premature EOF & truncated tool-call JSON detection via `_GroqStreamTruncatedError`), and `FallbackLLMProvider.generate_stream` (`saw_final` guard: empty stream fails over pre-token; partial-token-no-`final` raises `incomplete_stream` without provider switch).
  - **Parallel Read-Only Tool Batching (`orchestrator.py:841-953`):** Strictly limited to `READ_ONLY_TOOLS` (`search_restaurants`, `get_menu`, `view_cart`, `track_order`), uses `return_exceptions=True` (re-raising `asyncio.CancelledError` / `BaseException`, isolating per-tool `Exception`s as `TOOL_EXECUTION_ERROR` so every `tool_start` gets a `tool_end`), deduplicates identical same-batch read-only calls, and preserves exact `tool_call_id` and deterministic trace order. Mutations and mixed batches always run sequentially.
  - **Mid-Stream Safety:** P0-3 degenerate retry and max-steps synthesis never append `build_deterministic_tool_fallback` if content tokens were already streamed; P0-2 auto-preview suppresses pre-preview tokens until `preview_order` runs.
  - **Frontend SSE Sync (`App.tsx`, `chatSync.ts`, `ChatView.tsx`):** Optimistic user message renders immediately before `createConversation`; `meta`, `order_placed`, and `done` hydrate messages, sidebar conversations, cart, preview, and orders directly (0 redundant post-stream REST reloads; `refreshOrders` only on `cancel_order`); `scrollIntoView` uses `'auto'` while streaming.
- **Note on Real Provider Latency:** Local benchmarks are not treated as production Render/Neon latency; `GENIE_PERFORMANCE_REPORT.md` honestly records upstream Gemini 2.5 Flash variance (`2.88–3.82s` normal vs. `10.28–16.29s` transient spike).

---

## 8. Database & Transaction Audit (Phase 7)

- **Schema & Migrations (`backend/app/models/entities.py`, `backend/migrations/versions/`):**
  - 15 normalized tables, all monetary columns `Numeric(10, 2)`, UTC timezone-aware timestamps, check constraints (`price >= 0`, `spice_level BETWEEN 0 AND 5`, `quantity > 0`), unique constraints (`users.email`, `auth_tokens.token_hash`, `carts.user_id`, `cart_items(cart_id, dish_id)`, `orders.confirmation_id`, `orders.order_number` via `uq_orders_order_number` with redundant non-unique index cleanly removed).
  - Migration chain `6613203521bb` → `8b3c1f4d9a2e` (nullable `jain_friendly` + `jain_known`) → `9c4e2a7f1b0d` (`orders.order_number` backfill & `uq_orders_order_number`) verified live on isolated PostgreSQL 16.16 (upgrade, downgrade, re-upgrade, UUID preservation).
- **Concurrency & Transactions:**
  - Cart mutations acquire consistent per-user `carts` `SELECT ... FOR UPDATE` lock (`carts -> cart_items` order), preventing lost updates, `UniqueViolation` races, and clear/update deadlocks (verified live on PG 16: 6 simultaneous `+1` ops → qty 7; concurrent first-cart creation; concurrent clear+add).
  - Order placement uses `SELECT ... FOR UPDATE` on `order_confirmations` + `carts`, `SAVEPOINT` collision retry strictly scoped to PostgreSQL `SQLSTATE 23505` + `uq_orders_order_number`, and full outer rollback on exhaustion or non-collision integrity errors.
  - `auth_tokens.last_used_at` write-throttled to `60s` while still checking `revoked_at` and `expires_at` on every request (`test_postgres_transactions.py` verified).
- **Async/Sync DB Boundary (`P2-3`):** Chat streaming (`api/chat.py:124-137`) properly runs pre-stream DB work on threadpool/sync handler and closes `db` before streaming, and MCP tools execute via `asyncio.to_thread`. However, `api/orders.py:84-108` (`async def stream_order_tracking`) runs synchronous SQLAlchemy directly on the event loop every 2 seconds.

---

## 9. Frontend & UX Audit (Phase 8)

- **Strengths Verified (`frontend/src/*`, `50/50` tests + clean Vite build):**
  - **Auth & Onboarding (`AuthView.tsx`):** Quick Demo (`/api/eval/token`), Sign In, Create Account; uses `sessionStorage` + Bearer headers (no third-party cookie dependency).
  - **Cart Accessibility (`AppNavigation.tsx`, `ChatView.tsx`, `DiscoverView.tsx`, `CartPanel.tsx`, `cartOptimistic.ts`):** Always accessible via permanent desktop left-sidebar `Cart` nav item (between Discover and Orders) with live badge, mobile top bar + mobile drawer, Chat header button, Discover menu sticky bottom bar, dedicated `#cart` page, and responsive right panel / slide-over drawer. Immediate optimistic quantity updates, inline `+ Add` ↔ `− qty +` stepper, causal `clearCart` draining, and rollback on rejection.
  - **Checkout & Preview (`OrderPreviewCard.tsx`, `previewSync.ts`):** Server confirmation preview, explicit >₹2,000 checkbox gate, in-flight double-submit lock (`inFlightConfirmationsRef`), and cross-turn `confirmation_id` reconciliation.
  - **Orders Experience (`OrdersView.tsx`, `orderUi.ts`):** Customer-friendly heading (`Your Orders — Your food journey, from kitchen to doorstep.`), `Order #TG-XXXXX` with copy button, zero raw UUIDs, zero developer jargon, connected 5-stage horizontal + mobile vertical timeline showing only real `order_status_events` timestamps (never fabricated), and collapsible `Order Activity`.
- **Frontend Gaps Noted:**
  - `OrdersView.tsx:487-527` opens one SSE stream per active order and triggers `GET /api/orders` on every initial/subsequent status frame (`P2-3`).
  - `DiscoverView.tsx:444` uses `<div onClick>` on restaurant cards (not keyboard-focusable via Tab/Enter); `DiscoverView.tsx:296` (`openMenu`) and `ProfileView.tsx:55-68` (`handleSavePref`, `handleAddAddress`) omit inline error display (`P3-3`).

---

## 10. Automated Test Execution Results (Phase 10 — All Freshly Executed)

Every command below was freshly executed during this audit session on `2026-12-26`:

| Suite | Exact Command | Executed On | Total | Passed | Failed | Skipped | Time | Status |
|---|---|---|---:|---:|---:|---:|---:|---|
| **Ruff Lint** | `.venv\Scripts\ruff.exe check backend/app backend/tests` | Local workspace | — | All checks | `0` | `0` | `0.05s` | **PASS** |
| **Full Backend + Live PG 16.16 Suite** | `DATABASE_URL=sqlite:///:memory:` + `TEST_POSTGRES_URL=postgresql+psycopg://...@127.0.0.1:5433/twiggy_isolated_test` `.venv\Scripts\pytest.exe backend/tests -q -rs` | Isolated official EDB PostgreSQL 16.16 (SHA-256 verified) | **150** | **150** | **0** | **0** | `42.19s` | **PASS** |
| **Phase 2 Official MCP SDK + Phase 13 20-Step Evaluator E2E** | `.venv\Scripts\python.exe ...\scratch\eval_e2e_pg16_probe.py <isolated_pg16_e2e_url>` | Isolated PG 16.16 (`twiggy_isolated_e2e`) + live local Uvicorn | **8 check groups** | **8** | **0** | **0** | `7.79s` | **PASS** |
| **Frontend Unit & Regression Suite** | `cd frontend; npm test` (`node --test tests/*.test.ts`) | Local Node runtime (7 test files) | **50** | **50** | **0** | **0** | `0.51s` | **PASS** |
| **Frontend Production Build** | `cd frontend; npm run build` (`tsc -b && vite build`) | Local Node / Vite 6.4.6 | — | Clean (`dist/assets/index-B0iAv9Pc.js`, `268.51 kB`) | `0` | `0` | `2.43s` | **PASS** |

**Exact Backend Test Module Breakdown (`150` total — all `150` executed, `0` skipped):**
`test_agent_orchestrator.py` (14), `test_commerce_and_security.py` (23), `test_e2e_sse_and_lifecycle.py` (1), `test_genie_performance.py` (16), `test_mcp_protocol.py` (1), `test_order_numbers_and_experience.py` (9), `test_phase1_db_optimizations.py` (6), `test_postgres_transactions.py` (9 — live PG 16.16), `test_dataset_seeding.py` (7), `test_eta.py` (8), `test_evals_harness.py` (4), `test_lifecycle.py` (14), `test_llm_client_lifecycle.py` (6), `test_llm_resilience.py` (14), `test_policy_engine.py` (12), `test_security.py` (6).

**Exact Frontend Test Module Breakdown (`50` total — all `50` passed):**
`cartAccess.test.ts` (6), `cartNavigation.test.ts` (6), `cartOptimistic.test.ts` (13), `chatStreamSync.test.ts` (6), `menuStepperAndCartBar.test.ts` (6), `ordersExperience.test.ts` (7), `previewSync.test.ts` (6).

*(Note: Real live LLM calls against Gemini/Groq were NOT re-run in this audit to avoid burning free-tier grading quota; `GENIE_PERFORMANCE_REPORT.md` and `EVALUATION_REPORT.md` contain prior live Gemini/Groq evidence.)*

---

## 11. Deployment & Production Verification (Phase 11 — Read-Only)

Strict evidence-tier distinction:

| Target / Check | Evidence Tier | Observed Result | Status |
|---|---|---|---|
| **Render `/health`** (`https://twiggy-genie-api-e9rq.onrender.com/health`) | **Verified through production read-only checks** | `HTTP 200` (`554.6 ms`): `{"status":"ok","service":"twiggy-genie"}` | **VERIFIED** |
| **Render `/ready` + Neon DB Connectivity** (`.../ready`) | **Verified through production read-only checks** | `HTTP 200` (`3,296.4 ms`): `{"status":"ready","database":"connected","restaurants":120,"dishes":3000}` | **VERIFIED** |
| **Render `/mcp` Auth & No-Redirect** (`POST .../mcp`, unauth) | **Verified through production read-only checks** | `HTTP 401` (`4,227.4 ms`, `location: null`): `{"error":{"code":"MISSING_TOKEN","message":"Bearer token is required."}}`; header `Access-Control-Allow-Origin: *` | **VERIFIED** |
| **Render `/api/restaurants` Auth** (`GET .../api/restaurants`, unauth) | **Verified through production read-only checks** | `HTTP 401` (`1,988.1 ms`): `{"error":{"code":"MISSING_TOKEN",...}}` | **VERIFIED** |
| **Vercel Frontend App Functionality** | **Manually verified by the user** + **Verified locally (`npm test` 50/50, `vite build`)** | User confirmed deployed app works; local bundle builds & passes all 50 tests | **PARTIALLY VERIFIED** |
| **Vercel URL in `README.md` Anonymous Access** (`https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app`) | **Verified through production read-only checks** | `HTTP 302` → `https://vercel.com/sso-api?...` ("Protected by Vercel Authentication"). Per audit rules, **not** treated as a broken frontend build, but **blocks anonymous incognito evaluators** unless public alias / protection-off is used (`P1-1`) | **PARTIALLY VERIFIED** |
| **Authenticated Remote HTTPS `/mcp` 8-Tool Execution on Render** | **Not verified** *(verified in isolated PG 16.16 integration environment)* | Intentionally skipped in read-only audit to avoid creating eval users/orders in production Neon | **NOT VERIFIED** |

---

## 12. Documentation & Submission Readiness Audit (Phase 12)

- **Link Integrity:** `0` broken local links across `README.md` (14 local links), `ARCHITECTURE.md`, `SECURITY.md`, and `docs/AI_USAGE_LOG.md`.
- **Strengths:** Setup instructions, `.env.example`, `/api/eval/token` curl snippet, MCP Inspector connection steps, `SECURITY.md` 20-test matrix, and `GENIE_PERFORMANCE_REPORT.md` / `CART_PERFORMANCE_REPORT.md` are clear and reproducible.
- **Concrete Drift Found (`P1-2` / `REQ-S3 FAIL`):**
  1. `README.md:30-35,204-215` & `ARCHITECTURE.md:32,126-135`: Still report Alembic head `8b3c1f4d9a2e` (actual head is `9c4e2a7f1b0d` adding `orders.order_number`), outdated test counts (`104 passed, 5 skipped` backend; `12/12` frontend — actual is `150` backend / `50` frontend), and stale "Manual Remote Check Pending / Post-Fix Redeploy Check Pending" labels.
  2. `ARCHITECTURE.md:148`: Trade-off table still states *"post-tool chunked text stream"* despite genuine async streaming implemented in commit `5ca745d`.
  3. `README.md:147-161` & `render.yaml`: Omit `GEMINI_THINKING_BUDGET=128` (present in `.env.example:10` and `config.py:21`).
  4. `docs/AI_USAGE_LOG.md`: Timeline ends at commit `9f17e16` and does not cover commits `c369c53`..`5ca745d`.
  5. `docs/screenshots/`: Contains only `README.md` (`0` captured UI/MCP Inspector images).

---

## 13. Critical Findings (P0 / P1 / P2 / P3)

### P0 — Submission Blockers / Critical Security or Data-Integrity Issues
**None (`0` found).**

### P1 — Major Requirement / Submission Risks

#### P1-1: Submitted Vercel Hash URL Has Vercel Authentication (SSO) Enabled
- **Requirement affected:** `REQ-S2` (Public live deployment accessible to fresh evaluators in an incognito browser).
- **Root cause:** `README.md:19` and `ARCHITECTURE.md:27` publish a per-deployment hash URL (`https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app`) protected by Vercel Authentication (`HTTP 302` → `vercel.com/sso-api`).
- **File / Surface:** `README.md:19`, `ARCHITECTURE.md:27`, Vercel project Deployment Protection settings.
- **Reproduction:** `httpx.get("https://twiggy-genie-k6v24hroi-gulshan-kumars-projects-fc28828f.vercel.app", follow_redirects=False)` returns `302` to `vercel.com/sso-api`.
- **Impact:** External evaluators opening the submitted URL in an incognito window hit a Vercel login wall instead of Twiggy Genie.
- **Recommended minimal correction:** Disable Vercel Deployment Protection for Production (or verify the public production alias without SSO), verify `HTTP 200` returning Twiggy Genie's `<title>` in an incognito browser, and update `README.md`/`ARCHITECTURE.md` to that public production URL.
- **Regression check:** Unauthenticated `GET <frontend-url>` returns `200` with Twiggy Genie HTML (not `302` to `vercel.com/sso-api`).

#### P1-2: Core Documentation (`README.md`, `ARCHITECTURE.md`, `docs/AI_USAGE_LOG.md`) Out of Sync with Commits `ce9aaee..5ca745d`
- **Requirement affected:** `REQ-S3` (Engineering & Documentation synchronization).
- **Root cause:** Documentation was last refreshed at commit `8580178` prior to 7 major feature/performance commits (`c369c53`, `9ea38fd`, `4be2840`, `715c871`, `ce9aaee`, `4ad7c9f`, `5ca745d`).
- **Files:** `README.md:28-36,147-161,202-218`, `ARCHITECTURE.md:32,126-148`, `docs/AI_USAGE_LOG.md:22-37`.
- **Reproduction:** Compare `README.md`/`ARCHITECTURE.md` against `git log -n 8`, `alembic heads` (`9c4e2a7f1b0d`), `pytest --collect-only` (`150`), and `npm test` (`50`).
- **Impact:** Evaluators auditing docs against code or during the 20-minute walkthrough will spot contradictory migration IDs, test counts, and streaming architecture descriptions.
- **Recommended minimal correction:** Refresh `README.md`, `ARCHITECTURE.md`, and `docs/AI_USAGE_LOG.md` to match commit `5ca745d` (`9c4e2a7f1b0d`, `150` backend / `50` frontend tests, genuine async streaming, `TG-XXXXX` order numbers, optimistic cart + permanent Cart nav, `GEMINI_THINKING_BUDGET`).
- **Regression check:** Doc-vs-code consistency check confirming Alembic head, test counts, env vars, and public URLs match.

#### P1-3: Archived 40-Intent `EVALUATION_REPORT.md` Predates P0/P1 Fixes and Latest Git SHA
- **Requirement affected:** `REQ-M3` (M6 Evaluation).
- **Root cause:** `EVALUATION_REPORT.md` ran on `2026-12-25T09:45:50Z` (`Code Revision: not-a-git-repo`) before P0/P1 remediation and `5ca745d`; Rerun #2 (`20261225T113500Z`) hit Gemini daily quota after 19/19 passing live turns.
- **File:** `EVALUATION_REPORT.md:9-15`.
- **Impact:** Report still genuinely proves `40/40` (`>= 25`) real end-to-end intents (`90.0%`, `0%` violations), but lacks the current Git commit SHA and post-optimization TTFT/token metrics.
- **Recommended minimal correction:** When Gemini daily quota is fresh, run `evals/run_evals.py --limit 25` (or `40`) against `5ca745d` (preserving prior report history) or explicitly note the commit scope in `README.md`.

### P2 — Moderate Issues

- **P2-1 (`REQ-T2 FAIL`) — Wildcard CORS Override (`backend/app/main.py:44`):** `allow_origins=settings.cors_origin_list + ["*"]` ignores `CORS_ORIGINS` restrictions in production (confirmed live `ACAO: *`). *Fix:* Use `allow_origins=settings.cors_origin_list` (adding any needed MCP Inspector origin via `CORS_ORIGINS` env var) + add a CORS header regression test.
- **P2-2 (`REQ-P1 PARTIAL`) — Concurrent Simulator Transition Event Race (`commerce_service.py:1141-1166`, `entities.py:322-333`):** Simultaneous `track_order` calls at a due transition boundary lack `FOR UPDATE` on `orders` and have no `UNIQUE(order_id, to_status)` on `order_status_events`. *Fix:* Lock `orders` row before inserting transitions and/or add `UniqueConstraint("order_id", "to_status")` in a future migration + concurrent track test.
- **P2-3 (`REQ-J2 PARTIAL`) — Sync DB Inside `async def stream_order_tracking` (`api/orders.py:84-108`) & Multi-Order SSE Fan-Out (`OrdersView.tsx:487-527`):** `stream_order_tracking` calls synchronous `SessionLocal()` directly on the async event loop every 2s, and `OrdersView` fires `GET /api/orders` on every initial SSE frame per active order. *Fix:* Wrap DB polling in `asyncio.to_thread` and only call `onRefresh()` when `track.current_status` actually changes (not on initial snapshot).
- **P2-4 (`REQ-P1`) — `Order.estimated_delivery_at` (Simulator `990s`) vs. `Order.eta_minutes` (Haversine ETA) (`commerce_service.py:965`):** `eta_minutes` reports Haversine delivery minutes while `estimated_delivery_at` reports simulator completion time (`+16.5 min`). *Fix:* Clarify or align `estimated_delivery_at` with `placed_at + timedelta(minutes=conf.eta_minutes)` if clock consistency is preferred over simulator finish timestamp.
- **P2-5 (`REQ-L3 NOT VERIFIED`) — Remote Authenticated HTTPS `/mcp` Smoke Check:** Run one interactive MCP Inspector / SDK session against `https://twiggy-genie-api-e9rq.onrender.com/mcp` using a test `/api/eval/token` before submission (skipped here to keep prod Neon untouched).

### P3 — Minor Issues / Improvements

- **P3-1:** Explicitly declare `GEMINI_THINKING_BUDGET=128` in `render.yaml` for configuration transparency (`config.py:21` already defaults to `128`).
- **P3-2:** Apply `_sanitize_desc` (or name injection check) to `dish.name` inside `prompts.py:_compact_dish_for_llm` in addition to `restaurant.description` (already wrapped in `<UNTRUSTED_CATALOG_DATA>`).
- **P3-3:** Make Discover restaurant cards keyboard-focusable (`<button>`/`role="button"`, `DiscoverView.tsx:444`) and add inline `catch` error feedback to `DiscoverView.openMenu` (`L296`) and `ProfileView.handleSavePref`/`handleAddAddress` (`L55-68`).
- **P3-4:** Capture 4–6 clean UI & MCP Inspector screenshots into `docs/screenshots/` and embed in `README.md`.

---

## 14. Final Submission Scorecard (Evidence-Backed)

| Evaluation Dimension | Rating | Evidence Basis |
|---|---|---|
| **Requirement Coverage** | **Strong (`37/45` Verified, `5` Partial, `1` Not Verified, `2` Fail)** | All core M1–M5 functional/safety/MCP requirements verified; gaps are doc drift, CORS wildcard, and Vercel SSO URL check |
| **Functional Correctness** | **Strong** | `150/150` backend + live PG 16 tests, `50/50` frontend tests, live 20-step evaluator E2E + exact boundary probes all pass |
| **MCP Implementation** | **Strong (Local PG 16) / Pending Remote Auth Check** | Exact 8 tools, official `mcp==1.30.0` Streamable HTTP, Bearer `ContextVar` auth, zero `user_id` args, Render `/mcp` `401`/no-307 confirmed |
| **LLM Integration** | **Strong** | Gemini 2.5 Flash bounded thinking + Groq `openai/gpt-oss-120b` failover, genuine async streaming, iterator cleanup, Groq truncation guards, parallel read-only isolation |
| **Guardrails** | **Very Strong** | 100% backend-enforced diet, allergen, unknown Jain/allergen, closed-restaurant, 300s single-use confirmation, `>₹2,000` 2nd confirmation, 4-layer prompt-injection defense (`0%` violations) |
| **Security** | **Strong (1 P2 CORS Config Issue)** | Argon2id, SHA-256 tokens, `0` real secrets in 478 tracked files, 20/20 security tests passing; fix `+ ["*"]` in `main.py:44` |
| **Reliability** | **Strong** | PostgreSQL 16 `FOR UPDATE` cart & confirmation serialization, `SAVEPOINT` order-number retries, pre-token-only LLM retries/failover |
| **Frontend Experience** | **Strong** | Permanent Cart nav, instant optimistic cart + causal clear, immediate user bubble + zero post-stream REST reloads, redesigned Orders timeline (`Order #TG-XXXXX`) |
| **Documentation** | **Needs Refresh (`P1-2`)** | Rich docs with `0` broken links, but `README.md`/`ARCHITECTURE.md`/`AI_USAGE_LOG.md` lag behind last 7 commits |
| **Testing** | **Very Strong** | `200` total automated unit/integration/PG16/frontend tests freshly executed with `0` failures and `0` skips + live official MCP SDK E2E |
| **Deployment** | **Backend Verified Live / Frontend Public Access Needs Confirmation (`P1-1`)** | Render `/health`, `/ready` (`120`/`3000` Neon), `/mcp` (`401`) verified live; verify non-SSO public Vercel URL for incognito evaluators |

---

## 15. Final Recommendation

# **B. READY AFTER MINOR FIXES**

**Exact minimal checklist before final portal submission (estimated 20–30 minutes):**
1. Verify/expose a public (non-Vercel-SSO) Vercel production URL in an incognito browser and run one live authenticated remote `/mcp` check via MCP Inspector.
2. Sync `README.md`, `ARCHITECTURE.md`, and `docs/AI_USAGE_LOG.md` with commit `5ca745d` (`9c4e2a7f1b0d`, `150` backend / `50` frontend tests, genuine async streaming, `GEMINI_THINKING_BUDGET`, public Vercel URL).
3. Remove `+ ["*"]` from `CORSMiddleware` in `backend/app/main.py:44` (configuring allowed origins strictly via `CORS_ORIGINS`).
