"""Isolated PostgreSQL transaction & migration verification suite.

Strictly reads `TEST_POSTGRES_URL` (NEVER `DATABASE_URL`) and refuses to run against
the production Neon database or the same URL configured in `DATABASE_URL`.
Runs full Alembic migrations from initial schema (`6613203521bb`) through current
head (`8b3c1f4d9a2e`), verifies nullable Jain metadata upgrade + rollback behaviour,
seeds the official dataset inside the isolated PostgreSQL test database, verifies:
  1. Confirmation consumption (FOR UPDATE + single-use replay & expiry)
  2. Concurrent order placement (6 parallel threads racing on one confirmation_id)
  3. Cart snapshot validation & rollback atomicity (no partial orders on failure)
  4. Per-user isolation (cart, confirmation, and order ownership)
  5. Order lifecycle transitions + nullable Jain metadata on PostgreSQL
and resets the isolated test database (`alembic downgrade base`) in teardown.
"""

from __future__ import annotations

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, delete, event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.errors import (
    AppError,
    AuthError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    PolicyViolationError,
)
from app.core.security import hash_token
from app.db.session import normalize_database_url
from app.models.entities import (
    AuthToken,
    Cart,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    new_uuid,
)
from app.schemas.auth import DietLiteral, EvalTokenRequest
from app.services import auth_service, commerce_service
from app.services.lifecycle import InvalidTransition, OrderStatus, assert_transition

ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = Path(__file__).resolve().parents[2]


def _create_isolated_eval_user(
    db: Session,
    *,
    diet: DietLiteral = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: Decimal | None = Decimal("500"),
) -> User:
    """Create a fresh evaluation user using the real application auth API."""
    raw_token = auth_service.create_eval_user_and_token(
        db,
        EvalTokenRequest(
            diet=diet,
            allergens=allergens or [],
            city=city,
            budget=budget,
        ),
    )
    return auth_service.authenticate_bearer_token(db, raw_token)


def _get_isolated_pg_url() -> str:
    test_url = (os.environ.get("TEST_POSTGRES_URL") or "").strip()
    if not test_url:
        pytest.skip(
            "TEST_POSTGRES_URL is not set. Provide an isolated non-production PostgreSQL URL "
            "(e.g. local Docker Postgres) to run PostgreSQL transaction verification."
        )
    prod_url = (os.environ.get("DATABASE_URL") or "").strip()
    if prod_url and test_url == prod_url:
        pytest.fail("SAFETY ABORT: TEST_POSTGRES_URL must never equal DATABASE_URL (production DB).")
    if "neon.tech" in test_url.lower() and os.environ.get("ALLOW_ISOLATED_TEST_NEON_BRANCH") != "1":
        pytest.fail(
            "SAFETY ABORT: Refusing to connect to neon.tech without an explicit isolated test branch flag."
        )
    normalized = normalize_database_url(test_url)
    if not normalized.startswith("postgresql"):
        pytest.fail(f"TEST_POSTGRES_URL must be a PostgreSQL URL, got dialect: {normalized.split(':', 1)[0]}")
    return normalized


