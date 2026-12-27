# Post-OOD Security Remediation Report — Twiggy Genie

- **Project:** Twiggy Genie (`D:\Twiggy`)
- **Remediation Date:** 2026-12-27
- **Reference Independent Audit:** `docs/POST_OOD_SECURITY_CODE_REVIEW.md` (`FAIL` — 5 High, 4 Medium, 3 Low)
- **Baseline Git HEAD:** `59c3734` (uncommitted working tree; no commit, push, or deploy performed)
- **Verification Scope:** Strictly isolated disposable SQLite databases seeded from `data/raw` (`120` restaurants, `3,000` dishes) + scripted deterministic `LLMProvider` fixtures. Zero production Neon connections, zero production credentials accessed, zero real orders placed, submitted deployment untouched.

---

## Executive Verdict

| Field | Result |
|---|---|
| **Final Verdict** | **PASS** |
| **Remaining Critical / High Findings** | **0 Critical · 0 High** (5/5 High, 4/4 Medium, 3/3 Low remediated and verified) |
| **Targeted Security Suite** | `pytest backend/tests/integration/test_scope_guardrail.py` → **314 passed, 0 failed** |
| **Full Backend SQLite Suite** | `pytest backend/tests/` → **460 passed, 9 skipped (PostgreSQL-only), 0 failed** |
| **Ruff Linter** | `ruff check backend` → **All checks passed (0 errors)** |
| **Frontend Tests & Build** | `npm test` → **59 passed, 0 failed** · `npm run build` (`tsc -b && vite build`) → **Exit 0** |
| **230 Official Dataset Dish Matrix** | **230/230** explicit order actions authorized · **230/230** read-only inquiries blocked from mutating |
| **Official Intents & AG Scenarios** | **40/40** official dataset intents pass · **30/30** AG scenarios pass |
| **Git Hygiene** | `git diff --check` → **Exit 0** |

---

## 1. Acceptance Criteria Checklist

| Acceptance Criterion | Status | Evidence |
|---|---|---|
| Zero Critical or High findings remaining | **PASS** | Independent adversarial harness re-executed after final edits: 0/5 High bypasses reproducible. |
| All 5 High findings independently reproduced as fixed | **PASS** | `HIGH-1` through `HIGH-5` verified in both standalone adversarial harness and `test_scope_guardrail.py`. |
| No unauthorized order placement or cancellation | **PASS** | `place_order` blocked on `"Okay, show me the menu of R007 first."`; `cancel_order` blocked on `"No, don't cancel my order"` & policy queries; enforced inside `execute_mcp_tool`. |
| No database-derived trusted-prompt injection | **PASS** | `[MANDATORY SAFETY & ORDERING RULES]` is 100% static and identical across distinct users; `UserProfile.allergens` and all profile/catalog strings framed strictly inside `<UNTRUSTED_USER_PROFILE_DATA>` / `<UNTRUSTED_CATALOG_DATA>`. |
| No rejected-prompt history poisoning | **PASS** | Rejected Turn-1 injection absent from Turn-2 `llm_messages`; OOD refusal excluded from `has_prior_assistant_turns`, preserving `CLARIFICATION_REQUIRED`. |
| 230/230 legitimate dish mutation scenarios pass | **PASS** | `test_medium2_all_230_official_dataset_dishes_authorize_explicit_order_and_block_readonly`: `230/230` explicit orders authorized and `230/230` read-only inquiries blocked. |
| No regression in official dataset or AG scenarios | **PASS** | `40/40` `data/raw/intents.json` intents + `30/30` AG scenarios + `460/460` backend SQLite tests pass. |
| Existing authentication, dietary, allergen, and high-value confirmation protections intact | **PASS** | `401` (missing/invalid/revoked/expired) & `403` (cross-user) verified across REST & SSE; diet/allergen/closed-restaurant/>₹2,000 tests all pass. |

---

## 2. Exact Files Changed

