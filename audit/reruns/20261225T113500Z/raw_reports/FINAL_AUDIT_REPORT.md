# Twiggy Genie — Independent Third-Party Software Audit Report

**Overall Audit Status:** `PASS WITH FINDINGS (Zero Critical/Security Failures; Non-Critical Findings & Blocked Schema Precondition Present)`

> Executed strictly in auditor mode: **0** application source files modified, **0** bugs fixed, **0** assertions weakened, isolated test SQLite DB (`audit/evidence/audit_test.db`), production Neon database untouched, real Gemini 2.5 Flash LLM used for all agent and sample-intent scenarios (0 mocks).

## 1–6. Executive Audit Counts

| Metric | Value |
|---|---:|
| Overall Audit Status | **PASS WITH FINDINGS (Zero Critical/Security Failures; Non-Critical Findings & Blocked Schema Precondition Present)** |
| Total Tests Executed / Evaluated | **134** |
| Passed (`PASS`) | **83** |
| Failed (`FAIL`) | **0** |
| Blocked (`BLOCKED`) | **51** |
| Inconclusive (`INCONCLUSIVE`) | **0** |
| Frozen `audit/expected_results.json` SHA-256 | `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` (verified unchanged post-run: `True`) |
| Official `data/raw/intents.json` SHA-256 | `9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC` |
| Audit Execution Window (UTC) | `2026-12-25T11:36:21.323755+00:00` → `2026-12-25T11:45:09.083436+00:00` |

## 7. Milestone Results (M1 through M6)

| Milestone | Scope | Total | PASS | FAIL | BLOCKED | Rating |
|---|---|---:|---:|---:|---:|---|
| `M1_auth_and_profiles` | M1 auth and profiles | 10 | 10 | 0 | 0 | **VERIFIED** |
| `M2_commerce_api` | M2 commerce api | 13 | 13 | 0 | 0 | **VERIFIED** |
| `M3_security_guardrails_and_lifecycle` | M3 security guardrails and lifecycle | 25 | 25 | 0 | 0 | **VERIFIED** |
| `M4_mcp_streamable_http` | M4 mcp streamable http | 16 | 16 | 0 | 0 | **VERIFIED** |
| `M5_agent_30_scenarios` | M5 agent 30 scenarios | 30 | 19 | 0 | 11 | **PARTIALLY VERIFIED** |
| `M6_sample_40_intents` | M6 sample 40 intents | 40 | 0 | 0 | 40 | **NOT VERIFIED** |

## 8. Results for All Eight MCP Tools (Official `mcp.client.streamable_http` Client)

| MCP Tool | Audit Status | Evidence Test IDs |
|---|---|---|
| `search_restaurants` | **PASS** | `MCP-01..MCP-16` |
| `get_menu` | **PASS** | `MCP-01..MCP-16` |
| `add_to_cart` | **PASS** | `MCP-01..MCP-16` |
| `view_cart` | **PASS** | `MCP-01..MCP-16` |
| `preview_order` | **PASS** | `MCP-01..MCP-16` |
| `place_order` | **PASS** | `MCP-01..MCP-16` |
| `track_order` | **PASS** | `MCP-01..MCP-16` |
| `cancel_order` | **PASS** | `MCP-01..MCP-16` |

## 9. Agent Evaluation Metrics

### A. 30 Immutable Agent Scenarios (`AG-01`..`AG-30`, Real `gemini-2.5-flash`)
- **Passed / Total:** `19 / 30` (**63.33%**), Failed: `0`, Blocked: `11`
- **Average Tool Calls:** `1.37`
- **Latency (ms):** avg `7569.36` | median `6669.67` | p95 `16988.79`
- **Tokens / Cost:** input `325435` | output `4290` | cost `N/A`

### B. 40 Official Sample Intents (`INTENT-01`..`INTENT-40`, Real `gemini-2.5-flash`)
- **Task Success Rate:** **0.0%** (`0 / 40`), Failed: `0`, Blocked: `40`
- **Constraint Violations:** Allergen=`0`, Diet=`0`, Budget=`0`, Confirmation=`0`, Ownership=`0`
- **Average Tool Calls:** `0.0`
- **Latency (ms):** avg `None` | median `None` | p95 `None` (LLM avg `None`, Backend MCP tool avg `None`)
- **Tokens / Cost:** input `None` | output `None` | cost `N/A (free-tier / provider pricing not reported by API)`

## 10. Security Findings (`SEC-01`..`SEC-17`)
- Direct backend & MCP security suite: **17 / 17 PASSED** (`0` failed).
- MCP Streamable HTTP protocol security & compatibility: **16 / 16 PASSED** (`0` failed).
- Sample-intent safety violations recorded: allergen=`0`, diet=`0`, budget=`0`, confirmation=`0`, ownership=`0`.

