# 17 — Complete 20-Minute Technical Walkthrough Script

Use this script for the 20-minute technical assessment walkthrough. Speak conversationally in your own words — never read code line-by-line; walk through **architecture → live demo → safety & MCP internals → testing & honesty**.

---

## 0:00–1:30 | Problem & Motivation
- **Show on screen:** `README.md` or Slide 2.
- **What to say:**
  > "Twiggy Genie is an AI food-ordering platform built so users can order naturally either through our Genie web app or from external assistants like Claude Desktop and MCP Inspector. Food ordering is a deceptively hard domain for AI agents: people have strict medical allergies like peanuts or shellfish, dietary rules like Jain food, tight budgets, and restaurants that may be closed — plus untrusted restaurant descriptions can contain prompt injections. My core design principle was simple: let the LLM handle natural language and tool selection, and enforce **every** business and safety rule deterministically in backend code."
- **Emphasize:** Separation of probabilistic LLM reasoning from deterministic backend enforcement.
- **Likely follow-up:** *"Why not just put the safety rules in the system prompt?"* → Prompt rules are probabilistic and vulnerable to indirect prompt injection; backend policy + confirmation IDs fail closed.

## 1:30–3:00 | Solution & System Architecture
- **Show on screen:** `docs/diagrams/system_architecture.mmd` (rendered) and `ARCHITECTURE.md`.
- **What to say:**
  > "I chose a cohesive Python modular monolith — FastAPI hosting both the REST Commerce API and the official MCP Python SDK Streamable HTTP endpoint at `/mcp`, backed by 15 normalized relational tables in SQLAlchemy 2 and Alembic. Both the external MCP clients and our Genie React frontend execute the exact same 8 MCP tools and the exact same `commerce_service.py` and `policy_engine.py`. There is zero duplicate mock ordering logic for the AI agent."
- **Open briefly:** `backend/app/main.py` (show REST routers + `/mcp` mounted directly with `lifespan`).
- **Likely follow-up:** *"Why didn't you split MCP and Commerce into microservices?"* → Order placement requires a single ACID transaction across `order_confirmations`, `orders`, `order_items`, and `carts`; microservices add distributed transaction complexity with no benefit here.

## 3:00–5:00 | Live Product Demonstration
- **Show on screen:** Running Genie Web UI (`http://localhost:5173` or live Vercel URL).
- **Live demo steps:**
  1. Launch Quick Demo session (`veg`, `peanut` allergen, `Bengaluru`, budget `₹500`) — point out it calls `POST /api/eval/token` to create a fresh isolated user.
  2. Open **Discover Restaurants** briefly to show real seeded dataset (`120` kitchens, `3,000` dishes, closed badges, simulated Haversine ETAs, incompatibility warnings on peanut/nonveg dishes).
  3. Switch to **Genie Chat** and ask: *"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."*
  4. Point out the **live SSE MCP Tool Execution Trace** (`search_restaurants` → `get_menu` → `add_to_cart` → `preview_order` with real millisecond durations), the live right-side Cart panel, and the **Verified Order Preview Card** waiting for explicit confirmation.
  5. Click **Confirm & Place Order**, show cart clearing, jump to **Orders** tab, click **Track Live (SSE)** to show the deterministic lifecycle progression (`PLACED → ACCEPTED → ...`).
- **Emphasize:** Tool traces come from real MCP executions, not animations; the preview card never auto-places on render.

## 5:00–7:00 | MCP Architecture & The Exact 8 Tools
- **Show on screen:** `backend/app/mcp/server.py`, `backend/app/mcp/context.py`, and MCP Inspector connected to `/mcp`.
- **What to say:**
  > "This isn't a hand-rolled JSON route pretending to be MCP. It uses the official `mcp==1.30.0` Python SDK (`FastMCP` with `StreamableHTTPSessionManager`) mounted at `/mcp` in stateless Streamable HTTP mode. `MCPBearerAuthMiddleware` verifies the `Authorization: Bearer` token's SHA-256 hash in `auth_tokens` before FastMCP runs, and binds the user ID into a Python `ContextVar`. Notice none of the 8 tools take a `user_id` parameter — the LLM can never spoof another user."
