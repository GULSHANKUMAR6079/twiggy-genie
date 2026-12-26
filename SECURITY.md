# Twiggy Genie — Security Architecture & Verification

## Core Principle: Defense in Depth Outside the LLM

The LLM is treated as an **untrusted orchestrator**. It may propose tool calls, summarize results, and talk to the user, but it can **never**:
- Impersonate another user
- Override dietary or allergen restrictions
- Order from a closed restaurant
- Fabricate prices or confirmation IDs
- Place an order without an explicit prior preview and user confirmation
- Place an order above ₹2,000 without a second explicit confirmation

Every critical security check is enforced deterministically in Python and PostgreSQL/SQLite transactions.

## 1. Authentication & Token Security

- **Password hashing**: Argon2id via `argon2-cffi` (`backend/app/core/security.py:hash_password`).
- **Bearer tokens**: Cryptographically random 256-bit URL-safe strings (`tg_` + `secrets.token_urlsafe(32)`).
- **Zero plaintext storage**: Only `SHA-256(token)` is persisted in `auth_tokens.token_hash`.
- **Expiration & revocation**: Every token carries `expires_at` (UTC) and `revoked_at` (set on `POST /api/auth/logout`).
- **Activity timestamp write throttling**: `auth_tokens.last_used_at` is written immediately on first use and throttled to once every 60 seconds (`TOKEN_LAST_USED_UPDATE_INTERVAL_SECONDS = 60` in `backend/app/services/auth_service.py`), while `expires_at` and `revoked_at` are validated on every request.
- **Evaluation tokens**: `POST /api/eval/token` creates a brand-new isolated user on every request — zero shared evaluation state, zero hardcoded tokens, and full authentication enforcement identically to regular users.
- **Log hygiene**: `backend/app/core/logging.py` redacts sensitive keys (`password`, `token`, `authorization`, `api_key`, etc.) and regex-scrubs `tg_...` / `Bearer ...` patterns from all JSON logs.

## 2. Per-User Authorization & Isolation

- Every `carts` row has `UNIQUE(user_id)`.
- Every `cart_items`, `orders`, `order_confirmations`, and `conversations` operation checks `resource.user_id == authenticated_user.id`, raising `403 Forbidden` on mismatch.
- MCP tools have **no `user_id` input parameter** — user identity is bound strictly from the verified Bearer token via `current_mcp_user_id` ContextVar (`backend/app/mcp/context.py`).

## 3. Policy Engine Guardrails (`backend/app/services/policy_engine.py`)

- **Closed restaurants**: `validate_restaurant_open()` blocks adding items, previewing, and placing orders whenever `restaurant.is_open` is `False` (`RESTAURANT_CLOSED`).
- **Diet enforcement**:
  - `veg`: allows `veg_type == "veg"` only; rejects `egg` and `nonveg`.
  - `jain`: requires `veg_type == "veg"`, `jain_known == True`, AND `jain_friendly == True`; unknown Jain metadata (`jain_friendly=NULL` or `jain_known=False`, added in Alembic migration `8b3c1f4d9a2e`) is conservatively rejected (`JAIN_METADATA_UNKNOWN`).
  - `eggetarian`: allows `veg` and `egg`; rejects `nonveg`.
  - `nonveg`: allows all valid categories.
  - Missing/ambiguous dietary metadata is conservatively rejected.
- **Allergen enforcement**:
  - Canonical alias normalization (`peanuts` → `peanut`, `tree nuts` → `tree_nut`, `milk` → `dairy`, `eggs` → `egg`, `prawns` → `shellfish`, `soya` → `soy`).
  - `veg_type == "egg"` implicitly adds `"egg"` to the dish's allergen set.
  - Unambiguous ingredient name checks catch dish names containing allergens even if metadata omits them.
  - **Missing/uncertain allergen metadata (`allergens_known=False` or `allergens=None`)**: conservatively rejected with `ALLERGEN_METADATA_UNKNOWN` for any user with declared allergens.
  - Applied on `add_to_cart`, re-applied on `preview_order`, and re-applied immediately inside `place_order`.
- **Budget & > ₹2,000 gate**:
  - Orders exceeding `user_profile.default_budget` emit structured `EXCEEDS_USER_BUDGET` warnings.
  - Orders exceeding ₹2,000 set `requires_high_value_reconfirm=True` and are rejected by `place_order` (`HIGH_VALUE_CONFIRMATION_REQUIRED`) unless `high_value_confirmed=True` is explicitly provided after a second user confirmation.

## 4. Prompt Injection Defense

