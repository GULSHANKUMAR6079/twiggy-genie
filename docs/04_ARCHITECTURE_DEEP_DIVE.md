# 04 — Architecture Deep Dive

## 1. Request Lifecycle: External MCP Client vs. Genie Web UI

Both entry points converge at `backend/app/mcp/tools.py` and `backend/app/services/commerce_service.py`:

### Path A: External MCP Client (`POST /mcp`)
1. `MCPBearerAuthMiddleware.__call__` intercepts the ASGI scope before FastMCP sees the request.
2. Allows `OPTIONS` preflight for browser-based MCP Inspector CORS.
3. Extracts `Authorization: Bearer <token>`, calls `authenticate_bearer_token(db, raw_token)` against `auth_tokens.token_hash = SHA-256(token)`.
4. Rewrites `scope["path"]` from `/mcp` (or `/mcp/`) to `/` so `FastMCP(streamable_http_path="/")` handles the request directly with **zero 307 redirects**.
5. Sets `current_mcp_user_id.set(uid)` and `user_id_ctx.set(uid)` in a `try/finally` block that always resets both `ContextVar` tokens.
6. FastMCP parses JSON-RPC (`initialize`, `tools/list`, `tools/call`), validates arguments against the generated Pydantic JSON Schema, executes the registered Python tool wrapper in `backend/app/mcp/server.py` → `exec_*` in `backend/app/mcp/tools.py` → `commerce_service.*`.

### Path B: Genie Web App (`POST /api/chat/conversations/{id}/messages/stream`)
1. FastAPI `get_current_user` dependency authenticates the same Bearer token and validates `conversation.user_id == user.id` **before** opening the SSE stream (so unauthorized callers receive HTTP `401`/`403` rather than a `200` stream).
2. `stream_agent_turn()` persists the user message, updates `Conversation.state_json` constraints, constructs the trusted system prompt from the DB `UserProfile`, and runs up to `MAX_AGENT_STEPS = 8` LLM-tool turns.
3. Each tool call executes `execute_mcp_tool(user.id, tool_name, arguments)` — which sets `current_mcp_user_id` and invokes the exact same `exec_*` function from `backend/app/mcp/tools.py` in a worker thread (`asyncio.to_thread`) so blocking SQLAlchemy I/O never stalls the ASGI event loop.
4. Real `tool_start`, `tool_end`, `cart_update`, `preview`, `order_placed`, `token`, and `done` SSE frames are yielded as operations finish.

## 2. Why `create_mcp_server()` Is Factory-Scoped per App

During integration testing, we discovered that `mcp==1.30.0`'s `StreamableHTTPSessionManager.run()` enforces a strict one-run-per-instance invariant (`RuntimeError: StreamableHTTPSessionManager .run() can only be called once per instance`). Instantiating `FastMCP` at module import time breaks multi-app test suites or ASGI reloads. Making `create_mcp_server()` a factory invoked inside `create_app()` gives each FastAPI app instance its own clean `FastMCP` and `StreamableHTTPSessionManager` managed by FastAPI's `lifespan` context manager.

## 3. State Management Strategy

| State Type | Where Stored | Why |
|---|---|---|
| User profile, diet, allergens, budget, addresses | `user_profiles`, `addresses` (DB) | Authoritative security policy inputs; persisted across devices & MCP sessions |
| Explicit vs inferred preferences | `user_preferences` (`source` column) | Clearly separates permanent user choices from inferred patterns |
| Active shopping cart | `carts` + `cart_items` (`version` int) | Single-restaurant atomic cart; `version` invalidates stale previews |
| Pending order confirmation | `order_confirmations` (DB) | Server-authoritative, expiring, single-use, snapshot-hashed |
| Multi-turn conversational state | `conversations` + `conversation_messages` + `state_json` | Preserves active session constraints (`max_total`, `max_eta_minutes`, `diet_override`), `pending_preview`, and `high_value_ack_asked` across HTTP requests and page reloads |
| Frontend session token | `sessionStorage` (`twiggy_genie_bearer_token`) | Scoped to browser tab session; cleared on Sign Out (`POST /api/auth/logout` revokes server-side) |

## 4. Database Portability & Dialect Discipline

`backend/app/db/base.py` defines `JSONType = JSON().with_variant(JSONB(), "postgresql")`, and `backend/app/db/session.py` normalizes `postgres://` and `postgresql://` URLs to `postgresql+psycopg://` (psycopg v3). On SQLite (local tests / fallback dev), foreign key enforcement is enabled on every connection via `PRAGMA foreign_keys=ON`, and `SessionLocal.configure(bind=engine)` allows tests to rebind engines cleanly without stale module imports. On PostgreSQL, `place_order` additionally applies `SELECT ... FOR UPDATE` row-level locking on `order_confirmations`.
