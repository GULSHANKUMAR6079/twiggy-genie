# Twiggy Genie — Full Customer-Journey Performance Audit

**Audit Date:** 2026-12-26
**Audit Type:** Read-Only End-to-End Performance Audit (**zero source code modifications**, zero production Neon/Render access, zero real orders, zero commits/pushes/deployments)
**Production Bundle Measured:** `frontend/dist` (`index-4chUjJ3F.js`: `266.7 kB` / `76.7 kB` gzip; `index-B8S5y45m.css`: `28.1 kB` / `5.7 kB` gzip) served over local HTTP/1.1 proxy (`127.0.0.1:4173`) → local FastAPI (`127.0.0.1:8000`) backed by an isolated scratch SQLite DB seeded with the official `120` restaurants / `3,000` dishes dataset (Alembic head `9c4e2a7f1b0d`).
**Network Emulation:** Headless Chrome DevTools Protocol (CDP) with **`250 ms` RTT**, `10 Mbps` down / `5 Mbps` up broadband emulation.
**Prior Optimization Baselines Incorporated (Not Duplicated):**
- [PERFORMANCE_AUDIT.md](PERFORMANCE_AUDIT.md) (40-intent Gemini 2.5 Flash telemetry & Groq `openai/gpt-oss-120b` comparison)
- [PERFORMANCE_PHASE1_REPORT.md](PERFORMANCE_PHASE1_REPORT.md) (DB round-trip reduction: `get_menu` dedup, `list_orders` N+1 fix, zero open DB connections during SSE)
- [PERFORMANCE_PHASE2_REPORT.md](PERFORMANCE_PHASE2_REPORT.md) (Lifespan-managed reusable `genai.Client` & `httpx.AsyncClient` — `client_init_ms = 0` after boot)
- [CART_PERFORMANCE_REPORT.md](CART_PERFORMANCE_REPORT.md) (Optimistic cart UI `9–19 ms`, 60s `auth_tokens.last_used_at` write throttle, PostgreSQL 16.16 `SELECT ... FOR UPDATE` cart serialization, `clearCart` causal draining)

---

## 1. Executive Summary — Where Latency Actually Lives Now

After Phases 1–2 and the optimistic cart/PostgreSQL concurrency work, **cart interactions are effectively instant (`p50 = 15.9 ms` at `250 ms` RTT)** and **backend read endpoints execute in `1–2` SQL queries with `0` commits**.

Live Chrome measurement across all six customer journeys under `250 ms` RTT exposes **six clear remaining bottlenecks** — led by a massive gap between Genie Assistant (`10.9s` live turn, `10.66s` TTFT) and every other flow (`16–551 ms`), plus a **severe HTTP/1.1 connection-starvation and event-loop-blocking defect on the Orders page** when a customer has multiple active orders:

| Flow | Measured Action → Visible (`250 ms` RTT) | API Duration (`250 ms` RTT) | Network Calls | Backend SQL / Commits | CLS / Long Tasks | Overall Health |
|---|---:|---:|---:|---:|---|---|
| **1. Startup (Returning `/` Chat)** | **`p50 = 2,409 ms`**, `p95 = 3,017 ms` (`FCP p50 = 1,576 ms`) | 3 serial stages (`279 + 297 + 281 ms`) | `12` (`5` API + `7` assets) | `9` SQL / `0` commits | `CLS = 0`, `0` LT | **SLOW** (4-stage serial waterfall) |
| **1b. Startup (Direct `/#discover`)** | Shell `p50 = 1,656 ms`; **Cards `p50 = 1,969 ms`** | 4 serial stages (`257 + 295 + 279 + 294 ms`) | `13` (`6` API + `7` assets) | `11` SQL / `0` commits | `CLS = 0` | **SLOW** (Discover waits for unused Chat conv!) |
| **2. Discovery (Tab / Filter / Search)** | Tab revisit **`p50 = 326.3 ms`** (`p95 = 335.7 ms`); All Cities **`406.7 ms`**; Search **`319.8 ms`** | `277–375 ms` (`40.5–94.5 KB` JSON!) | `1` (or `2` uncancelled on rapid filter) | `2` SQL / `0` commits (`100.9 ms` SQLite CPU on All Cities!) | `CLS = 0` | **SUBOPTIMAL** (`5/5` redundant refetches, `78%` dead JSON bytes) |
| **3. Menu Experience** | Open menu **`p50 = 287.4 ms`** (`p95 = 305.8 ms`); Optimistic `+ Add`/`+` **`p50 = 15.9 ms`** (`p95 = 17.2 ms`) | Menu `p50 = 276.0 ms` (`9.5 KB`) | `1` per open (**`5/5` refetched on same restaurant**) | `2` SQL / `0` commits | **`CLS = 0.09218`** (near `0.10` warning!) | **MIXED** (Cart qty instant; repeat menu uncached + high CLS) |
| **4. Genie Assistant (Live Gemini 2.5 Flash)** | User bubble `297.2 ms`; First tool trace **`8,366 ms`**; **TTFT `10,662 ms`**; Settled **`10,933 ms`** *(40-intent avg `10,775 ms`, `p95 = 24,666 ms`)* | `POST /conversations` `278.5 ms` → SSE `10,382 ms` → **4 redundant GETs `261 ms`** | **`6` calls** for 1 read-only question! | `2` + tool SQL + `8` post-stream SQL | `6` `scrollIntoView` calls | **CRITICAL BOTTLENECK** (`97.5%` TTFT, `139:1` token bloat) |
| **5. Checkout (Preview & Place)** | Preview **`p50 = 284.6 ms`** (`p95 = 286.5 ms`); **Place Order `551.3 ms`** | Preview `p50 = 267.4 ms`; Place `283.9 ms` → `GET cart` + `GET orders` `270.2 ms` | Preview `1`; **Place `3`** (2 serial RTTs) | Preview `3` SQL/`1` commit; **Place `15` SQL** (`16` PG) / `1` commit | `CLS = 0` | **MODERATE** (2 accidental lazy-loads + serial post-place reload) |
| **6. Orders (2 active vs 8 active)** | Initial render `33.7–51.9 ms`; **2 active:** `2` SSE + **`2` redundant `GET /api/orders`** (`264–538 ms`); **8 active:** **HTTP/1.1 6-socket starvation — `Refresh` freezes (`timeout`)!** | `255–276 ms` SSE TTFB; `282.6 ms` refresh (2 orders) vs **hung** (8 orders) | `N` SSE streams + `N` redundant `GET /api/orders` on mount | **Every `2.0s` × `N` orders:** sync `SessionLocal()` + `2` SQL on `async def` event loop! | `CLS = 0` | **HIGH RELIABILITY RISK** (connection exhaustion & event-loop blocking) |

---

## 2. Detailed Flow-by-Flow Measurements & Code Evidence

### Flow 1 — Application Startup
**Measured at `250 ms` RTT (production bundle `frontend/dist`, returning user with 5 conversations, 3 orders, 1 cart item):**
- **Cold unauthenticated load (`AuthView`):** `7` requests: `/` (`0.9 KB`), `index-4chUjJ3F.js` (`266.8 KB`, `509.3 ms`), `index-B8S5y45m.css` (`28.2 KB`, `307.9 ms`), `/favicon.ico` (`281.4 ms`), plus external **render-blocking Google Fonts CSS** (`fonts.googleapis.com`, **`6,142.7 ms`** on cold TLS + `2` `.woff2` files at `1,320 ms` and `1,384 ms`).
- **Returning authenticated user landing on `/` (`n = 5`):**
  - `FCP`: `p50 = 1,576 ms`, `p95 = 2,144 ms`, `min = 804 ms`
  - **Time to Interactive App Shell:** `p50 = 2,409 ms`, `p95 = 3,017 ms`, `avg = 2,251.4 ms` (`max_cls = 0`, `0` long tasks, `12` requests, `315.5 KB` total)
  - **Exact measured API waterfall (3 strictly sequential stages blocking `setAuthChecking(false)`):**
    1. `t = 2,113 ms`: `GET /api/users/me` (`279.2 ms`, `1` SQL, `0.5 KB`)
    2. `t = 2,394 ms`: `Promise.all([GET /api/cart (278.5 ms), GET /api/orders (296.7 ms), GET /api/chat/conversations (278.2 ms)])`
    3. `t = 2,691 ms`: `GET /api/chat/conversations/{latest_id}` (`281.0 ms`, `2` SQL, `2.3 KB`) → **only now** does `App.tsx:161` execute `setAuthChecking(false)` and replace `"Restoring your Twiggy Genie session…"` with the UI!
