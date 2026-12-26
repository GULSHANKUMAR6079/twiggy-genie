"""Pydantic v2 schemas for restaurants, menus, carts, previews, and orders."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class EtaOut(BaseModel):
    prep_minutes: int
    travel_minutes: int
    handoff_minutes: int
    distance_km: float
    total_minutes: int
    simulated: bool = True
    method: str = "haversine_straight_line"


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    cuisine: str
    veg_type: str
    jain_friendly: bool | None
    jain_known: bool = True
    spice_level: int
    allergens: list[str] | None
    allergens_known: bool
    price: Decimal
    prep_minutes: int
    rating: Decimal
    is_available: bool
    compatible_with_profile: bool | None = None
    incompatibility_reason: str | None = None


class RestaurantSummaryOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: Decimal
    open_hours: str
    is_open: bool
    price_band: int
    eta: EtaOut
    min_dish_price: Decimal | None = None
    max_dish_price: Decimal | None = None
    veg_dish_count: int = 0
    jain_dish_count: int = 0
    matching_dishes: list[DishOut] = Field(default_factory=list)


class MenuResponse(BaseModel):
    restaurant: RestaurantSummaryOut
    dishes: list[DishOut]
    total_dishes: int


class CartItemAddRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)


class CartItemUpdateRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


class CartItemOut(BaseModel):
    id: str
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool | None
    jain_known: bool = True
    spice_level: int
    allergens: list[str] | None
    unit_price: Decimal
    quantity: int
    line_total: Decimal
    prep_minutes: int


class CartOut(BaseModel):
    cart_id: str
    restaurant_id: str | None
    restaurant_name: str | None
    restaurant_is_open: bool | None
    version: int
    items: list[CartItemOut]
    item_count: int
    subtotal: Decimal
    delivery_fee: Decimal
    total_amount: Decimal
    eta: EtaOut | None
    warnings: list[dict[str, Any]] = Field(default_factory=list)


class OrderPreviewOut(BaseModel):
    confirmation_id: str
    restaurant_id: str
    restaurant_name: str
    cart_version: int
    items: list[CartItemOut]
    subtotal: Decimal
    delivery_fee: Decimal
    total_amount: Decimal
    eta: EtaOut
    delivery_address: dict[str, Any]
    requires_high_value_reconfirm: bool
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    expires_at: datetime


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=4, max_length=128)
    high_value_confirmed: bool = False


class CancelOrderRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class OrderItemOut(BaseModel):
    id: str
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool | None
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class OrderStatusEventOut(BaseModel):
    from_status: str | None
    to_status: str
    status_label: str
    note: str | None
    occurred_at: datetime


class OrderOut(BaseModel):
    id: str
    order_number: str
    confirmation_id: str | None = None
    restaurant_id: str
    restaurant_name: str
    restaurant_cuisine: str | None = None
    status: str
    status_label: str
    subtotal: Decimal
    delivery_fee: Decimal
    total_amount: Decimal
    eta_minutes: int
    delivery_address: dict[str, Any]
    placed_at: datetime
    estimated_delivery_at: datetime
    updated_at: datetime
    cancelled_at: datetime | None
    cancellation_reason: str | None
    items: list[OrderItemOut]
    events: list[OrderStatusEventOut]
    can_cancel: bool


class OrderTrackOut(BaseModel):
    order_id: str
    order_number: str
    restaurant_id: str
    restaurant_name: str
    current_status: str
    status_label: str
    events: list[OrderStatusEventOut]
    eta_minutes: int
    estimated_delivery_at: datetime
    latest_update_at: datetime
    can_cancel: bool
    simulated_lifecycle: bool = True