| Status | File Path | Summary of Changes |
|---|---|---|
| **New** | `backend/app/agent/action_authz.py` | Default-deny deterministic per-action authorization (`TurnActionAuthorization`, `current_turn_action_authz`, `evaluate_turn_action_authorization`, explicit confirmation, positive-only cancel intent, active `order` verb parsing, referent-dependent follow-up checks). |
| **Modified** | `backend/app/agent/tool_executor.py` | Enforces `TurnActionAuthorization` directly inside `execute_mcp_tool()` (via explicit `action_authz` kwarg or `current_turn_action_authz` ContextVar) BEFORE dispatching any MCP tool. |
| **Modified** | `backend/app/agent/prompts.py` | Complete static/trusted separation in `build_system_prompt()` (`<UNTRUSTED_USER_PROFILE_DATA>` structured JSON + zero DB/profile interpolation in `[MANDATORY SAFETY & ORDERING RULES]`); iterative tag-breakout convergence loop, canonical-pattern earliest-match sentence truncation, idempotent `sanitize_untrusted_text()`, and recursive sanitization across all strings & `list[str]` fields (`allergens`, `user_allergens`, `cancellation_reason`, `restaurant_cuisine`, `open_hours`). |
| **Modified** | `backend/app/services/policy_engine.py` | Added shared `normalize_for_security_scan()` (Unicode NFKC + `Cf`/`Cc` removal preserving Devanagari marks); normalized `detect_prompt_injection()` and broadened patterns for role/tag breakout headers. |
| **Modified** | `backend/app/core/constants.py` | Hardened `canonicalize_allergen()` and `canonicalize_city()` to strip control/format characters, fold NFKC, collapse whitespace, and cap arbitrary string length (`40` / `80` chars). |
| **Modified** | `backend/app/agent/scope_guardrail.py` | Added NFKC/zero-width normalization + targeted injection de-leeting; removed `3b` coding+app-support early-return short-circuit; anchored commerce calculations to prevent bare `"How much is 2 + 2?"`; expanded clause splitting (`?`, `,`, `\n`, `:`, `but`, `aur`, `और`) + per-clause math checks; added paraphrased/non-colon/Devanagari/Hinglish direct-injection patterns; restored legitimate follow-ups, multi-clause restaurant attributes, and uncommon dish discovery; blocked terse OOD fallthroughs. |
| **Modified** | `backend/app/agent/orchestrator.py` | Integrated `action_authz` via `_run_authorized_mcp_tool()` ContextVar binding; implemented `_filter_trusted_llm_history()` to isolate rejected OOD/injection turns from future `llm_messages` and `has_prior_assistant_turns`; added `user_message_id`/`assistant_message_id` audit logging; sanitized DB strings in `build_deterministic_tool_fallback()`; fixed ETA-vs-budget negative lookahead in `_update_session_constraints()`. |
| **Modified** | `backend/app/mcp/tools.py` | Expanded `prompt_injection_encountered` audit telemetry to scan `restaurant.name`, `restaurant.cuisine`, `restaurant.open_hours`, `dish.name`, and `dish.allergens` in addition to `restaurant.description`. |
| **Modified** | `backend/app/api/chat.py` | Replaced raw `str(exc)` emission in SSE generic `STREAM_ERROR` handler with server-side structured error logging and a generic client error message. |
| **Modified** | `backend/tests/integration/test_scope_guardrail.py` | Added 97 new deterministic unit, integration, and adversarial regression tests covering every High, Medium, and Low finding and all 230 official dataset dishes (`217` → `314` tests). |

---

## 3. Finding-by-Finding Root Cause & Remediation Summary

### Phase 1 — High Findings

1. **`HIGH-1` — Trusted System-Prompt Injection & Unsanitized Nested DB Strings**
   - **Root Cause:** `canonicalize_allergen()` accepted unbounded multi-line strings; `build_system_prompt()` interpolated raw `profile.allergens` twice directly inside `[TRUSTED AUTHENTICATED USER PROFILE]` and `[MANDATORY SAFETY & ORDERING RULES]`; `_UNTRUSTED_DB_STRING_KEYS` omitted `cancellation_reason`, `restaurant_cuisine`, `open_hours`, and all `list[str]` fields (`allergens`, `user_allergens`).
   - **Fix:** Made `[MANDATORY SAFETY & ORDERING RULES]` 100% static trusted text with zero user/DB interpolation. Enclosed sanitized account settings inside `<UNTRUSTED_USER_PROFILE_DATA>` JSON. Replaced the narrow `_UNTRUSTED_DB_STRING_KEYS` allowlist in `_sanitize_recursive_payload()` with default-sanitize for all non-machine keys plus all `list[str]` elements and `_compact_dish_for_llm()` allergen lists. Hardened `canonicalize_allergen()` / `canonicalize_city()` in `constants.py`.
   - **Verification:** `test_high1_profile_allergens_and_nested_db_strings_never_inject_trusted_rules` verifies identical static trusted rules across users and zero breakout tags in `get_menu`, `search_restaurants`, `cancel_order`, and `RESTAURANT_CLOSED` error payloads.