- **Returning authenticated user landing directly on `/#discover` (`n = 3`):**
  - Shell interactive: `p50 = 1,656 ms`, `p95 = 1,671 ms`
  - **Restaurant cards visible:** `p50 = 1,969 ms`, `p95 = 1,990 ms`
  - Exact waterfall: `GET /api/users/me` (`799 ms`) → `Promise.all([cart, orders, conversations])` (`1,058 ms`) → `GET /api/chat/conversations/{id}` (`1,354 ms`) → **only at `t = 1,639 ms`** does `DiscoverView` mount and fire `GET /api/restaurants` (`294.4 ms`, `41.8 KB`)!
- **Root causes (`file:line`):**
  - `frontend/src/App.tsx:138-165` (`bootstrapSession`): awaits `api.getMe(tok)` *before* launching `refreshCart`, `refreshOrders`, `refreshConversations` (even though all 4 only require `tok` from `sessionStorage`!), and awaits `openConversation(tok, convs[0].id)` before `setAuthChecking(false)` regardless of active route (`#discover`, `#cart`, `#orders`, `#profile`).
  - `frontend/index.html:10-13`: synchronous render-blocking `<link rel="stylesheet" href="https://fonts.googleapis.com/...">` in `<head>`.
  - `backend/app/agent/orchestrator.py:302-309` (`list_conversations`): uses `joinedload(Conversation.messages)` solely to compute `len(c.messages)` in `backend/app/api/chat.py:48`, hydrating every historical message and JSONB trace blob into Python on every startup and every chat turn (`p95 = 63.75 ms` even with only 5 conversations × 6 messages).

---

### Flow 2 — Restaurant Discovery
**Measured at `250 ms` RTT + backend profiler (`n = 10` backend, `n = 5` browser):**
- **Tab revisit `Cart → Discover` (`n = 5`):** `p50 = 326.3 ms`, `p95 = 335.7 ms`, API `p50 = 307.9 ms` (`41.8 KB`). **`5 / 5` revisits triggered a full redundant network refetch** and skeleton flash because `App.tsx:585` conditionally unmounts `<DiscoverView>` whenever `tab !== 'discover'`.
- **Filter & search latencies (`250 ms` RTT):**
  - Cuisine (`South Indian`): `301.7 ms` (`API: 277.9 ms`, `4.6 KB`, `2` SQL)
  - Search (`"dosa"`): `319.8 ms` (`API: 277.3 ms`, `11.6 KB`, `2` SQL)
  - **`All Cities` (open only, `limit=40`):** **`406.7 ms`** (`API: 375.4 ms`, **`91.4 KB`**, `2` SQL — backend alone took **`p50 = 100.85 ms`, `p95 = 170.61 ms` on local SQLite** hydrating all 120 restaurants / 3,000 dishes in Python!).
- **Massive dead payload waste measured in `GET /api/restaurants`:**
  - `DiscoverView.tsx` **never reads `restaurant.matching_dishes`**, yet `commerce_service.py:293` serializes up to 5 full 14-field `DishOut` objects per restaurant:
    - Bengaluru Veg (`18` restaurants, `90` unused `matching_dishes`): **`34,928` of `45,204` bytes wasted (`77.3%` dead payload!)**
    - All Cities Open (`40` restaurants, `200` unused `matching_dishes`): **`82,285` of `105,072` bytes wasted (`78.3%` dead payload!)**
