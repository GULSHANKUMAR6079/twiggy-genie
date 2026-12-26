"""Shared commerce service — single source of truth for REST API, MCP server, and Genie agent.

Every restaurant query, menu lookup, cart mutation, order preview, atomic order
placement, lifecycle progression, and cancellation goes through this module.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.orm.attributes import set_committed_value

from app.core.config import get_settings
from app.core.constants import CITY_CENTERS, canonicalize_city
from app.core.errors import AppError, ConflictError, ForbiddenError, NotFoundError, PolicyViolationError
from app.core.logging import get_logger, log_event
from app.core.security import generate_confirmation_id, generate_order_number
from app.models.entities import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatusEvent,
    Restaurant,
    User,
    new_uuid,
)
from app.schemas.commerce import (
    CartItemOut,
    CartOut,
    DishOut,
    EtaOut,
    MenuResponse,
    OrderItemOut,
    OrderOut,
    OrderPreviewOut,
    OrderStatusEventOut,
    OrderTrackOut,
    RestaurantSummaryOut,
)
from app.services.eta import estimate_eta, haversine_km
from app.services.lifecycle import (
    OrderStatus,
    SimDurations,
    assert_transition,
    can_cancel,
    customer_transition_note,
    estimated_delivery_at,
    pending_transitions,
    status_label,
)
from app.services.policy_engine import (
    evaluate_budget,
    is_allergen_safe,
    is_diet_compatible,
    is_jain_metadata_known,
    validate_dish_for_user,
    validate_restaurant_open,
)

logger = get_logger("commerce")


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _sim_durations() -> SimDurations:
    s = get_settings()
    return SimDurations(
        placed=s.sim_placed_seconds,
        accepted=s.sim_accepted_seconds,
        preparing=s.sim_preparing_seconds,
        out_for_delivery=s.sim_out_for_delivery_seconds,
    )


def _get_user_delivery_address(user: User, fallback_city: str | None = None) -> dict[str, Any]:
    default_addr = next((a for a in user.addresses if a.is_default), None)
    if default_addr is None and user.addresses:
        default_addr = user.addresses[0]
    if default_addr is not None:
        return {
            "id": default_addr.id,
            "label": default_addr.label,
            "line1": default_addr.line1,
            "city": default_addr.city,
            "lat": default_addr.lat,
            "lng": default_addr.lng,
        }
    city = canonicalize_city(fallback_city or user.profile.city or "Bengaluru")
    lat, lng = CITY_CENTERS.get(city, CITY_CENTERS["Bengaluru"])
    return {
        "id": None,
        "label": "City Center",
        "line1": f"{city} City Center",
        "city": city,
        "lat": lat,
        "lng": lng,
    }


def _compute_eta_for_restaurant(
    restaurant: Restaurant,
    user: User,
    prep_minutes: int,
) -> EtaOut:
    settings = get_settings()
    addr = _get_user_delivery_address(user, fallback_city=restaurant.city)
    # If browsing a different city than the user's saved address, measure from that city's center
    if addr["city"].lower() != restaurant.city.lower():
        lat, lng = CITY_CENTERS.get(restaurant.city, (restaurant.lat, restaurant.lng))
    else:
        lat, lng = float(addr["lat"]), float(addr["lng"])
    dist_km = haversine_km(lat, lng, restaurant.lat, restaurant.lng)
    est = estimate_eta(
        prep_minutes=prep_minutes,
        distance_km=dist_km,
        avg_speed_kmph=settings.eta_avg_speed_kmph,
        handoff_minutes=settings.eta_handoff_minutes,
    )
    return EtaOut(
        prep_minutes=est.prep_minutes,
        travel_minutes=est.travel_minutes,
        handoff_minutes=est.handoff_minutes,
        distance_km=est.distance_km,
        total_minutes=est.total_minutes,
        simulated=est.simulated,
        method=est.method,
    )


def _dish_to_out(dish: Dish, restaurant: Restaurant, user: User) -> DishOut:
    diet_ok, diet_reason = is_diet_compatible(user.profile.diet, dish)
    allergen_ok, allergen_reason, _ = is_allergen_safe(user.profile.allergens, dish)
    compatible = diet_ok and allergen_ok and dish.is_available and restaurant.is_open
    reason = None
    if not restaurant.is_open:
        reason = "Restaurant is currently closed."
    elif not dish.is_available:
        reason = "Dish is currently unavailable."
    elif not diet_ok:
        reason = diet_reason
    elif not allergen_ok:
        reason = allergen_reason

    return DishOut(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        cuisine=restaurant.cuisine,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        jain_known=is_jain_metadata_known(dish),
        spice_level=dish.spice_level,
        allergens=list(dish.allergens) if dish.allergens is not None else None,
        allergens_known=dish.allergens_known,
        price=Decimal(dish.price).quantize(Decimal("0.01")),
        prep_minutes=dish.prep_minutes,
        rating=Decimal(dish.rating).quantize(Decimal("0.01")),
        is_available=dish.is_available,
        compatible_with_profile=compatible,
        incompatibility_reason=reason,
    )


def search_restaurants(
    db: Session,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    price_band: int | None = None,
    min_rating: Decimal | None = None,
    max_eta_minutes: int | None = None,
    open_only: bool | None = None,
    query: str | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    respect_profile: bool = False,
    limit: int = 20,
) -> list[RestaurantSummaryOut]:
    stmt = select(Restaurant).options(joinedload(Restaurant.dishes))

    effective_city = canonicalize_city(city) if city else None
    if effective_city:
        stmt = stmt.where(Restaurant.city.ilike(effective_city))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if price_band is not None:
        stmt = stmt.where(Restaurant.price_band == price_band)
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if open_only is True:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    elif open_only is False:
        stmt = stmt.where(Restaurant.is_open.is_(False))

    restaurants = db.scalars(stmt).unique().all()
    q_norm = query.strip().lower() if query and query.strip() else None

    results: list[RestaurantSummaryOut] = []
    for rest in restaurants:
        dishes = [d for d in rest.dishes if d.is_available]
        if not dishes:
            continue

        # Check restaurant-level keyword match vs dish-level keyword match
        rest_matches_query = (
            q_norm is None
            or q_norm in rest.name.lower()
            or q_norm in rest.cuisine.lower()
            or q_norm in rest.id.lower()
        )

        # Filter dishes according to requested criteria
        candidate_dishes: list[Dish] = []
        for d in dishes:
            if veg_only and d.veg_type != "veg":
                continue
            if jain_only and not (d.veg_type == "veg" and is_jain_metadata_known(d) and d.jain_friendly is True):
                continue
            if min_price is not None and Decimal(d.price) < min_price:
                continue
            if max_price is not None and Decimal(d.price) > max_price:
                continue
            if min_spice is not None and d.spice_level < min_spice:
                continue
            if max_spice is not None and d.spice_level > max_spice:
                continue
            if respect_profile:
                diet_ok, _ = is_diet_compatible(user.profile.diet, d)
                allergen_ok, _, _ = is_allergen_safe(user.profile.allergens, d)
                if not (diet_ok and allergen_ok):
                    continue
            if q_norm is not None and not rest_matches_query:
                # Match all whitespace tokens in dish name or cuisine
                tokens = [t for t in q_norm.split() if len(t) > 1]
                haystack = f"{d.name} {rest.cuisine} {rest.name}".lower()
                if not all(tok in haystack for tok in tokens):
                    continue
            candidate_dishes.append(d)

        if not candidate_dishes:
            continue

        # Estimate ETA using fastest matching dish (or restaurant min prep)
        min_prep = min(d.prep_minutes for d in candidate_dishes)
        eta = _compute_eta_for_restaurant(rest, user, prep_minutes=min_prep)
        if max_eta_minutes is not None:
            # Keep only dishes whose prep + travel <= max_eta_minutes
            fast_dishes = []
            for d in candidate_dishes:
                d_eta = _compute_eta_for_restaurant(rest, user, prep_minutes=d.prep_minutes)
                if d_eta.total_minutes <= max_eta_minutes:
                    fast_dishes.append(d)
            if not fast_dishes:
                continue
            candidate_dishes = fast_dishes
            eta = _compute_eta_for_restaurant(
                rest, user, prep_minutes=min(d.prep_minutes for d in candidate_dishes)
            )

        # Sort matching dishes by rating desc, then price asc
        candidate_dishes.sort(key=lambda d: (-Decimal(d.rating), Decimal(d.price)))
        prices = [Decimal(d.price) for d in dishes]
        results.append(
            RestaurantSummaryOut(
                id=rest.id,
                name=rest.name,
                city=rest.city,
                cuisine=rest.cuisine,
                description=rest.description,
                lat=rest.lat,
                lng=rest.lng,
                rating=Decimal(rest.rating).quantize(Decimal("0.01")),
                open_hours=rest.open_hours,
                is_open=rest.is_open,
                price_band=rest.price_band,
                eta=eta,
                min_dish_price=min(prices).quantize(Decimal("0.01")),
                max_dish_price=max(prices).quantize(Decimal("0.01")),
                veg_dish_count=sum(1 for d in dishes if d.veg_type == "veg"),
                jain_dish_count=sum(1 for d in dishes if is_jain_metadata_known(d) and d.jain_friendly is True),
                matching_dishes=[_dish_to_out(d, rest, user) for d in candidate_dishes[:5]],
            )
        )

    # Sort: open first, then rating desc, then ETA asc
    results.sort(key=lambda r: (not r.is_open, -r.rating, r.eta.total_minutes))
    return results[: max(1, min(limit, 120))]


def _restaurant_to_summary(rest: Restaurant, user: User) -> RestaurantSummaryOut:
    dishes = [d for d in rest.dishes if d.is_available]
    min_prep = min((d.prep_minutes for d in dishes), default=15)
    eta = _compute_eta_for_restaurant(rest, user, prep_minutes=min_prep)
    prices = [Decimal(d.price) for d in dishes]
    return RestaurantSummaryOut(
        id=rest.id,
        name=rest.name,
        city=rest.city,
        cuisine=rest.cuisine,
        description=rest.description,
        lat=rest.lat,
        lng=rest.lng,
        rating=Decimal(rest.rating).quantize(Decimal("0.01")),
        open_hours=rest.open_hours,
        is_open=rest.is_open,
        price_band=rest.price_band,
        eta=eta,
        min_dish_price=min(prices).quantize(Decimal("0.01")) if prices else None,
        max_dish_price=max(prices).quantize(Decimal("0.01")) if prices else None,
        veg_dish_count=sum(1 for d in dishes if d.veg_type == "veg"),
        jain_dish_count=sum(1 for d in dishes if is_jain_metadata_known(d) and d.jain_friendly is True),
        matching_dishes=[],
    )


def get_restaurant(db: Session, user: User, restaurant_id: str) -> RestaurantSummaryOut:
    stmt = (
        select(Restaurant)
        .options(joinedload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id.strip().upper())
    )
    rest = db.scalars(stmt).unique().first()
    if rest is None:
        raise NotFoundError(code="RESTAURANT_NOT_FOUND", message=f"Restaurant '{restaurant_id}' was not found.")
    return _restaurant_to_summary(rest, user)


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
    *,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: Decimal | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    query: str | None = None,
    compatible_only: bool = False,
) -> MenuResponse:
    stmt = (
        select(Restaurant)
        .options(joinedload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id.strip().upper())
    )
    rest = db.scalars(stmt).unique().first()
    if rest is None:
        raise NotFoundError(code="RESTAURANT_NOT_FOUND", message=f"Restaurant '{restaurant_id}' was not found.")

    summary = _restaurant_to_summary(rest, user)
    q_norm = query.strip().lower() if query and query.strip() else None

    out_dishes: list[DishOut] = []
    for d in sorted(rest.dishes, key=lambda x: x.id):
        if veg_only and d.veg_type != "veg":
            continue
        if jain_only and not (d.veg_type == "veg" and is_jain_metadata_known(d) and d.jain_friendly is True):
            continue
        if max_price is not None and Decimal(d.price) > max_price:
            continue
        if min_spice is not None and d.spice_level < min_spice:
            continue
        if max_spice is not None and d.spice_level > max_spice:
            continue
        if q_norm is not None and q_norm not in d.name.lower():
            continue
        dish_out = _dish_to_out(d, rest, user)
        if compatible_only and not dish_out.compatible_with_profile:
            continue
        out_dishes.append(dish_out)

    return MenuResponse(restaurant=summary, dishes=out_dishes, total_dishes=len(out_dishes))


def _is_postgresql(db: Session) -> bool:
    return db.bind is not None and db.bind.dialect.name == "postgresql"


def _ensure_cart_row_exists(db: Session, user_id: str) -> None:
    """Idempotently ensure a Cart row exists for `user_id` without leaking UniqueViolation
    under concurrent first-time requests and without committing the outer transaction."""
    values = {
        "id": new_uuid(),
        "user_id": user_id,
        "version": 1,
        "updated_at": datetime.now(UTC),
    }
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql":
        db.execute(pg_insert(Cart).values(**values).on_conflict_do_nothing(index_elements=["user_id"]))
    elif dialect == "sqlite":
        db.execute(sqlite_insert(Cart).values(**values).on_conflict_do_nothing(index_elements=["user_id"]))
    else:
        db.add(Cart(**values))
    db.flush()


def _load_or_create_cart(
    db: Session,
    user: User,
    *,
    for_update: bool = False,
    load_item_restaurants: bool = False,
) -> Cart:
    """Load (or safely create) the user's cart.

    When `for_update=True` on PostgreSQL, acquires an exclusive `SELECT ... FOR UPDATE`
    row lock on `carts` FIRST (before reading `cart_items`), then loads the eager graph
    with `populate_existing=True` in a fresh post-lock READ COMMITTED snapshot. This
    serializes all per-user cart mutations in one consistent lock order (`carts` ->
    `cart_items`) without introducing an extra commit inside the lock.
    """
    item_load = joinedload(Cart.items).joinedload(CartItem.dish)
    if load_item_restaurants:
        item_load = item_load.joinedload(Dish.restaurant)

    if for_update and _is_postgresql(db):
        cart_id = db.scalar(select(Cart.id).where(Cart.user_id == user.id).with_for_update())
        if cart_id is None:
            _ensure_cart_row_exists(db, user.id)
            cart_id = db.scalar(select(Cart.id).where(Cart.user_id == user.id).with_for_update())
        assert cart_id is not None
        stmt = (
            select(Cart)
            .options(joinedload(Cart.restaurant), item_load)
            .where(Cart.id == cart_id)
            .execution_options(populate_existing=True)
        )
        return db.scalars(stmt).unique().one()

    stmt = (
        select(Cart)
        .options(joinedload(Cart.restaurant), item_load)
        .where(Cart.user_id == user.id)
    )
    if for_update:
        stmt = stmt.execution_options(populate_existing=True)
    cart = db.scalars(stmt).unique().first()
    if cart is None:
        _ensure_cart_row_exists(db, user.id)
        if not for_update:
            db.commit()
        cart = db.scalars(stmt.execution_options(populate_existing=True)).unique().one()
    return cart


def _compute_cart_snapshot_hash(cart: Cart) -> str:
    canonical = {
        "restaurant_id": cart.restaurant_id,
        "items": [
            {
                "dish_id": item.dish_id,
                "quantity": item.quantity,
                "unit_price": f"{Decimal(item.dish.price):.2f}",
            }
            for item in sorted(cart.items, key=lambda i: i.dish_id)
        ],
    }
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _serialize_cart(cart: Cart, user: User) -> CartOut:
    settings = get_settings()
    items_out: list[CartItemOut] = []
    subtotal = Decimal("0.00")
    warnings: list[dict[str, Any]] = []

    for item in cart.items:
        unit_price = Decimal(item.dish.price).quantize(Decimal("0.01"))
        line_total = (unit_price * item.quantity).quantize(Decimal("0.01"))
        subtotal += line_total
        items_out.append(
            CartItemOut(
                id=item.id,
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                veg_type=item.dish.veg_type,
                jain_friendly=item.dish.jain_friendly,
                jain_known=is_jain_metadata_known(item.dish),
                spice_level=item.dish.spice_level,
                allergens=list(item.dish.allergens) if item.dish.allergens is not None else None,
                unit_price=unit_price,
                quantity=item.quantity,
                line_total=line_total,
                prep_minutes=item.dish.prep_minutes,
            )
        )
        # Re-check policy warnings if user edited profile after adding item
        if cart.restaurant is not None:
            try:
                validate_dish_for_user(user.profile, cart.restaurant, item.dish)
            except PolicyViolationError as exc:
                warnings.append({"code": exc.code, "dish_id": item.dish_id, "message": exc.message})

    delivery_fee = settings.delivery_fee_inr.quantize(Decimal("0.01")) if items_out else Decimal("0.00")
    total_amount = (subtotal + delivery_fee).quantize(Decimal("0.01"))

    if items_out:
        budget_eval = evaluate_budget(user.profile, total_amount)
        warnings.extend(budget_eval.warnings)

    eta = None
    if items_out and cart.restaurant is not None:
        max_prep = max(i.prep_minutes for i in items_out)
        eta = _compute_eta_for_restaurant(cart.restaurant, user, prep_minutes=max_prep)

    return CartOut(
        cart_id=cart.id,
        restaurant_id=cart.restaurant_id,
        restaurant_name=cart.restaurant.name if cart.restaurant else None,
        restaurant_is_open=cart.restaurant.is_open if cart.restaurant else None,
        version=cart.version,
        items=items_out,
        item_count=sum(i.quantity for i in items_out),
        subtotal=subtotal.quantize(Decimal("0.01")),
        delivery_fee=delivery_fee,
        total_amount=total_amount,
        eta=eta,
        warnings=warnings,
    )


def get_cart(db: Session, user: User) -> CartOut:
    cart = _load_or_create_cart(db, user)
    return _serialize_cart(cart, user)


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    *,
    replace_cart: bool = False,
) -> CartOut:
    if quantity < 1 or quantity > 50:
        raise AppError(code="INVALID_QUANTITY", message="Quantity must be between 1 and 50.", status_code=422)

    dish = db.scalars(
        select(Dish).options(joinedload(Dish.restaurant)).where(Dish.id == dish_id.strip().upper())
    ).first()
    if dish is None:
        raise NotFoundError(code="DISH_NOT_FOUND", message=f"Dish '{dish_id}' was not found.")

    restaurant = dish.restaurant
    try:
        validate_dish_for_user(user.profile, restaurant, dish)
    except PolicyViolationError as exc:
        log_event(
            logger,
            "policy_violation_add_to_cart",
            user_id=user.id,
            code=exc.code,
            dish_id=dish.id,
            restaurant_id=restaurant.id,
        )
        raise

    cart = _load_or_create_cart(db, user, for_update=True)
    if replace_cart and cart.items:
        db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        set_committed_value(cart, "items", [])
        cart.restaurant_id = None
        cart.restaurant = None
    elif cart.items and cart.restaurant_id and cart.restaurant_id != restaurant.id:
        raise ConflictError(
            code="DIFFERENT_RESTAURANT_IN_CART",
            message=(
                f"Your cart currently contains items from '{cart.restaurant.name}' ({cart.restaurant_id}). "
                f"Clear your cart before adding items from '{restaurant.name}' ({restaurant.id})."
            ),
            details={
                "current_restaurant_id": cart.restaurant_id,
                "requested_restaurant_id": restaurant.id,
            },
        )

    cart.restaurant_id = restaurant.id
    cart.restaurant = restaurant
    existing = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing is not None:
        new_qty = existing.quantity + quantity
        if new_qty > 50:
            raise AppError(
                code="INVALID_QUANTITY",
                message="Total quantity for a single dish cannot exceed 50.",
                status_code=422,
            )
        existing.quantity = new_qty
    else:
        now = datetime.now(UTC)
        new_item = CartItem(
            id=new_uuid(),
            cart_id=cart.id,
            dish_id=dish.id,
            quantity=quantity,
            created_at=now,
            updated_at=now,
        )
        new_item.dish = dish
        cart.items.append(new_item)

    cart.version += 1
    db.commit()
    if db.expire_on_commit:
        cart = _load_or_create_cart(db, user)
    return _serialize_cart(cart, user)


def update_cart_item(db: Session, user: User, item_id: str, quantity: int) -> CartOut:
    if quantity < 0 or quantity > 50:
        raise AppError(code="INVALID_QUANTITY", message="Quantity must be between 0 and 50.", status_code=422)

    if _is_postgresql(db):
        # Acquire per-user cart row lock FIRST so lock order is strictly `carts -> cart_items`
        # across every cart mutation, preventing deadlocks and stale snapshots.
        cart = _load_or_create_cart(db, user, for_update=True, load_item_restaurants=True)
        item = next((i for i in cart.items if i.id == item_id), None)
        if item is None:
            owner_id = db.scalar(
                select(Cart.user_id)
                .join(CartItem, CartItem.cart_id == Cart.id)
                .where(CartItem.id == item_id)
            )
            if owner_id is not None and owner_id != user.id:
                raise ForbiddenError(code="CART_OWNERSHIP_VIOLATION", message="You cannot modify another user's cart.")
            raise NotFoundError(code="CART_ITEM_NOT_FOUND", message=f"Cart item '{item_id}' not found.")
    else:
        item = db.scalars(
            select(CartItem)
            .options(
                joinedload(CartItem.cart).joinedload(Cart.restaurant),
                joinedload(CartItem.cart).joinedload(Cart.items).joinedload(CartItem.dish),
                joinedload(CartItem.dish).joinedload(Dish.restaurant),
            )
            .where(CartItem.id == item_id)
        ).unique().first()
        if item is None:
            raise NotFoundError(code="CART_ITEM_NOT_FOUND", message=f"Cart item '{item_id}' not found.")
        if item.cart.user_id != user.id:
            raise ForbiddenError(code="CART_OWNERSHIP_VIOLATION", message="You cannot modify another user's cart.")
        cart = item.cart

    if quantity == 0:
        cart.items.remove(item)
        if not cart.items:
            cart.restaurant_id = None
            cart.restaurant = None
    else:
        validate_dish_for_user(user.profile, item.dish.restaurant, item.dish)
        item.quantity = quantity

    cart.version += 1
    db.commit()
    if db.expire_on_commit:
        cart = _load_or_create_cart(db, user)
    return _serialize_cart(cart, user)


def set_cart_dish_quantity(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int,
    *,
    replace_cart: bool = False,
) -> CartOut:
    """Set exact quantity (or remove when quantity == 0) for a dish in the user's cart
    within a single transaction and without redundant cart reloads."""
    if quantity < 0 or quantity > 50:
        raise AppError(code="INVALID_QUANTITY", message="Quantity must be between 0 and 50.", status_code=422)

    if replace_cart and quantity > 0:
        return add_to_cart(db, user, dish_id=dish_id, quantity=quantity, replace_cart=True)

    dish_id_norm = dish_id.strip().upper()
    cart = _load_or_create_cart(db, user, for_update=True)
    if replace_cart and quantity == 0:
        if cart.items:
            db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
            set_committed_value(cart, "items", [])
            cart.restaurant_id = None
            cart.restaurant = None
            cart.version += 1
            db.commit()
            if db.expire_on_commit:
                cart = _load_or_create_cart(db, user)
        return _serialize_cart(cart, user)

    target = next((i for i in cart.items if i.dish_id == dish_id_norm), None)
    if quantity == 0:
        if target is None:
            return _serialize_cart(cart, user)
        cart.items.remove(target)
        if not cart.items:
            cart.restaurant_id = None
            cart.restaurant = None
        cart.version += 1
        db.commit()
        if db.expire_on_commit:
            cart = _load_or_create_cart(db, user)
        return _serialize_cart(cart, user)

    if target is None:
        return add_to_cart(db, user, dish_id=dish_id_norm, quantity=quantity, replace_cart=replace_cart)

    restaurant = cart.restaurant
    if restaurant is None:
        restaurant = db.get(Restaurant, target.dish.restaurant_id)
    assert restaurant is not None
    validate_dish_for_user(user.profile, restaurant, target.dish)
    target.quantity = quantity
    cart.version += 1
    db.commit()
    if db.expire_on_commit:
        cart = _load_or_create_cart(db, user)
    return _serialize_cart(cart, user)


def remove_cart_item(db: Session, user: User, item_id: str) -> CartOut:
    return update_cart_item(db, user, item_id, quantity=0)


def clear_cart(db: Session, user: User) -> CartOut:
    cart = _load_or_create_cart(db, user, for_update=True)
    if cart.items:
        db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        set_committed_value(cart, "items", [])
    cart.restaurant_id = None
    cart.restaurant = None
    cart.version += 1
    db.commit()
    if db.expire_on_commit:
        cart = _load_or_create_cart(db, user)
    return _serialize_cart(cart, user)


def preview_order(db: Session, user: User, now: datetime | None = None) -> OrderPreviewOut:
    settings = get_settings()
    current_time = _ensure_utc(now or datetime.now(UTC))
    cart = _load_or_create_cart(db, user)

    if not cart.items or cart.restaurant is None:
        raise AppError(code="EMPTY_CART", message="Cannot preview order because your cart is empty.", status_code=400)

    restaurant = cart.restaurant
    validate_restaurant_open(restaurant)
    for item in cart.items:
        validate_dish_for_user(user.profile, restaurant, item.dish)

    cart_out = _serialize_cart(cart, user)
    assert cart_out.eta is not None
    budget_eval = evaluate_budget(user.profile, cart_out.total_amount)
    delivery_address = _get_user_delivery_address(user, fallback_city=restaurant.city)
    snapshot_hash = _compute_cart_snapshot_hash(cart)
    confirmation_id = generate_confirmation_id()
    expires_at = current_time + timedelta(seconds=settings.confirmation_ttl_seconds)

    snapshot_payload = {
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "items": [i.model_dump(mode="json") for i in cart_out.items],
        "subtotal": str(cart_out.subtotal),
        "delivery_fee": str(cart_out.delivery_fee),
        "total_amount": str(cart_out.total_amount),
        "eta": cart_out.eta.model_dump(mode="json"),
        "delivery_address": delivery_address,
    }

    confirmation = OrderConfirmation(
        id=confirmation_id,
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=restaurant.id,
        address_id=delivery_address.get("id"),
        cart_version=cart.version,
        cart_snapshot_hash=snapshot_hash,
        snapshot_json=snapshot_payload,
        subtotal=cart_out.subtotal,
        delivery_fee=cart_out.delivery_fee,
        total_amount=cart_out.total_amount,
        eta_minutes=cart_out.eta.total_minutes,
        requires_high_value_reconfirm=budget_eval.requires_high_value_reconfirm,
        warnings_json=budget_eval.warnings,
        expires_at=expires_at,
        created_at=current_time,
    )
    db.add(confirmation)
    db.commit()

    log_event(
        logger,
        "order_preview_created",
        user_id=user.id,
        restaurant_id=restaurant.id,
        total_amount=str(cart_out.total_amount),
        requires_high_value_reconfirm=budget_eval.requires_high_value_reconfirm,
    )

    return OrderPreviewOut(
        confirmation_id=confirmation_id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        cart_version=cart.version,
        items=cart_out.items,
        subtotal=cart_out.subtotal,
        delivery_fee=cart_out.delivery_fee,
        total_amount=cart_out.total_amount,
        eta=cart_out.eta,
        delivery_address=delivery_address,
        requires_high_value_reconfirm=budget_eval.requires_high_value_reconfirm,
        warnings=budget_eval.warnings,
        expires_at=expires_at,
    )


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    *,
    high_value_confirmed: bool = False,
    now: datetime | None = None,
) -> OrderOut:
    current_time = _ensure_utc(now or datetime.now(UTC))
    cid = (confirmation_id or "").strip()
    if not cid:
        raise AppError(
            code="MISSING_CONFIRMATION_ID",
            message="A valid confirmation_id from preview_order is required to place an order.",
            status_code=400,
        )

    # Lock confirmation row on PostgreSQL; atomic conditional UPDATE below handles all backends
    stmt = select(OrderConfirmation).where(OrderConfirmation.id == cid)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    conf = db.scalar(stmt)
    if conf is None:
        raise NotFoundError(
            code="CONFIRMATION_NOT_FOUND",
            message="Invalid confirmation_id. Call preview_order first to obtain a valid confirmation.",
        )

    if conf.user_id != user.id:
        log_event(logger, "confirmation_ownership_violation", user_id=user.id, target_owner=conf.user_id)
        raise ForbiddenError(
            code="CONFIRMATION_OWNERSHIP_MISMATCH",
            message="This confirmation_id belongs to another user and cannot be used.",
        )

    if conf.consumed_at is not None:
        details: dict[str, Any] | None = None
        if conf.order_id:
            existing_order_number = db.scalar(
                select(Order.order_number).where(Order.id == conf.order_id)
            )
            details = {"order_id": conf.order_id}
            if existing_order_number:
                details["order_number"] = existing_order_number
        raise ConflictError(
            code="CONFIRMATION_ALREADY_USED",
            message="This confirmation_id has already been used to place an order.",
            details=details,
        )

    if _ensure_utc(conf.expires_at) <= current_time:
        raise ConflictError(
            code="CONFIRMATION_EXPIRED",
            message="This order confirmation has expired. Please run preview_order again.",
        )

    if conf.requires_high_value_reconfirm and not high_value_confirmed:
        raise PolicyViolationError(
            code="HIGH_VALUE_CONFIRMATION_REQUIRED",
            message=(
                f"Order total ₹{Decimal(conf.total_amount):.2f} exceeds ₹{get_settings().high_value_order_threshold:.2f}. "
                "Explicit second confirmation (high_value_confirmed=true) is required before placing this order."
            ),
            details={
                "total_amount": str(conf.total_amount),
                "threshold": str(get_settings().high_value_order_threshold),
                "confirmation_id": conf.id,
            },
            status_code=422,
        )

    cart = _load_or_create_cart(db, user, for_update=True)
    if not cart.items or cart.restaurant is None:
        raise ConflictError(
            code="CART_MODIFIED_AFTER_PREVIEW",
            message="Cart is empty or changed after preview_order. Please generate a new preview.",
        )

    current_hash = _compute_cart_snapshot_hash(cart)
    if cart.version != conf.cart_version or current_hash != conf.cart_snapshot_hash:
        raise ConflictError(
            code="CART_MODIFIED_AFTER_PREVIEW",
            message="Cart was modified after preview_order was called. Please call preview_order again.",
            details={"preview_version": conf.cart_version, "current_version": cart.version},
        )

    # Final mandatory backend revalidation immediately before order creation
    restaurant = cart.restaurant
    validate_restaurant_open(restaurant)
    for item in cart.items:
        validate_dish_for_user(user.profile, restaurant, item.dish)

    cart_out = _serialize_cart(cart, user)
    if cart_out.total_amount != Decimal(conf.total_amount).quantize(Decimal("0.01")):
        raise ConflictError(
            code="PRICE_CHANGED_AFTER_PREVIEW",
            message="Authoritative prices changed after preview. Please call preview_order again.",
        )

    # Atomic single-use confirmation consumption — prevents race conditions / duplicate orders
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
        raise ConflictError(
            code="CONFIRMATION_ALREADY_USED",
            message="This confirmation_id has already been consumed by a concurrent request.",
        )

    est_deliv = estimated_delivery_at(current_time, _sim_durations())
    delivery_address = conf.snapshot_json.get("delivery_address") or _get_user_delivery_address(user, restaurant.city)

    order = _insert_order_with_unique_number(
        db,
        user=user,
        restaurant=restaurant,
        confirmation_id=conf.id,
        delivery_address=delivery_address,
        subtotal=cart_out.subtotal,
        delivery_fee=cart_out.delivery_fee,
        total_amount=cart_out.total_amount,
        eta_minutes=conf.eta_minutes,
        placed_at=current_time,
        est_delivery_at=est_deliv,
    )

    for item in cart.items:
        unit_price = Decimal(item.dish.price).quantize(Decimal("0.01"))
        order.items.append(
            OrderItem(
                id=new_uuid(),
                order_id=order.id,
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                veg_type=item.dish.veg_type,
                jain_friendly=item.dish.jain_friendly,
                unit_price=unit_price,
                quantity=item.quantity,
                line_total=(unit_price * item.quantity).quantize(Decimal("0.01")),
            )
        )

    order.events.append(
        OrderStatusEvent(
            id=new_uuid(),
            order_id=order.id,
            from_status=None,
            to_status=OrderStatus.PLACED.value,
            note=customer_transition_note(OrderStatus.PLACED),
            occurred_at=current_time,
        )
    )

    conf.order_id = order.id
    # Clear cart cleanly
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    set_committed_value(cart, "items", [])
    cart.restaurant_id = None
    cart.restaurant = None
    cart.version += 1

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if _is_confirmation_duplicate_conflict(exc):
            raise ConflictError(
                code="DUPLICATE_ORDER_PREVENTED",
                message="Duplicate order submission was prevented.",
            ) from exc
        raise AppError(
            code="ORDER_PERSISTENCE_ERROR",
            message="Unable to persist order due to a database integrity error.",
            status_code=500,
        ) from exc

    log_event(
        logger,
        "order_placed",
        user_id=user.id,
        order_id=order.id,
        order_number=order.order_number,
        restaurant_id=restaurant.id,
        total_amount=str(order.total_amount),
    )

    if db.expire_on_commit:
        return get_order(db, user, order.id, now=current_time)
    return _order_to_out(order)


_PUBLIC_ORDER_NUMBER_RE = re.compile(r"^(?:order\s*)?#?\s*(tg-\d{4,10})$", re.I)
MAX_ORDER_NUMBER_ATTEMPTS = 12


def normalize_public_order_number(raw: str | None) -> str | None:
    """Return canonical public Order Number (e.g. 'TG-10482') if `raw` matches a customer
    order reference ('TG-10482', '#TG-10482', 'Order #TG-10482', 'tg-10482'), else None."""
    if not raw:
        return None
    match = _PUBLIC_ORDER_NUMBER_RE.match(raw.strip())
    return match.group(1).upper() if match else None


def _is_order_number_conflict(exc: IntegrityError) -> bool:
    """Return True strictly for a unique-constraint collision on `orders.order_number`.

    On PostgreSQL (psycopg), requires SQLSTATE 23505 (UniqueViolation) AND
    diag.constraint_name == "uq_orders_order_number". Never retries NotNullViolation (23502),
    ForeignKeyViolation (23503), CheckViolation (23514), or unrelated unique constraints.
    On SQLite, matches strictly the exact unique constraint error for `orders.order_number`.
    """
    orig = exc.orig
    sqlstate = getattr(orig, "sqlstate", None)
    if sqlstate is not None:
        constraint_name = getattr(getattr(orig, "diag", None), "constraint_name", None)
        return sqlstate == "23505" and constraint_name == "uq_orders_order_number"
    msg = str(orig or exc).strip().lower()
    return "unique constraint failed: orders.order_number" in msg


def _is_confirmation_duplicate_conflict(exc: IntegrityError) -> bool:
    """Return True strictly for a unique-constraint violation on `orders.confirmation_id`."""
    orig = exc.orig
    sqlstate = getattr(orig, "sqlstate", None)
    if sqlstate is not None:
        constraint_name = getattr(getattr(orig, "diag", None), "constraint_name", None)
        return sqlstate == "23505" and constraint_name == "orders_confirmation_id_key"
    msg = str(orig or exc).strip().lower()
    return "unique constraint failed: orders.confirmation_id" in msg


def _insert_order_with_unique_number(
    db: Session,
    *,
    user: User,
    restaurant: Restaurant,
    confirmation_id: str,
    delivery_address: dict[str, Any],
    subtotal: Decimal,
    delivery_fee: Decimal,
    total_amount: Decimal,
    eta_minutes: int,
    placed_at: datetime,
    est_delivery_at: datetime,
) -> Order:
    """Insert an Order row with a server-generated, concurrency-safe unique public order_number.

    Uses SAVEPOINT (`db.begin_nested()`) so a rare concurrent random collision rolls back
    only the attempted INSERT and retries cleanly without disturbing the outer transaction.
    """
    for attempt in range(MAX_ORDER_NUMBER_ATTEMPTS):
        digits = 5 if attempt < 8 else 6
        candidate_number = generate_order_number(digits=digits)
        if db.scalar(select(Order.id).where(Order.order_number == candidate_number)) is not None:
            continue

        order = Order(
            id=new_uuid(),
            order_number=candidate_number,
            user_id=user.id,
            restaurant_id=restaurant.id,
            confirmation_id=confirmation_id,
            delivery_address_snapshot=delivery_address,
            status=OrderStatus.PLACED.value,
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            total_amount=total_amount,
            eta_minutes=eta_minutes,
            placed_at=placed_at,
            estimated_delivery_at=est_delivery_at,
            updated_at=placed_at,
        )
        order.restaurant = restaurant
        try:
            with db.begin_nested():
                db.add(order)
                db.flush()
            return order
        except IntegrityError as exc:
            if _is_order_number_conflict(exc):
                continue
            db.rollback()
            if _is_confirmation_duplicate_conflict(exc):
                raise ConflictError(
                    code="DUPLICATE_ORDER_PREVENTED",
                    message="Duplicate order submission was prevented.",
                ) from exc
            raise AppError(
                code="ORDER_PERSISTENCE_ERROR",
                message="Unable to persist order due to a database integrity error.",
                status_code=500,
            ) from exc

    db.rollback()
    raise AppError(
        code="ORDER_NUMBER_ALLOCATION_FAILED",
        message="Unable to allocate a unique order number. Please try again.",
        status_code=503,
    )


def _sanitize_event_note(to_status: str, raw_note: str | None) -> str:
    """Return customer-friendly event description, translating any legacy technical notes."""
    text = (raw_note or "").strip()
    if not text or text.lower().startswith("simulated transition to"):
        return customer_transition_note(to_status)
    return text


def _apply_pending_transitions(order: Order, current_time: datetime) -> bool:
    """Apply any due simulated transitions to `order` in-place (no commit).
    Returns True if at least one state transition was staged."""
    current_status = OrderStatus(order.status)
    transitions = pending_transitions(
        current=current_status,
        placed_at=_ensure_utc(order.placed_at),
        now=current_time,
        durations=_sim_durations(),
    )
    if not transitions:
        return False

    prev = current_status
    for next_state, occurred_at in transitions:
        assert_transition(prev, next_state)
        order.status = next_state.value
        order.updated_at = occurred_at
        order.events.append(
            OrderStatusEvent(
                id=new_uuid(),
                order_id=order.id,
                from_status=prev.value,
                to_status=next_state.value,
                note=customer_transition_note(next_state),
                occurred_at=occurred_at,
            )
        )
        prev = next_state
    return True


def advance_order_lifecycle(db: Session, order: Order, now: datetime | None = None) -> Order:
    """Deterministically advance order status according to elapsed time since placement."""
    current_time = _ensure_utc(now or datetime.now(UTC))
    if not _apply_pending_transitions(order, current_time):
        return order

    db.commit()
    if db.expire_on_commit:
        db.refresh(order)
    return order


def _load_order_owned(db: Session, user: User, order_id: str) -> Order:
    raw = (order_id or "").strip()
    public_number = normalize_public_order_number(raw)
    stmt = select(Order).options(
        joinedload(Order.restaurant),
        joinedload(Order.items),
        joinedload(Order.events),
    )
    if public_number is not None:
        stmt = stmt.where(Order.order_number == public_number)
    else:
        stmt = stmt.where(Order.id == raw)
    order = db.scalars(stmt).unique().first()
    if order is None:
        raise NotFoundError(code="ORDER_NOT_FOUND", message=f"Order '{raw}' was not found.")
    if order.user_id != user.id:
        raise ForbiddenError(code="ORDER_OWNERSHIP_VIOLATION", message="You cannot access another user's order.")
    return order


def _order_to_out(order: Order) -> OrderOut:
    status = OrderStatus(order.status)
    return OrderOut(
        id=order.id,
        order_number=order.order_number,
        confirmation_id=order.confirmation_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name,
        restaurant_cuisine=order.restaurant.cuisine,
        status=order.status,
        status_label=status_label(status),
        subtotal=Decimal(order.subtotal).quantize(Decimal("0.01")),
        delivery_fee=Decimal(order.delivery_fee).quantize(Decimal("0.01")),
        total_amount=Decimal(order.total_amount).quantize(Decimal("0.01")),
        eta_minutes=order.eta_minutes,
        delivery_address=order.delivery_address_snapshot,
        placed_at=_ensure_utc(order.placed_at),
        estimated_delivery_at=_ensure_utc(order.estimated_delivery_at),
        updated_at=_ensure_utc(order.updated_at),
        cancelled_at=_ensure_utc(order.cancelled_at) if order.cancelled_at else None,
        cancellation_reason=order.cancellation_reason,
        items=[
            OrderItemOut(
                id=i.id,
                dish_id=i.dish_id,
                dish_name=i.dish_name,
                veg_type=i.veg_type,
                jain_friendly=i.jain_friendly,
                unit_price=Decimal(i.unit_price).quantize(Decimal("0.01")),
                quantity=i.quantity,
                line_total=Decimal(i.line_total).quantize(Decimal("0.01")),
            )
            for i in order.items
        ],
        events=[
            OrderStatusEventOut(
                from_status=e.from_status,
                to_status=e.to_status,
                status_label=status_label(e.to_status),
                note=_sanitize_event_note(e.to_status, e.note),
                occurred_at=_ensure_utc(e.occurred_at),
            )
            for e in sorted(order.events, key=lambda x: _ensure_utc(x.occurred_at))
        ],
        can_cancel=can_cancel(status),
    )


def list_orders(db: Session, user: User, now: datetime | None = None) -> list[OrderOut]:
    current_time = _ensure_utc(now or datetime.now(UTC))
    stmt = (
        select(Order)
        .options(
            joinedload(Order.restaurant),
            joinedload(Order.items),
            joinedload(Order.events),
        )
        .where(Order.user_id == user.id)
        .order_by(Order.placed_at.desc())
    )
    orders = list(db.scalars(stmt).unique().all())
    any_changed = False
    for o in orders:
        if _apply_pending_transitions(o, current_time):
            any_changed = True
    if any_changed:
        db.commit()
        if db.expire_on_commit:
            orders = list(db.scalars(stmt).unique().all())
    return [_order_to_out(o) for o in orders]


def get_order(db: Session, user: User, order_id: str, now: datetime | None = None) -> OrderOut:
    current_time = _ensure_utc(now or datetime.now(UTC))
    order = _load_order_owned(db, user, order_id)
    if _apply_pending_transitions(order, current_time):
        db.commit()
        if db.expire_on_commit:
            order = _load_order_owned(db, user, order_id)
    return _order_to_out(order)


def track_order(db: Session, user: User, order_id: str, now: datetime | None = None) -> OrderTrackOut:
    order_out = get_order(db, user, order_id, now=now)
    latest_at = order_out.events[-1].occurred_at if order_out.events else order_out.updated_at
    return OrderTrackOut(
        order_id=order_out.id,
        order_number=order_out.order_number,
        restaurant_id=order_out.restaurant_id,
        restaurant_name=order_out.restaurant_name,
        current_status=order_out.status,
        status_label=order_out.status_label,
        events=order_out.events,
        eta_minutes=order_out.eta_minutes,
        estimated_delivery_at=order_out.estimated_delivery_at,
        latest_update_at=latest_at,
        can_cancel=order_out.can_cancel,
        simulated_lifecycle=True,
    )


def cancel_order(
    db: Session,
    user: User,
    order_id: str,
    *,
    reason: str | None = None,
    now: datetime | None = None,
) -> OrderOut:
    current_time = _ensure_utc(now or datetime.now(UTC))
    order = _load_order_owned(db, user, order_id)
    advanced = _apply_pending_transitions(order, current_time)

    current_status = OrderStatus(order.status)
    if not can_cancel(current_status):
        if advanced:
            db.commit()
        raise ConflictError(
            code="ORDER_NOT_CANCELLABLE",
            message=(
                f"Order #{order.order_number} cannot be cancelled once it is in "
                f"'{status_label(current_status)}' status."
            ),
            details={
                "order_id": order.id,
                "order_number": order.order_number,
                "current_status": current_status.value,
                "status_label": status_label(current_status),
            },
        )

    assert_transition(current_status, OrderStatus.CANCELLED)
    order.status = OrderStatus.CANCELLED.value
    order.cancelled_at = current_time
    order.cancellation_reason = (reason or "Cancelled by customer").strip()
    order.updated_at = current_time
    order.events.append(
        OrderStatusEvent(
            id=new_uuid(),
            order_id=order.id,
            from_status=current_status.value,
            to_status=OrderStatus.CANCELLED.value,
            note=order.cancellation_reason,
            occurred_at=current_time,
        )
    )
    db.commit()
    log_event(
        logger,
        "order_cancelled",
        user_id=user.id,
        order_id=order.id,
        order_number=order.order_number,
        from_status=current_status.value,
    )
    if db.expire_on_commit:
        return get_order(db, user, order.id, now=current_time)
    return _order_to_out(order)
