# 09 — Genie AI Agent Engineering

## Simple Explanation

The Genie Agent is the conversational brain that translates natural-language requests (*"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"* or Hinglish *"Thoda teekha kuch order karo"*) into calls to the 8 Twiggy MCP tools. Crucially, the agent is **not** trusted to enforce safety rules on its own — it proposes actions while Python guardrails and the Commerce Service verify every single step.

## Engineering Explanation

### 1. Four Clean Layers of Separation

| Layer | File | Responsibility |
|---|---|---|
| **Prompt & Untrusted Framing** | `backend/app/agent/prompts.py` | Builds trusted system prompt from authenticated DB `UserProfile` + `Conversation.state_json`; wraps `search_restaurants` / `get_menu` payloads in `<UNTRUSTED_CATALOG_DATA>` and strips obvious injection directives from the LLM view |
| **Provider Abstraction** | `backend/app/agent/llm_provider.py` | `LLMProvider` ABC with `GeminiProvider` (`google-genai`, `gemini-2.5-flash`) and `GroqProvider` (OpenAI-compatible `httpx`) + 4-attempt exponential backoff on HTTP 429/503 + real token usage capture |
| **MCP Tool Bridge** | `backend/app/agent/tool_executor.py` | Exposes JSON schemas for the exact 8 MCP tools and executes `app.mcp.tools.exec_*` under `current_mcp_user_id` ContextVar, measuring exact `duration_ms` |
| **Orchestrator & Safety Gate** | `backend/app/agent/orchestrator.py` | Multi-turn loop (`MAX_AGENT_STEPS = 8`), constraint extraction & persistence, hard explicit-confirmation gate, high-value (>₹2,000) two-step gate, SSE event streaming |

See [docs/diagrams/agent_execution_flow.mmd](diagrams/agent_execution_flow.mmd).

### 2. Walking Through a Complete Multi-Turn Flow

**Turn 1:** *"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."*
1. Orchestrator persists user message and updates `state_json.active_constraints = {"diet_override": "veg", "max_total": 300, "max_eta_minutes": 30, "spice": "spicy"}`.
2. LLM calls `search_restaurants(city="Bengaluru", veg_only=True, max_price=300, max_eta_minutes=30, min_spice=3)`.
3. Tool returns open Bengaluru kitchens with peanut-free vegetarian spicy dishes arriving in ≤30m (simulated ETA).
4. LLM calls `add_to_cart(dish_id=..., quantity=1)` → backend policy engine validates open status, veg diet, and peanut safety.
5. LLM calls `preview_order()` → backend creates `cnf_...` confirmation and returns itemized preview.
6. **Hard Confirmation Gate:** Even if the LLM tried to call `place_order` on Turn 1, `stream_agent_turn()` rejects it (`EXPLICIT_CONFIRMATION_REQUIRED`) because `preview_generated_this_turn` is `True` and `explicit_confirm` is `False`.
7. Genie streams the itemized preview card and asks: *"Would you like me to place this order?"*

**Turn 2 (Multi-turn edit):** *"Actually, make it Jain"* or *"Make it two"* or *"Swap for less spicy"*
- `_update_session_constraints()` tightens `active_constraints` (never weakening profile diet/allergens).
- Calling `add_to_cart` clears `state["pending_preview"]` and increments `cart.version`, automatically invalidating the old `confirmation_id` in PostgreSQL.
- Agent calls `preview_order()` again to generate a fresh confirmation ID.

**Turn 3 (Ambiguous reply):** *"maybe"*
- `is_explicit_order_confirmation("maybe")` returns `False` (`_AMBIGUOUS_OR_NEGATIVE_PATTERNS`). Any attempted `place_order` call is blocked by the hard code gate.

**Turn 4 (Explicit confirmation):** *"Yes, place the order"* (or clicking **Confirm & Place Order** in the UI)
- `is_explicit_order_confirmation()` returns `True` and `had_pending_preview` is `True`.
- If `total_amount <= 2000`, `place_order(confirmation_id=...)` executes atomically.
- If `total_amount > 2000`, the first `"yes"` sets `state["high_value_ack_asked"] = True` and blocks (`HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED`), requiring a second explicit confirmation before passing `high_value_confirmed=True` to `place_order`.

### 3. Clarification Policy
The system prompt instructs Genie to ask **one focused question** only when essential intent is genuinely missing (e.g., *"something nice"*, *"make it two"* with an empty cart, or an unknown restaurant name like *"Spice House 7"* in Intent #6), while acting proactively when constraints + profile suffice.

### 4. Verification Evidence
- `backend/tests/integration/test_agent_orchestrator.py` verifies all 5 orchestration & safety invariants deterministically (`5/5 PASS`).
- `backend/tests/integration/test_e2e_sse_and_lifecycle.py` verifies real SSE event streaming (`meta`, `tool_start`, `tool_end`, `cart_update`, `preview`, `token`, `done`) end-to-end (`1/1 PASS`).
- Live Gemini/Groq natural-language quality across the 40 intents is **NOT VERIFIED** yet pending API key configuration in `.env`.