- **Missing request cancellation (`DiscoverView.tsx:252-274`):** Changing two filters in quick succession (`filter_all_cities_open`) dispatched **2 overlapping `GET /api/restaurants` requests `0.1 ms` apart** (`41.8 KB` + `91.4 KB`) with no `AbortController`, risking out-of-order stale UI overwrites.

---

### Flow 3 — Menu Experience
**Measured at `250 ms` RTT (`n = 5`):**
- **Open restaurant menu (`R001`, `25` dishes):** `p50 = 287.4 ms`, `p95 = 305.8 ms`, API `p50 = 276.0 ms` (`9.5 KB`, `2` SQL, `0` commits).
- **Repeat opens of the exact same restaurant:** **`5 / 5` opens triggered a full `GET /api/restaurants/R001/menu` refetch** with a blank `"Loading menu…"` state (`DiscoverView.tsx:281-289` has no in-memory menu cache).
- **Layout shift (`CLS = 0.09218`):** Opening `RestaurantMenuModal` initially renders a tiny `~96 px` centered `"Loading menu…"` card (`DiscoverView.tsx:56`), then expands abruptly to `85vh` (`532` DOM nodes) `287 ms` later when dishes arrive — generating a **`0.09218` CLS** (barely under Google's `0.10` "Needs Improvement" cutoff).
- **Images & rendering:** `0` `<img>` tags (lightweight vector icons + badges), `532` DOM nodes, `0` long tasks.
- **Quantity controls & cart sync (`+ Add` and `4× +` at `250 ms` RTT):** **`p50 = 15.9 ms`, `p95 = 17.2 ms`, `min = 6.8 ms`** (optimistic coordinator already verified and instant!).

---

### Flow 4 — Genie Assistant
**Measured live in Chrome (`250 ms` RTT, real Gemini 2.5 Flash, single read-only query `"Show me top rated South Indian veg restaurants in Bengaluru"`) + historical 40-intent & Groq baselines:**
- **Live Chrome end-to-end timeline (`6` network requests total for 1 read-only prompt!):**
  1. `t = 27.4 ms`: `POST /api/chat/conversations` (`278.5 ms`) — blocks **even rendering the user's own optimistic message bubble** until `t = 297.2 ms` (`App.tsx:261-275`)!
  2. `t = 307.3 ms`: `POST /api/chat/conversations/{id}/messages/stream` (`TTFB = 295.0 ms`, **total SSE stream = `10,382.3 ms`**):
     - `first_tool_trace_ms = 8,366.0 ms` — **8.06 seconds** waiting for Gemini 2.5 Flash Step 1 (`search_restaurants` decision, carrying `11.7 KB / ~2,916 tokens` of prompt+schemas + uncapped dynamic thinking tokens!).
     - **`first_streamed_token_ms (TTFT) = 10,662.1 ms`** (`97.5%` of total turn time!) — **2.3 seconds** for Step 2 (`24.7 KB / ~6,182 tokens` of `search_restaurants` JSON prefill + full non-streaming text generation), followed by fake 48-char chunks dumped in `< 28 ms` (`orchestrator.py:905-908`)!
  3. `t = 10,690.2 ms`: **Post-stream 4-REST reload storm** (`App.tsx:355-360` unconditionally calls `Promise.all([GET conversation, GET conversations, GET cart, GET orders])` = `4` extra requests, `+261.1 ms`, `8` extra backend SQL queries — even though SSE `done` already sent `assistant_message`, `traces`, `cart`, `preview`, and `order`!).
  4. `turn_settled_in_ui_ms = 10,933.0 ms`; `scrollIntoView({ behavior: 'smooth' })` fired `6` times (`ChatView.tsx:62-64` runs on every 48-char chunk state update).
- **Historical 40-intent Gemini 2.5 Flash & Groq baselines (`PERFORMANCE_AUDIT.md`, `evals/results/latest.json`, `GROQ_MODEL_COMPARISON.md`):**
  - 40 official intents (local SQLite): `avg = 10,775 ms`, `p50 = 8,000 ms`, `p95 = 24,666 ms`, `p99 = 34,527 ms`, `max = 40,070 ms`.
  - **Input token bloat (`139:1` input-to-output ratio):** `23,081` avg input tokens/turn (`p95 = 56,688`, `max = 67,898`) vs `166` avg output tokens.
  - **Redundant search loops:** `search_restaurants` is `64.7%` (`75/116`) of all tool calls; `32.5%` (`13/40`) of intents called `search_restaurants` `2–8` times (driving `21–40s` tail spikes on unavailable categories/cities and causing `46.7%` HTTP 429s on Groq's `8,000 TPM` tier).
  - **Sequential multi-tool execution (`orchestrator.py:725-866`):** `for tc in resp.tool_calls:` executes independent read-only tools sequentially; `place_order` also runs an extra sequential `view_cart` MCP tool call (`orchestrator.py:854-861`) solely to emit an empty cart!
  - **LLM provider init:** Already fixed in Phase 2 (`client_init_ms = 0.0 ms` after lifespan startup warmup).

---

### Flow 5 — Checkout
**Measured at `250 ms` RTT + backend profiler (`n = 5`):**
- **Preview Order (`POST /api/orders/preview`):**
  - Click → `OrderPreviewCard` visible: `p50 = 284.6 ms`, `p95 = 286.5 ms` (`API p50 = 267.4 ms`, `3` SQL, `1` commit, `0.9 KB`). Clean and fast.
- **Place Order (`POST /api/orders/place`):**
  - Click → cart cleared & confirmed: **`551.3 ms`** (**2 full sequential RTTs!**):
    1. `POST /api/orders/place`: `283.9 ms` (`1.5 KB`)
    2. `Promise.all([GET /api/cart (258.8 ms), GET /api/orders (270.2 ms)])` (`App.tsx:394`) — redundant because `POST /api/orders/place` already returns the complete `OrderOut` and guarantees the cart is now empty!
  - **Backend SQL inefficiency (`15` SQL statements on SQLite; `16` on PostgreSQL with `FOR UPDATE`!):**
    - `commerce_service.py:905-935`: after `_insert_order_with_unique_number()` calls `db.flush()` inside a `SAVEPOINT`, `order.items.append(...)` and `order.events.append(...)` trigger **2 unnecessary SQLAlchemy lazy-load `SELECT`s** (`SELECT order_items...` and `SELECT order_status_events...`) on a brand-new `Order` with 0 rows!
    - Plus `_insert_order_with_unique_number()` executes a redundant pre-check `SELECT orders.id FROM orders WHERE order_number = ?` before the `SAVEPOINT` + `INSERT` + `RELEASE SAVEPOINT` (already guarded by `uq_orders_order_number`). On Render ↔ Neon (`150 ms` RTT), those 3–4 avoidable round trips add **`~450–600 ms`** to every checkout!
- **Correctness checks:** Duplicate submission guard (`inFlightConfirmationsRef` in `App.tsx:383`) and in-flight optimistic cart protection (`disabled={previewBusy || syncing}` in `CartPanel.tsx:318`) are both intact and verified.

---

### Flow 6 — Orders
**Measured at `250 ms` RTT (both `2` active orders and `8` active orders):**
- **Initial page render:** Fast (`33.7 ms` for 2 cards; `p50 = 51.9 ms` for 9 cards; `CLS = 0`) because `orders` are preloaded in `App.tsx`.
- **CRITICAL DEFECT A — Per-Order SSE Fan-Out Causes HTTP/1.1 6-Socket Starvation & UI Freeze:**
  - `OrdersView.tsx:565` opens **1 dedicated long-lived SSE stream (`GET /api/orders/{ref}/track/stream`) per active order**.
  - **Measured with `8` active orders:** Streams `1–6` consumed all **6 Chrome HTTP/1.1 per-origin connections** (`status: 200`); streams `7–8` (`TG-33078`, `TG-71511`) starved at `status: null`; all `6` triggered `GET /api/orders` calls starved at `status: null`; and clicking **`Refresh` hung past the 8-second timeout (`manual_refresh_ms: -1`)**!
- **CRITICAL DEFECT B — Synchronous DB Polling Every `2.0s` Directly on FastAPI's `async def` Event Loop:**
  - `backend/app/api/orders.py:85-108` (`stream_order_tracking`) is `async def`, yet runs synchronous `with SessionLocal() as session: load_user_full(...); track_order(...)` directly on the event loop **every `2.0` seconds for up to 10 minutes (`300` loops) per active order**!
  - Even with HTTP/2 in production (Vercel → Render), `K` active orders execute **`K × 30` synchronous Neon DB query bursts per minute**, blocking FastAPI's single uvicorn event loop on every poll tick and preventing Neon scale-to-zero!
- **DEFECT C — Immediate `N×` Redundant `GET /api/orders` Storm on Mount:**
  - `OrdersView.tsx:555-562` invokes `void onRefreshRef.current()` (`GET /api/orders`) on **every** SSE `status` event — including the initial snapshot emitted immediately on connect!
  - Measured with `2` active orders: opening Orders fired `2` SSE streams + **`2` simultaneous duplicate `GET /api/orders` calls (`264.2 ms` and `537.8 ms`)** within `277 ms` of mount.
  - Also, `activeOrderRefsKey` (`OrdersView.tsx:517-520`) tears down and reconnects ALL remaining active streams whenever any one order reaches `DELIVERED`.

---

## 3. Ranked Bottlenecks by Customer Impact

| Rank | Bottleneck & Root Cause (`file:line`) | Customer Impact (Measured) | Recommended Optimization | Expected Benefit | Regression Risk | Safe Before Submission? |
|---:|---|---|---|---|---|---|
| **1** | **Genie Assistant LLM Latency, Token Bloat & Fake Streaming** (`orchestrator.py:725-908`, `llm_provider.py`, `prompts.py`, `App.tsx:261-360`) | **`10.9s` live turn** (`p50 = 8.0s`, `p95 = 24.7s`), **`10.66s` TTFT (`97.5%`)**, `297 ms` user-bubble delay, `23k` avg input tok (`139:1`), `4–8` step search loops, `6` network calls/turn | **(a)** Compact LLM-only tool payloads (strip unused fields in `frame_untrusted_tool_output`, return available cities/cuisines on 0 results) **(b)** Bound Gemini 2.5 Flash `thinking_budget` + enable true async token streaming on final synthesis **(c)** Render optimistic user bubble before `createConversation` & hydrate from SSE `done` instead of 4 post-stream REST calls | **TTFT `10.7s → ~2–3.5s` (−65–75%)**; avg turn **`10.8s → ~3.5–5s`**; input tokens **−55–70%**; eliminates Groq `8,000 TPM` 429s & 4 redundant REST calls | **Low–Medium** (must keep `/mcp` schemas untouched, keep all backend safety gates, and only stream final text when no tool calls are emitted) | **YES — Highest ROI** (Phase A: payload compaction + thinking budget + remove 4-REST fan-out is very low risk; Phase B: true token streaming is medium) |
| **2** | **Orders Per-Order SSE Starvation, Event-Loop Blocking & Mount `N×` `GET /api/orders` Storm** (`orders.py:85-108`, `OrdersView.tsx:517-575`) | **Complete UI/Refresh freeze at ≥6 active orders** on HTTP/1.1; **`N` duplicate `GET /api/orders`** on mount; **blocks uvicorn event loop** every `2.0s × N` orders | **(a)** Replace `N` per-order streams with **1 multiplexed `/api/orders/track/stream`** (or lightweight visibility-aware polling every `5–10s` backed by `list_orders`) **(b)** Offload DB reads inside SSE via `asyncio.to_thread` **(c)** Only call `onRefresh()` when `status` or `events.length` actually changed (not on initial snapshot) | Eliminates **100% of 6-socket starvation freezes**, eliminates **`N` mount-time `GET /api/orders`**, cuts background Neon queries by **75–90%**, unblocks FastAPI event loop | **Low** (additive endpoint or simple frontend status-diff check + `asyncio.to_thread` wrap) | **YES — Strongly Recommended** (critical reliability + backend stability fix!) |
| **3** | **Startup 4-to-5 Stage Sequential Auth/Bootstrap Waterfall + Render-Blocking Google Fonts** (`App.tsx:138-165`, `index.html:10-13`, `orchestrator.py:302-309`) | **`p50 = 2,409 ms` (`p95 = 3,017 ms`)** blank loading screen on `/`; **`1,969 ms`** to cards on `/#discover`; `6.1s` cold Google Fonts TLS | **(a)** Run `getMe`, `getCart`, `listOrders`, `listConversations` in **1 parallel wave** (`Promise.all`) **(b)** Unlock UI (`setAuthChecking(false)`) as soon as `getMe` resolves; hydrate latest conversation non-blockingly only on `#chat` **(c)** Make Google Fonts non-render-blocking (`media="print" onload=...` or `font-display: swap` async) **(d)** Use `COUNT` subquery in `list_conversations` instead of `joinedload(messages)` | Startup interactive **`2,409 ms → ~850–1,100 ms` (−55–65%)**; direct `/#discover` cards **`1,969 ms → ~1,100 ms` (−44%)**; eliminates 2 serial RTTs | **Very Low** (zero API schema changes; preserves 401 token invalidation cleanly) | **YES — Quick Win** (~30 lines in `App.tsx` + `orchestrator.py`) |
| **4** | **Discover Unmount-Refetch, `78%` Dead `matching_dishes` JSON, Uncached Menu & `0.092` Modal CLS** (`DiscoverView.tsx`, `App.tsx:585`, `commerce_service.py:193-298`) | **`326 ms`** skeleton wait on every tab revisit (`5/5`); **`287 ms`** wait on every repeat menu open (`5/5`); **`77–78%` wasted wire bytes** (`94.5 KB` All Cities); **`CLS = 0.092`** | **(a)** Add lightweight query/menu cache (Map with 60s TTL + `AbortController`) or preserve Discover state across tab switches **(b)** Add optional `include_dishes=false` query param for `DiscoverView` (`-78%` payload & skips serializing 200 unused `DishOut`s) **(c)** Give `RestaurantMenuModal` skeleton a fixed `min-h-[60vh]` container to eliminate CLS | Tab revisit **`326 ms → < 16 ms` (−95%)**; repeat menu open **`287 ms → < 16 ms` (−94%)**; Discover payload **`-78%`**; **`CLS 0.092 → 0.00`** | **Very Low** (keeps full `matching_dishes` default for MCP & existing REST callers) | **YES — Quick Win** (minimal, isolated frontend + optional query param) |
| **5** | **Checkout `place_order` 15–16 SQL Statements (2 Lazy-Loads) & Serial Post-Place Reload** (`commerce_service.py:890-945`, `App.tsx:394`) | **`551.3 ms`** confirmation wait (`2` serial RTTs); `15–16` sequential SQL statements (~`2.4s` on Render ↔ Neon) | **(a)** Call `set_committed_value(order, "items", [])` & `set_committed_value(order, "events", [])` before appending (eliminates 2 lazy-load `SELECT`s) and skip pre-check `SELECT` before `SAVEPOINT` **(b)** Update `orders` state directly from `POST /api/orders/place` response + clear cart locally via coordinator instead of blocking on `Promise.all([refreshCart, refreshOrders])` | Checkout confirmation **`551 ms → ~280 ms` (−49%)** at `250 ms` RTT; saves **3–4 Neon RTTs (`-450 to -600 ms`)** on Render ↔ Neon | **Low** (strictly preserves confirmation lock, unique order number SAVEPOINT retry, and transaction atomicity) | **YES — Quick Win** (~15 lines, zero behavioral change) |
| **6** | **Smooth-Scroll Layout Thrashing During Streaming (`ChatView.tsx:62-64`)** | `scrollIntoView({ behavior: 'smooth' })` re-triggered on every SSE token chunk | Use `behavior: 'auto'` during `isStreaming` and `'smooth'` only on new message count | Eliminates continuous layout/scroll-animation restarts during true token streaming | **Trivial** | **YES** (1-line change alongside Genie streaming) |

---

## 4. What Can Be Safely Done Before Hackathon Submission

**Safe, High-Impact Pre-Submission Tier (Zero Schema Migrations, Zero Frozen-Audit Risk):**
1. **Genie Assistant Latency & Token Optimization** (payload compaction in LLM framing + Gemini `thinking_budget` tuning + true token streaming + removing the 4-REST post-stream fan-out & serial pre-bubble `createConversation`).
2. **Orders SSE Event-Loop Offload + Stop Initial Duplicate `GET /api/orders` + Cap/Multiplex Active Streams** (prevents live demo freezes when placing multiple test orders!).
3. **Startup Waterfall Parallelization** (`Promise.all` for `getMe`/`cart`/`orders`/`conversations`, non-blocking conversation load, `COUNT` query in `list_conversations`).
4. **Discover/Menu Client Cache + `AbortController` + `include_dishes=false` + Menu Modal `min-h` CLS Fix**.
5. **`place_order` Lazy-Load Elimination + Instant State Reconciliation from `OrderOut`**.

**Defer Until Post-Submission:**
- Rewriting `search_restaurants` Python filtering into complex SQL/JSONB `EXISTS` pushdown (higher regression risk against allergen/Jain/diet edge cases in `policy_engine.py`, whereas `include_dishes=false` + client caching already removes 78% of wire overhead and 95% of tab-revisit latency safely).
- Cross-tab BroadcastChannel/WebSocket cart sync.

---

## 5. Single Highest-Impact Next Optimization

### **Optimize the Genie Assistant Critical Path (LLM Payload Compaction + Gemini Thinking-Budget / True Token Streaming + Eliminate Pre/Post-Stream REST Waterfalls)**

- **Why this single area dominates everything else:** Every non-AI interaction in Twiggy Genie now responds in **`15–550 ms`** at `250 ms` RTT, whereas a **single read-only Genie Assistant turn takes `10,933 ms` live (`TTFT = 10,662 ms` = `97.5%` of total wait; 40-intent `p95 = 24,666 ms`, `max = 40,070 ms`)** — **`20× to 600×` slower** than the rest of the application, while burning **`23,081` average input tokens per turn** (`139:1` input-to-output ratio) and triggering `46.7%` HTTP 429s on Groq's `8,000 TPM` fallback tier.
- **Expected measurable win:**
  - **TTFT:** `~10.7s → ~2.0–3.5s` (**−65% to −80% perceived latency**)
  - **Total turn latency:** `~10.8s avg → ~3.5–5.0s` (and eliminating `22–40s` missing-category search loops)
  - **Input tokens per turn:** `~23,081 → ~7,000–9,000` (**−60% to −70%**, unlocking reliable Groq fallback without immediate `8,000 TPM` exhaustion)
  - **Network calls per turn:** `6 → 1` (instant `< 16 ms` user bubble + zero post-stream 4-REST fan-out)
- **Safety guarantee:** All `/mcp` tool schemas, backend policy guardrails (`policy_engine.py`), and server-enforced preview/confirmation workflows remain **100% untouched**.
