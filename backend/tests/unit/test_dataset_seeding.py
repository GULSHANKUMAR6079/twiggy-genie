"""Focused tests for safe, idempotent, concurrent-safe dataset cold-start seeding."""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models.entities import (
    Address,
    AuthToken,
    Cart,
    Conversation,
    Dish,
    Order,
    Restaurant,
    User,
    UserProfile,
)
from app.schemas.auth import EvalTokenRequest
from app.services import auth_service, commerce_service

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = str(ROOT / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from import_dataset import _acquire_pg_seed_lock, import_dataset  # noqa: E402

RAW_DIR = ROOT / "data" / "raw"


def _make_sqlite_db(tmp_path: Path, name: str = "seed_test.db"):
    db_path = tmp_path / name
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        future=True,
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def test_empty_database_seeding(tmp_path: Path):
    engine, SF = _make_sqlite_db(tmp_path, "empty.db")
    try:
        with SF() as db:
            stats = import_dataset(db, raw_dir=RAW_DIR)
            assert stats == {
                "restaurants_inserted": 120,
                "restaurants_updated": 0,
                "dishes_inserted": 3000,
                "dishes_updated": 0,
                "skipped": False,
            }
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
            assert db.scalar(select(func.count()).select_from(Dish)) == 3000
    finally:
        engine.dispose()


def test_complete_database_seed_skips_all_writes(tmp_path: Path):
    engine, SF = _make_sqlite_db(tmp_path, "complete_skip.db")
    try:
        with SF() as db:
            first = import_dataset(db, raw_dir=RAW_DIR)
            assert first["skipped"] is False

        write_sql: list[str] = []

        @event.listens_for(engine, "before_cursor_execute")
        def _record_writes(_conn, _cursor, statement: str, *_args: Any) -> None:
            head = statement.lstrip().split(None, 1)[0].upper() if statement.strip() else ""
            if head in ("INSERT", "UPDATE", "DELETE"):
                write_sql.append(statement)

        with SF() as db:
            second = import_dataset(db, raw_dir=RAW_DIR)

        assert second == {
            "restaurants_inserted": 0,
            "restaurants_updated": 0,
            "dishes_inserted": 0,
            "dishes_updated": 0,
            "skipped": True,
        }
        assert write_sql == [], f"Expected zero write SQL statements on complete DB, saw: {write_sql[:3]}"
    finally:
        engine.dispose()


def test_partially_seeded_database_recovers_missing_and_drifted_records(tmp_path: Path):
    engine, SF = _make_sqlite_db(tmp_path, "partial.db")
    try:
        with SF() as db:
            import_dataset(db, raw_dir=RAW_DIR)
            # Simulate a crashed partial seed: keep only 1 restaurant (R001) and 5 of its dishes
            dishes_to_delete = db.scalars(select(Dish).where(Dish.id > "D0005")).all()
            for d in dishes_to_delete:
                db.delete(d)
            rests_to_delete = db.scalars(select(Restaurant).where(Restaurant.id != "R001")).all()
            for r in rests_to_delete:
                db.delete(r)
            db.commit()
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 1
            assert db.scalar(select(func.count()).select_from(Dish)) == 5

        # Must NOT skip just because 1 restaurant exists; must recover exact missing rows without rewriting valid ones
        with SF() as db:
            recovered = import_dataset(db, raw_dir=RAW_DIR)
            assert recovered == {
                "restaurants_inserted": 119,
                "restaurants_updated": 0,
                "dishes_inserted": 2995,
                "dishes_updated": 0,
                "skipped": False,
            }
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
            assert db.scalar(select(func.count()).select_from(Dish)) == 3000

        # Simulate metadata drift on 1 official dish -> completeness check detects it and repairs strictly that row
        with SF() as db:
            d1 = db.get(Dish, "D0001")
            assert d1 is not None
            d1.price = Decimal("9999.00")
            d1.jain_known = False
            db.commit()

        with SF() as db:
            repaired = import_dataset(db, raw_dir=RAW_DIR)
            assert repaired == {
                "restaurants_inserted": 0,
                "restaurants_updated": 0,
                "dishes_inserted": 0,
                "dishes_updated": 1,
                "skipped": False,
            }
            d1_after = db.get(Dish, "D0001")
            assert d1_after is not None and d1_after.jain_known is True and d1_after.price != Decimal("9999.00")
    finally:
        engine.dispose()


def test_repeated_startup_idempotency(tmp_path: Path):
    engine, SF = _make_sqlite_db(tmp_path, "idempotent.db")
    try:
        runs = []
        for _ in range(3):
            with SF() as db:
                runs.append(import_dataset(db, raw_dir=RAW_DIR))

        assert runs[0]["skipped"] is False
        assert runs[0]["restaurants_inserted"] == 120
        assert runs[0]["dishes_inserted"] == 3000
        assert runs[1]["skipped"] is True and runs[1]["dishes_updated"] == 0
        assert runs[2]["skipped"] is True and runs[2]["dishes_updated"] == 0

        with SF() as db:
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
            assert db.scalar(select(func.count()).select_from(Dish)) == 3000
    finally:
        engine.dispose()


def test_concurrent_seeding_safety(tmp_path: Path):
    engine, SF = _make_sqlite_db(tmp_path, "concurrent.db")
    try:
        def _worker(_: int) -> dict[str, Any]:
            with SF() as db:
                return import_dataset(db, raw_dir=RAW_DIR)

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(_worker, range(6)))

        inserted_runs = [r for r in results if not r["skipped"]]
        skipped_runs = [r for r in results if r["skipped"]]
        assert len(inserted_runs) == 1
        assert inserted_runs[0]["restaurants_inserted"] == 120
        assert inserted_runs[0]["dishes_inserted"] == 3000
        assert len(skipped_runs) == 5

        with SF() as db:
            assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
            assert db.scalar(select(func.count()).select_from(Dish)) == 3000
    finally:
        engine.dispose()