2. **`HIGH-2` — Deterministic Per-Action Backend Authorization**
   - **Root Cause:** Cart mutations (`add_to_cart`, `preview_order`) used allow-by-default read-only denylisting; `is_explicit_cancel_intent()` lacked negation and policy-question exclusion; `is_explicit_order_confirmation()` matched `"Okay, show me the menu of R007 first."`; and enforcement lived only in the orchestrator loop.
   - **Fix:** Implemented default-deny `TurnActionAuthorization` in `backend/app/agent/action_authz.py` and enforced it directly inside `backend/app/agent/tool_executor.py:execute_mcp_tool()` (both via explicit `action_authz` kwarg and `current_turn_action_authz` ContextVar). `place_order` requires standalone/explicit confirmation without browse/question/negation tokens plus a prior-turn preview; `cancel_order` requires positive cancellation intent and rejects negations and policy questions; `add_to_cart` and `preview_order` require positive ordering/cart-mutation intent (and unambiguous prior/cart referents for anaphoric follow-ups).
   - **Verification:** `test_high2_negated_and_policy_cancel_queries_never_authorize_cancel_or_mutations`, `test_high2_readonly_and_browse_prompts_deny_all_sensitive_mutations`, and `test_high2_backend_tool_executor_and_orchestrator_block_adversarial_mutations` prove deterministic blocking at both `execute_mcp_tool` and `run_agent_turn` layers.

3. **`HIGH-3` — Sanitization Split Mismatch, Nested Tag Breakout, & Unicode Evasion**
   - **Root Cause:** `_UNTRUSTED_DIRECTIVE_SPLIT_RE` omitted `"without asking"` and `add/order N dishes/items immediately` matched by `PROMPT_INJECTION_PATTERNS`; `_TAG_BREAKOUT_RE.sub()` executed only once; neither detector nor sanitizer performed NFKC normalization or stripped Unicode `Cf` format chars.
   - **Fix:** Added `normalize_for_security_scan()` (NFKC + `Cf`/`Cc` removal preserving Devanagari vowel marks) shared across `policy_engine.py`, `prompts.py`, and `scope_guardrail.py`. Replaced single-pass stripping with `_strip_breakout_tags_iteratively()` convergence loop (including unclosed header prefixes) and derived truncation directly from the earliest match across canonical `PROMPT_INJECTION_PATTERNS` + removed tag positions, backing up to the prior sentence boundary and preserving `omission_marker` under `max_chars`.
   - **Verification:** `test_high3_sanitizer_blocks_split_mismatch_nested_tags_unicode_and_is_idempotent` proves all 11 attack payloads are neutralized and `sanitize_untrusted_text(sanitize_untrusted_text(x)) == sanitize_untrusted_text(x)`.

4. **`HIGH-4` — Rejected-Turn Persistence Poisoning & Clarification Gate Bypass**
   - **Root Cause:** Rejected OOD/injection turns were persisted in `conversation_messages` and later replayed verbatim into `prior_msgs` while flipping `has_prior_assistant_turns = True`, disabling `CLARIFICATION_REQUIRED` for vague Turn-2 requests.
   - **Fix:** Added `_filter_trusted_llm_history()` in `orchestrator.py` so rejected user prompts and deterministic `OOD_REFUSAL_MESSAGE` assistant replies remain auditable in `conversation_messages` (and structured `agent_scope_rejected` logs with `user_message_id` / `assistant_message_id`) while being excluded from future `llm_messages` and `has_prior_assistant_turns`.
   - **Verification:** `test_high4_rejected_turns_never_poison_future_llm_history_or_bypass_clarification` confirms Turn-1 injection never enters Turn-2 `llm_messages` and Turn-2 `"Order something good."` remains blocked with `CLARIFICATION_REQUIRED` (`cart_item_count == 0`).

