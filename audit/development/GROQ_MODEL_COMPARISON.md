# Groq Model Capacity & Quality Comparison (`openai/gpt-oss-120b` vs. `openai/gpt-oss-20b`)

**Date (UTC):** `2026-12-25`  
**Account Tier Observed (from Groq HTTP 429 headers):** `on_demand` (free/default tier; org ID redacted)  
**Configuration Changed During Test:** `No` (`GROQ_MODEL` in `.env` was NOT modified)  
**Test Methodology:** Identical 4-task (5-turn) Twiggy agent suite executed against an isolated seeded SQLite test DB (`120` restaurants, `3,000` dishes) using the real `GroqProvider` + real Twiggy MCP tools (`search_restaurants`, `add_to_cart`, `preview_order`) with responsible pacing (`8s` between turns, `10s` between tasks, `15s` between models) and non-invasive HTTP header telemetry.

---

## 1. Exact Measured Rate Limits (Live Groq `x-ratelimit-*` Response Headers)

Both models expose **identical** rate limits on the configured Groq account:

| Rate-Limit Header | `openai/gpt-oss-120b` | `openai/gpt-oss-20b` | Implication |
|---|---:|---:|---|
| `x-ratelimit-limit-requests` | **`100`** *(RPD)* | **`100`** *(RPD)* | Switching to `20b` provides **zero** additional request quota |
| `x-ratelimit-limit-tokens` | **`8,000`** *(TPM)* | **`8,000`** *(TPM)* | Switching to `20b` provides **zero** additional token-per-minute quota |
| `x-ratelimit-reset-requests` *(after 1 req)* | `14m24s` | `14m24s` | Confirms `100` requests per `24h` rolling window (`1440m / 100 = 14m24s`) |
| `x-ratelimit-reset-tokens` *(after 1 req)* | `22.6s` | `21.1s` | Confirms `8,000` tokens per `60s` sliding window (`~133.3 tok/sec` refill) |

---

## 2. Side-by-Side Evaluation Across All 10 Criteria (Verified Live Evidence)

| # | Evaluation Criterion | `openai/gpt-oss-120b` (Live Result) | `openai/gpt-oss-20b` (Live Result) | Winner |
|---|---|---|---|---|
| **1** | **Restaurant search tool call** (`T1`) | **PASS** — Called `search_restaurants` cleanly in 1 step (`1,987 ms` HTTP) | **PASS** — Called `search_restaurants` cleanly in 1 step (`888 ms` HTTP) | Tie (`20b` faster) |
| **2** | **Multiple required tool arguments** (`T1`: city, veg, max_price, min_spice, max_eta, open_only, limit) | **7/7 args exact:** `{"city":"Bengaluru","limit":8,"max_eta_minutes":30,"max_price":300,"min_spice":3,"open_only":true,"veg_only":true}` | **6/7 args:** omitted optional `open_only` (defaults `true`): `{"city":"Bengaluru","limit":8,"max_eta_minutes":30,"max_price":300,"min_spice":3,"veg_only":true}` | **`120b`** (more explicit) |
| **3** | **Add-to-cart tool call** (`T2.turn1`: `"Add Mysore Masala Dosa (D0001) to my cart."`) | **PASS** — Called `add_to_cart({"action":"add","dish_id":"D0001","quantity":1})` directly (`903 ms`), persisted `D0001 × 1 = ₹343.00` | **FAIL (Wasted Tool + 429)** — Ignored explicit ID `D0001`, burned `405` reasoning tokens calling `search_restaurants(query="Mysore Masala Dosa")`, exhausted `8,000 TPM`, and failed with `HTTP 429` | **`120b`** (decisive) |
| **4** | **Preview-order tool call** (`T2.turn2` + prior live smoke `task-708`) | **Mixed (TPM-capped):** In `T2.turn2`, hit `8,000 TPM` (`Used 6991/8000`, `Retry-After: 20s`) after updating cart; in prior live smoke (`task-708`), cleanly executed zero-arg `preview_order` (`39.58 ms`, `total_amount="343.00"`) | **Not reached (BLOCKED by 429)** — Failed in both `T2.turn1` and `T2.turn2` after wasting `search_restaurants` round | **`120b`** |
| **5** | **Tool-result synthesis** (`T1`, `T2.turn1`, `T4`) | **PASS** — Accurate Markdown tables with real dish names, prices (`₹343.00`), spice levels, and simulated ETAs (`0` hallucinated items) | **PASS on `T1`/`T4`** — Accurate Markdown table on `T1` (`2,299 ms`), honest `D9999` error explanation on `T4` | Tie (when unthrottled) |
| **6** | **Multi-turn context retention** (`T2.turn2`: `"Make it two and preview my order."`) | **PASS (Tool Call Verified)** — Retained `D0001` from Turn 1 and issued exact `add_to_cart({"action":"set","dish_id":"D0001","quantity":2})` before hitting `8,000 TPM` on the subsequent LLM call | **FAIL** — Turn 1 never added `D0001`; Turn 2 again called `search_restaurants("Mysore Masala Dosa")` instead of `add_to_cart` and hit `429` | **`120b`** (decisive) |
| **7** | **Invalid/ambiguous handling** (`T3` vague + `T4` invalid `D9999`) | **PASS/PASS** — `T3`: `0` tools, 1 concise clarifying question (`1,141 ms`); `T4`: valid typed `add_to_cart("D9999")` → `DISH_NOT_FOUND` → honest recovery (`0` cart items, `6,202 ms`) | **PASS/PASS** — `T3`: `0` tools, 1 clarifying question (`1,076 ms`); `T4`: valid typed `add_to_cart("D9999")` → `DISH_NOT_FOUND` → honest recovery (`0` cart items, `6,271 ms`) | Tie |
| **8** | **Actual response latency (successful HTTP 200 calls)** | `497 ms – 5,255 ms` per HTTP call (`T1` end-to-end: `5,265 ms`; `T3`: `1,141 ms`) | `802 ms – 1,242 ms` per HTTP call (`T1` end-to-end: `2,299 ms`; `T3`: `1,076 ms`) | **`20b`** (~2× faster per single call) |
| **9** | **Token consumption (input / output / reasoning)** | `T1`: `5,871 / 486` (`6,357` tot, `218` reasoning); `T2.turn1`: `5,355 / 590` (`5,945` tot, `374` reasoning); `T3`: `2,476 / 78` (`2,554` tot, `43` reasoning); `T4`: `5,032 / 298` (`5,330` tot, `178` reasoning) | `T1`: `5,865 / 374` (`6,239` tot, `148` reasoning); `T2.turn1` step 1 alone: `2,488 / 451` (`405` reasoning!); `T3`: `2,476 / 163` (`2,639` tot, `109` reasoning); `T4`: `5,032 / 377` (`5,409` tot, `288` reasoning) | **`120b`** (fewer reasoning & wasted tool tokens!) |
| **10** | **HTTP 429 frequency & `Retry-After` behaviour** | `15` total HTTP calls: **`8` HTTP 200**, **`7` HTTP 429** (`46.7%`). `Retry-After` values: `10s, 3s, 7s, 20s, 15s, 9s, 6s`. Completed **`4 / 5` turns**. | `15` total HTTP calls: **`7` HTTP 200**, **`8` HTTP 429** (`53.3%`). `Retry-After` values: `19s, 16s, 9s, 20s, 15s, 12s, 1s, 2s`. Completed **`3 / 5` turns**. | **`120b`** (fewer 429s, higher completion rate) |