def test_postgres_dialect_acquires_advisory_xact_lock():
    executed: list[tuple[str, dict[str, Any]]] = []

    class _FakeDialect:
        name = "postgresql"

    class _FakeBind:
        dialect = _FakeDialect()

    class _FakeSession:
        def get_bind(self):
            return _FakeBind()

        def execute(self, stmt, params):
            executed.append((str(stmt), dict(params)))

    _acquire_pg_seed_lock(_FakeSession())  # type: ignore[arg-type]
    assert len(executed) == 1
    assert "pg_advisory_xact_lock" in executed[0][0]


def test_existing_user_data_and_non_seed_records_preserved(tmp_path: Path):
    engine, SF = _make_sqlite_db(tmp_path, "preserve_user.db")
    try:
        with SF() as db:
            import_dataset(db, raw_dir=RAW_DIR)
            tok = auth_service.create_eval_user_and_token(
                db,
                EvalTokenRequest(diet="veg", allergens=["peanuts"], city="Bengaluru", budget=Decimal("500")),
            )
            user = auth_service.authenticate_bearer_token(db, tok)
            commerce_service.add_to_cart(db, user, dish_id="D0001", quantity=2)
            pv = commerce_service.preview_order(db, user)
            order = commerce_service.place_order(db, user, pv.confirmation_id)
            commerce_service.add_to_cart(db, user, dish_id="D0003", quantity=1)
            conv = Conversation(user_id=user.id, title="Keep Me", state_json={"k": "v"})
            db.add(conv)
            # Also add a non-seed custom restaurant & dish to prove non-seed rows are untouched
            db.add(
                Restaurant(
                    id="R_CUSTOM",
                    name="Custom Kitchen",
                    city="Bengaluru",
                    cuisine="South Indian",
                    description="User/admin custom row",
                    lat=12.97,
                    lng=77.59,
                    rating=Decimal("4.80"),
                    open_hours="09:00-22:00",
                    is_open=True,
                    price_band=2,
                )
            )
            db.flush()
            db.add(
                Dish(
                    id="D_CUSTOM",
                    restaurant_id="R_CUSTOM",
                    name="Custom Special",
                    veg_type="veg",
                    jain_friendly=True,
                    jain_known=True,
                    spice_level=1,
                    allergens=[],
                    allergens_known=True,
                    price=Decimal("250.00"),
                    prep_minutes=15,
                    rating=Decimal("4.90"),
                    is_available=True,
                )
            )
            # Delete one official dish (D3000) to force a partial-recovery run alongside user data
            d3000 = db.get(Dish, "D3000")
            assert d3000 is not None
            db.delete(d3000)
            db.commit()
            uid, oid, cid = user.id, order.id, conv.id

        # Run partial recovery + skip + force=True
        with SF() as db:
            rec = import_dataset(db, raw_dir=RAW_DIR)
            assert rec["skipped"] is False and rec["dishes_inserted"] == 1
        with SF() as db:
            sk = import_dataset(db, raw_dir=RAW_DIR)
            assert sk["skipped"] is True
        with SF() as db:
            frc = import_dataset(db, raw_dir=RAW_DIR, force=True)
            assert frc["skipped"] is False and frc["dishes_updated"] == 0

        # Confirm EVERY user-owned record and custom non-seed row survived intact
        with SF() as db:
            assert db.get(User, uid) is not None
            assert db.get(UserProfile, uid) is not None
            assert db.scalar(select(func.count()).select_from(Address).where(Address.user_id == uid)) >= 1
            assert db.scalar(select(func.count()).select_from(AuthToken).where(AuthToken.user_id == uid)) == 1
            assert db.get(Order, oid) is not None
            assert db.get(Conversation, cid) is not None
            cart = db.scalar(select(Cart).where(Cart.user_id == uid))
            assert cart is not None and len(cart.items) == 1 and cart.items[0].dish_id == "D0003"
            assert db.get(Restaurant, "R_CUSTOM") is not None
            assert db.get(Dish, "D_CUSTOM") is not None
            assert db.get(Dish, "D3000") is not None
    finally:
        engine.dispose()
