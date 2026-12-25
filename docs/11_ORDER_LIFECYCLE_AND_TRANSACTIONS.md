# 11 — Order Lifecycle Simulator & Transaction Safety

## Simple Explanation

Two things can go terribly wrong in food ordering:
1. **Double ordering:** A user clicks "Confirm" twice or a network retry hits the server simultaneously, creating two real orders.
2. **Stuck or fake tracking:** An order sits in `PLACED` forever unless someone manually edits the database, or a background timer thread dies when a free cloud server goes to sleep.

Twiggy Genie prevents double orders using a single-use server-locked confirmation ticket, and drives order tracking using deterministic clock math so orders progress cleanly from `PLACED` to `DELIVERED` without needing fragile background daemons.

## Engineering Explanation

### 1. Why Confirmation IDs Live in Backend Code

An LLM outputting `"confirmed": true` or inventing a string ID proves nothing: the LLM is susceptible to hallucination and prompt injection. Instead:
- `preview_order()` (`backend/app/services/commerce_service.py`) generates `cnf_` + 192 bits of cryptographic entropy (`secrets.token_urlsafe(24)`), hashes the canonical cart JSON (`restaurant_id` + sorted `(dish_id, quantity, unit_price)`) with SHA-256, and stores it in `order_confirmations` with `user_id`, `cart_version`, `total_amount`, `requires_high_value_reconfirm`, and `expires_at` (`now + 300s`).
- `place_order()` verifies **seven invariants** inside one transaction:
  1. Confirmation exists (`404`)
  2. `conf.user_id == user.id` (`403`)
  3. `conf.consumed_at is None` (`409`)
  4. `conf.expires_at > now` (`409`)
  5. If `requires_high_value_reconfirm`, `high_value_confirmed` must be `True` (`422` — does NOT consume)
  6. `cart.version == conf.cart_version` AND recomputed SHA-256 `cart_snapshot_hash` matches (`409`)
  7. Re-run `validate_restaurant_open`, `validate_dish_for_user` for every item, and authoritative total match.

### 2. Concurrency Control & Atomic Consumption

```python
consume_res = db.execute(
    update(OrderConfirmation)
    .where(
        OrderConfirmation.id == conf.id,
        OrderConfirmation.user_id == user.id,
        OrderConfirmation.consumed_at.is_(None),
    )
    .values(consumed_at=current_time)
)
if consume_res.rowcount != 1:
    db.rollback()
    raise ConflictError(code="CONFIRMATION_ALREADY_USED", ...)
```

- On PostgreSQL, `SELECT ... FOR UPDATE` locks the confirmation row first.
- On both PostgreSQL and SQLite, the atomic conditional `UPDATE ... WHERE consumed_at IS NULL` guarantees at most one transaction observes `rowcount == 1`, reinforced by the `UNIQUE` constraint on `orders.confirmation_id`.
- Proven by `test_sec_10_and_18_concurrent_duplicate_order_placement` (8 concurrent worker threads → exactly 1 `Order` created, 7 rejected).

See [docs/diagrams/order_confirmation_flow.mmd](diagrams/order_confirmation_flow.mmd).

### 3. Deterministic Order Lifecycle Simulator (`backend/app/services/lifecycle.py`)

State machine:
`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED`
Cancellation allowed ONLY from `PLACED` or `ACCEPTED` → `CANCELLED`.
`assert_transition(current, target)` rejects every invalid jump (`InvalidTransition`).

See [docs/diagrams/order_lifecycle.mmd](diagrams/order_lifecycle.mmd).

**Lazy Progression Algorithm:**
- Configurable durations (`SIM_PLACED_SECONDS=30`, `SIM_ACCEPTED_SECONDS=60`, `SIM_PREPARING_SECONDS=300`, `SIM_OUT_FOR_DELIVERY_SECONDS=600` — tests can inject any `now` timestamp or set 1-second intervals for accelerated demos).
- `scheduled_transitions(placed_at, durations)` computes the exact UTC timestamp when each state should be entered.
- Whenever `get_order()`, `list_orders()`, `track_order()`, or `cancel_order()` runs, `advance_order_lifecycle(db, order, now)` inserts one `OrderStatusEvent` per elapsed state timestamped at its **scheduled** transition time (not the read time) and updates `order.status`.
- Terminal states (`DELIVERED`, `CANCELLED`) never progress further and reject cancellation (`409 ORDER_NOT_CANCELLABLE`).
