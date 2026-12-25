# Groq Fallback Remediation Report

**Date (UTC):** `2026-12-25`  
**Audit Finding Addressed:** Frozen audit rerun `20261225T113500Z` blocked `50` live LLM scenarios (`AG-20..26`, `AG-28..30`, `INTENT-01..40`) because Gemini hit free-tier `429 rate_limit` and `GroqProvider` fell back to an invalid hardcoded default model (`llama-3.3-70b-versatile`) returning `HTTP 404 model_not_found`.

---

## 1. Live Model Selection & Capability Verification (Configured Groq Account)

Rather than guessing from model names, **all 4 chat candidates** returned by `GET https://api.groq.com/openai/v1/models` (`HTTP 200`) were tested live against Twiggy's full 8-tool OpenAI-format `TOOL_SCHEMAS` with a realistic two-step tool-call + tool-response synthesis flow (API key redacted).

| Model | Step 1 HTTP | Step 1 Latency (ms) | Tool Call & Parsed Arguments | Step 2 Tool-Result Synthesis | Selection Decision |
|---|---:|---:|---|---|---|
| `allam-2-7b` | `400` | `429.3` | Unsupported (`"tool calling is not supported with this model"`) | N/A | **Rejected** |
| `qwen/qwen3.8-27b` | `200` | `725.4` | `search_restaurants({'city': 'Bengaluru', 'veg_only': True})` — dropped `max_price=300` & `min_spice=3` | `HTTP 200` (`706.2 ms`), returned empty string `''` | **Rejected** |
| `openai/gpt-oss-20b` | `200` | `864.5` | `search_restaurants({'city': 'Bengaluru', 'limit': 8, 'max_price': 300, 'min_spice': 3, 'veg_only': True})` | `HTTP 200` (`808.3 ms`), clean formatted summary | Viable smaller alternative |
| **`openai/gpt-oss-120b`** | **`200`** | **`836.8`** | `search_restaurants({'city': 'Bengaluru', 'limit': 8, 'max_price': 300, 'min_spice': 3, 'open_only': True, 'veg_only': True})` | **`HTTP 200` (`1054.2 ms`), accurate formatted summary noting simulated ETA** | **Selected (`GROQ_MODEL`)** |

---

## 2. Code & Configuration Changes Applied

- **`backend/app/agent/llm_provider.py`:**
  - Removed the invalid hardcoded default `"llama-3.3-70b-versatile"` from `GroqProvider.__init__` and `get_llm_provider()`.
  - Added an explicit configuration check in `GroqProvider.generate()`: when `GROQ_MODEL` is empty, it immediately raises `AppError(code="LLM_NOT_CONFIGURED", status_code=503, details={"category": "model_not_configured"})` with an actionable remediation message instead of issuing a doomed request.
  - Enhanced HTTP `>= 400` handling in `GroqProvider.generate()` to parse Groq's JSON error body (`code`, `message`), classify `model_not_found` explicitly, include the offending model name in the error message, and never retry non-retryable `4xx` errors.
  - Hardened Groq tool-call argument parsing to safely handle `None`, `""`, `"null"`, pre-parsed dicts, and malformed JSON (logging `groq_tool_args_parse_error` without crashing).
  - Preserved `LLMProvider` abstraction and existing Gemini primary behavior (`LLM_PROVIDER=gemini`, `GEMINI_MODEL=gemini-2.5-flash`).
- **`.env` (gitignored, not printed/committed) & `.env.example`:**
  - Configured `GROQ_MODEL=openai/gpt-oss-120b`.
  - Runtime resolution confirmed: `FallbackLLMProvider([('gemini', 'gemini-2.5-flash'), ('groq', 'openai/gpt-oss-120b')])`.

---

## 3. Verification Evidence (Strictly Separated by Evidence Type)

### A. Verified LIVE Results (Real Groq API Calls — Zero Mocks for Groq)

#### Live Smoke 1 — Direct `GroqProvider` Tool Call (`openai/gpt-oss-120b`)
- **Result:** **PASS** (exit code `0`)
- **Observed Evidence (secrets redacted):**
  ```json
  {
    "provider": "groq",
    "model": "openai/gpt-oss-120b",
    "latency_ms": 2517.19,
    "tool_calls": [
      {
        "id": "fc_b382ac74-0704-499d-8a57-24a8bee4afba",
        "name": "search_restaurants",
        "arguments": {
          "city": "Bengaluru",
          "limit": 8,
          "max_price": 300,
          "min_spice": 3,
          "open_only": true,
          "veg_only": true
        }
      }
    ],
    "usage": {
      "input_tokens": 837,
      "output_tokens": 127,
      "total_tokens": 964
    }
  }
  ```