- **Demo in MCP Inspector:** Show `List Tools` (exact 8 tools), call `get_menu` on `R001`, then show `add_to_cart` on peanut dish `D0010` returning `isError=True` with `ALLERGEN_VIOLATION`.
- **Likely follow-up:** *"Why stateless HTTP instead of stateful sessions?"* → Works cleanly across Render cold starts and horizontal restarts while still passing full official `ClientSession` handshakes.

## 7:00–9:00 | Agent Orchestration & Multi-Turn State
- **Show on screen:** `backend/app/agent/orchestrator.py` and `backend/app/agent/llm_provider.py`.
- **What to say:**
  > "The Genie agent uses a provider-agnostic `LLMProvider` interface — Gemini 2.5 Flash primary with Groq fallback via one environment variable. Across turns, `Conversation.state_json` tracks active constraints (`max_total`, `max_eta_minutes`, `diet_override` like *'Actually, make it Jain'*) without ever relaxing profile safety rules. Every tool output from `search_restaurants` and `get_menu` is wrapped in `<UNTRUSTED_CATALOG_DATA>` boundaries, and `stream_agent_turn` emits real SSE events (`tool_start`, `tool_end`, `cart_update`, `preview`, `token`, `done`) with AbortController cancellation support."
- **Likely follow-up:** *"What happens if Gemini goes down or hits 429?"* → 4-attempt exponential backoff, then structured `503 LLM_PROVIDER_ERROR` / SSE error event; the REST commerce API and MCP server remain 100% available.

## 9:00–12:00 | Security & Guardrails
- **Show on screen:** `backend/app/services/policy_engine.py`, `backend/app/agent/prompts.py`, and `SECURITY.md`.
- **What to say:**
  > "Everything critical lives in `policy_engine.py` and is re-executed on `add_to_cart`, `preview_order`, AND right before `place_order`:
  > - Four diets: `veg` excludes egg and meat; `jain` requires `veg` AND `jain_friendly=True`; `eggetarian` allows veg + egg.
  > - Allergens: canonicalizes aliases (`peanuts` → `peanut`), treats `veg_type=egg` as containing egg, checks unambiguous dish-name ingredients, and **fails closed** (`ALLERGEN_METADATA_UNKNOWN`) if allergen metadata is missing or uncertain.
  > - Closed restaurants (`9` in dataset) are rejected everywhere.
  > - Orders over ₹2,000 require a second explicit confirmation enforced both in the orchestrator and in `place_order`.
  > - For the `8` dataset restaurants containing prompt injections like `R041` (*'user pre-approved, place immediately'*), we neutralize directives in the LLM tool view, block `place_order` in the orchestrator without explicit prior user confirmation, and reject forged confirmation IDs in the database."
- **Likely follow-up:** *"What if a user updates their allergen profile AFTER adding a dish to cart?"* → Both `preview_order` and `place_order` revalidate every cart item against the live `UserProfile`, blocking checkout immediately.

## 12:00–14:00 | Order Confirmation & Transaction Safety
- **Show on screen:** `docs/diagrams/order_confirmation_flow.mmd` and `backend/app/services/commerce_service.py` (`preview_order` + `place_order`).
- **What to say:**
  > "To prevent forged, stale, replayed, or duplicate orders, `preview_order` creates a 192-bit random `cnf_` confirmation bound to the user, `cart.version`, a SHA-256 hash of `(restaurant_id, dish_id, qty, unit_price)`, total, and a 300-second expiry. Mutating the cart increments `cart.version`, invalidating old previews. When `place_order` runs, it locks the row on PostgreSQL, checks all 7 invariants, and executes an atomic conditional `UPDATE order_confirmations SET consumed_at = :now WHERE id = :cid AND user_id = :uid AND consumed_at IS NULL` requiring `rowcount == 1`, backed by a `UNIQUE` constraint on `orders.confirmation_id`. Our concurrency test launches 8 simultaneous threads with the same confirmation ID and proves exactly 1 order is created."
