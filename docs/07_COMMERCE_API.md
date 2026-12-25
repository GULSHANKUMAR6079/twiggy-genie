# 07 — Commerce REST API

## Simple Explanation

The Commerce REST API is the standard HTTP interface that powers the Genie web app's Discover tab, Cart sidebar, Orders view, Profile editor, and Auth screens — and uses the exact same underlying service functions as the MCP server.

## Engineering Specification

All endpoints return consistent structured error payloads (`backend/app/core/errors.py`):
```json
{"error": {"code": "ALLERGEN_VIOLATION", "message": "...", "details": {...}}}
```

### Complete Implemented Endpoint Inventory

| Method | Path | Auth | Purpose | Source | Verified By |
|---|---|---|---|---|---|
| `GET` | `/health` | Public | Liveness probe (`{"status": "ok"}`) | `api/health.py` | `test_health_and_ready` |
| `GET` | `/ready` | Public | DB connectivity + dataset seed check (`120`, `3000`) | `api/health.py` | `test_health_and_ready` |
| `POST` | `/api/auth/signup` | Public | Register user, profile, city address, empty cart, Bearer token | `api/auth.py` | `test_signup_login_me_patch_and_logout` |
| `POST` | `/api/auth/login` | Public | Verify Argon2id password & issue Bearer token | `api/auth.py` | `test_signup_login_me_patch_and_logout` |
| `POST` | `/api/auth/logout` | Bearer | Revoke current Bearer token (`204`) | `api/auth.py` | `test_signup_login_me_patch_and_logout` |
| `POST` | `/api/eval/token` | Public | Provision fresh isolated eval user (`veg\|jain\|eggetarian\|nonveg`) & return `{"token": "..."}` | `api/auth.py` | `test_eval_token_supports_all_four_diets_and_fresh_users` |
| `GET` | `/api/users/me` | Bearer | Fetch user profile, diet, allergens, addresses, preferences | `api/auth.py` | `test_signup_login_me_patch_and_logout` |
| `PATCH` | `/api/users/me` | Bearer | Update name, diet, allergens, budget, city | `api/auth.py` | `test_signup_login_me_patch_and_logout` |
| `POST` | `/api/users/me/addresses` | Bearer | Add saved delivery address | `api/auth.py` | `auth_service.add_user_address` |
| `PUT` | `/api/users/me/preferences` | Bearer | Upsert explicit/inferred user preference | `api/auth.py` | `auth_service.upsert_user_preference` |
| `GET` | `/api/restaurants` | Bearer | Filter by `city`, `cuisine`, `veg_only`, `jain_only`, `min_price`, `max_price`, `price_band`, `min_rating`, `max_eta_minutes`, `open_only`, `query`, `min_spice`, `max_spice`, `respect_profile`, `limit` | `api/restaurants.py` | `test_restaurants_search_filters_and_menu` |
| `GET` | `/api/restaurants/{id}` | Bearer | Restaurant metadata + simulated ETA | `api/restaurants.py` | `commerce_service.get_restaurant` |
| `GET` | `/api/restaurants/{id}/menu` | Bearer | Full dish menu with `compatible_with_profile` & `incompatibility_reason` | `api/restaurants.py` | `test_restaurants_search_filters_and_menu` |
| `GET` | `/api/cart` | Bearer | Current user's cart with server totals, simulated ETA & warnings | `api/cart.py` | `test_sec_04_*` |
| `POST` | `/api/cart/items` | Bearer | Policy-checked dish add (ignores any client price) | `api/cart.py` | `test_sec_11..14_*` |
| `PATCH` | `/api/cart/items/{item_id}` | Bearer | Update quantity (or remove if `0`); owner-verified (`403` cross-user) | `api/cart.py` | `test_sec_04_*` |
| `DELETE` | `/api/cart/items/{item_id}` | Bearer | Remove single cart item; owner-verified | `api/cart.py` | `test_sec_04_*` |
| `DELETE` | `/api/cart` | Bearer | Clear cart & reset `restaurant_id` | `api/cart.py` | `commerce_service.clear_cart` |
| `GET` | `/api/orders` | Bearer | List user's orders (lazily advanced through simulated lifecycle) | `api/orders.py` | `commerce_service.list_orders` |
| `POST` | `/api/orders/preview` | Bearer | Revalidate all constraints & create expiring `cnf_` confirmation | `api/orders.py` | `test_sec_06..09_*`, `test_sec_15_*` |
| `POST` | `/api/orders/place` | Bearer | Atomically consume confirmation & create order (`high_value_confirmed` required if > ₹2,000) | `api/orders.py` | `test_sec_06..10_*`, `test_sec_15_*` |
| `GET` | `/api/orders/{order_id}` | Bearer | Owned order details + items + status events (`403` cross-user) | `api/orders.py` | `test_sec_05_*` |
| `GET` | `/api/orders/{order_id}/track` | Bearer | Advance lifecycle & return current status + event history | `api/orders.py` | `test_sec_19_and_20_*`, `test_e2e_sse_and_lifecycle` |
| `GET` | `/api/orders/{order_id}/track/stream` | Bearer | Live SSE stream pushing status updates until `DELIVERED`/`CANCELLED` | `api/orders.py` | Implemented; verified unit/REST tracking |
| `POST` | `/api/orders/{order_id}/cancel` | Bearer | Cancel eligible (`PLACED`/`ACCEPTED`) order; rejects `DELIVERED` (`409`) | `api/orders.py` | `test_sec_19_and_20_*`, `test_e2e_sse_and_lifecycle` |
| `GET/POST` | `/api/chat/conversations` | Bearer | List or create user-owned Genie conversations | `api/chat.py` | `test_conversation_ownership_isolation` |
| `GET` | `/api/chat/conversations/{id}` | Bearer | Load conversation messages, tool traces & previews (`403` cross-user) | `api/chat.py` | `test_e2e_sse_and_lifecycle` |
| `POST` | `/api/chat/conversations/{id}/messages` | Bearer | Synchronous Genie agent turn (JSON response) | `api/chat.py` | `test_conversation_ownership_isolation` |
| `POST` | `/api/chat/conversations/{id}/messages/stream` | Bearer | Streaming SSE Genie turn (`meta`, `tool_start`, `tool_end`, `cart_update`, `preview`, `order_placed`, `token`, `done`) | `api/chat.py` | `test_e2e_sse_and_lifecycle` |

### Simulated Delivery ETA Formula (`backend/app/services/eta.py`)

$$\text{ETA}_{\text{minutes}} = \text{prep\_minutes} + \text{handoff\_minutes} + \left\lceil \frac{d_{\text{haversine}}(\text{lat}_1, \text{lng}_1, \text{lat}_2, \text{lng}_2)}{v_{\text{avg}}} \times 60 \right\rceil$$

- Default parameters (`.env`): $v_{\text{avg}} = 20\text{ km/h}$, $\text{handoff\_minutes} = 5$.
- **Explicit Disclosure:** Every ETA payload returns `"simulated": true` and `"method": "haversine_straight_line"`. Twiggy Genie does not claim live road traffic or Google Maps routing.
