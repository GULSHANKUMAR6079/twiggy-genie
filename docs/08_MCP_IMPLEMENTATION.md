# 08 — Model Context Protocol (MCP) Implementation

## Simple Explanation

Before MCP, every AI app had to write custom integration code for every API. **MCP (Model Context Protocol)** is like USB-C for AI tools: a server advertises its tools and typed input/output schemas in a standard JSON-RPC format, and any compatible AI client (Claude Desktop, Cursor, MCP Inspector, or Genie) can discover and call those tools safely without custom glue code.

## Engineering Explanation

### 1. REST Endpoint vs. Python Function vs. MCP Tool vs. LLM Tool Call

- **Python Function** (`commerce_service.add_to_cart`): In-process domain logic taking a SQLAlchemy `Session` and authenticated `User`.
- **REST Endpoint** (`POST /api/cart/items`): HTTP/JSON resource route consumed by web/mobile browsers.
- **MCP Tool** (`add_to_cart` on `/mcp`): Protocol-standardized remote capability declared via JSON Schema (`tools/list`), invoked over JSON-RPC 2.0 (`tools/call`) on Streamable HTTP, authenticated via HTTP Bearer header, and returning structured content + `isError` flags.
- **LLM Tool Call**: A structured JSON proposal emitted by Gemini/Groq during inference (`FunctionCall(name="add_to_cart", args={...})`) that the host orchestrator must validate and execute against the MCP tool layer.

### 2. Streamable HTTP Transport & Protocol Lifecycle

Implemented in `backend/app/mcp/server.py` using the official `mcp==1.30.0` Python SDK (`FastMCP` + `StreamableHTTPSessionManager`):
1. **Transport**: Streamable HTTP mounted directly at `/mcp` (and `/mcp/`) inside FastAPI (`backend/app/main.py`) with `stateless_http=True` and `transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False)` for remote Render/Vercel/MCP Inspector compatibility without `307` redirects or `421` host-header rejections.
2. **Lifespan**: FastAPI's `@asynccontextmanager lifespan` runs `async with mcp_server.session_manager.run():` cleanly per app instance.
3. **Handshake & Discovery**: Clients send JSON-RPC `initialize` → `notifications/initialized` → `tools/list` → `tools/call` over `POST /mcp` with `Accept: application/json, text/event-stream` and `Authorization: Bearer <token>`.
4. **Authentication**: `MCPBearerAuthMiddleware` validates the Bearer token against `auth_tokens.token_hash` before FastMCP executes, returning HTTP `401` (`MISSING_TOKEN`, `INVALID_TOKEN`, `TOKEN_EXPIRED`, `TOKEN_REVOKED`) with `WWW-Authenticate: Bearer realm="twiggy-mcp"`. Valid requests bind `current_mcp_user_id` (`backend/app/mcp/context.py`) in a `ContextVar` reset in `finally:`.

See [docs/diagrams/mcp_tool_execution.mmd](diagrams/mcp_tool_execution.mmd).

### 3. The Exact 8 Registered MCP Tools

Verified by `test_mcp_protocol.py` (`assert tool_names == EXPECTED_EIGHT_TOOLS` using real `mcp.client.streamable_http.streamable_http_client`):

| # | Tool Name | Typed Inputs | Typed Output Schema | Validation & Errors | Source |
|---|---|---|---|---|---|
| 1 | `search_restaurants` | `city`, `cuisine`, `veg_only`, `jain_only`, `max_price`, `min_price`, `price_band`, `min_rating`, `max_eta_minutes`, `open_only`, `query`, `min_spice`, `max_spice`, `limit` | `SearchRestaurantsOutput` (includes `data_trust_notice`, `is_open`, simulated ETA, matching dishes) | Respects user diet & allergen profile; never fakes open status | `app/mcp/tools.py:exec_search_restaurants` |
| 2 | `get_menu` | `restaurant_id` (req), `veg_only`, `jain_only`, `max_price`, `min_spice`, `max_spice`, `query`, `compatible_only` | `GetMenuOutput` (restaurant + 25 dishes with compatibility reasons) | `RESTAURANT_NOT_FOUND` | `app/mcp/tools.py:exec_get_menu` |
| 3 | `add_to_cart` | `dish_id` (req), `quantity=1`, `action="add"\|"set"\|"remove"`, `replace_cart=False` | `CartOut` | `DISH_NOT_FOUND`, `RESTAURANT_CLOSED`, `DIET_VIOLATION`, `ALLERGEN_VIOLATION`, `ALLERGEN_METADATA_UNKNOWN`, `DIFFERENT_RESTAURANT_IN_CART`, `INVALID_QUANTITY` | `app/mcp/tools.py:exec_add_to_cart` |
| 4 | `view_cart` | *(none)* | `CartOut` | Isolated to authenticated user; authoritative Decimal totals & warnings | `app/mcp/tools.py:exec_view_cart` |
| 5 | `preview_order` | *(none)* | `OrderPreviewOut` | `EMPTY_CART`, `RESTAURANT_CLOSED`, `DIET_VIOLATION`, `ALLERGEN_VIOLATION`; sets `requires_high_value_reconfirm` if > ₹2,000 | `app/mcp/tools.py:exec_preview_order` |
| 6 | `place_order` | `confirmation_id` (req), `high_value_confirmed=False` | `OrderOut` | `CONFIRMATION_NOT_FOUND`, `CONFIRMATION_OWNERSHIP_MISMATCH`, `CONFIRMATION_ALREADY_USED`, `CONFIRMATION_EXPIRED`, `HIGH_VALUE_CONFIRMATION_REQUIRED`, `CART_MODIFIED_AFTER_PREVIEW` | `app/mcp/tools.py:exec_place_order` |
| 7 | `track_order` | `order_id` (req) | `OrderTrackOut` | `ORDER_NOT_FOUND`, `ORDER_OWNERSHIP_VIOLATION`; advances deterministic lifecycle | `app/mcp/tools.py:exec_track_order` |
| 8 | `cancel_order` | `order_id` (req), `reason=None` | `OrderOut` | `ORDER_NOT_FOUND`, `ORDER_OWNERSHIP_VIOLATION`, `ORDER_NOT_CANCELLABLE` | `app/mcp/tools.py:exec_cancel_order` |

### 4. Verified Protocol Evidence

`backend/tests/integration/test_mcp_protocol.py` starts a real `uvicorn` server on an ephemeral port and connects two isolated users via `mcp.client.streamable_http.streamable_http_client` + `mcp.ClientSession`:
- Confirms unauthenticated `/mcp` returns `401`.
- Confirms `session.initialize()` succeeds and `session.list_tools()` returns **exact 8 tools**.
- Runs all 8 tools end-to-end (`R001`, `D0001`), verifies `D0010` (peanut) returns `isError=True` with `ALLERGEN_VIOLATION`, verifies replay of `confirmation_id` returns `isError=True` with `CONFIRMATION_ALREADY_USED`, and verifies User B receives `ORDER_OWNERSHIP_VIOLATION` when attempting to track User A's order.
- Note: Interactive GUI verification in **MCP Inspector** (`npx @modelcontextprotocol/inspector`) is ready via the instructions in `README.md`; live GUI screenshot capture is currently `PENDING LIVE CAPTURE`.
