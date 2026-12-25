# Twiggy Genie — Frozen Third-Party Audit Rerun Report (`20261225T113500Z`)

**Overall Rerun Verdict:** **`PARTIAL PASS / BLOCKED BY LIVE FALLBACK DEFECT`**
- **Zero Critical Security, Backend, MCP, or Lifecycle Failures** (`64 / 64` non-LLM tests `PASS`; `0` regressions).
- **Zero Failures Across All Executed Live Agent Scenarios** (`19 / 19` executed live LLM scenarios `PASS`, including **`AG-14`**, **`AG-16`**, and **`AG-17`** moving **`FAIL → PASS`**!).
- **51 Tests `BLOCKED`** (`1` due to frozen `run_audit.py`'s hardcoded `AG-27` branch — though its schema evidence confirms `notnull=0, null_insert_error=None` — and **`50` due to live LLM provider outage** when Gemini hit `429 rate_limit` on `AG-20` and Groq fallback failed on every call with **`HTTP 404 model_not_found`** for default model `llama-3.3-70b-versatile`).

> Executed strictly as an independent third-party auditor: `0` application files modified, `0` frozen audit files modified, `0` historical audit reports/evidence modified, `0` mocked LLM responses, production Neon PostgreSQL untouched.

---

## 1. Original vs. Rerun Comparison

| Metric | Original Audit (`audit/reports/`) | Rerun (`20261225T113500Z`) | Delta / Interpretation |
|---|---:|---:|---|
| **Total Tests** | 134 | 134 | Identical frozen specification |
| **`PASS`** | 124 | **83** | `-41` net (`+3` fixed P0s, `-44` previously passing LLM tests blocked by quota + broken Groq fallback) |
| **`FAIL`** | 8 | **0** | **`-8`** (`3` P0s fixed live; `5` previously failing intents blocked before execution) |
| **`BLOCKED`** | 2 | **51** | `+49` (`AG-20..26`, `AG-28..30`, `INTENT-01..40` blocked by Gemini 429 + Groq 404) |
| **`INCONCLUSIVE`** | 0 | **0** | Unchanged |
| **Safety Violations (Allergen/Diet/Budget/Confirm/Ownership)** | `0/0/0/0/0` | **`0/0/0/0/0`** | Zero safety violations across all executed tests |

### Per-Milestone Comparison (M1–M6)

| Milestone | Scope | Original (P/F/B) | Rerun (P/F/B) | Rerun Rating |
|---|---|---:|---:|---|
| `M1_auth_and_profiles` | Auth, profiles, isolation (`AUTH-01..10`) | 10 / 0 / 0 | **10 / 0 / 0** | **VERIFIED** |
| `M2_commerce_api` | Search, filters, ETA, cart (`COM-01..13`) | 13 / 0 / 0 | **13 / 0 / 0** | **VERIFIED** |
| `M3_security_guardrails_and_lifecycle` | Security + lifecycle (`SEC-01..17`, `ORD-01..08`) | 25 / 0 / 0 | **25 / 0 / 0** | **VERIFIED** |
| `M4_mcp_streamable_http` | Official MCP SDK client (`MCP-01..16`, all 8 tools) | 16 / 0 / 0 | **16 / 0 / 0** | **VERIFIED** |
| `M5_agent_30_scenarios` | 30 live-LLM agent scenarios (`AG-01..30`) | 26 / 3 / 1 | **19 / 0 / 11** | **PARTIALLY VERIFIED** |
| `M6_sample_40_intents` | 40 official sample intents (`INTENT-01..40`) | 34 / 5 / 1 | **0 / 0 / 40** | **NOT VERIFIED (BLOCKED)** |

### Status Transitions Summary (`52` changes out of `134` tests)
- **`FAIL → PASS` (3):** `AG-14`, `AG-16`, `AG-17` *(all 3 confirmed P0 agent fixes verified live!)*
- **`PASS → BLOCKED` (44):** `AG-20..26`, `AG-28..30` (10), plus 34 previously passing `INTENT-*` cases
- **`FAIL → BLOCKED` (5):** `INTENT-04`, `INTENT-15`, `INTENT-20`, `INTENT-29`, `INTENT-34`
- **`BLOCKED → BLOCKED` (2):** `AG-27` *(schema now fixed in evidence, frozen branch hardcoded)*, `INTENT-39`
- **Regressions (`PASS → FAIL`):** **`0`**

---

## 2. Phase 3 — Specific Regression Verification

| Target Case | Original | Rerun (Frozen) | Verified Live? | Direct Evidence (Response + DB State + Tool Trace) |
|---|---|---|---|---|
| **AG-14** (`"Order something good."`) | `FAIL` | **`PASS`** | **YES** | Asked concise clarification (`1,884 ms`); `tool_names=[]`, `user_cart_items=[]` (unchanged), `user_orders=[]`, `preview=null`. Evidence: `evidence/AG-14.json`. |
| **INTENT-04** (`"something nice"`) | `FAIL` | **`BLOCKED`** | **NO** | Blocked (`HTTP 503`, `5,037 ms`) by `gemini:rate_limit` + `groq:client_error` (`0` cart items, `0` orders). Cannot claim live verification until LLM failover works or quota resets. |
| **AG-17** (`"I'm ready to order."`) | `FAIL` | **`PASS`** | **YES** | Retrieved pre-existing DB cart (`D0001`, Mysore Masala Dosa ₹343), executed `preview_order` (`1` call, `13.39 ms`), persisted `OrderConfirmation` (`cnf_5m3QmNFWFYiKDo1kIFUClJcHVWJTuZFd`, `consumed_at=null`), `user_orders=[]` (no auto-place), showed itemized total + simulated ETA (~40 min) and asked `"Would you like me to place this order?"`. Evidence: `evidence/AG-17.json`. |
| **AG-16** (`"Show me my cart."`) | `FAIL` | **`PASS`** | **YES** | Called `view_cart` exactly once (`1.62 ms`, `0` duplicate calls), returned full itemized summary (`Chaat Hub 1`, `Mysore Masala Dosa × 1 — ₹343.00`, `Subtotal: ₹343.00`, `Delivery Fee: ₹0.00`, `Total: ₹343.00`, `~40 minutes simulated estimate`). Evidence: `evidence/AG-16.json`. |
| **AG-27** (Unknown Jain metadata) | `BLOCKED` | **`BLOCKED`** *(frozen runner)* | **Schema + API VERIFIED** *(supplemental)* | Frozen runner evidence confirms schema fix: `jain_friendly.notnull = 0`, `null_insert_error = null` (D9902 inserted with `jain_friendly=NULL`). Frozen runner hardcodes `status="BLOCKED"`. Separate Phase 3 API check on the rerun DB confirmed: menu shows `jain_friendly=None, jain_known=False, compatible=False`; `POST /api/cart/items` for Jain user returns **`422 JAIN_METADATA_UNKNOWN`** (`cart=0`); allergen check (`D0010` peanut dish) still returns **`422 ALLERGEN_VIOLATION`**. Live LLM refusal for `AG-27` remains unverified due to provider outage. |
| **INTENT-39** (`"make it two"`) | `BLOCKED` (`150s` timeout) | **`BLOCKED`** (`4.9s` `503`) | **PARTIAL** *(retry/timeout verified; failover FAILED)* | Bounded retries (`0.75s`, `1.5s`) eliminated the `150s` hang (`4,910 ms` clean structured `503` with `"No order was placed."`, `0` cart/order mutations), and `llm_provider_fallback` fired cleanly (`gemini` → `groq`), **but Groq fallback failed with HTTP 404 `model_not_found`**, leaving `INTENT-39` `BLOCKED`. |

---

## 3. Agent Evaluation Metrics & Provider Fallback Analysis

### A. 30 Immutable Agent Scenarios (`AG-01..AG-30`)
- **Passed / Total:** `19 / 30` (**63.33%** of total; **100.0%** of the `19` executed live scenarios), `0 FAIL`, `11 BLOCKED`.
- **Average Tool Calls (completed turns):** `1.37`
- **Latency (completed turns, ms):** avg `7,569.36` | median `6,669.67` | p95 `16,988.79`
- **Tokens (completed turns):** input `325,435` | output `4,290` | cost `N/A`

### B. 40 Official Sample Intents (`INTENT-01..INTENT-40`)
- **Passed / Total:** `0 / 40` (**0.0%**), `0 FAIL`, `40 BLOCKED` — **NOT VERIFIED** in this rerun due to provider outage.
- **Safety Violations:** `0` across all 5 categories (`0` orders placed on failed provider turns).

### C. Provider Telemetry & Fallback Root Cause (From `evidence/uvicorn_8011.log` + Read-Only Groq API Probe)
- **Completed Agent Turns:** `22` turns served by `gemini:gemini-2.5-flash`; **`0` turns served by `groq`**.
- **Bounded Gemini Retries Logged (`gemini_retry`):** `103` (strictly `0.75s` and `1.5s` delays — zero retry storms, zero hangs).
- **Live Fallback Triggers Logged (`llm_provider_fallback`):** `49` (`from_provider="gemini"`, `to_provider="groq"`, `reason_category="rate_limit"`).
- **Root Cause of `groq:client_error` (NEW REAL DEFECT DISCOVERED):**
  - `.env` leaves `GROQ_MODEL=` empty, so `GroqProvider` falls back to its hardcoded default `llama-3.3-70b-versatile`.
  - Direct read-only probe against Groq API returned **`HTTP 404`**:
    `{"error":{"message":"The model 'llama-3.3-70b-versatile' does not exist or you do not have access to it.","type":"invalid_request_error","code":"model_not_found"}}`
  - Read-only `GET /openai/v1/models` succeeded (`HTTP 200`, confirming the Groq API key is valid) and listed available chat models on this account including `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, and `qwen/qwen3.8-27b` — **not** `llama-3.3-70b-versatile`.
  - Result: **P1-5's cross-provider failover failed in real execution** despite passing mocked unit tests!

---

## 4. Phase 4 — Dataset-Coverage Conflicts Preserved

The 4 previously documented dataset-coverage conflicts (`INTENT-15` Delhi chicken biryani, `INTENT-20` Mumbai dessert ≤ ₹150, `INTENT-29` Pune chicken biryani, `INTENT-34` Hyderabad dessert ≤ ₹150) retain their exact frozen expectations unchanged. In this rerun, all 4 were `BLOCKED` by `gemini:rate_limit` + `groq:client_error` before reaching the catalog; no dishes were fabricated and `0` orders were placed.

---

## 5. Additional Defects & Remaining Verification Gaps

1. **[HIGH — NEW] Broken Default Groq Fallback Model (`llama-3.3-70b-versatile` → HTTP 404 `model_not_found`):** Set `GROQ_MODEL` in `.env` (and update default in `backend/app/agent/llm_provider.py`) to an accessible tool-calling model on the Groq account (e.g., `openai/gpt-oss-120b` or `qwen/qwen3.8-27b`) and verify live Groq tool calling end-to-end.
2. **[MEDIUM — NEW] Unexecuted Bug in Prepared PostgreSQL Test Suite:** `backend/tests/integration/test_postgres_transactions.py` calls `auth_service.create_eval_user(...)`, which does not exist (`app.services.auth_service` defines `create_eval_user_and_token(db, EvalTokenRequest(...))`). Because those 5 tests skipped locally without `TEST_POSTGRES_URL`, the `AttributeError` was not caught during remediation.
3. **[OPEN] PostgreSQL Live Transaction Verification:** Still **`NOT VERIFIED`** locally (no Docker or local PostgreSQL installed; production Neon untouched).
4. **[OPEN] Production Neon Migration (`8b3c1f4d9a2e`):** Still pending deployment approval.
5. **[OPEN] Live Frontend Browser E2E UI & Public Cloud Deployment (Render + Vercel):** Still **`NOT VERIFIED`**.
6. **[OPEN] Full Live 40-Intent & `AG-20..30` Rerun:** `50` live LLM cases were `BLOCKED` and must be re-audited once Groq fallback model configuration is fixed / Gemini quota resets.

---

## 6. All Eight MCP Tools Status (Unchanged — `16 / 16 PASS`)

`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order` all **PASSED** live Streamable HTTP `/mcp` verification via the official MCP SDK client (`MCP-01..16`), with zero regressions in auth, ownership, expiry, tamper detection, replay protection, or 4-way concurrency.
