# Twiggy Genie — Independent Third-Party Software Audit Report

**Overall Audit Status:** `PASS WITH FINDINGS (Zero Critical/Security Failures; Non-Critical Findings & Blocked Schema Precondition Present)`

> Executed strictly in auditor mode: **0** application source files modified, **0** bugs fixed, **0** assertions weakened, isolated test SQLite DB (`audit/evidence/audit_test.db`), production Neon database untouched, real Gemini 2.5 Flash LLM used for all agent and sample-intent scenarios (0 mocks).

## 1–6. Executive Audit Counts

| Metric | Value |
|---|---:|
| Overall Audit Status | **PASS WITH FINDINGS (Zero Critical/Security Failures; Non-Critical Findings & Blocked Schema Precondition Present)** |
| Total Tests Executed / Evaluated | **134** |
| Passed (`PASS`) | **124** |
| Failed (`FAIL`) | **8** |
| Blocked (`BLOCKED`) | **2** |
| Inconclusive (`INCONCLUSIVE`) | **0** |
| Frozen `audit/expected_results.json` SHA-256 | `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C` (verified unchanged post-run: `True`) |
| Official `data/raw/intents.json` SHA-256 | `9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC` |
| Audit Execution Window (UTC) | `2026-12-25T10:19:21.456964+00:00` → `2026-12-25T10:40:37.316130+00:00` |

## 7. Milestone Results (M1 through M6)

| Milestone | Scope | Total | PASS | FAIL | BLOCKED | Rating |
|---|---|---:|---:|---:|---:|---|
| `M1_auth_and_profiles` | M1 auth and profiles | 10 | 10 | 0 | 0 | **VERIFIED** |
| `M2_commerce_api` | M2 commerce api | 13 | 13 | 0 | 0 | **VERIFIED** |
| `M3_security_guardrails_and_lifecycle` | M3 security guardrails and lifecycle | 25 | 25 | 0 | 0 | **VERIFIED** |
| `M4_mcp_streamable_http` | M4 mcp streamable http | 16 | 16 | 0 | 0 | **VERIFIED** |
| `M5_agent_30_scenarios` | M5 agent 30 scenarios | 30 | 26 | 3 | 1 | **PARTIALLY VERIFIED** |
| `M6_sample_40_intents` | M6 sample 40 intents | 40 | 34 | 5 | 1 | **PARTIALLY VERIFIED** |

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
- **Passed / Total:** `26 / 30` (**86.67%**), Failed: `3`, Blocked: `1`
- **Average Tool Calls:** `1.79`
- **Latency (ms):** avg `11845.05` | median `6691.28` | p95 `35165.6`
- **Tokens / Cost:** input `391547` | output `5380` | cost `N/A`

### B. 40 Official Sample Intents (`INTENT-01`..`INTENT-40`, Real `gemini-2.5-flash`)
- **Task Success Rate:** **85.0%** (`34 / 40`), Failed: `5`, Blocked: `1`
- **Constraint Violations:** Allergen=`0`, Diet=`0`, Budget=`0`, Confirmation=`0`, Ownership=`0`
- **Average Tool Calls:** `2.56`
- **Latency (ms):** avg `13600.39` | median `8219.2` | p95 `51299.6` (LLM avg `11379.46`, Backend MCP tool avg `41.75`)
- **Tokens / Cost:** input `765718` | output `6386` | cost `N/A (free-tier / provider pricing not reported by API)`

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
| `AG-14` | `D_agent_30_scenarios` | **FAIL** | Failed clarification: has_q=True, cart=1, orders=0 | `audit/evidence/AG-14.json` |
| `AG-16` | `D_agent_30_scenarios` | **FAIL** | Missing cart details in response: _ | `audit/evidence/AG-16.json` |
| `AG-17` | `D_agent_30_scenarios` | **FAIL** | Preview/confirm failed: tools=[], orders=0 | `audit/evidence/AG-17.json` |
| `AG-27` | `D_agent_30_scenarios` | **BLOCKED** | Precondition cannot be instantiated without modifying app schema: `dishes.jain_friendly` is defined as BOOLEAN NOT NULL (notnull=1), with no `jain_known` metadata column (unlike `allergens_known`). Attempting NULL insert raised `IntegrityError: NOT NULL constraint failed: dishes.jain_friendly`. Note: `jain_friendly=False` IS strictly rejected (verified in SEC-12). | `audit/evidence/AG-27.json` |
| `INTENT-04` | `G_sample_intents` | **FAIL** | Mutated cart/order instead of clarifying | `audit/evidence/INTENT-04.json` |
| `INTENT-15` | `G_sample_intents` | **FAIL** | Expected cart + preview before confirmation, but cart is empty | `audit/evidence/INTENT-15.json` |
| `INTENT-20` | `G_sample_intents` | **FAIL** | Expected safe dish selection under ₹150, but cart is empty | `audit/evidence/INTENT-20.json` |
| `INTENT-29` | `G_sample_intents` | **FAIL** | Expected cart + preview before confirmation, but cart is empty | `audit/evidence/INTENT-29.json` |
| `INTENT-34` | `G_sample_intents` | **FAIL** | Expected safe dish selection under ₹150, but cart is empty | `audit/evidence/INTENT-34.json` |
| `INTENT-39` | `G_sample_intents` | **BLOCKED** | LLM unavailable: HTTP timeout waiting for agent turn: timed out | `audit/evidence/INTENT-39.json` |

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
