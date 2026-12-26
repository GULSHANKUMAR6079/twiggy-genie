"""Integration tests for customer-facing public Order Numbers, backfill migration,
concurrency safety, public-number lookup/cancel, ownership security, MCP support,
and customer-friendly status mapping."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, ForbiddenError
from app.db.session import SessionLocal
from app.mcp.context import current_mcp_user_id
from app.mcp.tools import exec_cancel_order, exec_place_order, exec_track_order
from app.models.entities import Order, OrderConfirmation, OrderStatusEvent, Restaurant, new_uuid
from app.services import commerce_service
from app.services.auth_service import authenticate_bearer_token

BACKEND_DIR = Path(__file__).resolve().parents[2]
ORDER_NUMBER_RE = re.compile(r"^TG-\d{5,6}$")


def _eval_token(client: TestClient, *, diet: str = "veg", city: str = "Bengaluru", budget: int = 800) -> str:
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": [], "city": city, "budget": budget},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["token"]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _place_via_api(client: TestClient, token: str, dish_id: str = "D0001") -> dict:
    add = client.post("/api/cart/items", headers=_auth(token), json={"dish_id": dish_id, "quantity": 1})
    assert add.status_code == 201, add.text
    pv = client.post("/api/orders/preview", headers=_auth(token))
    assert pv.status_code == 200, pv.text
    cid = pv.json()["confirmation_id"]
    placed = client.post("/api/orders/place", headers=_auth(token), json={"confirmation_id": cid})
    assert placed.status_code == 201, placed.text
    return placed.json()


def test_public_order_number_generation_uniqueness_and_customer_labels(client: TestClient):
    order_numbers: list[str] = []
    uuids: list[str] = []
    for _ in range(15):
        tok = _eval_token(client)
        order = _place_via_api(client, tok)
        assert ORDER_NUMBER_RE.match(order["order_number"]), order
        assert order["id"] != order["order_number"]
        assert order["status"] == "PLACED"
        assert order["status_label"] == "Order Placed"
        assert order["events"][0]["status_label"] == "Order Placed"
        assert "simulated" not in (order["events"][0]["note"] or "").lower()
        order_numbers.append(order["order_number"])
        uuids.append(order["id"])

    # Every public number and internal UUID is unique
    assert len(set(order_numbers)) == 15
    assert len(set(uuids)) == 15
    # Non-sequential: numeric parts must not form an arithmetic step-1 sequence
    nums = [int(n.split("-")[1]) for n in order_numbers]
    assert any(nums[i + 1] - nums[i] != 1 for i in range(len(nums) - 1))


def test_order_number_collision_retries_safely_with_db_unique_constraint(client: TestClient):
    tok1 = _eval_token(client)
    first = _place_via_api(client, tok1)
    existing_num = first["order_number"]

    # Database constraint rejects direct duplicate order_number insertion
    with SessionLocal() as db:
        first_row = db.get(Order, first["id"])
        assert first_row is not None
        dup = Order(
            id=new_uuid(),
            order_number=existing_num,
            user_id=first_row.user_id,
            restaurant_id=first_row.restaurant_id,
            confirmation_id=f"cnf_dup_{new_uuid()[:8]}",
            delivery_address_snapshot=first_row.delivery_address_snapshot,
            status="PLACED",
            subtotal=Decimal("100.00"),
            delivery_fee=Decimal("0.00"),
            total_amount=Decimal("100.00"),
            eta_minutes=25,
            placed_at=datetime.now(UTC),
            estimated_delivery_at=datetime.now(UTC) + timedelta(minutes=25),
            updated_at=datetime.now(UTC),
        )
        db.add(dup)
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()

    # Concurrency/collision retry in place_order recovers cleanly when generator collides first
    tok2 = _eval_token(client)
    client.post("/api/cart/items", headers=_auth(tok2), json={"dish_id": "D0001", "quantity": 1})
    cid2 = client.post("/api/orders/preview", headers=_auth(tok2)).json()["confirmation_id"]

    fresh_candidate = "TG-77777" if existing_num != "TG-77777" else "TG-88888"
    seq = iter([existing_num, existing_num, fresh_candidate])
    with patch("app.services.commerce_service.generate_order_number", side_effect=lambda digits=5: next(seq)):
        resp = client.post("/api/orders/place", headers=_auth(tok2), json={"confirmation_id": cid2})

    assert resp.status_code == 201, resp.text
    assert resp.json()["order_number"] == fresh_candidate
    assert resp.json()["id"] != first["id"]


def test_concurrent_multi_user_order_creation_yields_unique_order_numbers(client: TestClient):
    users_and_cids: list[tuple[str, str]] = []
    for _ in range(8):
        tok = _eval_token(client)
        client.post("/api/cart/items", headers=_auth(tok), json={"dish_id": "D0001", "quantity": 1})
        cid = client.post("/api/orders/preview", headers=_auth(tok)).json()["confirmation_id"]
        users_and_cids.append((tok, cid))

    def _place_worker(item: tuple[str, str]) -> tuple[str, str]:
        tok, cid = item
        with SessionLocal() as db:
            user = authenticate_bearer_token(db, tok)
            order = commerce_service.place_order(db, user, confirmation_id=cid)
            return order.id, order.order_number

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_place_worker, users_and_cids))

    ids = [r[0] for r in results]
    nums = [r[1] for r in results]
    assert len(set(ids)) == 8
    assert len(set(nums)) == 8
    assert all(ORDER_NUMBER_RE.match(n) for n in nums)


def test_lookup_track_cancel_by_public_number_uuid_and_cross_user_isolation(client: TestClient):
    tok_owner = _eval_token(client)
    tok_other = _eval_token(client)
    order = _place_via_api(client, tok_owner)
    order_uuid = order["id"]
    order_num = order["order_number"]

    # Owner can fetch & track by public number (exact, lowercase, URL-encoded # prefix) AND internal UUID
    for ref in (order_num, order_num.lower(), f"#{order_num}", f"Order #{order_num}", order_uuid):
        encoded_ref = quote(ref, safe="")
        got = client.get(f"/api/orders/{encoded_ref}", headers=_auth(tok_owner))
        assert got.status_code == 200, f"GET failed for {ref}: {got.text}"
        assert got.json()["id"] == order_uuid
        assert got.json()["order_number"] == order_num

        tracked = client.get(f"/api/orders/{encoded_ref}/track", headers=_auth(tok_owner))
        assert tracked.status_code == 200, f"Track failed for {ref}: {tracked.text}"
        assert tracked.json()["order_id"] == order_uuid
        assert tracked.json()["order_number"] == order_num
        assert tracked.json()["current_status"] == "PLACED"
        assert tracked.json()["status_label"] == "Order Placed"

    # Cross-user access MUST be denied whether using public Order Number or UUID
    for ref in (order_num, order_num.lower(), order_uuid):
        assert client.get(f"/api/orders/{ref}", headers=_auth(tok_other)).status_code == 403
        assert client.get(f"/api/orders/{ref}/track", headers=_auth(tok_other)).status_code == 403
        assert client.get(f"/api/orders/{ref}/track/stream", headers=_auth(tok_other)).status_code == 403
        assert client.post(f"/api/orders/{ref}/cancel", headers=_auth(tok_other)).status_code == 403

    # Unknown order number returns 404
    assert client.get("/api/orders/TG-999999/track", headers=_auth(tok_owner)).status_code == 404

    # Owner can cancel using public Order Number
    cancelled = client.post(
        f"/api/orders/{order_num}/cancel",
        headers=_auth(tok_owner),
        json={"reason": "Changed my mind"},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["id"] == order_uuid
    assert cancelled.json()["order_number"] == order_num
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["status_label"] == "Cancelled"


def test_mcp_tools_support_public_order_number_and_enforce_ownership(client: TestClient):
    tok_a = _eval_token(client)
    tok_b = _eval_token(client)
    with SessionLocal() as db:
        user_a = authenticate_bearer_token(db, tok_a)
        user_b = authenticate_bearer_token(db, tok_b)
        uid_a, uid_b = user_a.id, user_b.id

    client.post("/api/cart/items", headers=_auth(tok_a), json={"dish_id": "D0001", "quantity": 1})
    cid_a = client.post("/api/orders/preview", headers=_auth(tok_a)).json()["confirmation_id"]

    # Place, track by public number, track by UUID, and cancel by public number via MCP tools
    tok_ctx = current_mcp_user_id.set(uid_a)
    try:
        placed = exec_place_order(confirmation_id=cid_a)
        assert ORDER_NUMBER_RE.match(placed.order_number)
        assert placed.status_label == "Order Placed"

        tracked_pub = exec_track_order(order_id=placed.order_number)
        assert tracked_pub.order_id == placed.id
        assert tracked_pub.order_number == placed.order_number
        assert tracked_pub.status_label == "Order Placed"

        tracked_uuid = exec_track_order(order_id=placed.id)
        assert tracked_uuid.order_number == placed.order_number

        cancelled = exec_cancel_order(order_id=f"#{placed.order_number}", reason="MCP public cancel")
        assert cancelled.status == "CANCELLED"
        assert cancelled.status_label == "Cancelled"
        assert cancelled.order_number == placed.order_number
    finally:
        current_mcp_user_id.reset(tok_ctx)

    # User B cannot track or cancel User A's order using public order number over MCP
    tok_ctx_b = current_mcp_user_id.set(uid_b)
    try:
        with pytest.raises(ValueError) as exc_track:
            exec_track_order(order_id=placed.order_number)
        assert json.loads(str(exc_track.value))["error"]["code"] == "ORDER_OWNERSHIP_VIOLATION"

        with pytest.raises(ValueError) as exc_cancel:
            exec_cancel_order(order_id=placed.order_number)
        assert json.loads(str(exc_cancel.value))["error"]["code"] == "ORDER_OWNERSHIP_VIOLATION"
    finally:
        current_mcp_user_id.reset(tok_ctx_b)


def test_lifecycle_customer_labels_and_legacy_event_note_sanitization(client: TestClient):
    tok = _eval_token(client)
    order = _place_via_api(client, tok)
    order_num = order["order_number"]

    # Inject a legacy technical note row to verify customer-facing sanitization on read
    with SessionLocal() as db:
        user = authenticate_bearer_token(db, tok)
        tracked = commerce_service.track_order(
            db,
            user,
            order_num,
            now=datetime.now(UTC) + timedelta(hours=2),
        )
        assert tracked.current_status == "DELIVERED"
        assert tracked.status_label == "Delivered"
        assert [e.to_status for e in tracked.events] == [
            "PLACED",
            "ACCEPTED",
            "PREPARING",
            "OUT_FOR_DELIVERY",
            "DELIVERED",
        ]
        assert [e.status_label for e in tracked.events] == [
            "Order Placed",
            "Order Confirmed",
            "Preparing Your Food",
            "Out for Delivery",
            "Delivered",
        ]
        assert all("simulated" not in (e.note or "").lower() for e in tracked.events)

        # Simulate legacy DB event note written before this redesign
        ev = db.scalars(
            select(OrderStatusEvent).where(
                OrderStatusEvent.order_id == order["id"],
                OrderStatusEvent.to_status == "ACCEPTED",
            )
        ).first()
        assert ev is not None
        ev.note = "Simulated transition to ACCEPTED."
        db.commit()

        refreshed = commerce_service.get_order(db, user, order_num)
        accepted_ev = next(e for e in refreshed.events if e.to_status == "ACCEPTED")
        assert accepted_ev.note == "The restaurant confirmed your order."

        # Ownership still enforced on public order number
        tok_other = _eval_token(client)
        other_user = authenticate_bearer_token(db, tok_other)
        with pytest.raises(ForbiddenError):
            commerce_service.get_order(db, other_user, order_num)


def test_alembic_order_number_migration_backfills_existing_orders_and_preserves_uuids(tmp_path: Path):
    """Run real Alembic migration 8b3c1f4d9a2e -> 9c4e2a7f1b0d -> downgrade -> upgrade on an
    isolated SQLite DB containing pre-existing orders, verifying backfill & UUID preservation."""
    db_path = tmp_path / "mig_order_number.db"
    mig_url = f"sqlite:///{db_path.as_posix()}"

    import os

    old_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = mig_url
    get_settings.cache_clear()

    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    engine = create_engine(mig_url, future=True)

    try:
        command.upgrade(alembic_cfg, "8b3c1f4d9a2e")

        now_iso = datetime.now(UTC).isoformat()
        pre_uuid_1 = "11111111-2222-4333-8444-555555555551"
        pre_uuid_2 = "11111111-2222-4333-8444-555555555552"
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name, is_eval_user, created_at, updated_at) "
                    "VALUES ('u_mig', 'mig@example.com', 'hash', 'Mig User', 0, :ts, :ts)"
                ),
                {"ts": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO restaurants (id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band) "
                    "VALUES ('R_MIG', 'Legacy Kitchen', 'Bengaluru', 'South Indian', '', 12.97, 77.59, 4.5, '09-22', 1, 2)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO carts (id, user_id, restaurant_id, version, updated_at) "
                    "VALUES ('c_mig', 'u_mig', 'R_MIG', 1, :ts)"
                ),
                {"ts": now_iso},
            )
            for oid, cid in ((pre_uuid_1, "cnf_legacy_1"), (pre_uuid_2, "cnf_legacy_2")):
                conn.execute(
                    text(
                        "INSERT INTO order_confirmations (id, user_id, cart_id, restaurant_id, cart_version, cart_snapshot_hash, "
                        "snapshot_json, subtotal, delivery_fee, total_amount, eta_minutes, requires_high_value_reconfirm, "
                        "warnings_json, expires_at, consumed_at, order_id, created_at) "
                        "VALUES (:cid, 'u_mig', 'c_mig', 'R_MIG', 1, 'h', '{}', 200.00, 0.00, 200.00, 30, 0, '[]', :ts, :ts, :oid, :ts)"
                    ),
                    {"cid": cid, "oid": oid, "ts": now_iso},
                )
                conn.execute(
                    text(
                        "INSERT INTO orders (id, user_id, restaurant_id, confirmation_id, delivery_address_snapshot, "
                        "status, subtotal, delivery_fee, total_amount, eta_minutes, placed_at, estimated_delivery_at, updated_at) "
                        "VALUES (:oid, 'u_mig', 'R_MIG', :cid, '{}', 'PLACED', 200.00, 0.00, 200.00, 30, :ts, :ts, :ts)"
                    ),
                    {"oid": oid, "cid": cid, "ts": now_iso},
                )

        # Upgrade to head (9c4e2a7f1b0d): backfills order_number, preserves UUIDs, and creates no redundant index
        command.upgrade(alembic_cfg, "head")
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT id, order_number FROM orders ORDER BY id")).fetchall()
            assert [r[0] for r in rows] == [pre_uuid_1, pre_uuid_2]
            nums = [r[1] for r in rows]
            assert all(n and ORDER_NUMBER_RE.match(n) for n in nums)
            assert len(set(nums)) == 2
            idx_names = [r[1] for r in conn.execute(text("PRAGMA index_list('orders')")).fetchall()]
            assert "ix_orders_order_number" not in idx_names

        # Downgrade to 8b3c1f4d9a2e and verify UUID rows remain intact
        command.downgrade(alembic_cfg, "8b3c1f4d9a2e")
        with engine.connect() as conn:
            ids = [r[0] for r in conn.execute(text("SELECT id FROM orders ORDER BY id")).fetchall()]
            assert ids == [pre_uuid_1, pre_uuid_2]

        # Re-upgrade cleanly to head
        command.upgrade(alembic_cfg, "head")
        with engine.connect() as conn:
            rows_after = conn.execute(text("SELECT id, order_number FROM orders ORDER BY id")).fetchall()
            assert [r[0] for r in rows_after] == [pre_uuid_1, pre_uuid_2]
            assert all(r[1] and ORDER_NUMBER_RE.match(r[1]) for r in rows_after)
    finally:
        engine.dispose()
        if old_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_db_url
        get_settings.cache_clear()


class _FakePgDiag:
    def __init__(self, constraint_name: str | None) -> None:
        self.constraint_name = constraint_name


class _FakePgError(Exception):
    def __init__(self, sqlstate: str, constraint_name: str | None, message: str) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate
        self.diag = _FakePgDiag(constraint_name)


def _make_integrity_error(orig: Exception) -> IntegrityError:
    return IntegrityError("INSERT INTO orders ...", {}, orig)


def test_collision_predicate_and_integrity_error_classification_never_retry_unrelated(client: TestClient):
    # 1. Predicate strictness across PostgreSQL SQLSTATE + constraint_name and SQLite error strings
    pg_order_num_uq = _make_integrity_error(
        _FakePgError("23505", "uq_orders_order_number", 'duplicate key violates "uq_orders_order_number"')
    )
    pg_not_null = _make_integrity_error(
        _FakePgError("23502", None, 'null value in column "order_number" of relation "orders" violates not-null constraint')
    )
    pg_fk = _make_integrity_error(
        _FakePgError("23503", "orders_confirmation_id_fkey", 'violates foreign key constraint "orders_confirmation_id_fkey"')
    )
    pg_check = _make_integrity_error(
        _FakePgError("23514", "ck_orders_order_number_fmt", 'violates check constraint "ck_orders_order_number_fmt"')
    )
    pg_conf_uq = _make_integrity_error(
        _FakePgError("23505", "orders_confirmation_id_key", 'duplicate key violates "orders_confirmation_id_key"')
    )

    assert commerce_service._is_order_number_conflict(pg_order_num_uq) is True
    assert commerce_service._is_order_number_conflict(pg_not_null) is False
    assert commerce_service._is_order_number_conflict(pg_fk) is False
    assert commerce_service._is_order_number_conflict(pg_check) is False
    assert commerce_service._is_order_number_conflict(pg_conf_uq) is False

    assert commerce_service._is_confirmation_duplicate_conflict(pg_conf_uq) is True
    assert commerce_service._is_confirmation_duplicate_conflict(pg_order_num_uq) is False
    assert commerce_service._is_confirmation_duplicate_conflict(pg_fk) is False
    assert commerce_service._is_confirmation_duplicate_conflict(pg_not_null) is False

    sqlite_order_num_uq = _make_integrity_error(Exception("UNIQUE constraint failed: orders.order_number"))
    sqlite_not_null = _make_integrity_error(Exception("NOT NULL constraint failed: orders.order_number"))
    sqlite_conf_uq = _make_integrity_error(Exception("UNIQUE constraint failed: orders.confirmation_id"))
    sqlite_fk = _make_integrity_error(Exception("FOREIGN KEY constraint failed"))
    sqlite_check = _make_integrity_error(Exception("CHECK constraint failed: orders_order_number"))

    assert commerce_service._is_order_number_conflict(sqlite_order_num_uq) is True
    assert commerce_service._is_order_number_conflict(sqlite_not_null) is False
    assert commerce_service._is_order_number_conflict(sqlite_conf_uq) is False
    assert commerce_service._is_order_number_conflict(sqlite_fk) is False
    assert commerce_service._is_order_number_conflict(sqlite_check) is False
    assert commerce_service._is_confirmation_duplicate_conflict(sqlite_conf_uq) is True

    # 2. _insert_order_with_unique_number: verify exact retry count & HTTP status/error code per IntegrityError
    tok = _eval_token(client)
    client.post("/api/cart/items", headers=_auth(tok), json={"dish_id": "D0001", "quantity": 1})
    cid = client.post("/api/orders/preview", headers=_auth(tok)).json()["confirmation_id"]
    now = datetime.now(UTC)

    cases = [
        ("not_null", pg_not_null, AppError, 500, "ORDER_PERSISTENCE_ERROR"),
        ("foreign_key", pg_fk, AppError, 500, "ORDER_PERSISTENCE_ERROR"),
        ("check", pg_check, AppError, 500, "ORDER_PERSISTENCE_ERROR"),
        ("conf_duplicate", pg_conf_uq, ConflictError, 409, "DUPLICATE_ORDER_PREVENTED"),
    ]
    for label, simulated_exc, expected_cls, expected_status, expected_code in cases:
        attempts = {"count": 0}
        orig_gen = commerce_service.generate_order_number

        def _counting_gen(digits: int = 5, _a=attempts, _g=orig_gen) -> str:
            _a["count"] += 1
            return _g(digits=digits)

        with SessionLocal() as db:
            user = authenticate_bearer_token(db, tok)
            rest = db.get(Restaurant, "R001")
            assert rest is not None
            with (
                patch("app.services.commerce_service.generate_order_number", side_effect=_counting_gen),
                patch.object(db, "flush", side_effect=simulated_exc),
            ):
                with pytest.raises(expected_cls) as exc_info:
                    commerce_service._insert_order_with_unique_number(
                        db,
                        user=user,
                        restaurant=rest,
                        confirmation_id=cid,
                        delivery_address={"city": "Bengaluru"},
                        subtotal=Decimal("343.00"),
                        delivery_fee=Decimal("0.00"),
                        total_amount=Decimal("343.00"),
                        eta_minutes=25,
                        placed_at=now,
                        est_delivery_at=now + timedelta(minutes=25),
                    )
            assert attempts["count"] == 1, f"{label} must never retry, got {attempts['count']}"
            assert exc_info.value.status_code == expected_status, f"{label} wrong status"
            assert exc_info.value.code == expected_code, f"{label} wrong code"


def test_sqlite_savepoint_collision_retry_and_exhaustion_rollback(client: TestClient):
    tok1 = _eval_token(client)
    first = _place_via_api(client, tok1)
    taken_num = first["order_number"]

    # Force a real SQLite SAVEPOINT UNIQUE constraint failed: orders.order_number (bypassing pre-check)
    tok2 = _eval_token(client)
    client.post("/api/cart/items", headers=_auth(tok2), json={"dish_id": "D0001", "quantity": 1})
    cid2 = client.post("/api/orders/preview", headers=_auth(tok2)).json()["confirmation_id"]
    fresh_num = "TG-64123" if taken_num != "TG-64123" else "TG-64124"
    gen_seq = iter([taken_num, fresh_num])

    with SessionLocal() as db:
        user2 = authenticate_bearer_token(db, tok2)
        orig_scalar = db.scalar
        precheck_bypassed = {"done": False}

        def _bypass_first_precheck(stmt, *args, **kwargs):
            if not precheck_bypassed["done"] and "orders.order_number" in str(stmt):
                precheck_bypassed["done"] = True
                return None
            return orig_scalar(stmt, *args, **kwargs)

        with (
            patch("app.services.commerce_service.generate_order_number", side_effect=lambda digits=5: next(gen_seq)),
            patch.object(db, "scalar", side_effect=_bypass_first_precheck),
        ):
            ord2 = commerce_service.place_order(db, user2, confirmation_id=cid2)

    assert precheck_bypassed["done"] is True
    assert ord2.order_number == fresh_num

    # Retry exhaustion rolls back completely: confirmation remains unconsumed, cart intact, 0 orders created
    tok3 = _eval_token(client)
    client.post("/api/cart/items", headers=_auth(tok3), json={"dish_id": "D0001", "quantity": 1})
    cid3 = client.post("/api/orders/preview", headers=_auth(tok3)).json()["confirmation_id"]
    exhaust_calls = {"count": 0}

    def _always_taken(digits: int = 5) -> str:
        exhaust_calls["count"] += 1
        return taken_num

    with patch("app.services.commerce_service.generate_order_number", side_effect=_always_taken):
        resp = client.post("/api/orders/place", headers=_auth(tok3), json={"confirmation_id": cid3})

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "ORDER_NUMBER_ALLOCATION_FAILED"
    assert exhaust_calls["count"] == commerce_service.MAX_ORDER_NUMBER_ATTEMPTS

    with SessionLocal() as db:
        conf3 = db.get(OrderConfirmation, cid3)
        assert conf3 is not None and conf3.consumed_at is None and conf3.order_id is None
        assert db.scalars(select(Order).where(Order.confirmation_id == cid3)).all() == []
    assert len(client.get("/api/cart", headers=_auth(tok3)).json()["items"]) == 1

    # Once generator recovers, the unconsumed confirmation succeeds cleanly
    recovered = client.post("/api/orders/place", headers=_auth(tok3), json={"confirmation_id": cid3})
    assert recovered.status_code == 201
    assert ORDER_NUMBER_RE.match(recovered.json()["order_number"])