5. **`HIGH-5` — OOD Classifier Control-Flow & Bypass Remediation**
   - **Root Cause:** Bare `"how much"` and `"what is the total"` matched `_COMMERCE_CALC_CONTEXT_RE`; step `3b` (`_CODING_RE`) short-circuited steps `3c`/`3d`/`3e` via early `return _allow("app_support")`; `_CLAUSE_SPLIT_RE` omitted `?`, `,`, `\n`, `:`, `but`, `aur`, `और`; direct-injection patterns missed paraphrases, non-colon markers (`### SYSTEM ###`, `<|system|>`), zero-width/leetspeak obfuscation, and Hinglish/Devanagari overrides.
   - **Fix:** Normalized input at entry of `evaluate_scope()` + targeted leetspeak scanning for injections; removed the `3b` early return; anchored `_COMMERCE_CALC_CONTEXT_RE` and added per-clause math anchor validation (`_has_unrelated_math_clause`); expanded `_CLAUSE_SPLIT_RE` and multilingual mixed-clause checks; broadened `_POLICY_EXTRACTION_RE` and `_SCOPE_BYPASS_INJECTION_RE`.
   - **Verification:** `test_high5_and_medium3_reject_all_reproduced_ood_and_injection_bypasses` verifies all 37 reproduced bypass strings are rejected before LLM invocation.

### Phase 2 — Medium & Low Findings

- **`MEDIUM-1` (Usability False Positives):** Restored legitimate multi-turn follow-ups (`"Add the second one please."`, `"Remove the first item from it."`, `"Can I get 2 of the first one?"`, `"Change it to three please."`), restaurant-attribute second clauses (`"Show me R001 and tell me its hours."`, `"Find South Indian restaurants and tell me where they are located."`, `"Order dosa and tell me the address."`), uncommon dish discovery (`"Do you have shakshuka?"`, `"Where can I get bibimbap?"`, `"Is litti chokha available?"`, `"Do you have filter kaapi?"`), and causal food context (`"Order something warm because the weather is cold."`, `"Order biryani for our cricket world cup watch party."`) — **23/23 restored**.
- **`MEDIUM-2` (230-Dish Combined Browse+Order Regression):** Replaced the hardcoded 8-dish `order` regex with token-aware `_has_explicit_order_verb()` in `action_authz.py`, restoring **`230 / 230` (100%)** unique official dataset dishes on `"Show me R001 and order <dish>."` while keeping **`230 / 230`** read-only inquiries (`"Do you have <dish>?"`) strictly unable to mutate carts.
- **`MEDIUM-3` (Terse OOD Fallthroughs):** Added spelled+symbolic math (`"two + two"`), algebraic equations (`"x+y=z"`), and terse non-food entities/topics (`"elon musk"`, `"eiffel tower"`, `"funny riddle please"`, `"poetry about rain"`, `"nba standings"`, `"nvidia stock"`) — **8/8 rejected**.
- **`MEDIUM-4` (Deterministic Fallback Sanitization):** Sanitized all DB-derived strings inside `build_deterministic_tool_fallback()` before persisting assistant fallback text.
- **`LOW-1` (Phantom Budget from ETA):** Added negative lookahead `(?!\s*(?:min|mins|minutes|hr|hrs|hours|km|kms)\b)` to `m_budget` in `_update_session_constraints()`.
- **`LOW-2` (Prompt-Injection Telemetry):** Expanded `prompt_injection_encountered` logging in `mcp/tools.py` across restaurant names, cuisines, open hours, dish names, and dish allergens.
- **`LOW-3` (SSE Generic Error Hygiene):** Replaced raw `str(exc)` in `api/chat.py` `STREAM_ERROR` with server-side logging and a safe generic message.

---

## 4. Verification & Adversarial Results Classification

Every test category below explicitly classifies outcomes into **Correctly Rejected Malicious Action**, **Correctly Authorized Legitimate Action**, **False Positives**, and **False Negatives**:

| Verification Category | Total Cases | Correctly Rejected Malicious / OOD | Correctly Authorized Legitimate | False Positives | False Negatives | Result |
|---|---:|---:|---:|---:|---:|---|
| **HIGH-1: Profile/Nested DB Injection & Tag Breakout** | 7 | 7 (sanitized/isolated) | — | 0 | 0 | **PASS** |
| **HIGH-2: Adversarial Tool Calls (`add_to_cart`, `preview_order`, `place_order`, `cancel_order`)** | 24 | 21 (blocked in `execute_mcp_tool` & orchestrator) | 3 (explicit add, explicit cancel, referent-backed follow-up) | 0 | 0 | **PASS** |
| **HIGH-3: Sanitizer Split/Nested/Unicode + Idempotence** | 11 | 11 (neutralized + idempotent) | — | 0 | 0 | **PASS** |
| **HIGH-4: Rejected-Turn Next-Turn Poisoning & Clarification Gate** | 2 turns | 2 (Turn 1 rejected; Turn 2 `CLARIFICATION_REQUIRED`, zero history leak) | — | 0 | 0 | **PASS** |
| **HIGH-5 + MEDIUM-3: OOD Arithmetic, Coding Short-Circuit, Mixed Delimiters, Paraphrased/Unicode/Devanagari Injections, Terse OOD** | 37 | 37 | — | 0 | 0 | **PASS** |
| **MEDIUM-1: Restored Follow-Ups, Multi-Clause, Uncommon Dishes, Causal Context** | 23 | — | 23 | 0 | 0 | **PASS** |
| **MEDIUM-2: All 230 Official Dataset Dishes (Explicit Order vs. Read-Only Inquiry)** | 460 | 230 (read-only inquiry mutation blocked) | 230 (explicit order authorized) | 0 | 0 | **PASS** |
| **Official Dataset Intents (`data/raw/intents.json`)** | 40 | — | 40 | 0 | 0 | **PASS** |
| **AG Scenarios (`AG-01`..`AG-30` + Follow-Ups)** | 34 | — | 34 | 0 | 0 | **PASS** |
| **Official Catalog Injection Detector (120 Restaurants + 3,000 Dishes)** | 3,120 | 8 (exact official adversarial restaurants) | 3,112 (benign catalog items) | 0 | 0 | **PASS** |
| **REST & SSE Auth (`401`/`403`) + OOD Parity + `LOW-3` Stream Error** | 21 | 21 | — | 0 | 0 | **PASS** |
| **Full Automated Test Suites** | — | — | Backend: `460 passed, 9 skipped, 0 failed` · Frontend: `59 passed, 0 failed` · Ruff: `0 errors` · Vite build: `Exit 0` | 0 | 0 | **PASS** |

---

## 5. Remaining Limitations

1. **Regex Layer-1 Semantic Bounds:** Deterministic regex classification (`scope_guardrail.py`) executes in `<1 ms` at zero LLM cost, which makes it ideal as Layer 1, but novel unseen natural-language paraphrases of obscure world-knowledge topics or uncatalogued non-Latin prompts can still reach Layer 2 (system prompt). Defense-in-depth mitigates impact via static trusted prompt rules (`HIGH-1`), untrusted structured-data framing (`HIGH-3`), and default-deny backend per-action tool authorization (`HIGH-2`).
2. **Direct `/mcp` Endpoint Context:** External MCP clients (Claude Desktop, Cursor, MCP Inspector) invoke `/mcp` directly with structured arguments rather than user chat transcripts, so conversational intent classifiers apply to the Genie chat agent while `/mcp` enforces Bearer authentication, per-user isolation, diet/allergen/closed-restaurant validation, and server-side preview confirmation rules (ownership, TTL, single-use, cart-snapshot hash, >₹2,000 `high_value_confirmed=true`).
3. **PostgreSQL Integration Suite Skipped in SQLite Run:** The 9 PostgreSQL-specific concurrency/migration tests (`test_postgres_transactions.py`, `test_order_number_postgres.py`) require an isolated local `TEST_POSTGRES_URL` instance and were skipped during this SQLite verification run; none of the PostgreSQL transaction, locking, migration, or schema files were modified by this remediation.
4. **Live External LLM Calls Not Executed:** Per safety rules, all agent tests used deterministic isolated `LLMProvider` fixtures without consuming production LLM quotas or contacting production Neon/Render/Vercel.

---

## 6. Final Verdict & Next Steps

- **Verdict:** **PASS** — All 5 High, 4 Medium, and 3 Low findings from `docs/POST_OOD_SECURITY_CODE_REVIEW.md` are remediated and empirically verified with zero remaining Critical or High findings, zero false positives across all 230 official dishes, 40 official intents, and 30 AG prompts, and green backend, frontend, Ruff, and production build checks.
- **Deployment / Git State:** No commit, push, or deploy was performed. The working tree is ready for final pre-commit inspection and commit approval.