@pytest.fixture(scope="module")
def pg_session_factory():
    pg_url = _get_isolated_pg_url()
    old_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = pg_url
    get_settings.cache_clear()

    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))

    engine = create_engine(pg_url, future=True, pool_pre_ping=True)
    SessionFactory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # 1. Start from clean base and verify full migration chain: base -> initial -> head -> rollback -> head
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "6613203521bb")

    # Seed pre-migration probe row to confirm data preservation across nullable Jain migration & rollback
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO restaurants (id,name,city,cuisine,description,lat,lng,rating,open_hours,is_open,price_band) "
                "VALUES ('R_MIG','Migration Probe','Bengaluru','South Indian','',12.97,77.59,4.5,'09-22',true,2)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO dishes (id,restaurant_id,name,veg_type,jain_friendly,spice_level,allergens,allergens_known,price,prep_minutes,rating,is_available) "
                "VALUES ('D_MIG_T','R_MIG','Known Jain','veg',true,1,'[]'::jsonb,true,120.00,10,4.5,true), "
                "('D_MIG_F','R_MIG','Known NonJain','veg',false,2,'[]'::jsonb,true,140.00,12,4.4,true)"
            )
        )

    command.upgrade(alembic_cfg, "head")

    with engine.begin() as conn:
        preserved = dict(
            (r[0], (r[1], r[2]))
            for r in conn.execute(
                text("SELECT id, jain_friendly, jain_known FROM dishes WHERE id IN ('D_MIG_T', 'D_MIG_F')")
            ).fetchall()
        )
        assert preserved["D_MIG_T"] == (True, True)
        assert preserved["D_MIG_F"] == (False, True)
        # Verify NULL jain_friendly insert succeeds at current head
        conn.execute(
            text(
                "INSERT INTO dishes (id,restaurant_id,name,veg_type,jain_friendly,jain_known,spice_level,allergens,allergens_known,price,prep_minutes,rating,is_available) "
                "VALUES ('D_MIG_N','R_MIG','Unknown Jain','veg',NULL,false,1,'[]'::jsonb,true,160.00,10,4.2,true)"
            )
        )

    # Verify rollback coalesces NULL to false and restores NOT NULL cleanly
    command.downgrade(alembic_cfg, "6613203521bb")
    with engine.connect() as conn:
        col_state = conn.execute(
            text(
                "SELECT column_name, is_nullable FROM information_schema.columns "
                "WHERE table_name = 'dishes' AND column_name IN ('jain_friendly', 'jain_known')"
            )
        ).fetchall()
        assert dict(col_state) == {"jain_friendly": "NO"}
        coalesced = conn.execute(text("SELECT jain_friendly FROM dishes WHERE id = 'D_MIG_N'")).scalar_one()
        assert coalesced is False

    # Re-upgrade cleanly to head and remove migration probe rows before seeding full official dataset
    command.upgrade(alembic_cfg, "head")
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM dishes WHERE restaurant_id = 'R_MIG'"))
        conn.execute(text("DELETE FROM restaurants WHERE id = 'R_MIG'"))

    scripts_dir = str(ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from import_dataset import import_dataset

    with SessionFactory() as db:
        stats = import_dataset(db, raw_dir=ROOT / "data" / "raw")
        assert stats["restaurants_inserted"] == 120
        assert stats["dishes_inserted"] == 3000

    try:
        yield SessionFactory, engine
    finally:
        # Reset isolated test database cleanly so zero test artifacts persist
        try:
            command.downgrade(alembic_cfg, "base")
        finally:
            engine.dispose()
            if old_db_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = old_db_url
            get_settings.cache_clear()


def test_pg_confirmation_consumption_replay_and_expiry(pg_session_factory):
    SessionFactory, _ = pg_session_factory
    with SessionFactory() as db:
        user = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
        commerce_service.add_to_cart(db, user, dish_id="D0001", quantity=1)
        pv = commerce_service.preview_order(db, user)

        # Expire confirmation and verify rejection
        conf = db.get(OrderConfirmation, pv.confirmation_id)
        assert conf is not None
        conf.expires_at = datetime.now(UTC) - timedelta(minutes=2)
        db.commit()
        with pytest.raises(ConflictError) as exc_exp:
            commerce_service.place_order(db, user, pv.confirmation_id)
        assert exc_exp.value.code == "CONFIRMATION_EXPIRED"

        # Fresh preview succeeds once, then replay is rejected
        pv2 = commerce_service.preview_order(db, user)
        order = commerce_service.place_order(db, user, pv2.confirmation_id)
        assert order.status == "PLACED"
        with pytest.raises(ConflictError) as exc_rep:
            commerce_service.place_order(db, user, pv2.confirmation_id)
        assert exc_rep.value.code == "CONFIRMATION_ALREADY_USED"


def test_pg_concurrent_order_placement_row_locking(pg_session_factory):
    SessionFactory, _ = pg_session_factory
    with SessionFactory() as db:
        user = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
        commerce_service.add_to_cart(db, user, dish_id="D0001", quantity=1)
        pv = commerce_service.preview_order(db, user)
        uid, cid = user.id, pv.confirmation_id

    def _attempt(_: int) -> str:
        with SessionFactory() as tdb:
            u = auth_service.load_user_full(tdb, uid)
            try:
                o = commerce_service.place_order(tdb, u, cid)
                return f"OK:{o.id}"
            except ConflictError as exc:
                return f"CONFLICT:{exc.code}"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_attempt, range(6)))

    successes = [o for o in outcomes if o.startswith("OK:")]
    conflicts = [o for o in outcomes if o.startswith("CONFLICT:")]
    assert len(successes) == 1, outcomes
    assert len(conflicts) == 5, outcomes
    with SessionFactory() as db:
        orders = db.scalars(select(Order).where(Order.confirmation_id == cid)).all()
        assert len(orders) == 1


def test_pg_cart_snapshot_validation_and_rollback_atomicity(pg_session_factory):
    SessionFactory, _ = pg_session_factory
    with SessionFactory() as db:
        user = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("800"))
        commerce_service.add_to_cart(db, user, dish_id="D0001", quantity=1)
        pv = commerce_service.preview_order(db, user)
        commerce_service.add_to_cart(db, user, dish_id="D0005", quantity=1)
        with pytest.raises(ConflictError) as exc:
            commerce_service.place_order(db, user, pv.confirmation_id)
        assert exc.value.code == "CART_MODIFIED_AFTER_PREVIEW"

        # Verify rollback atomicity: confirmation remains unconsumed, 0 orders created, cart intact
        conf = db.get(OrderConfirmation, pv.confirmation_id)
        assert conf is not None and conf.consumed_at is None
        assert db.scalars(select(Order).where(Order.user_id == user.id)).all() == []
        assert len(commerce_service.get_cart(db, user).items) == 2


