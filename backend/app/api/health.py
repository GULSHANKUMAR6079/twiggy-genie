"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.entities import Dish, Restaurant

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "twiggy-genie"}


@router.get("/ready")
def ready(response: Response, db: Session = Depends(get_db)) -> dict[str, object]:
    try:
        db.execute(text("SELECT 1"))
        rest_count = db.scalar(select(func.count()).select_from(Restaurant)) or 0
        dish_count = db.scalar(select(func.count()).select_from(Dish)) or 0
        is_ready = rest_count > 0 and dish_count > 0
        if not is_ready:
            response.status_code = 503
        return {
            "status": "ready" if is_ready else "not_seeded",
            "database": "connected",
            "restaurants": rest_count,
            "dishes": dish_count,
        }
    except Exception as exc:
        response.status_code = 503
        return {"status": "error", "database": "unreachable", "detail": type(exc).__name__}
