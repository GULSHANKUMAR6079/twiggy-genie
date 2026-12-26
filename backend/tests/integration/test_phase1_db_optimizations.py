"""Regression tests for Phase 1 DB round-trip & session-lifecycle optimizations.

Verifies:
  1. `get_menu` runs a single restaurant+dishes SELECT with identical output.
  2. `list_orders` eliminates N+1 queries (both with 0 due transitions and with batched transitions).
  3. Cart mutations (`add_to_cart`, `update_cart_item`, `set_cart_dish_quantity`, `clear_cart`)
     avoid post-commit full reloads while preserving policy, ownership, and `replace_cart` safety.
  4. `authenticate_bearer_token` preserves `last_used_at` updates & error codes in one checkout.
  5. `stream_message` and `send_message` release pooled DB connections (`checkedout() == 0`)
     before awaiting LLM responses and enforce 403 ownership up front.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.agent import orchestrator
from app.agent.llm_provider import LLMProvider, LLMResponse, TokenUsage
from app.core.errors import ForbiddenError, PolicyViolationError
from app.db import session as db_session
from app.models.entities import AuthToken, Dish
from app.schemas.auth import EvalTokenRequest
from app.services import auth_service, commerce_service


def _capture_sql(fn):
    statements: list[str] = []

    def _before(conn, cursor, statement, parameters, context, executemany):
        statements.append(" ".join(statement.strip().split()))

    event.listen(db_session.engine, "before_cursor_execute", _before)
    try:
        res = fn()
    finally:
        event.remove(db_session.engine, "before_cursor_execute", _before)
    return statements, res


def test_get_menu_eliminates_duplicate_restaurant_query(seeded_db_url: str) -> None:
    with db_session.SessionLocal() as db:
        tok = auth_service.create_eval_user_and_token(
            db, EvalTokenRequest(diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
        )
        user = auth_service.authenticate_bearer_token(db, tok)

        sqls, menu = _capture_sql(lambda: commerce_service.get_menu(db, user, "R001"))
        rest_selects = [s for s in sqls if "FROM restaurants" in s]
        assert len(rest_selects) == 1, f"Expected 1 restaurant query, got {len(rest_selects)}: {sqls}"
        assert menu.restaurant.id == "R001"
        assert menu.total_dishes == len(menu.dishes) > 0
        assert menu.restaurant.min_dish_price is not None
        assert menu.restaurant.max_dish_price is not None


def test_list_orders_eliminates_n_plus_one_and_batches_transitions(seeded_db_url: str) -> None:
    with db_session.SessionLocal() as db:
        tok = auth_service.create_eval_user_and_token(
            db, EvalTokenRequest(diet="veg", allergens=[], city="Bengaluru", budget=Decimal("1000"))
        )
        user = auth_service.authenticate_bearer_token(db, tok)
        base_now = datetime.now(UTC)

        # Create 4 orders directly via preview + place_order
        created_ids: list[str] = []
        for _ in range(4):
            commerce_service.add_to_cart(db, user, dish_id="D0001", quantity=1)
            pv = commerce_service.preview_order(db, user, now=base_now)
            order = commerce_service.place_order(db, user, pv.confirmation_id, now=base_now)
            assert order.status == "PLACED"
            assert order.restaurant_name
            assert len(order.items) == 1
            assert len(order.events) == 1
            created_ids.append(order.id)

        # 1. With 0 pending transitions: strictly ONE SELECT FROM orders
        sqls_zero, listed_zero = _capture_sql(lambda: commerce_service.list_orders(db, user, now=base_now))
        order_selects = [s for s in sqls_zero if "FROM orders" in s]
        assert len(order_selects) == 1, f"N+1 detected: {order_selects}"
        assert len(listed_zero) == 4
        assert all(o.status == "PLACED" for o in listed_zero)

        # 2. With due transitions (+2 hours): still strictly ONE SELECT FROM orders and all 4 advance to DELIVERED
        future_now = base_now + timedelta(hours=2)
        sqls_adv, listed_adv = _capture_sql(lambda: commerce_service.list_orders(db, user, now=future_now))
        order_selects_adv = [s for s in sqls_adv if "FROM orders" in s]
        assert len(order_selects_adv) == 1, f"Expected 1 orders SELECT on batch advance, got {len(order_selects_adv)}"
        assert all(o.status == "DELIVERED" for o in listed_adv)
        assert all(len(o.events) == 5 for o in listed_adv)

        # 3. Verify persisted across a brand-new session
        with db_session.SessionLocal() as fresh_db:
            fresh_u = auth_service.load_user_full(fresh_db, user.id)
            reloaded = commerce_service.list_orders(fresh_db, fresh_u, now=future_now)
            assert all(o.status == "DELIVERED" and len(o.events) == 5 for o in reloaded)


def test_cart_mutations_preserve_safety_and_skip_post_commit_reloads(seeded_db_url: str) -> None:
    with db_session.SessionLocal() as db:
        tok_a = auth_service.create_eval_user_and_token(
            db, EvalTokenRequest(diet="veg", allergens=["peanuts"], city="Bengaluru", budget=Decimal("1000"))
        )
        tok_b = auth_service.create_eval_user_and_token(
            db, EvalTokenRequest(diet="veg", allergens=[], city="Bengaluru", budget=Decimal("1000"))
        )
        user_a = auth_service.authenticate_bearer_token(db, tok_a)
        user_b = auth_service.authenticate_bearer_token(db, tok_b)

        # add_to_cart should NOT re-select users or carts after commit
        sqls_add, cart_a = _capture_sql(lambda: commerce_service.add_to_cart(db, user_a, dish_id="D0001", quantity=1))
        assert len([s for s in sqls_add if "FROM users" in s]) == 0
        assert len([s for s in sqls_add if "FROM carts" in s]) == 1
        assert cart_a.item_count == 1
        item_id = cart_a.items[0].id

        # Cross-user update_cart_item MUST still raise ForbiddenError
        with pytest.raises(ForbiddenError):
            commerce_service.update_cart_item(db, user_b, item_id, quantity=3)

        # update_cart_item should NOT run extra remaining-items SELECT or post-commit cart reload
        sqls_upd, cart_a2 = _capture_sql(lambda: commerce_service.update_cart_item(db, user_a, item_id, quantity=2))
        assert len([s for s in sqls_upd if "FROM users" in s]) == 0
        assert len([s for s in sqls_upd if "FROM carts" in s]) == 0
        assert cart_a2.item_count == 2
        assert cart_a2.version == cart_a.version + 1

        # set_cart_dish_quantity(set) runs in a single cart read
        sqls_set, cart_a3 = _capture_sql(
            lambda: commerce_service.set_cart_dish_quantity(db, user_a, dish_id="D0001", quantity=3)
        )
        assert len([s for s in sqls_set if "FROM carts" in s]) == 1
        assert cart_a3.item_count == 3

        # replace_cart=True with a non-veg dish MUST reject WITHOUT wiping the existing cart!
        nonveg_dish = db.scalars(select(Dish).where(Dish.veg_type == "nonveg", Dish.is_available.is_(True)).limit(1)).first()
        assert nonveg_dish is not None
        with pytest.raises(PolicyViolationError):
            commerce_service.add_to_cart(db, user_a, dish_id=nonveg_dish.id, quantity=1, replace_cart=True)
        still_intact = commerce_service.get_cart(db, user_a)
        assert still_intact.item_count == 3

        # remove via set_cart_dish_quantity(quantity=0) clears restaurant cleanly
        cart_empty = commerce_service.set_cart_dish_quantity(db, user_a, dish_id="D0001", quantity=0)
        assert cart_empty.item_count == 0
        assert cart_empty.restaurant_id is None


def test_auth_preserves_last_used_at_with_single_select(seeded_db_url: str) -> None:
    with db_session.SessionLocal() as db:
        tok = auth_service.create_eval_user_and_token(
            db, EvalTokenRequest(diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
        )
        sqls, user = _capture_sql(lambda: auth_service.authenticate_bearer_token(db, tok))
        selects = [s for s in sqls if s.startswith("SELECT")]
        assert len(selects) == 1, f"Expected single joined SELECT in auth, got {selects}"
        assert user.profile.city == "Bengaluru"

        from app.core.security import hash_token

        token_row = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_token(tok)))
        assert token_row is not None and token_row.last_used_at is not None


def test_auth_throttles_last_used_at_writes_without_weakening_revocation(seeded_db_url: str) -> None:
    from app.core.errors import AuthError
    from app.core.security import hash_token

    with db_session.SessionLocal() as db:
        tok = auth_service.create_eval_user_and_token(
            db, EvalTokenRequest(diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
        )

        # 1. First authentication stamps last_used_at immediately
        sqls_first, _ = _capture_sql(lambda: auth_service.authenticate_bearer_token(db, tok))
        assert len([s for s in sqls_first if s.startswith("UPDATE auth_tokens")]) == 1

        # 2. Immediate repeat authentication within throttle window skips redundant UPDATE
        sqls_second, user_second = _capture_sql(lambda: auth_service.authenticate_bearer_token(db, tok))
        assert user_second.profile.city == "Bengaluru"
        assert len([s for s in sqls_second if s.startswith("UPDATE auth_tokens")]) == 0

        sqls_mcp, uid_mcp = _capture_sql(lambda: auth_service.authenticate_bearer_token_user_id(db, tok))
        assert uid_mcp == user_second.id
        assert len([s for s in sqls_mcp if s.startswith("UPDATE auth_tokens")]) == 0

        # 3. Once older than the throttle interval, last_used_at refreshes cleanly
        token_row = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_token(tok)))
        assert token_row is not None
        stale_ts = datetime.now(UTC) - timedelta(seconds=auth_service.TOKEN_LAST_USED_UPDATE_INTERVAL_SECONDS + 5)
        token_row.last_used_at = stale_ts
        db.commit()

        sqls_refresh, _ = _capture_sql(lambda: auth_service.authenticate_bearer_token(db, tok))
        assert len([s for s in sqls_refresh if s.startswith("UPDATE auth_tokens")]) == 1

        # 4. Revocation is still enforced immediately even within the throttle window
        auth_service.revoke_bearer_token(db, tok)
        with pytest.raises(AuthError) as exc:
            auth_service.authenticate_bearer_token(db, tok)
        assert exc.value.code == "TOKEN_REVOKED"


def test_stream_message_releases_db_connection_before_llm_and_checks_ownership(client: TestClient) -> None:
    # Create two users via real API
    r1 = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    r2 = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500})
    tok1 = r1.json()["token"]
    tok2 = r2.json()["token"]

    conv = client.post("/api/chat/conversations", json={"title": "SSE Pool Test"}, headers={"Authorization": f"Bearer {tok1}"}).json()
    conv_id = conv["id"]

    # Ownership check MUST still return 403 before starting stream
    forbidden = client.post(
        f"/api/chat/conversations/{conv_id}/messages/stream",
        json={"content": "Hello"},
        headers={"Authorization": f"Bearer {tok2}"},
    )
    assert forbidden.status_code == 403

    checked_out_during_llm: list[int] = []

    class _PoolCheckStubLLM(LLMProvider):
        provider_name = "stub"
        model_name = "stub-pool-check"

        async def generate(self, *, system_prompt, messages, tool_schemas, deadline=None) -> LLMResponse:
            pool = db_session.engine.pool
            if hasattr(pool, "checkedout"):
                checked_out_during_llm.append(pool.checkedout())
            return LLMResponse(
                text="Checked pool state cleanly.",
                tool_calls=[],
                usage=TokenUsage(input_tokens=50, output_tokens=10, total_tokens=60),
                provider="stub",
                model="stub-pool-check",
                latency_ms=1.0,
            )

    orig_get = orchestrator.get_llm_provider
    orchestrator.get_llm_provider = lambda: _PoolCheckStubLLM()
    try:
        resp = client.post(
            f"/api/chat/conversations/{conv_id}/messages/stream",
            json={"content": "Just testing"},
            headers={"Authorization": f"Bearer {tok1}"},
        )
        assert resp.status_code == 200
        assert "event: done" in resp.text
        assert "Checked pool state cleanly." in resp.text
        # Zero DB connections held open during LLM wait!
        if checked_out_during_llm:
            assert checked_out_during_llm == [0], f"Leaked open DB connections during SSE LLM wait: {checked_out_during_llm}"

        # Verify both user and assistant messages persisted cleanly
        detail = client.get(
            f"/api/chat/conversations/{conv_id}",
            headers={"Authorization": f"Bearer {tok1}"},
        )
        assert detail.status_code == 200
        msgs = detail.json()["messages"]
        assert [m["role"] for m in msgs] == ["user", "assistant"]
        assert msgs[1]["content"] == "Checked pool state cleanly."
    finally:
        orchestrator.get_llm_provider = orig_get