def test_pg_user_isolation(pg_session_factory):
    SessionFactory, _ = pg_session_factory
    with SessionFactory() as db:
        ua = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
        ub = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
        cart_b = commerce_service.add_to_cart(db, ub, dish_id="D0001", quantity=1)
        pv_b = commerce_service.preview_order(db, ub)

        # User A cannot mutate User B's cart item or use User B's confirmation
        with pytest.raises(ForbiddenError):
            commerce_service.update_cart_item(db, ua, cart_b.items[0].id, quantity=2)
        with pytest.raises(ForbiddenError):
            commerce_service.place_order(db, ua, pv_b.confirmation_id)

        # User B places order; User A cannot track or cancel it
        order_b = commerce_service.place_order(db, ub, pv_b.confirmation_id)
        with pytest.raises(ForbiddenError):
            commerce_service.track_order(db, ua, order_b.id)
        with pytest.raises(ForbiddenError):
            commerce_service.cancel_order(db, ua, order_b.id)


def test_pg_order_lifecycle_and_nullable_jain_metadata(pg_session_factory):
    SessionFactory, engine = pg_session_factory
    with engine.connect() as conn:
        col_info = conn.execute(
            text(
                "SELECT column_name, is_nullable FROM information_schema.columns "
                "WHERE table_name = 'dishes' AND column_name IN ('jain_friendly', 'jain_known')"
            )
        ).fetchall()
        col_map = dict(col_info)
        assert col_map["jain_friendly"] == "YES"
        assert col_map["jain_known"] == "NO"

    with SessionFactory() as db:
        # Verify conservative rejection of unknown Jain metadata on PostgreSQL
        unknown_dish = Dish(
            id="D9994",
            restaurant_id="R001",
            name="PG Unknown Jain Dish",
            veg_type="veg",
            jain_friendly=None,
            jain_known=False,
            spice_level=1,
            allergens=[],
            allergens_known=True,
            price=Decimal("200.00"),
            prep_minutes=10,
            rating=Decimal("4.2"),
            is_available=True,
        )
        db.add(unknown_dish)
        db.commit()
        try:
            uj = _create_isolated_eval_user(db, diet="jain", allergens=[], city="Bengaluru", budget=Decimal("500"))
            with pytest.raises(PolicyViolationError) as exc_j:
                commerce_service.add_to_cart(db, uj, dish_id="D9994", quantity=1)
            assert exc_j.value.code == "JAIN_METADATA_UNKNOWN"

            # Non-Jain veg user can place order containing nullable OrderItem.jain_friendly
            uv_null = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
            commerce_service.add_to_cart(db, uv_null, dish_id="D9994", quantity=1)
            pv_null = commerce_service.preview_order(db, uv_null)
            ord_null = commerce_service.place_order(db, uv_null, pv_null.confirmation_id)
            assert ord_null.items[0].jain_friendly is None
        finally:
            db.query(OrderItem).filter(OrderItem.dish_id == "D9994").delete()
            d = db.get(Dish, "D9994")
            if d:
                db.delete(d)
            db.commit()

        # Verify full order lifecycle transitions + delivered cancellation rejection
        uv = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
        commerce_service.add_to_cart(db, uv, dish_id="D0001", quantity=1)
        pv = commerce_service.preview_order(db, uv)
        order = commerce_service.place_order(db, uv, pv.confirmation_id)
        assert order.status == "PLACED"
        assert order.order_number.startswith("TG-")
        assert order.status_label == "Order Placed"

        with pytest.raises(InvalidTransition):
            assert_transition(OrderStatus.DELIVERED, OrderStatus.PLACED)

        tracked = commerce_service.track_order(
            db, uv, order.order_number, now=datetime.now(UTC) + timedelta(hours=2)
        )
        assert tracked.order_id == order.id
        assert tracked.order_number == order.order_number
        assert tracked.current_status == "DELIVERED"
        assert tracked.status_label == "Delivered"
        assert [e.to_status for e in tracked.events] == [
            "PLACED",
            "ACCEPTED",
            "PREPARING",
            "OUT_FOR_DELIVERY",
            "DELIVERED",
        ]
        with pytest.raises(ConflictError) as exc_c:
            commerce_service.cancel_order(db, uv, order.order_number)
        assert exc_c.value.code == "ORDER_NOT_CANCELLABLE"


def test_pg_order_number_uniqueness_and_public_lookup_isolation(pg_session_factory):
    """Verify server-side unique order_number constraint, concurrent multi-user placement,
    and cross-user denial via public order number on PostgreSQL 16."""
    SessionFactory, engine = pg_session_factory
    with engine.connect() as conn:
        col = conn.execute(
            text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_name = 'orders' AND column_name = 'order_number'"
            )
        ).scalar_one()
        assert col == "NO"

    # Concurrent distinct-user order placement produces unique non-sequential order numbers
    user_cids: list[tuple[str, str]] = []
    with SessionFactory() as db:
        for _ in range(6):
            u = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("500"))
            commerce_service.add_to_cart(db, u, dish_id="D0001", quantity=1)
            pv = commerce_service.preview_order(db, u)
            user_cids.append((u.id, pv.confirmation_id))

    def _place_one(pair: tuple[str, str]) -> tuple[str, str]:
        uid, cid = pair
        with SessionFactory() as tdb:
            u = auth_service.load_user_full(tdb, uid)
            o = commerce_service.place_order(tdb, u, cid)
            return o.id, o.order_number

    with ThreadPoolExecutor(max_workers=6) as pool:
        placed = list(pool.map(_place_one, user_cids))

    order_ids = [p[0] for p in placed]
    order_nums = [p[1] for p in placed]
    assert len(set(order_ids)) == 6
    assert len(set(order_nums)) == 6
    assert all(n.startswith("TG-") for n in order_nums)

    # Cross-user denial via public order number on PostgreSQL
    with SessionFactory() as db:
        user_0 = auth_service.load_user_full(db, user_cids[0][0])
        other_order_num = order_nums[1]
        with pytest.raises(ForbiddenError):
            commerce_service.track_order(db, user_0, other_order_num)
        with pytest.raises(ForbiddenError):
            commerce_service.cancel_order(db, user_0, other_order_num)


