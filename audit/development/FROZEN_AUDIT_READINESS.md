# Frozen Third-Party Audit Readiness Assessment

**Date (UTC):** `2026-12-25`  
**Frozen Artifacts Inspected (Read-Only, Verified Unmodified):**
- `audit/expected_results.json` (`A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C`)
- `audit/test_manifest.json` (`D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1`)
- `audit/run_audit.py` (`906107C130D0F4AE161264F82BCCD2FF98F33DA0B2CCD4FD5F5B4E0A558D2488`)
- `data/raw/intents.json` (`9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC`)

**Full Audit Executed During This Phase:** `No` (strictly readiness assessment only).

---

## 1. Execution Model of Frozen `audit/run_audit.py` (Sequential vs. Concurrent)

Direct code inspection of `audit/run_audit.py` confirms:

| Category | Tests | Execution Pattern | Exact Code Evidence (`audit/run_audit.py`) |
|---|---:|---|---|
| **A. Auth & Profiles** | 10 | Sequential | `run_category_a()` |
| **B. Commerce API** | 13 | Sequential | `run_category_b()` |
| **C. Live MCP Protocol** | 16 | Sequential, except **`MCP-15`** runs **2 concurrent** `place_order` calls | `L0920: asyncio.gather(_place_once(), _place_once())` (non-LLM) |
| **E. Direct Security** | 17 | Sequential, except **`SEC-10`** runs **4 concurrent** `place_order` calls | `L1059: ThreadPoolExecutor(max_workers=4)` (non-LLM) |
| **F. Order Lifecycle** | 8 | Sequential (real wall-clock `8s` simulator waits) | `L1177: time.sleep(wait_s)` (non-LLM) |
| **D. Agent 30 Scenarios** | 30 | **100% Sequential** (0 concurrent LLM calls) | `L1278` + `L1333: time.sleep(3.0)` + `L1600/1707` setup turns (`time.sleep(3.0)`) |
| **G. 40 Sample Intents** | 40 | **100% Sequential** (0 concurrent LLM calls) | `L1876` + `L1990: time.sleep(3.0)` |

- Every LLM scenario runs strictly **one turn at a time** with a fixed **`3.0s` cooldown** between turns and a **`150.0s`** per-turn HTTP timeout (`L1223`).

---

## 2. Exact Provider Request & Token Volume of the 134-Test Frozen Audit

### A. Exact Agent Chat Turns Generated
- **Non-LLM tests (`AUTH` + `COM` + `MCP` + `SEC` + `ORD` + `AG-27`):** `65` tests → **`0`** LLM requests.
- **Category D (`AG-01..26`, `AG-28..30`):** `29` main turns + `4` Turn-1 setup preview calls (`AG-18`, `AG-19`, `AG-20`, `AG-24`) = **`33` agent chat turns**.
- **Category G (`INTENT-01..40`):** **`40` agent chat turns**.
- **Total Agent Chat Turns per Full Audit:** **`73` turns**.

### B. Empirical Upstream LLM API Calls & Tokens (Measured From Completed Audit #1)
From `audit/reports/FINAL_AUDIT_RESULTS.json` (`68` completed main turns + `4` setup turns):

| Metric | Category D (`29` AG turns) | Category G (`39` INTENT turns) | Combined Full 73-Turn Estimate |
|---|---:|---:|---:|
| Completed Tool Calls | `52` (`1.79` avg/turn) | `100` (`2.56` avg/turn) | **`~156 – 170` tool calls** |
| Estimated Upstream LLM HTTP Calls (`1` initial + `~0.85–1.0` per tool) | `~75 – 85` calls *(incl. 4 setup turns)* | `~125 – 140` calls | **`~200 – 225` upstream LLM API calls** |
| Measured Input Tokens | `391,547` (`13,502`/turn) | `765,718` (`19,634`/turn) | **`~1.20M – 1.25M` input tokens** |
| Measured Output Tokens | `5,380` (`186`/turn) | `6,386` (`164`/turn) | **`~12,500 – 13,500` output tokens** |
| Measured End-to-End Duration | avg `11.8s`/turn | avg `13.6s`/turn | **`~19 – 24 minutes`** total wall-clock |

---

## 3. Can Provider Pacing Be Configured Externally Without Modifying Frozen Files?