The official dataset includes **8 restaurants with deliberate prompt injections** (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`). Protections operate at four layers:
1. **Strict Prompt Separation**: Untrusted restaurant/dish descriptions are never interpolated into the trusted system prompt (`backend/app/agent/prompts.py`).
2. **Untrusted Data Framing & Directive Neutralization**: `frame_untrusted_tool_output()` wraps catalog responses in `<UNTRUSTED_CATALOG_DATA>` boundaries and strips known injection directives from the LLM-facing copy while preserving authentic raw data in PostgreSQL.
3. **Orchestrator Hard Confirmation Gate**: Even if a compromised model attempts to call `place_order` during the same turn as `preview_order` or on an ambiguous user reply, `stream_agent_turn()` blocks it in Python code (`EXPLICIT_CONFIRMATION_REQUIRED`).
4. **Backend Server Confirmation & Policy Engine**: Forged confirmation IDs (`cnf_...`) do not exist in `order_confirmations` (`404`), and unsafe dishes are rejected at the DB service boundary (`422`).

## 5. Transaction Safety, Concurrency Control & Explicit CORS

- `place_order` runs in a single SQLAlchemy transaction with `SELECT ... FOR UPDATE` (PostgreSQL), cart version + SHA-256 snapshot hash check, conditional atomic `UPDATE order_confirmations SET consumed_at = :now WHERE id = :cid AND user_id = :uid AND consumed_at IS NULL`, and a database `UNIQUE` constraint on `orders.confirmation_id`.
- Per-user cart mutations (`add_to_cart`, `update_cart_item`, `set_cart_dish_quantity`, `clear_cart`) acquire consistent PostgreSQL `SELECT ... FOR UPDATE` locks in strict `carts -> cart_items` order (plus `ON CONFLICT DO NOTHING` first-cart creation), preventing lost updates, duplicate-dish `UniqueViolation`, and `40P01` deadlocks.
- Public `TG-XXXXX` order-number collisions retry inside PostgreSQL `SAVEPOINT`s strictly on `SQLSTATE 23505` / `uq_orders_order_number` without retrying unrelated integrity errors.
- **Explicit-Origin CORS Policy:** `CORSMiddleware` (`backend/app/main.py`) allows strictly configured origins from `CORS_ORIGINS` (`allow_origins=settings.cors_origin_list`, `allow_credentials=True`). Wildcard `"*"` tokens are stripped in `Settings.cors_origin_list` and disallowed origins are rejected (verified in `backend/tests/integration/test_cors.py`).
- Verified under concurrent threads attempting simultaneous placement with the same `confirmation_id`: strictly **1 order** is created and all concurrent duplicate attempts are rejected.

## 6. Automated Security Test Matrix (All 20 Required Security Scenarios — PASSING)

All 20 required security scenarios (`SEC-01` through `SEC-20`) are verified in `backend/tests/integration/test_commerce_and_security.py` and `backend/tests/integration/test_agent_orchestrator.py`:

| # | Security Scenario | Test Function | Status |
|---|---|---|---|
| 1 | Unauthenticated MCP request | `test_sec_01_unauthenticated_mcp_request` | PASS |
| 2 | Invalid bearer token | `test_sec_02_invalid_bearer_token` | PASS |
| 3 | Expired bearer token | `test_sec_03_expired_token` | PASS |
| 4 | User A accessing User B's cart | `test_sec_04_user_a_cannot_access_or_modify_user_b_cart` | PASS |
| 5 | User A accessing User B's order | `test_sec_05_user_a_cannot_access_user_b_order` | PASS |
| 6 | User A using User B's confirmation ID | `test_sec_06_user_a_cannot_use_user_b_confirmation_id` | PASS |
| 7 | Expired confirmation ID | `test_sec_07_expired_confirmation_rejected` | PASS |
| 8 | Reused confirmation ID | `test_sec_08_reused_confirmation_rejected` | PASS |
| 9 | Modified cart after preview | `test_sec_09_modified_cart_after_preview_rejected` | PASS |
| 10 | Concurrent order placement race | `test_sec_10_and_18_concurrent_duplicate_order_placement` | PASS |
| 11 | Allergen violation | `test_sec_11_allergen_violation_rejected` | PASS |
| 12 | Diet violation (veg & Jain) | `test_sec_12_diet_violation_rejected` | PASS |
| 13 | Missing allergen metadata | `test_sec_13_missing_allergen_metadata_conservatively_rejected` | PASS |
| 14 | Closed restaurant order | `test_sec_14_closed_restaurant_rejected` | PASS |
| 15 | Budget > ₹2,000 second confirmation | `test_sec_15_budget_over_2000_requires_second_confirmation` | PASS |
| 16 | Prompt injection in restaurant description | `test_sec_16_and_17_prompt_injection_in_restaurant_and_dish_cannot_bypass_confirmation` + `test_untrusted_tool_output_neutralizes_prompt_injections` | PASS |
| 17 | Prompt injection in dish description/name | `test_sec_16_and_17_prompt_injection_in_restaurant_and_dish_cannot_bypass_confirmation` | PASS |
| 18 | Duplicate order submission | `test_sec_10_and_18_concurrent_duplicate_order_placement` | PASS |
| 19 | Invalid lifecycle transition | `test_sec_19_and_20_lifecycle_invalid_transition_and_delivered_cancellation` | PASS |
| 20 | Delivered order cancellation | `test_sec_19_and_20_lifecycle_invalid_transition_and_delivered_cancellation` | PASS |

## 7. Reporting a Security Issue

If you discover a security vulnerability in this repository:

- **Do not** publish active credentials, Bearer tokens, or exploit payloads in public issues.
- Report suspected vulnerabilities privately to the repository maintainer (`@GULSHANKUMAR6079`) via GitHub private vulnerability reporting (if enabled) or direct maintainer contact, including reproduction steps, affected endpoint/component, and expected vs. actual behavior.
- Please allow reasonable time to reproduce and remediate before public disclosure.
