"""FastAPI dependencies for database sessions and bearer-token authentication."""

from __future__ import annotations

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.errors import AuthError
from app.core.logging import user_id_ctx
from app.db.session import get_db
from app.models.entities import User
from app.services.auth_service import authenticate_bearer_token


def extract_bearer_token(authorization: str | None = Header(default=None)) -> str:
    if not authorization:
        raise AuthError(code="MISSING_TOKEN", message="Authorization Bearer token header is required.")
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthError(code="INVALID_AUTH_HEADER", message="Authorization header must use 'Bearer <token>'.")
    return parts[1].strip()


def get_current_user(
    token: str = Depends(extract_bearer_token),
    db: Session = Depends(get_db),
) -> User:
    user = authenticate_bearer_token(db, token)
    user_id_ctx.set(user.id)
    return user
