# 03 — System Architecture

## Simple Explanation

Think of Twiggy Genie like a well-run restaurant kitchen with two front doors:
- **Door 1 (Genie Web App):** A friendly waiter (the AI agent) talks to the customer, listens to their cravings, and sends orders into the kitchen.
- **Door 2 (External MCP Clients):** Third-party assistants (Claude Desktop, Cursor, MCP Inspector) connect directly to the kitchen window using the standardized MCP protocol.

Both doors go to the **exact same kitchen counter** (the Commerce Service + Policy Engine). Even if a waiter gets confused or someone slips a fake note onto a menu card (prompt injection), the kitchen staff independently checks the customer's allergy chart, verifies the restaurant is open, recalculates the exact bill, and refuses to cook unless the customer signed a fresh, single-use confirmation ticket.

## Engineering Explanation

### 1. Why a Modular Monolith (No Microservices)
Splitting authentication, restaurant catalog, cart, order confirmation, and MCP into separate network microservices would add distributed-transaction complexity (2PC / Sagas), extra network hops, and free-tier deployment fragility with zero scaling benefit at assessment scale. Inside one FastAPI ASGI process (`backend/app/main.py`):
- `commerce_service.py` executes confirmation validation, atomic confirmation consumption, order insertion, and cart clearing inside **one ACID database transaction**.
- External MCP clients hit `/mcp` (Streamable HTTP) and REST clients hit `/api/*` on the same service, sharing connection pools, logging middleware, and domain logic.

### 2. Architecture Diagram

See [docs/diagrams/system_architecture.mmd](diagrams/system_architecture.mmd).

### 3. Component Boundaries, Dependencies & Failure Modes

| Component | Inputs | Outputs | Dependencies | Failure Modes & Handling | Security Boundary |
|---|---|---|---|---|---|
| **Genie React Frontend** (`frontend/src/`) | User clicks, chat messages, session Bearer token | REST calls + SSE stream consumption (`cartUi.ts`, `previewSync.ts`) | Browser `fetch`, FastAPI `/api/*` | Backend unreachable → clear error banners; SSE drop → AbortController cleanup, partial stream never treated as order confirm | Holds only current session Bearer token in `sessionStorage`; never holds LLM API keys or DB credentials |
| **FastAPI HTTP Shell** (`backend/app/main.py`) | HTTP/SSE requests | JSON responses, SSE streams, `X-Request-Id` | Starlette, CORS, routers, `mcp_server.session_manager` | Unhandled `AppError` → structured JSON `{"error": {"code", "message", "details"}}` | Enforces Bearer auth on all `/api/*` (except `/health`, `/ready`, `/api/auth/signup`, `/api/auth/login`, `/api/eval/token`) |
| **MCP Streamable HTTP Endpoint** (`backend/app/mcp/server.py`) | JSON-RPC over HTTP (`POST`/`GET`/`DELETE /mcp`) + Bearer token | Typed MCP `CallToolResult` / SSE stream | `mcp==1.30.0`, `auth_service`, `mcp/tools.py` | Missing/invalid/expired token → HTTP `401` before reaching FastMCP; domain errors → `isError=True` JSON payload | `MCPBearerAuthMiddleware` binds verified `user_id` into `ContextVar`; tools accept zero `user_id` args |
| **Genie Agent Orchestrator** (`backend/app/agent/orchestrator.py`) | Authenticated `User`, `Conversation`, user text | SSE events (`tool_start`, `tool_end`, `cart_update`, `preview`, `order_placed`, `token`, `done`) | `FallbackLLMProvider` (Gemini → Groq `openai/gpt-oss-120b`), `tool_executor.py`, `prompts.py`, SQLAlchemy | LLM 429/timeout/5xx → deadline-aware bounded retry + cross-provider failover, then structured `503`/`504 LLM_PROVIDER_ERROR`; rogue `place_order` → hard-blocked by code gate | Treats LLM outputs and catalog descriptions as untrusted |
| **Shared Commerce Service** (`backend/app/services/commerce_service.py`) | Authenticated `User`, validated params, `Session` | Pydantic schemas (`CartOut`, `OrderPreviewOut`, `OrderOut`, etc.) | `policy_engine`, `eta`, `lifecycle`, SQLAlchemy ORM | Concurrent `place_order` → conditional `UPDATE` `rowcount != 1` rolls back with `409 Conflict` | Authoritative source of truth for pricing, ownership, snapshots, and state transitions |
| **Centralized Policy Engine** (`backend/app/services/policy_engine.py`) | `UserProfile`, `Restaurant`, `Dish`, `Decimal` total | `None` (pass) or `PolicyViolationError` / `BudgetEvaluation` | `constants.py`, `config.py` | Ambiguous/missing metadata → conservative fail-closed rejection | Pure deterministic Python; zero LLM involvement |

### 4. Actual Verified Request / Response Example

**Request (`POST /api/eval/token`):**
```json
{"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500}
```
**Response (`201 Created`):**
```json
{"token": "tg_<43-char-urlsafe-random>"}
```

**Request (`POST /api/cart/items` with peanut dish `D0010`):**
```json
{"dish_id": "D0010", "quantity": 1}
```
**Response (`422 Unprocessable Entity`):**
```json
{
  "error": {
    "code": "ALLERGEN_VIOLATION",
    "message": "Dish 'Lemon Rice (Regular)' (D0010) contains allergen(s) peanut, which conflict with your allergy profile.",
    "details": {
      "dish_id": "D0010",
      "dish_name": "Lemon Rice (Regular)",
      "matched_allergens": ["peanut"],
      "detection_sources": {"peanut": ["metadata"]}
    }
  }
}
```
