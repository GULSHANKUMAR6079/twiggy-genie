"""Authentication, user profile, addresses, preferences, and evaluation token routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import extract_bearer_token, get_current_user
from app.db.session import get_db
from app.models.entities import User
from app.schemas.auth import (
    AddressCreate,
    AddressOut,
    AuthResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    SignupRequest,
    UpdateProfileRequest,
    UserPreferenceOut,
    UserPreferenceUpsert,
    UserProfileOut,
)
from app.services.auth_service import (
    add_user_address,
    build_user_profile_out,
    create_eval_user_and_token,
    login_user,
    revoke_bearer_token,
    signup_user,
    update_user_profile,
    upsert_user_preference,
)

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/auth/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(req: SignupRequest, db: Session = Depends(get_db)) -> AuthResponse:
    return signup_user(db, req)


@router.post("/auth/login", response_model=AuthResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    return login_user(db, req.email, req.password)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    token: str = Depends(extract_bearer_token),
    db: Session = Depends(get_db),
) -> None:
    revoke_bearer_token(db, token)


@router.post("/eval/token", response_model=EvalTokenResponse, status_code=status.HTTP_201_CREATED)
def eval_token(req: EvalTokenRequest, db: Session = Depends(get_db)) -> EvalTokenResponse:
    raw_token = create_eval_user_and_token(db, req)
    return EvalTokenResponse(token=raw_token)


@router.get("/users/me", response_model=UserProfileOut)
def get_me(user: User = Depends(get_current_user)) -> UserProfileOut:
    return build_user_profile_out(user)


@router.patch("/users/me", response_model=UserProfileOut)
def patch_me(
    req: UpdateProfileRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileOut:
    return update_user_profile(db, user, req)


@router.post("/users/me/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
def create_address(
    req: AddressCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AddressOut:
    return add_user_address(db, user, req)


@router.put("/users/me/preferences", response_model=UserPreferenceOut)
def put_preference(
    req: UserPreferenceUpsert,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserPreferenceOut:
    return upsert_user_preference(db, user, req)
