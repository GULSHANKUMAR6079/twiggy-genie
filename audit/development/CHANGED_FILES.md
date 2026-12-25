# Changed Files — Post-Audit Defect Remediation

All changes below were implemented strictly after the frozen independent third-party audit (`audit/expected_results.json` SHA-256 `A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C`).

**Zero frozen audit files modified:**
- `audit/expected_results.json`: **UNTOUCHED** (`A3CD39D04CD7DA757041C3B54337E355B3031333243729356965F3110346722C`)
- `audit/test_manifest.json`: **UNTOUCHED** (`D281E4A72735F012B9CBDA6845B000A117FFCF2DA32D2C0F7BD37870C6F554D1`)
- `audit/evidence/*` and `audit/reports/*`: **UNTOUCHED**
- Production Neon PostgreSQL database: **UNTOUCHED**

---

## Modified Application Files

| File | Defect(s) | Summary of Change |
|---|---|---|
| `backend/app/agent/prompts.py` | P0-1, P0-2, P1-4 | Extended `build_system_prompt()` to inject authoritative `[LIVE USER CART STATE]` from DB; tightened Rule 5 so vague prompts ask one clarifying question without mutating cart; added explicit Rule 7 checkout-readiness behavior for existing carts; added unknown Jain/allergen guidance to Rule 1. |
| `backend/app/agent/orchestrator.py` | P0-1, P0-2, P0-3, P1-5 | Loaded live DB cart at turn start (`commerce_service.get_cart`) and refreshed after mutations; added `is_underspecified_vague_request()` hard gate blocking `add_to_cart`/`preview_order` with `CLARIFICATION_REQUIRED`; added `is_checkout_readiness_signal()` guardrail executing real `preview_order` when an existing cart is ready for checkout; added `is_degenerate_response()`, 1 bounded tool-free retry, and `build_deterministic_tool_fallback()`; propagated turn deadline to LLM provider and tracked actual winning provider/model on fallback. |
| `backend/app/agent/llm_provider.py` | P1-5 | Added hard per-call timeout (`asyncio.wait_for` + `HttpOptions.timeout` / `httpx` timeout), deadline-aware bounded retries (`_remaining_timeout`, `_compute_retry_delay`, `Retry-After` parsing), non-retryable 4xx detection, structured error categories (`rate_limit`, `timeout`, `upstream_5xx`, `deadline_exceeded`, `client_error`), `FallbackLLMProvider` composite failover, and automatic Gemini→Groq wiring in `get_llm_provider()`. |
| `backend/app/core/config.py` | P1-5 | Added configurable resilience settings (`llm_fallback_enabled`, `llm_request_timeout_seconds`, `llm_turn_deadline_seconds`, `llm_max_retries`, `llm_retry_base_delay_seconds`, `llm_retry_max_delay_seconds`). |
| `backend/app/models/entities.py` | P1-4 | Made `Dish.jain_friendly` nullable (`bool \| None`), added `Dish.jain_known` (`Boolean`, `NOT NULL`, `server_default=true()`), and made `OrderItem.jain_friendly` nullable so non-Jain users can still order dishes with unknown Jain metadata. |
| `backend/app/services/policy_engine.py` | P1-4 | Added `is_jain_metadata_known(dish)`; updated `is_diet_compatible()` and `validate_diet()` to conservatively reject dishes with `jain_friendly is None` or `jain_known is False` for `diet == "jain"` using structured code `JAIN_METADATA_UNKNOWN` (`HTTP 422`), while preserving existing `DIET_VIOLATION` and allergen safeguards. |
| `backend/app/schemas/commerce.py` | P1-4 | Updated `DishOut` and `CartItemOut` to expose `jain_friendly: bool \| None` and `jain_known: bool = True`; updated `OrderItemOut.jain_friendly` to `bool \| None`. |
| `backend/app/services/commerce_service.py` | P1-4 | Updated `_dish_to_out`, `search_restaurants`, `get_restaurant`, `get_menu`, and `_serialize_cart` to emit `jain_known` and require `is_jain_metadata_known(d) and d.jain_friendly is True` for `jain_only` filters and `jain_dish_count`. |
| `backend/app/agent/tool_executor.py` | P1-4 | Updated `get_menu` tool description to explicitly document nullable `jain_friendly`, `jain_known`, and `allergens_known`. |
| `scripts/import_dataset.py` | P1-4 | Handled nullable `jain_friendly` and `allergens` cleanly during dataset import, setting `jain_known = raw_jain is not None` and preserving all 3,000 existing boolean values (`jain_known=True`). |
| `frontend/src/types.ts` | P1-4 | Updated TypeScript interfaces `Dish`, `CartItem`, and `OrderItem` to accept `jain_friendly: boolean \| null` and `jain_known` (`npm run build` verified 0 errors). |
| `.env.example` | P1-5 | Documented new optional LLM resilience environment variables without exposing any secrets. |

---

## Created Application, Migration & Test Files

| File | Defect(s) | Summary of Purpose |
|---|---|---|
| `backend/migrations/versions/8b3c1f4d9a2e_nullable_jain_metadata.py` | P1-4 | Alembic migration revising `6613203521bb`: alters `dishes.jain_friendly` and `order_items.jain_friendly` to nullable, adds `dishes.jain_known BOOLEAN NOT NULL DEFAULT true`, and includes a safe downgrade coalescing `NULL` to `False`. |
| `backend/tests/unit/test_llm_resilience.py` | P1-5 | 8 deterministic resilience unit tests covering Gemini 429 retry, Gemini hard timeout, Groq 429+503 retry, Groq non-retryable 400, primary→secondary fallback, all-providers-failed structured error, deadline-bounded retry abort, and `get_llm_provider()` fallback wiring. |
| `backend/tests/integration/test_postgres_transactions.py` | PostgreSQL verification | Isolated PostgreSQL migration + transaction test suite (reads ONLY `TEST_POSTGRES_URL`, aborts on production DB) verifying confirmation consumption, 6-thread concurrent placement (`FOR UPDATE`), cart snapshot validation, user isolation, lifecycle transitions, and nullable Jain metadata on real PostgreSQL. |

---

## Updated Existing Regression Test Files

| File | Tests Added | What They Verify |
|---|---|---|
| `backend/tests/unit/test_policy_engine.py` | +1 test (`12` total) | `test_jain_conservatively_rejects_unknown_or_null_jain_metadata` (`jain_friendly=None`, `jain_known=False`, and veg compatibility). |
| `backend/tests/integration/test_commerce_and_security.py` | +2 tests (`23` total) | `test_p1_4_unknown_jain_metadata_api_db_and_menu` (API menu serialization, `jain_only` exclusion, `422 JAIN_METADATA_UNKNOWN` on cart add, veg order placement with `NULL` `OrderItem.jain_friendly`) and `test_p1_4_alembic_migration_upgrade_and_downgrade` (full Alembic upgrade/data-preservation/downgrade/re-upgrade round-trip). |
| `backend/tests/integration/test_agent_orchestrator.py` | +8 tests (`14` total) | Classifiers + end-to-end tests for P0-1 (`AG-14`, `INTENT-04`), P0-2 (`AG-17`), P0-3 (`AG-16` fallback + bounded retry), P1-4 (`AG-27` agent rejection), and P1-5 (mid-turn fallback without duplicate `add_to_cart`, all-providers-failed structured error with 0 orders). |

---

## Development Report Artifacts Created

- `audit/development/DEFECT_REMEDIATION_REPORT.md`
- `audit/development/CHANGED_FILES.md`
- `audit/development/DATASET_COVERAGE_FINDINGS.md`
