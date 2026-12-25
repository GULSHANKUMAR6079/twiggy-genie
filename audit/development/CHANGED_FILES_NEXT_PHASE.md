# Changed Files — Groq Fallback & PostgreSQL Integration Remediation

**Date (UTC):** `2026-12-25`

## Immutable Artifacts Integrity Verified (Zero Modifications)
- `audit/expected_results.json` — **UNCHANGED** (`A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C`)
- `audit/test_manifest.json` — **UNCHANGED** (`D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1`)
- `audit/run_audit.py` — **UNCHANGED** (`906107C130D0F4AE161264F82BCCD2FF98F33DA0B2CCD4FD5F5B4E0A558D2488`)
- `data/raw/intents.json` — **UNCHANGED** (`9135AEE90A94CC974C912253203610D96D07E3C94F9AFA4B1B42BD012DF0A2BC`)
- `audit/reports/*` and `audit/reruns/20261225T113500Z/RERUN_RESULTS.json` (`B6AE37018598A579E1E7AC08C9242BC6FDD5B262FA833C5390CD98D58DE53BFF`) — **UNCHANGED**
- Production Neon PostgreSQL database — **UNTOUCHED**

---

## Modified Files

| File | Objective | Summary of Changes |
|---|---|---|
| `backend/app/agent/llm_provider.py` | Objective A (Groq Fallback) | Removed invalid hardcoded default `llama-3.3-70b-versatile` from `GroqProvider.__init__` and `get_llm_provider()`; added explicit actionable `LLM_NOT_CONFIGURED` (`model_not_configured`) error when `GROQ_MODEL` is missing; surfaced structured `model_not_found` upstream error details on HTTP 404 without retrying; hardened Groq tool-argument JSON parsing (`None`, `""`, `"null"`, dict, malformed JSON logging). Preserved Gemini primary behavior and `LLMProvider` abstraction. |
| `.env` *(gitignored, never printed or committed)* | Objective A (Groq Fallback) | Set `GROQ_MODEL=openai/gpt-oss-120b` (live-verified tool-calling model on the configured Groq account). No keys logged or committed. |
| `.env.example` | Objective A (Groq Fallback) | Documented `GROQ_MODEL=openai/gpt-oss-120b` with note that it is required when using Groq and must match an enabled tool-calling model on the account. |
| `backend/tests/unit/test_llm_resilience.py` | Objective A (Groq Fallback) | Expanded from `8` to **`12`** deterministic unit tests: added `test_gemini_success_preserves_provider_and_usage`, `test_groq_missing_model_raises_clear_actionable_config_error`, `test_groq_404_model_not_found_surfaces_explicit_category_without_retry`, and `test_groq_tool_call_argument_parsing_handles_typed_empty_and_malformed_args`; updated test model references to `openai/gpt-oss-120b`. |
| `backend/tests/integration/test_agent_orchestrator.py` | Objective A (Groq Fallback) | Updated fallback test model reference to `openai/gpt-oss-120b`, added assertion on `res.model == "openai/gpt-oss-120b"`, and added explicit `status_code == 503` + `cart_items == 0` assertions on the all-providers-unavailable test. |
| `backend/tests/integration/test_postgres_transactions.py` | Objective B (PostgreSQL Tests) | Replaced non-existent `auth_service.create_eval_user(...)` with real application API `_create_isolated_eval_user()` calling `auth_service.create_eval_user_and_token(db, EvalTokenRequest(...))` + `authenticate_bearer_token`; expanded migration verification (`base -> 6613203521bb -> head -> rollback -> head -> teardown downgrade base`), rollback atomicity assertions, and nullable `OrderItem.jain_friendly` order placement verification. |

---

## Created Documentation Reports

- `audit/development/GROQ_FALLBACK_REMEDIATION.md`
- `audit/development/POSTGRESQL_TEST_REMEDIATION.md`
- `audit/development/CHANGED_FILES_NEXT_PHASE.md`