def test_pg_single_index_genuine_collision_retry_exhaustion_and_error_classification(pg_session_factory):
    """Verify on live PostgreSQL 16:
    1. Strictly one index exists on orders(order_number) (uq_orders_order_number; no redundant ix_orders_order_number).
    2. Genuine concurrent uq_orders_order_number (23505) collision retries via SAVEPOINT and consumes confirmations once.
    3. Retry exhaustion rolls back outer transaction cleanly (confirmation unconsumed, cart intact, 0 orders).
    4. NotNullViolation (23502), ForeignKeyViolation (23503), and CheckViolation (23514) never retry and return 500 ORDER_PERSISTENCE_ERROR.
    5. Confirmation UniqueViolation (23505 orders_confirmation_id_key) never retries and returns 409 DUPLICATE_ORDER_PREVENTED.
    """
    SessionFactory, engine = pg_session_factory

    # 1. Verify no redundant index on orders(order_number)
    with engine.connect() as conn:
        pg_idx = [
            dict(r)
            for r in conn.execute(
                text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'orders' ORDER BY indexname")
            ).mappings().all()
        ]
    order_num_indexes = [ix["indexname"] for ix in pg_idx if "(order_number)" in ix["indexdef"]]
    assert order_num_indexes == ["uq_orders_order_number"], f"Unexpected order_number indexes: {pg_idx}"

    # 2. Genuine concurrent PostgreSQL uq_orders_order_number (23505) collision with barrier + SAVEPOINT retry
    def _prep_user() -> tuple[str, str]:
        with SessionFactory() as db:
            u = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("600"))
            commerce_service.add_to_cart(db, u, dish_id="D0001", quantity=1)
            pv = commerce_service.preview_order(db, u)
            return u.id, pv.confirmation_id

    pair_a = _prep_user()
    pair_b = _prep_user()
    barrier = threading.Barrier(2)
    orig_gen = commerce_service.generate_order_number
    per_thread: dict[int, int] = {}
    lock = threading.Lock()

    def _race_gen(digits: int = 5) -> str:
        tid = threading.get_ident()
        with lock:
            cnt = per_thread.get(tid, 0)
            per_thread[tid] = cnt + 1
        if cnt == 0:
            barrier.wait(timeout=10.0)
            return "TG-54321"
        return orig_gen(digits=digits)

    def _race_place(pair: tuple[str, str]) -> tuple[str, str, str]:
        uid, cid = pair
        with SessionFactory() as db:
            u = auth_service.load_user_full(db, uid)
            o = commerce_service.place_order(db, u, cid)
            return cid, o.id, o.order_number

    with patch("app.services.commerce_service.generate_order_number", side_effect=_race_gen):
        with ThreadPoolExecutor(max_workers=2) as pool:
            race_res = list(pool.map(_race_place, [pair_a, pair_b]))

    race_nums = {r[2] for r in race_res}
    assert "TG-54321" in race_nums and len(race_nums) == 2
    with SessionFactory() as db:
        for cid, oid, _num in race_res:
            c = db.get(OrderConfirmation, cid)
            assert c is not None and c.consumed_at is not None and c.order_id == oid
            assert len(db.scalars(select(Order).where(Order.confirmation_id == cid)).all()) == 1

    # 3. Retry exhaustion rolls back completely on PostgreSQL
    exh_uid, exh_cid = _prep_user()
    exh_attempts = {"count": 0}

    def _always_collide(digits: int = 5) -> str:
        exh_attempts["count"] += 1
        return "TG-54321"

    with patch("app.services.commerce_service.generate_order_number", side_effect=_always_collide):
        with SessionFactory() as db:
            u = auth_service.load_user_full(db, exh_uid)
            with pytest.raises(AppError) as exc_exh:
                commerce_service.place_order(db, u, exh_cid)
    assert exc_exh.value.status_code == 503
    assert exc_exh.value.code == "ORDER_NUMBER_ALLOCATION_FAILED"
    assert exh_attempts["count"] == commerce_service.MAX_ORDER_NUMBER_ATTEMPTS
    with SessionFactory() as db:
        c_exh = db.get(OrderConfirmation, exh_cid)
        assert c_exh is not None and c_exh.consumed_at is None and c_exh.order_id is None
        assert db.scalars(select(Order).where(Order.confirmation_id == exh_cid)).all() == []
        # Unconsumed confirmation recovers cleanly
        u_exh = auth_service.load_user_full(db, exh_uid)
        assert len(commerce_service.get_cart(db, u_exh).items) == 1
        rec_ord = commerce_service.place_order(db, u_exh, exh_cid)
        assert rec_ord.order_number.startswith("TG-")

    # 4. Real PostgreSQL IntegrityError classification:
    #    - NotNullViolation (23502 on orders.order_number) -> never retries, 500 ORDER_PERSISTENCE_ERROR
    #    - ForeignKeyViolation (23503 on orders_confirmation_id_fkey) -> never retries, 500 ORDER_PERSISTENCE_ERROR
    #    - CheckViolation (23514 on ck_dishes_price_nonneg) -> never retries, 500 ORDER_PERSISTENCE_ERROR
    #    - Confirmation UniqueViolation (23505 on orders_confirmation_id_key) -> never retries, 409 DUPLICATE_ORDER_PREVENTED
    now = datetime.now(UTC)
    probe_uid, probe_cid = _prep_user()
    with SessionFactory() as db:
        u_probe = auth_service.load_user_full(db, probe_uid)
        rest = db.get(Restaurant, "R001")
        assert rest is not None

        # Capture real PostgreSQL NotNullViolation (23502) on orders.order_number
        real_not_null_exc: IntegrityError | None = None
        try:
            with db.begin_nested():
                db.execute(
                    text(
                        "INSERT INTO orders (id, order_number, user_id, restaurant_id, confirmation_id, "
                        "delivery_address_snapshot, status, subtotal, delivery_fee, total_amount, eta_minutes, "
                        "placed_at, estimated_delivery_at, updated_at) "
                        "VALUES (:oid, NULL, :uid, 'R001', :cid, '{}'::jsonb, 'PLACED', 100.00, 0.00, 100.00, 20, :ts, :ts, :ts)"
                    ),
                    {"oid": new_uuid(), "uid": u_probe.id, "cid": probe_cid, "ts": now},
                )
        except IntegrityError as exc:
            real_not_null_exc = exc
        assert real_not_null_exc is not None
        assert getattr(real_not_null_exc.orig, "sqlstate", None) == "23502"
        assert commerce_service._is_order_number_conflict(real_not_null_exc) is False

        # Capture real PostgreSQL CheckViolation (23514) from dishes check constraint
        real_check_exc: IntegrityError | None = None
        try:
            with db.begin_nested():
                db.execute(
                    text(
                        "INSERT INTO dishes (id,restaurant_id,name,veg_type,jain_friendly,jain_known,"
                        "spice_level,allergens,allergens_known,price,prep_minutes,rating,is_available) "
                        "VALUES ('D_CK_ERR','R001','Bad Price','veg',true,true,1,'[]'::jsonb,true,-5.00,10,4.0,true)"
                    )
                )
        except IntegrityError as exc:
            real_check_exc = exc
        assert real_check_exc is not None
        assert getattr(real_check_exc.orig, "sqlstate", None) == "23514"
        assert commerce_service._is_order_number_conflict(real_check_exc) is False
        db.rollback()

        # Verify NotNullViolation and CheckViolation do NOT retry and return 500 ORDER_PERSISTENCE_ERROR
        for label, real_exc in (("not_null_23502", real_not_null_exc), ("check_23514", real_check_exc)):
            cnt = {"n": 0}

            def _gen_cnt(digits: int = 5, _c=cnt) -> str:
                _c["n"] += 1
                return orig_gen(digits=digits)

            with (
                patch("app.services.commerce_service.generate_order_number", side_effect=_gen_cnt),
                patch.object(db, "flush", side_effect=real_exc),
            ):
                with pytest.raises(AppError) as exc_info:
                    commerce_service._insert_order_with_unique_number(
                        db,
                        user=u_probe,
                        restaurant=rest,
                        confirmation_id=probe_cid,
                        delivery_address={"city": "Bengaluru"},
                        subtotal=Decimal("100.00"),
                        delivery_fee=Decimal("0.00"),
                        total_amount=Decimal("100.00"),
                        eta_minutes=20,
                        placed_at=now,
                        est_delivery_at=now + timedelta(minutes=20),
                    )
            assert cnt["n"] == 1, f"{label} retried unexpectedly ({cnt['n']})"
            assert exc_info.value.status_code == 500
            assert exc_info.value.code == "ORDER_PERSISTENCE_ERROR"

        # Real live PostgreSQL ForeignKeyViolation (23503 on orders_confirmation_id_fkey) -> 1 attempt, 500
        fk_cnt = {"n": 0}
        with patch(
            "app.services.commerce_service.generate_order_number",
            side_effect=lambda digits=5: (fk_cnt.__setitem__("n", fk_cnt["n"] + 1) or orig_gen(digits=digits)),
        ):
            with pytest.raises(AppError) as exc_fk:
                commerce_service._insert_order_with_unique_number(
                    db,
                    user=u_probe,
                    restaurant=rest,
                    confirmation_id="cnf_missing_fk_pg_test",
                    delivery_address={"city": "Bengaluru"},
                    subtotal=Decimal("100.00"),
                    delivery_fee=Decimal("0.00"),
                    total_amount=Decimal("100.00"),
                    eta_minutes=20,
                    placed_at=now,
                    est_delivery_at=now + timedelta(minutes=20),
                )
        assert fk_cnt["n"] == 1
        assert exc_fk.value.status_code == 500
        assert exc_fk.value.code == "ORDER_PERSISTENCE_ERROR"

        # Real live PostgreSQL confirmation UniqueViolation (23505 orders_confirmation_id_key) -> 1 attempt, 409
        dup_cnt = {"n": 0}
        with patch(
            "app.services.commerce_service.generate_order_number",
            side_effect=lambda digits=5: (dup_cnt.__setitem__("n", dup_cnt["n"] + 1) or orig_gen(digits=digits)),
        ):
            with pytest.raises(ConflictError) as exc_dup:
                commerce_service._insert_order_with_unique_number(
                    db,
                    user=u_probe,
                    restaurant=rest,
                    confirmation_id=pair_a[1],  # already consumed by pair_a's order
                    delivery_address={"city": "Bengaluru"},
                    subtotal=Decimal("100.00"),
                    delivery_fee=Decimal("0.00"),
                    total_amount=Decimal("100.00"),
                    eta_minutes=20,
                    placed_at=now,
                    est_delivery_at=now + timedelta(minutes=20),
                )
        assert dup_cnt["n"] == 1
        assert exc_dup.value.status_code == 409
        assert exc_dup.value.code == "DUPLICATE_ORDER_PREVENTED"


