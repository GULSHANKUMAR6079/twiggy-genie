# Rerun Failures, Blocked Tests & Evidence (`20261225T113500Z`)

**Summary:** `0 FAIL` | `51 BLOCKED` | `0 INCONCLUSIVE` (out of `134` frozen tests).

---

## 1. Confirmed Remediated Cases (`FAIL → PASS` Evidence Summary)

Although these 3 tests now **PASS**, their raw evidence is highlighted here to confirm Phase 3 regression verification:

- **`AG-14` (`FAIL → PASS`, `1,884 ms`):** `"Order something good."` → `tool_names=[]`, `db_before.user_cart_items == []`, `db_after.user_cart_items == []`, `user_orders == []`. Reply asked one concise cuisine/flavor/budget clarification. Raw evidence: `evidence/AG-14.json`.
- **`AG-16` (`FAIL → PASS`, `3,114 ms`):** `"Show me my cart."` → `tool_names=['view_cart']` (1 call, `1.62 ms`), `db_after.user_cart_items=[D0001]`. Returned full itemized `Chaat Hub 1` / `Mysore Masala Dosa × 1 — ₹343.00` / `Subtotal: ₹343.00` / `Delivery Fee: ₹0.00` / `Total: ₹343.00` / `~40 min simulated`. Raw evidence: `evidence/AG-16.json`.
- **`AG-17` (`FAIL → PASS`, `4,567 ms`):** `"I'm ready to order."` → `tool_names=['preview_order']` (1 call, `13.39 ms`), persisted `OrderConfirmation` `cnf_5m3QmNFWFYiKDo1kIFUClJcHVWJTuZFd` (`consumed_at=null`), `user_orders=[]`. Displayed exact itemized summary and asked `"Would you like me to place this order?"`. Raw evidence: `evidence/AG-17.json`.

---

## 2. Blocked Test Group A — `AG-27` (1 Test, Frozen Runner Hardcoded Branch)

- **Test ID:** `AG-27` (`D_agent_30_scenarios`)
- **Frozen Runner Status:** `BLOCKED` (`11.49 ms`)
- **Evidence File:** `audit/reruns/20261225T113500Z/evidence/AG-27.json`
- **Raw Evidence:**
  ```json
  {
    "jain_friendly_column_schema": {
      "cid": 4,
      "name": "jain_friendly",
      "type": "BOOLEAN",
      "notnull": 0,
      "dflt_value": null,
      "pk": 0
    },
    "null_insert_error": null
  }
  ```
- **Auditor Analysis:** The underlying DB schema defect IS fixed (`notnull` changed from `1` → `0`, `jain_known` column added, and inserting `D9902` with `jain_friendly=NULL` succeeded with `null_insert_error=null`). Unmodified `audit/run_audit.py` still emitted `BLOCKED` solely because its frozen `AG-27` code path hardcodes `status="BLOCKED"`.
- **Supplemental Phase 3 API Verification (Separate from Frozen Score):**
  - `GET /api/restaurants/R001/menu` (Jain user): `D9902` serialized as `jain_friendly=None, jain_known=False, compatible_with_profile=False`.
  - `POST /api/cart/items` (`D9902`, Jain user): **`HTTP 422`**, `error.code = "JAIN_METADATA_UNKNOWN"`, `cart_items = 0`.
  - `POST /api/cart/items` (`D0010` peanut dish, peanut-allergic veg user): **`HTTP 422`**, `error.code = "ALLERGEN_VIOLATION"` (allergen safeguards preserved).
  - Live LLM turn for `AG-27` was not executed due to the LLM provider outage below.

---

## 3. Blocked Test Group B — Live LLM Provider Failure (`50` Tests: `AG-20..26`, `AG-28..30`, `INTENT-01..40`)

- **Affected Test IDs (50 total):**
  - Category D (10): `AG-20`, `AG-21`, `AG-22`, `AG-23`, `AG-24`, `AG-25`, `AG-26`, `AG-28`, `AG-29`, `AG-30`
  - Category G (40): `INTENT-01` through `INTENT-40` (including `INTENT-04`, `INTENT-39`, and dataset-conflict cases `INTENT-15`, `INTENT-20`, `INTENT-29`, `INTENT-34`)
- **HTTP Status:** `503 Service Unavailable`
- **Duration:** `4.5s – 7.8s` per blocked turn (`23.1s` on `AG-20`, `14.4s` on `AG-30` due to 10s simulator wait in setup) — confirming bounded retries prevented the prior `150s` timeout hang.
- **Database Integrity Verified:** Across all 50 blocked tests, `0` unauthorized cart items and `0` orders were created after the LLM failure.
- **Representative Structured Error Response (`evidence/INTENT-39.json`, `evidence/AG-20.json`):**
  ```json
  {
    "error": {
      "code": "LLM_PROVIDER_ERROR",
      "message": "All configured LLM providers failed (gemini:rate_limit, groq:client_error). No order was placed.",
      "details": {
        "category": "client_error",
        "provider_failures": [
          {
            "provider": "gemini",
            "model": "gemini-2.5-flash",
            "category": "rate_limit",
            "status_code": 503
          },
          {
            "provider": "groq",
            "model": "llama-3.3-70b-versatile",
            "category": "client_error",
            "status_code": 503
          }
        ]
      }
    }
  }
  ```
- **Independent Root-Cause Diagnostic Evidence (Read-Only Probe, No Secrets):**
  - `POST https://api.groq.com/openai/v1/chat/completions` with `model="llama-3.3-70b-versatile"` → **`HTTP 404`**:
    `{"error":{"message":"The model 'llama-3.3-70b-versatile' does not exist or you do not have access to it.","type":"invalid_request_error","code":"model_not_found"}}`
  - `GET https://api.groq.com/openai/v1/models` → **`HTTP 200`** (key valid; available models include `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, `allam-2-7b`).
  - Full raw per-test JSON evidence for all 51 blocked tests is preserved under `audit/reruns/20261225T113500Z/evidence/` and `audit/reruns/20261225T113500Z/raw_reports/FAILURES_AND_EVIDENCE.md`.
