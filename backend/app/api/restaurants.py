"""Restaurant discovery and menu browsing routes."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.entities import User
from app.schemas.commerce import MenuResponse, RestaurantSummaryOut
from app.services import commerce_service

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router.get("", response_model=list[RestaurantSummaryOut])
def list_restaurants(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    price_band: int | None = Query(default=None, ge=1, le=4),
    min_rating: Decimal | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1),
    open_only: bool | None = Query(default=None),
    query: str | None = Query(default=None),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    respect_profile: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=120),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RestaurantSummaryOut]:
    return commerce_service.search_restaurants(
        db,
        user,
        city=city,
        cuisine=cuisine,
        veg_only=veg_only,
        jain_only=jain_only,
        min_price=min_price,
        max_price=max_price,
        price_band=price_band,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        open_only=open_only,
        query=query,
        min_spice=min_spice,
        max_spice=max_spice,
        respect_profile=respect_profile,
        limit=limit,
    )


@router.get("/{restaurant_id}", response_model=RestaurantSummaryOut)
def get_restaurant(
    restaurant_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RestaurantSummaryOut:
    return commerce_service.get_restaurant(db, user, restaurant_id)


@router.get("/{restaurant_id}/menu", response_model=MenuResponse)
def get_restaurant_menu(
    restaurant_id: str,
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    max_price: Decimal | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    query: str | None = Query(default=None),
    compatible_only: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MenuResponse:
    return commerce_service.get_menu(
        db,
        user,
        restaurant_id,
        veg_only=veg_only,
        jain_only=jain_only,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        query=query,
        compatible_only=compatible_only,
    )