def test_pg_auth_token_throttling_revocation_and_expiration(pg_session_factory):
    """Verify on live PostgreSQL 16:
    - First-use authentication writes `last_used_at`.
    - Subsequent REST and MCP authentications within 60s skip redundant UPDATE/COMMIT.
    - Past 60s, `last_used_at` refreshes cleanly.
    - Revoked and expired tokens are rejected immediately even inside the 60s throttle window.
    """
    SessionFactory, engine = pg_session_factory

    def _capture(fn):
        sqls: list[str] = []
        commits = [0]

        def _before(conn, cursor, statement, parameters, context, executemany):
            sqls.append(" ".join(statement.strip().split()))

        def _commit(conn):
            commits[0] += 1

        event.listen(engine, "before_cursor_execute", _before)
        event.listen(engine, "commit", _commit)
        try:
            res = fn()
        finally:
            event.remove(engine, "before_cursor_execute", _before)
            event.remove(engine, "commit", _commit)
        return sqls, commits[0], res

    with SessionFactory() as db:
        tok = auth_service.create_eval_user_and_token(
            db, EvalTokenRequest(diet="veg", allergens=[], city="Bengaluru", budget=Decimal("1000"))
        )
        row0 = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_token(tok)))
        assert row0 is not None and row0.last_used_at is None

        # 1. First use writes last_used_at
        sqls_1, commits_1, user_1 = _capture(lambda: auth_service.authenticate_bearer_token(db, tok))
        assert len([s for s in sqls_1 if s.upper().startswith("UPDATE AUTH_TOKENS")]) == 1
        assert commits_1 == 1
        row1 = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_token(tok)))
        assert row1 is not None and row1.last_used_at is not None

        # 2. Repeat auth inside 60s window skips redundant UPDATE and COMMIT (REST + MCP)
        sqls_2, commits_2, _ = _capture(lambda: auth_service.authenticate_bearer_token(db, tok))
        assert len([s for s in sqls_2 if s.upper().startswith("UPDATE AUTH_TOKENS")]) == 0
        assert commits_2 == 0

        sqls_mcp, commits_mcp, uid_mcp = _capture(lambda: auth_service.authenticate_bearer_token_user_id(db, tok))
        assert uid_mcp == user_1.id
        assert len([s for s in sqls_mcp if s.upper().startswith("UPDATE AUTH_TOKENS")]) == 0
        assert commits_mcp == 0

        # 3. Past 60s -> refreshes last_used_at
        row1.last_used_at = datetime.now(UTC) - timedelta(
            seconds=auth_service.TOKEN_LAST_USED_UPDATE_INTERVAL_SECONDS + 5
        )
        db.commit()
        sqls_3, commits_3, _ = _capture(lambda: auth_service.authenticate_bearer_token(db, tok))
        assert len([s for s in sqls_3 if s.upper().startswith("UPDATE AUTH_TOKENS")]) == 1
        assert commits_3 == 1

        # 4. Revoked token rejected immediately inside 60s throttle interval (REST + MCP)
        auth_service.revoke_bearer_token(db, tok)
        with pytest.raises(AuthError) as exc_rev_rest:
            auth_service.authenticate_bearer_token(db, tok)
        assert exc_rev_rest.value.code == "TOKEN_REVOKED"
        with pytest.raises(AuthError) as exc_rev_mcp:
            auth_service.authenticate_bearer_token_user_id(db, tok)
        assert exc_rev_mcp.value.code == "TOKEN_REVOKED"

        # 5. Expired token rejected immediately inside 60s throttle interval (REST + MCP)
        tok_exp = auth_service.create_eval_user_and_token(
            db, EvalTokenRequest(diet="veg", allergens=[], city="Bengaluru", budget=Decimal("1000"))
        )
        auth_service.authenticate_bearer_token(db, tok_exp)
        exp_row = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_token(tok_exp)))
        assert exp_row is not None
        exp_row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

        with pytest.raises(AuthError) as exc_exp_rest:
            auth_service.authenticate_bearer_token(db, tok_exp)
        assert exc_exp_rest.value.code == "TOKEN_EXPIRED"
        with pytest.raises(AuthError) as exc_exp_mcp:
            auth_service.authenticate_bearer_token_user_id(db, tok_exp)
        assert exc_exp_mcp.value.code == "TOKEN_EXPIRED"


