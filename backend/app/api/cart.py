"""Cart management routes (per-user isolated, server-priced, policy-checked)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.entities import User
from app.schemas.commerce import CartItemAddRequest, CartItemUpdateRequest, CartOut
from app.services import commerce_service

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartOut)
def get_cart(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return commerce_service.get_cart(db, user)


@router.post("/items", response_model=CartOut, status_code=status.HTTP_201_CREATED)
def add_cart_item(
    req: CartItemAddRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return commerce_service.add_to_cart(db, user, dish_id=req.dish_id, quantity=req.quantity)


@router.patch("/items/{item_id}", response_model=CartOut)
def patch_cart_item(
    item_id: str,
    req: CartItemUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return commerce_service.update_cart_item(db, user, item_id=item_id, quantity=req.quantity)


@router.delete("/items/{item_id}", response_model=CartOut)
def delete_cart_item(
    item_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return commerce_service.remove_cart_item(db, user, item_id=item_id)


@router.delete("", response_model=CartOut)
def clear_cart(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return commerce_service.clear_cart(db, user)