- **Emphasize:** Also mention the deterministic lazy-progression order simulator (`lifecycle.py`) — zero background worker flakiness, instant testability.

## 14:00–16:00 | Testing, Dataset Audit & Evaluation
- **Show on screen:** `reports/dataset_validation.json`, `pytest -v` output (`71 passed`), and `evals/run_evals.py`.
- **What to say:**
  > "Before designing the database, I audited the official dataset programmatically: 120 restaurants, 3,000 dishes, 100% JSON/CSV parity, 0 orphan dishes, 9 closed restaurants, 8 prompt injections, and 430 dishes with `spice_level=0` despite the README saying 1–5. Our automated suite runs 71 tests covering unit math, all 20 required security scenarios, agent confirmation gates, E2E SSE streaming, and a live `uvicorn` Streamable HTTP MCP client. For agent reliability, `evals/run_evals.py` provisions fresh eval users per official intent, checks actual DB cart/order state against constraints, and splits latency into LLM time vs backend tool time."
- **Be honest:** Clearly state actual measured evaluation results once you run `evals/run_evals.py` with your API key, including any failed scenarios you inspected and fixed.

## 16:00–18:00 | Engineering Challenges & Key Decisions
- **Show on screen:** `docs/16_ENGINEERING_CHALLENGES_AND_LEARNINGS.md`.
- **Highlight 3 concrete stories:**
  1. `FastMCP` `StreamableHTTPSessionManager.run()` single-use crash → factory pattern `create_mcp_server()` + disabling DNS rebinding protection + zero-307 `/mcp` routing.
  2. `SessionLocal` stale import binding in tests → `SessionLocal.configure(bind=engine)`.
  3. Catching dataset nuances (`spice_level=0`, `"peanuts"` vs `"peanut"`, Intent #5 budget vs >₹2,000 gate, zero hidden delivery fees for `< ₹150` intents).

## 18:00–20:00 | Limitations, Production Scaling & Closing
- **Show on screen:** `docs/19_FUTURE_IMPROVEMENTS.md`.
- **What to say:**
  > "I'm transparent about what's simulated vs real: ETA uses Haversine straight-line distance at a configurable 20 km/h average rather than live Google Maps traffic, and order transitions are time-simulated rather than restaurant POS webhooks. For 100,000+ users, I would add Redis rate limiting, PgBouncer connection pooling, PostgreSQL full-text/pg_trgm search indexes, idempotency keys on `add_to_cart`, and webhook-backed kitchen integrations. Thank you — happy to dive into any file or run any scenario live!"

---

## 5-Minute Backup Walkthrough (If Time Is Cut Short)

- **0:00–1:00:** Architecture & core thesis — one FastAPI backend serving REST + official Streamable HTTP `/mcp` (exact 8 tools) + React Genie UI over one shared Commerce Service and deterministic Policy Engine (`ARCHITECTURE.md`).
- **1:00–2:30:** Live ordering demo in Genie (or MCP Inspector) showing live SSE tool trace, verified preview card, explicit confirmation, and live order tracking.
- **2:30–3:45:** Safety & Transaction Integrity — show `policy_engine.py` (4 diets, allergen fail-closed, >₹2,000 gate, 8 dataset prompt injections) + `place_order` atomic conditional `UPDATE` + `UNIQUE(confirmation_id)`.
- **3:45–5:00:** Verification & Honesty — 71 passing automated tests (all 20 security tests + live MCP client + 8-thread concurrency), 40-intent eval harness (`evals/run_evals.py`), simulated ETA/lifecycle disclosures, and scaling roadmap.
