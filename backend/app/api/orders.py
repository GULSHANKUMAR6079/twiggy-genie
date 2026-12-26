"""Order preview, placement, listing, tracking, SSE live updates, and cancellation routes."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.api.deps import get_current_user
from app.db.session import SessionLocal, get_db
from app.models.entities import User
from app.schemas.commerce import (
    CancelOrderRequest,
    OrderOut,
    OrderPreviewOut,
    OrderTrackOut,
    PlaceOrderRequest,
)
from app.services import commerce_service
from app.services.auth_service import load_user_full
from app.services.lifecycle import TERMINAL, OrderStatus

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("", response_model=list[OrderOut])
def list_orders(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderOut]:
    return commerce_service.list_orders(db, user)


@router.post("/preview", response_model=OrderPreviewOut)
def preview_order(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewOut:
    return commerce_service.preview_order(db, user)


@router.post("/place", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def place_order(
    req: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    return commerce_service.place_order(
        db,
        user,
        confirmation_id=req.confirmation_id,
        high_value_confirmed=req.high_value_confirmed,
    )


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    return commerce_service.get_order(db, user, order_id)


@router.get("/{order_id}/track", response_model=OrderTrackOut)
def track_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderTrackOut:
    return commerce_service.track_order(db, user, order_id)


@router.get("/{order_id}/track/stream")
async def stream_order_tracking(
    order_id: str,
    request: Request,
    user: User = Depends(get_current_user),
) -> EventSourceResponse:
    """Live SSE order status stream (emits state changes until terminal state)."""
    user_id = user.id
    # Validate existence and ownership upfront before opening the SSE response
    with SessionLocal() as initial_session:
        initial_user = load_user_full(initial_session, user_id)
        commerce_service.track_order(initial_session, initial_user, order_id)

    async def event_generator():
        last_status = None
        last_event_count = -1
        for _ in range(300):
            if await request.is_disconnected():
                break
            with SessionLocal() as session:
                fresh_user = load_user_full(session, user_id)
                tracked = commerce_service.track_order(session, fresh_user, order_id)
            if tracked.current_status != last_status or len(tracked.events) != last_event_count:
                last_status = tracked.current_status
                last_event_count = len(tracked.events)
                yield {"event": "status", "data": json.dumps(tracked.model_dump(mode="json"))}
            if OrderStatus(tracked.current_status) in TERMINAL:
                break
            await asyncio.sleep(2.0)

    return EventSourceResponse(event_generator())


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(
    order_id: str,
    req: CancelOrderRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    return commerce_service.cancel_order(
        db,
        user,
        order_id,
        reason=req.reason if req else None,
    )