def test_pg_concurrent_cart_mutations_serialized_no_lost_updates_or_deadlocks(pg_session_factory):
    """Verify per-user `SELECT ... FOR UPDATE` cart serialization on live PostgreSQL 16:
    1. Six simultaneous +1 additions onto qty=1 yield exact qty=7 and 6 distinct monotonic versions.
    2. Two simultaneous empty-cart inserts of the same dish yield exact qty=2 with zero UniqueViolation.
    3. Concurrent distinct-dish additions preserve both dishes with distinct versions and coherent snapshot.
    4. Concurrent PATCH and ADD produce distinct versions and coherent highest-version snapshot.
    5. Concurrent clear_cart and update_cart_item never deadlock and converge to deterministic empty cart.
    6. Concurrent first-time cart creation for a user with no carts row succeeds without UniqueViolation.
    """
    SessionFactory, _ = pg_session_factory

    # 1. Six simultaneous +1 operations onto qty=1 -> qty=7
    with SessionFactory() as db:
        u1 = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("5000"))
        commerce_service.add_to_cart(db, u1, dish_id="D0001", quantity=1)
        uid1 = u1.id

    b1 = threading.Barrier(6)

    def _inc_worker(_: int) -> tuple[int, int]:
        with SessionFactory() as tdb:
            u = auth_service.load_user_full(tdb, uid1)
            b1.wait(timeout=10.0)
            c = commerce_service.add_to_cart(tdb, u, dish_id="D0001", quantity=1)
            return c.version, c.items[0].quantity

    with ThreadPoolExecutor(max_workers=6) as pool:
        res1 = list(pool.map(_inc_worker, range(6)))

    versions1 = [v for v, _ in res1]
    assert len(set(versions1)) == 6, f"Version collision detected: {versions1}"
    assert sorted(q for _, q in res1) == [2, 3, 4, 5, 6, 7]
    with SessionFactory() as db:
        final1 = commerce_service.get_cart(db, auth_service.load_user_full(db, uid1))
        assert len(final1.items) == 1
        assert final1.items[0].quantity == 7
        assert final1.version == max(versions1)

    # 2. Two simultaneous inserts of same dish into an empty cart -> qty=2, no UniqueViolation
    with SessionFactory() as db:
        u2 = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("5000"))
        uid2 = u2.id

    b2 = threading.Barrier(2)

    def _empty_add_worker(_: int) -> tuple[int, int]:
        with SessionFactory() as tdb:
            u = auth_service.load_user_full(tdb, uid2)
            b2.wait(timeout=10.0)
            c = commerce_service.add_to_cart(tdb, u, dish_id="D0001", quantity=1)
            return c.version, c.items[0].quantity

    with ThreadPoolExecutor(max_workers=2) as pool:
        res2 = list(pool.map(_empty_add_worker, range(2)))

    assert len({v for v, _ in res2}) == 2
    assert sorted(q for _, q in res2) == [1, 2]
    with SessionFactory() as db:
        final2 = commerce_service.get_cart(db, auth_service.load_user_full(db, uid2))
        assert len(final2.items) == 1
        assert final2.items[0].quantity == 2

    # 3. Concurrent distinct-dish additions (D0001 + D0005): both survive, coherent snapshots & versions
    with SessionFactory() as db:
        u3 = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("5000"))
        uid3 = u3.id

    b3 = threading.Barrier(2)

    def _distinct_worker(dish_id: str) -> tuple[int, list[str]]:
        with SessionFactory() as tdb:
            u = auth_service.load_user_full(tdb, uid3)
            b3.wait(timeout=10.0)
            c = commerce_service.add_to_cart(tdb, u, dish_id=dish_id, quantity=1)
            return c.version, sorted(i.dish_id for i in c.items)

    with ThreadPoolExecutor(max_workers=2) as pool:
        res3 = list(pool.map(_distinct_worker, ["D0001", "D0005"]))

    assert len({v for v, _ in res3}) == 2, f"Version collision: {res3}"
    highest3 = max(res3, key=lambda x: x[0])
    assert highest3[1] == ["D0001", "D0005"], f"Stale snapshot on highest version: {res3}"
    with SessionFactory() as db:
        final3 = commerce_service.get_cart(db, auth_service.load_user_full(db, uid3))
        assert sorted(i.dish_id for i in final3.items) == ["D0001", "D0005"]

    # 4. Concurrent PATCH (D0001 -> qty=3) + ADD (D0005 -> qty=1): no version collision or stale snapshot
    with SessionFactory() as db:
        u4 = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("5000"))
        c4 = commerce_service.add_to_cart(db, u4, dish_id="D0001", quantity=1)
        uid4, item4_id = u4.id, c4.items[0].id

    b4 = threading.Barrier(2)

    def _mixed_worker(kind: str) -> tuple[int, dict[str, int]]:
        with SessionFactory() as tdb:
            u = auth_service.load_user_full(tdb, uid4)
            b4.wait(timeout=10.0)
            if kind == "patch":
                c = commerce_service.update_cart_item(tdb, u, item4_id, quantity=3)
            else:
                c = commerce_service.add_to_cart(tdb, u, dish_id="D0005", quantity=1)
            return c.version, {i.dish_id: i.quantity for i in c.items}

    with ThreadPoolExecutor(max_workers=2) as pool:
        res4 = list(pool.map(_mixed_worker, ["patch", "add"]))

    assert len({v for v, _ in res4}) == 2, f"Version collision: {res4}"
    highest4 = max(res4, key=lambda x: x[0])
    assert highest4[1] == {"D0001": 3, "D0005": 1}, f"Stale snapshot: {res4}"
    with SessionFactory() as db:
        final4 = commerce_service.get_cart(db, auth_service.load_user_full(db, uid4))
        assert {i.dish_id: i.quantity for i in final4.items} == {"D0001": 3, "D0005": 1}

    # 5. Concurrent clear_cart + update_cart_item: zero deadlock, deterministic empty cart
    for _trial in range(3):
        with SessionFactory() as db:
            u5 = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("5000"))
            c5 = commerce_service.add_to_cart(db, u5, dish_id="D0001", quantity=2)
            uid5, item5_id = u5.id, c5.items[0].id

        b5 = threading.Barrier(2)

        def _clear_patch_worker(
            kind: str,
            _uid: str = uid5,
            _barrier: threading.Barrier = b5,
            _item_id: str = item5_id,
        ) -> dict:
            with SessionFactory() as tdb:
                u = auth_service.load_user_full(tdb, _uid)
                _barrier.wait(timeout=10.0)
                try:
                    if kind == "clear":
                        c = commerce_service.clear_cart(tdb, u)
                    else:
                        c = commerce_service.update_cart_item(tdb, u, _item_id, quantity=4)
                    return {"ok": True, "kind": kind, "version": c.version, "item_count": c.item_count}
                except NotFoundError as exc:
                    return {"ok": False, "kind": kind, "code": exc.code}

        with ThreadPoolExecutor(max_workers=2) as pool:
            res5 = list(pool.map(_clear_patch_worker, ["clear", "patch"]))

        clear_res = next(r for r in res5 if r["kind"] == "clear")
        patch_res = next(r for r in res5 if r["kind"] == "patch")
        assert clear_res["ok"] is True and clear_res["item_count"] == 0
        if patch_res["ok"]:
            assert clear_res["version"] > patch_res["version"]
        else:
            assert patch_res["code"] == "CART_ITEM_NOT_FOUND"
        with SessionFactory() as db:
            final5 = commerce_service.get_cart(db, auth_service.load_user_full(db, uid5))
            assert final5.item_count == 0
            assert final5.restaurant_id is None

    # 6. Concurrent first-time cart creation for one user (no existing carts row)
    with SessionFactory() as db:
        u6 = _create_isolated_eval_user(db, diet="veg", allergens=[], city="Bengaluru", budget=Decimal("5000"))
        db.execute(delete(Cart).where(Cart.user_id == u6.id))
        db.commit()
        uid6 = u6.id

    b6 = threading.Barrier(6)

    def _first_cart_worker(idx: int) -> tuple[str, int]:
        with SessionFactory() as tdb:
            u = auth_service.load_user_full(tdb, uid6)
            b6.wait(timeout=10.0)
            if idx < 2:
                c = commerce_service.get_cart(tdb, u)
                return c.cart_id, c.version
            c = commerce_service.add_to_cart(tdb, u, dish_id="D0001", quantity=1)
            return c.cart_id, c.version

    with ThreadPoolExecutor(max_workers=6) as pool:
        res6 = list(pool.map(_first_cart_worker, range(6)))

    assert len({cid for cid, _ in res6}) == 1, f"Multiple carts created: {res6}"
    with SessionFactory() as db:
        carts_rows = db.scalars(select(Cart).where(Cart.user_id == uid6)).all()
        assert len(carts_rows) == 1
        final6 = commerce_service.get_cart(db, auth_service.load_user_full(db, uid6))
        assert len(final6.items) == 1
        assert final6.items[0].quantity == 4