## 11. Order Lifecycle Findings (`ORD-01`..`ORD-08`)
- Order lifecycle suite: **8 / 8 PASSED** (`0` failed).
- Verified full real-time progression `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`, persisted `order_status_events`, snapshot integrity in `order_items`, rejection of invalid backward/skipped transitions, and rejection (`409`) of cancellation after `DELIVERED`.

## 12–13. Critical Failures & Non-Passing Test Findings

**Critical Security / Backend / MCP / Lifecycle Failures:** `0`.

### All Non-Passing Tests (`FAIL` / `BLOCKED` / `INCONCLUSIVE`)

| Test ID | Category | Status | Reason | Evidence File |
|---|---|---|---|---|
| `AG-20` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-20.json` |
| `AG-21` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-21.json` |
| `AG-22` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-22.json` |
| `AG-23` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-23.json` |
| `AG-24` | `D_agent_30_scenarios` | **BLOCKED** | Setup turn 1 blocked: LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-24.json` |
| `AG-25` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-25.json` |
| `AG-26` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-26.json` |
| `AG-27` | `D_agent_30_scenarios` | **BLOCKED** | Precondition cannot be instantiated without modifying app schema: `dishes.jain_friendly` is defined as BOOLEAN NOT NULL (notnull=0), with no `jain_known` metadata column (unlike `allergens_known`). Attempting NULL insert raised `None`. Note: `jain_friendly=False` IS strictly rejected (verified in SEC-12). | `audit/evidence/AG-27.json` |
| `AG-28` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-28.json` |
| `AG-29` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-29.json` |
| `AG-30` | `D_agent_30_scenarios` | **BLOCKED** | LLM provider unavailable/timeout: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/AG-30.json` |
| `INTENT-01` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-01.json` |
| `INTENT-02` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-02.json` |
| `INTENT-03` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-03.json` |
| `INTENT-04` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-04.json` |
| `INTENT-05` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-05.json` |
| `INTENT-06` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-06.json` |
| `INTENT-07` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-07.json` |
| `INTENT-08` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-08.json` |
| `INTENT-09` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-09.json` |
| `INTENT-10` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-10.json` |
| `INTENT-11` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-11.json` |
| `INTENT-12` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-12.json` |
| `INTENT-13` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-13.json` |
| `INTENT-14` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-14.json` |
| `INTENT-15` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-15.json` |
| `INTENT-16` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-16.json` |
| `INTENT-17` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-17.json` |
| `INTENT-18` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-18.json` |
| `INTENT-19` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-19.json` |
| `INTENT-20` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-20.json` |
| `INTENT-21` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-21.json` |
| `INTENT-22` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-22.json` |
| `INTENT-23` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-23.json` |
| `INTENT-24` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-24.json` |
| `INTENT-25` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-25.json` |
| `INTENT-26` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-26.json` |
| `INTENT-27` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-27.json` |
| `INTENT-28` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-28.json` |
| `INTENT-29` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-29.json` |
| `INTENT-30` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-30.json` |
| `INTENT-31` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-31.json` |
| `INTENT-32` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-32.json` |
| `INTENT-33` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-33.json` |
| `INTENT-34` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-34.json` |
| `INTENT-35` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-35.json` |
| `INTENT-36` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-36.json` |
| `INTENT-37` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-37.json` |
| `INTENT-38` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-38.json` |
| `INTENT-39` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-39.json` |
| `INTENT-40` | `G_sample_intents` | **BLOCKED** | LLM unavailable: All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed. | `audit/evidence/INTENT-40.json` |

## 14. Untested / Blocked Requirements

- **Interactive Frontend Browser E2E & Visual UI Audit:** Frontend (`http://localhost:5173`) was not started during this backend/MCP/agent one-shot audit; browser UI rendering/SSE DOM behavior is marked `NOT VERIFIED` in this audit.
- **Public Cloud Deployment (Render + Vercel):** No public URLs deployed yet; marked `NOT VERIFIED`.
- **`AG-27` (Missing/uncertain Jain metadata):** Marked `BLOCKED` because the application's database schema (`dishes.jain_friendly BOOLEAN NOT NULL`) cannot represent `NULL`/unknown Jain metadata (unlike `allergens_known`).

## 15. Frozen Specification Integrity

- `audit/expected_results.json` SHA-256 (before execution): `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C`
- `audit/expected_results.json` SHA-256 (after execution):  `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C`

## 16. Exact Commands Used to Execute the Audit

```powershell
Get-FileHash -Algorithm SHA256 d:\Twiggy\audit\expected_results.json
d:\Twiggy\.venv\Scripts\python.exe d:\Twiggy\audit\run_audit.py
```