#### Live Smoke 2 — End-to-End Gemini `429` → Real Groq Fallback Through `run_agent_turn` (Isolated Temp SQLite DB, Real Dataset)
- **Setup:** Simulated Gemini `429 rate_limit` primary paired with **real live** `GroqProvider(model="openai/gpt-oss-120b")` inside `FallbackLLMProvider`, executing real MCP tools against the 120-restaurant / 3,000-dish dataset.
- **Result:** **PASS** (exit code `0`)
- **Observed Telemetry & State (secrets redacted):**
  - `llm_provider_fallback` logged: `from_provider="gemini"`, `to_provider="groq"`, `reason_category="rate_limit"`.
  - Real MCP tool executed: `search_restaurants` (`status="success"`, `30.53 ms`, `"Found 2 matching restaurant(s) in Bengaluru"`).
  - `agent_turn_completed` telemetry attributed accurately: **`provider="groq"`, `model="openai/gpt-oss-120b"`**.
  - Total turn latency: `3,067.83 ms` (`llm_latency_ms=2,984.12`, `tool_latency_ms=30.73`); tokens: `5,879` in / `835` out (`6,714` total); `orders_placed=0`.
  - Assistant response truthfully recommended two real peanut-free spicy veg dishes under ₹300 and ≤30 min ETA: *Mysore Masala Dosa (Regular)* ₹272 from *Sweet Corner 85* (~25 min) and *Pani Puri (Regular)* ₹92 from *Urban Junction 109* (~27 min).

#### Live Smoke 3 — Multi-Tool Burst (`add_to_cart` + `preview_order` Directly on Live Groq)
- **Observed Result:** **Partial / Hit Groq Free-Tier TPM Rate Limit on Step 3** (exit code `1` on step 3 final synthesis)
- **What Happened (Important Real-World Operational Evidence):**
  1. Step 1: Real Groq `openai/gpt-oss-120b` invoked `add_to_cart` (`38.23 ms`, `status="success"`).
  2. Step 2: Hit Groq free-tier TPM `429`, respected `Retry-After` (`groq_retry attempt=1 delay_s=3.0`), **recovered without duplicating `add_to_cart`**, and invoked `preview_order` (`39.58 ms`, `order_preview_created`, `total_amount="343.00"`).
  3. Step 3 (immediately after Live Smoke 1 & 2 consumed ~7,700 tokens inside the same 60-second window): hit Groq free-tier TPM `429` on all 3 bounded attempts (`delay_s=4.0`, `delay_s=4.0`) and exited cleanly with structured `AppError: Groq provider failed (rate_limit) after 3 attempt(s): HTTP 429` — **zero retry storm, zero duplicate cart mutation, zero auto-placed order**.
- **Operational Takeaway:** `openai/gpt-oss-120b` works accurately for Twiggy tool calling, **and** Groq's free tier enforces a tight per-minute token (TPM) ceiling across rapid multi-step bursts; sustained automated evaluations should either allow pacing between multi-step Groq fallback turns or use a higher-TPM Groq tier.

---

### B. Unit-Test & Mocked Provider Resilience Results (`pytest`, Deterministic — NOT Live Provider Evidence)

| Suite / Command | Exit Code | Result | What It Verifies (Mocked / Deterministic) |
|---|---:|---|---|
| `d:\Twiggy\.venv\Scripts\ruff.exe check d:\Twiggy\backend\app d:\Twiggy\backend\tests` | `0` | `All checks passed!` | Static lint cleanliness across all backend app & test files |
| `d:\Twiggy\.venv\Scripts\pytest.exe d:\Twiggy\backend\tests\unit -v` | `0` | **`56 passed`** (`7.69s`) | Includes **`12/12`** tests in `test_llm_resilience.py`: Gemini success + usage, Gemini 429 bounded retry, Gemini hard timeout, Groq 429+503 retry, Groq non-retryable 400, missing `GROQ_MODEL` actionable `LLM_NOT_CONFIGURED`, Groq 404 `model_not_found`, Groq tool-call argument parsing (typed JSON, `"null"`, malformed JSON), Gemini 429 → Groq fallback + provider/model attribution, all-providers-unavailable structured 503, deadline-capped retry abort, and `get_llm_provider()` wiring |
| `d:\Twiggy\.venv\Scripts\pytest.exe d:\Twiggy\backend\tests -v` | `0` | **`95 passed, 5 skipped`** (`25.64s`) | Full backend unit + integration suite including `test_agent_orchestrator.py` (`14/14` PASS: mid-turn Gemini 429 → Groq fallback without duplicate `add_to_cart`, `res.provider=="groq"`, `res.model=="openai/gpt-oss-120b"`, and both-providers-unavailable `503` with `0` cart items & `0` orders). The `5` skipped are the isolated PostgreSQL suite (`TEST_POSTGRES_URL` unset). |
| `cd d:\Twiggy\frontend; npm run build` | `0` | `✓ built in 6.47s` | `tsc -b && vite build` clean (`0` errors) |

---

### C. Blocked / Unverified Items (Honest Boundary)

1. **Live Gemini Primary Call During This Session:** Not re-probed after earlier quota exhaustion (`gemini-2.5-flash` behavior was preserved untouched and verified via unit tests; live Gemini verification will resume once Gemini free-tier quota resets).
2. **Full 134-Test Frozen Audit Rerun:** **Not executed automatically** per task instructions (`STOP after verification. Do not automatically rerun the frozen audit.`).
3. **Isolated PostgreSQL Integration Suite:** **`BLOCKED`** locally (detailed in `audit/development/POSTGRESQL_TEST_REMEDIATION.md`).