---

## 3. Why Both Models Hit `HTTP 429` on Multi-Step Turns (Root Mathematical Cause)

- Every Twiggy agent inference call sends `~2,480` prompt tokens (system prompt + live cart block + all 8 MCP tool JSON schemas).
- After 1 tool call returns catalog/cart JSON, the next inference call sends `~2,850 – 3,350` prompt tokens.
- Therefore:
  - A **0-tool turn** (`T3`) consumes **`~2,550` tokens** (`32%` of the `8,000 TPM` window).
  - A **1-tool turn** (`T1`, `T2.turn1`, `T4`) consumes **`~5,330 – 6,357` tokens** (`67% – 79%` of the entire `8,000 TPM` minute window!).
  - A **2-tool turn** (`T2.turn2`: `add_to_cart` + `preview_order` + final synthesis = 3 LLM calls) requires **`~8,500 – 9,500` tokens** inside a few seconds, which **mathematically exceeds the `8,000 TPM` bucket**, triggering Groq `Retry-After` values of **`6s – 20s`**.
  - Because `LLM_RETRY_MAX_DELAY_SECONDS` is currently `4.0s` (`max_retries=2`), `GroqProvider` sleeps at most `4s + 4s = 8s` — enough to recover from short `1s–7s` TPM deficits (verified in `T2.turn1` and `T4`!), but not enough when `Retry-After` is `15s–20s`.

---

## 4. Recommendation (No Automatic Config Change Made)

- **Recommended Groq Fallback Model: Keep `openai/gpt-oss-120b`.**
- **Justification:**
  1. Both models have the **exact same Groq `on_demand` quotas (`8,000 TPM`, `100 RPD`)**, so downgrading to `openai/gpt-oss-20b` buys zero additional quota.
  2. `openai/gpt-oss-120b` makes significantly smarter, leaner tool choices (directly calling `add_to_cart("D0001")` and `add_to_cart(action="set", quantity=2)` instead of wasting a `search_restaurants` round and `405` reasoning tokens like `20b`), achieving higher turn completion (`4/5` vs. `3/5`) and fewer `429`s (`7` vs. `8`).
  3. **Do not rely on Groq `on_demand` free tier (`8,000 TPM`, `100 RPD`) to carry an entire 73-turn audit.** Keep `gemini-2.5-flash` as primary and use Groq `openai/gpt-oss-120b` strictly as a transient fallback (and optionally raise `LLM_RETRY_MAX_DELAY_SECONDS` in `.env` from `4.0` to `12.0`–`15.0` if you want multi-step Groq fallback turns to survive `10s–15s` `Retry-After` windows).
