"""Safe, idempotent importer for the official Twiggy Genie v1 dataset.

Reads `data/raw/restaurants.json` (120 restaurants) and `data/raw/dishes.json`
(3,000 dishes), preserves all original IDs (R001-R120, D0001-D3000) and
authentic untrusted descriptions, and guarantees:
  1. Complete-dataset fast skip: validates all 120 official restaurants and all
     3,000 official dishes (including FK linkage and normalized metadata fields)
     using two lightweight SELECT queries; if complete and valid (and not
     `force=True`), skips all writes cleanly on cold boots.
  2. Partial-seed recovery: inserts missing official records and updates only
     drifted official records without ever touching user tables or non-seed rows.
  3. Concurrent startup safety: uses a transaction-scoped PostgreSQL advisory
     lock (`pg_advisory_xact_lock`) on PostgreSQL and serialized/retry-safe
     commit handling on SQLite so simultaneous container boots cannot create
     duplicate records or crash.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.exc import IntegrityError, OperationalError  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.models.entities import Dish, Restaurant  # noqa: E402

RAW_DIR = ROOT / "data" / "raw"

# Deterministic 32-bit advisory lock key scoped to Twiggy dataset seeding
_SEED_ADVISORY_LOCK_KEY = 774201601
_SQLITE_SEED_LOCK = threading.Lock()


def _q2(val: Any) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"))


def _normalize_restaurant(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(r["id"]),
        "name": str(r["name"]),
        "city": str(r["city"]),
        "cuisine": str(r["cuisine"]),
        "description": str(r["description"]),
        "lat": float(r["lat"]),
        "lng": float(r["lng"]),
        "rating": _q2(r["rating"]),
        "open_hours": str(r["open_hours"]),
        "is_open": bool(r["is_open"]),
        "price_band": int(r["price_band"]),
    }


def _normalize_dish(d: dict[str, Any]) -> dict[str, Any]:
    raw_jain = d.get("jain_friendly")
    jain_known = raw_jain is not None
    jain_friendly = bool(raw_jain) if jain_known else None

    raw_allergens = d.get("allergens")
    allergens_known = raw_allergens is not None
    allergens_val = list(raw_allergens) if allergens_known else None

    return {
        "id": str(d["id"]),
        "restaurant_id": str(d["restaurant_id"]),
        "name": str(d["name"]),
        "veg_type": str(d["veg_type"]),
        "jain_friendly": jain_friendly,
        "jain_known": jain_known,
        "spice_level": int(d["spice_level"]),
        "allergens": allergens_val,
        "allergens_known": allergens_known,
        "price": _q2(d["price"]),
        "prep_minutes": int(d["prep_minutes"]),
        "rating": _q2(d["rating"]),
        "is_available": True,
    }


def _restaurant_matches(row: tuple[Any, ...], exp: dict[str, Any]) -> bool:
    (
        _rid,
        name,
        city,
        cuisine,
        description,
        lat,
        lng,
        rating,
        open_hours,
        is_open,
        price_band,
    ) = row
    return (
        name == exp["name"]
        and city == exp["city"]
        and cuisine == exp["cuisine"]
        and description == exp["description"]
        and abs(float(lat) - exp["lat"]) < 1e-6
        and abs(float(lng) - exp["lng"]) < 1e-6
        and _q2(rating) == exp["rating"]
        and open_hours == exp["open_hours"]
        and bool(is_open) is exp["is_open"]
        and int(price_band) == exp["price_band"]
    )


def _dish_matches(row: tuple[Any, ...], exp: dict[str, Any]) -> bool:
    (
        _did,
        restaurant_id,
        name,
        veg_type,
        jain_friendly,
        jain_known,
        spice_level,
        allergens,
        allergens_known,
        price,
        prep_minutes,
        rating,
        is_available,
    ) = row
    actual_allergens = list(allergens) if allergens is not None else None
    actual_jain = bool(jain_friendly) if jain_friendly is not None else None
    return (
        restaurant_id == exp["restaurant_id"]
        and name == exp["name"]
        and veg_type == exp["veg_type"]
        and actual_jain is exp["jain_friendly"]
        and bool(jain_known) is exp["jain_known"]
        and int(spice_level) == exp["spice_level"]
        and actual_allergens == exp["allergens"]
        and bool(allergens_known) is exp["allergens_known"]
        and _q2(price) == exp["price"]
        and int(prep_minutes) == exp["prep_minutes"]
        and _q2(rating) == exp["rating"]
        and bool(is_available) is exp["is_available"]
    )


def is_dataset_complete(
    db: Session,
    expected_restaurants: dict[str, dict[str, Any]],
    expected_dishes: dict[str, dict[str, Any]],
) -> bool:
    """Verify every official restaurant and dish exists and matches expected schema metadata.

    Performs strictly two read-only SELECT queries with zero writes and never uses
    a synthetic seed marker or count-only shortcut. Non-official rows (user data or
    test probes) are ignored and preserved.
    """
    rest_rows = db.execute(
        select(
            Restaurant.id,
            Restaurant.name,
            Restaurant.city,
            Restaurant.cuisine,
            Restaurant.description,
            Restaurant.lat,
            Restaurant.lng,
            Restaurant.rating,
            Restaurant.open_hours,
            Restaurant.is_open,
            Restaurant.price_band,
        )
    ).all()
    rest_by_id = {str(r[0]): r for r in rest_rows if str(r[0]) in expected_restaurants}
    if len(rest_by_id) != len(expected_restaurants):
        return False
    for rid, exp in expected_restaurants.items():
        if not _restaurant_matches(rest_by_id[rid], exp):
            return False

    dish_rows = db.execute(
        select(
            Dish.id,
            Dish.restaurant_id,
            Dish.name,
            Dish.veg_type,
            Dish.jain_friendly,
            Dish.jain_known,
            Dish.spice_level,
            Dish.allergens,
            Dish.allergens_known,
            Dish.price,
            Dish.prep_minutes,
            Dish.rating,
            Dish.is_available,
        )
    ).all()
    dish_by_id = {str(d[0]): d for d in dish_rows if str(d[0]) in expected_dishes}
    if len(dish_by_id) != len(expected_dishes):
        return False
    for did, exp in expected_dishes.items():
        if not _dish_matches(dish_by_id[did], exp):
            return False

    return True


def _acquire_pg_seed_lock(db: Session) -> None:
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": _SEED_ADVISORY_LOCK_KEY})


def _sync_dataset_once(
    db: Session,
    expected_restaurants: dict[str, dict[str, Any]],
    expected_dishes: dict[str, dict[str, Any]],
    *,
    force: bool,
) -> dict[str, Any]:
    _acquire_pg_seed_lock(db)

    if not force and is_dataset_complete(db, expected_restaurants, expected_dishes):
        # Release any read transaction cleanly without writing to DB
        db.rollback()
        return {
            "restaurants_inserted": 0,
            "restaurants_updated": 0,
            "dishes_inserted": 0,
            "dishes_updated": 0,
            "skipped": True,
        }

    existing_rests = {r.id: r for r in db.scalars(select(Restaurant)).all()}
    rest_inserted = 0
    rest_updated = 0
    for rid, exp in expected_restaurants.items():
        obj = existing_rests.get(rid)
        if obj is None:
            db.add(Restaurant(**exp))
            rest_inserted += 1
        else:
            row_tuple = (
                obj.id,
                obj.name,
                obj.city,
                obj.cuisine,
                obj.description,
                obj.lat,
                obj.lng,
                obj.rating,
                obj.open_hours,
                obj.is_open,
                obj.price_band,
            )
            if not _restaurant_matches(row_tuple, exp):
                obj.name = exp["name"]
                obj.city = exp["city"]
                obj.cuisine = exp["cuisine"]
                obj.description = exp["description"]
                obj.lat = exp["lat"]
                obj.lng = exp["lng"]
                obj.rating = exp["rating"]
                obj.open_hours = exp["open_hours"]
                obj.is_open = exp["is_open"]
                obj.price_band = exp["price_band"]
                rest_updated += 1
    db.flush()

    existing_dishes = {d.id: d for d in db.scalars(select(Dish)).all()}
    dish_inserted = 0
    dish_updated = 0
    for did, exp in expected_dishes.items():
        obj = existing_dishes.get(did)
        if obj is None:
            db.add(Dish(**exp))
            dish_inserted += 1
        else:
            row_tuple = (
                obj.id,
                obj.restaurant_id,
                obj.name,
                obj.veg_type,
                obj.jain_friendly,
                obj.jain_known,
                obj.spice_level,
                obj.allergens,
                obj.allergens_known,
                obj.price,
                obj.prep_minutes,
                obj.rating,
                obj.is_available,
            )
            if not _dish_matches(row_tuple, exp):
                obj.restaurant_id = exp["restaurant_id"]
                obj.name = exp["name"]
                obj.veg_type = exp["veg_type"]
                obj.jain_friendly = exp["jain_friendly"]
                obj.jain_known = exp["jain_known"]
                obj.spice_level = exp["spice_level"]
                obj.allergens = exp["allergens"]
                obj.allergens_known = exp["allergens_known"]
                obj.price = exp["price"]
                obj.prep_minutes = exp["prep_minutes"]
                obj.rating = exp["rating"]
                obj.is_available = exp["is_available"]
                dish_updated += 1

    db.commit()
    return {
        "restaurants_inserted": rest_inserted,
        "restaurants_updated": rest_updated,
        "dishes_inserted": dish_inserted,
        "dishes_updated": dish_updated,
        "skipped": False,
    }


def import_dataset(
    db: Session,
    raw_dir: Path = RAW_DIR,
    *,
    force: bool = False,
) -> dict[str, Any]:
    restaurants_raw = json.loads((raw_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes_raw = json.loads((raw_dir / "dishes.json").read_text(encoding="utf-8"))
    expected_restaurants = {str(r["id"]): _normalize_restaurant(r) for r in restaurants_raw}
    expected_dishes = {str(d["id"]): _normalize_dish(d) for d in dishes_raw}

    bind = db.get_bind()
    is_sqlite = bind is not None and bind.dialect.name == "sqlite"

    max_attempts = 4
    for attempt in range(max_attempts):
        try:
            if is_sqlite:
                with _SQLITE_SEED_LOCK:
                    return _sync_dataset_once(
                        db,
                        expected_restaurants,
                        expected_dishes,
                        force=force,
                    )
            return _sync_dataset_once(
                db,
                expected_restaurants,
                expected_dishes,
                force=force,
            )
        except (IntegrityError, OperationalError):
            db.rollback()
            if attempt == max_attempts - 1:
                raise
            # Another concurrent process/thread won the race; re-check completeness next iteration
    raise RuntimeError("Dataset seeding failed after bounded retries.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Idempotently seed official Twiggy Genie dataset.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reconcile all official dataset rows even if the completeness check passes.",
    )
    args = parser.parse_args(argv)

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        stats = import_dataset(db, force=args.force)
    print(json.dumps({"status": "ok", **stats}, indent=2))


if __name__ == "__main__":
    main()