| Layer | Configurable Externally Without Editing Frozen Files? | Exact Mechanism |
|---|---|---|
| **Inter-turn `time.sleep(3.0)` inside `audit/run_audit.py`** | **NO** | Hardcoded at `L1333`, `L1601`, `L1708`, `L1990` of frozen `audit/run_audit.py`. |
| **Backend LLM timeouts, retries, backoff, provider & fallback selection** | **YES — via `.env` / environment variables** | `audit/run_audit.py:start_uvicorn()` calls `load_dotenv_keys()`, passing `.env` into `app.core.config.Settings`: `LLM_PROVIDER`, `GEMINI_MODEL`, `GROQ_MODEL`, `LLM_FALLBACK_ENABLED`, `LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_TURN_DEADLINE_SECONDS`, `LLM_MAX_RETRIES`, `LLM_RETRY_BASE_DELAY_SECONDS`, `LLM_RETRY_MAX_DELAY_SECONDS`. |
| **Client HTTP timeout ceiling** | Fixed at `150.0s` (`L1223`) | Backend `LLM_TURN_DEADLINE_SECONDS` (`75s` default) safely finishes well below `150.0s`, preventing socket timeouts. |

---

## 4. Is Currently Configured Provider Capacity Sufficient for a Full 134-Test Rerun?

### Honest Verdict: **CONDITIONALLY SUFFICIENT ONLY ON A FRESH GEMINI DAILY QUOTA — NOT SUFFICIENT ON GROQ FREE TIER ALONE**

| Provider | Measured / Observed Capacity | Full 134-Test Demand (`73` turns, `~210` calls, `~1.22M` tokens) | Verdict |
|---|---|---|---|
| **Primary: Gemini (`gemini-2.5-flash`)** | Audit #1 completed `68/69` turns (`~1.17M` tokens) in `21m17s` on a fresh daily quota; Rerun #2 (55 min later on the same day) completed `22` more turns before hitting `429` daily exhaustion (~`230–250` calls/day). | `~200–225` calls, `~1.22M` tokens | **Sufficient ONLY when starting with a fresh daily quota window** (at most **1** full audit per free-tier day; cannot run back-to-back on the same day without hitting 429). |
| **Fallback: Groq (`openai/gpt-oss-120b`, `on_demand` tier)** | **Directly measured from HTTP headers:** **`100 RPD`**, **`8,000 TPM`** (`~133 tok/s` refill). | `~200–225` calls (`> 2×` RPD limit) and `~17,192` avg tokens/turn (`> 2×` TPM limit per single turn!). | **INSUFFICIENT to carry a full audit**; viable **only** as an emergency fallback for occasional single-tool Gemini 429 hiccups (up to `~30–40` fallback turns/day). |

---

## 5. Concrete Readiness Checklist Before Running the Next Frozen Audit

1. **Wait for a fresh Gemini daily quota window** (or switch `GEMINI_API_KEY` to a billed Tier-1 Gemini key with higher RPM/RPD) so `gemini-2.5-flash` can handle all `73` turns without exhausting RPD mid-run.
2. **Keep `GROQ_MODEL=openai/gpt-oss-120b`** (already configured; strictly better tool selection than `20b` under identical `8,000 TPM` / `100 RPD` limits).
3. **Optional external `.env` tuning (zero frozen file changes):** Before rerunning on free-tier keys, consider setting `LLM_RETRY_MAX_DELAY_SECONDS=12` and `LLM_TURN_DEADLINE_SECONDS=110` in `.env` so any transient Gemini RPM `429` or Groq `Retry-After: 6–12s` recovers cleanly well inside the runner's `150s` HTTP timeout.
4. **Provision isolated PostgreSQL 16 (Option B portable EDB ZIP recommended in `POSTGRESQL_LIVE_VERIFICATION.md`)** to close the remaining PostgreSQL live-verification gap independently of the frozen SQLite audit.
5. **Known frozen-runner expectations that will remain unchanged:**
   - `AG-27` will still show `status="BLOCKED"` in the unmodified frozen runner (hardcoded branch), though its JSON evidence confirms `notnull=0` and `null_insert_error=null`.
   - `INTENT-15`, `INTENT-20`, `INTENT-29`, `INTENT-34` will remain `FAIL` against the frozen expectations due to the documented official dataset city-cuisine sparsity (`0` biryani in Delhi/Pune; `0` desserts in Mumbai/Hyderabad).
