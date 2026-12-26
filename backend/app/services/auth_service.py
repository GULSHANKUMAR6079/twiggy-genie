"""Authentication, token lifecycle, and user profile management service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.constants import CITY_CENTERS, canonicalize_allergens, canonicalize_city
from app.core.errors import AuthError, ConflictError, NotFoundError
from app.core.logging import get_logger, log_event
from app.core.security import generate_token, hash_password, hash_token, verify_password
from app.models.entities import Address, AuthToken, Cart, User, UserPreference, UserProfile
from app.schemas.auth import (
    AddressCreate,
    AddressOut,
    AuthResponse,
    EvalTokenRequest,
    SignupRequest,
    UpdateProfileRequest,
    UserPreferenceOut,
    UserPreferenceUpsert,
    UserProfileOut,
)

logger = get_logger("auth")

# Avoid writing `auth_tokens.last_used_at` on every rapid-fire request (e.g. cart clicks),
# saving 1 UPDATE + 1 COMMIT round trip per request on remote PostgreSQL while still
# recording first-use immediately and keeping activity timestamps fresh within 60 seconds.
TOKEN_LAST_USED_UPDATE_INTERVAL_SECONDS = 60


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _should_refresh_last_used(token_row: AuthToken, now: datetime) -> bool:
    if token_row.last_used_at is None:
        return True
    return (now - _ensure_utc(token_row.last_used_at)).total_seconds() >= TOKEN_LAST_USED_UPDATE_INTERVAL_SECONDS


def _default_coords(city: str) -> tuple[float, float]:
    return CITY_CENTERS.get(canonicalize_city(city), CITY_CENTERS["Bengaluru"])


def build_user_profile_out(user: User) -> UserProfileOut:
    profile = user.profile
    return UserProfileOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_eval_user=user.is_eval_user,
        diet=profile.diet,  # type: ignore[arg-type]
        allergens=list(profile.allergens or []),
        default_budget=profile.default_budget,
        city=profile.city,
        addresses=[AddressOut.model_validate(a) for a in user.addresses],
        preferences=[UserPreferenceOut.model_validate(p) for p in user.preferences],
        created_at=_ensure_utc(user.created_at),
    )


def issue_token(
    db: Session,
    user: User,
    token_type: str = "access",
    ttl_minutes: int | None = None,
) -> tuple[str, datetime]:
    settings = get_settings()
    ttl = ttl_minutes if ttl_minutes is not None else (
        settings.eval_token_ttl_minutes if token_type == "eval" else settings.access_token_ttl_minutes
    )
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=ttl)
    raw_token = generate_token()
    db.add(
        AuthToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            token_type=token_type,
            expires_at=expires_at,
        )
    )
    db.flush()
    return raw_token, expires_at


def signup_user(db: Session, req: SignupRequest) -> AuthResponse:
    email_norm = req.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == email_norm))
    if existing is not None:
        raise ConflictError(code="EMAIL_EXISTS", message="An account with this email already exists.")

    city = canonicalize_city(req.city)
    lat, lng = _default_coords(city)

    user = User(
        email=email_norm,
        password_hash=hash_password(req.password),
        full_name=req.full_name.strip(),
        is_eval_user=False,
    )
    db.add(user)
    db.flush()

    db.add(
        UserProfile(
            user_id=user.id,
            diet=req.diet,
            allergens=canonicalize_allergens(req.allergens),
            default_budget=req.budget,
            city=city,
        )
    )
    db.add(
        Address(
            user_id=user.id,
            label="Home",
            line1=req.address_line1.strip() if req.address_line1 else f"{city} City Center",
            city=city,
            lat=lat,
            lng=lng,
            is_default=True,
        )
    )
    db.add(Cart(user_id=user.id, version=1))
    raw_token, expires_at = issue_token(db, user, token_type="access")
    db.commit()

    loaded = load_user_full(db, user.id)
    log_event(logger, "user_signup", user_id=user.id, city=city, diet=req.diet)
    return AuthResponse(token=raw_token, expires_at=expires_at, user=build_user_profile_out(loaded))


def login_user(db: Session, email: str, password: str) -> AuthResponse:
    email_norm = email.strip().lower()
    user = db.scalar(select(User).where(User.email == email_norm))
    if user is None or not verify_password(password, user.password_hash):
        log_event(logger, "auth_login_failed", email_domain=email_norm.split("@")[-1])
        raise AuthError(code="INVALID_CREDENTIALS", message="Invalid email or password.")

    raw_token, expires_at = issue_token(db, user, token_type="access")
    db.commit()
    loaded = load_user_full(db, user.id)
    log_event(logger, "user_login", user_id=user.id)
    return AuthResponse(token=raw_token, expires_at=expires_at, user=build_user_profile_out(loaded))


def create_eval_user_and_token(db: Session, req: EvalTokenRequest) -> str:
    """Create a completely fresh isolated evaluation user and opaque bearer token."""
    city = canonicalize_city(req.city)
    lat, lng = _default_coords(city)
    unique_suffix = uuid.uuid4().hex
    email = f"eval_{unique_suffix}@eval.twiggy.local"
    # Unusable high-entropy random password hashed with Argon2id
    random_secret = generate_token() + generate_token()

    user = User(
        email=email,
        password_hash=hash_password(random_secret),
        full_name=f"Eval User ({req.diet}, {city})",
        is_eval_user=True,
    )
    db.add(user)
    db.flush()

    db.add(
        UserProfile(
            user_id=user.id,
            diet=req.diet,
            allergens=canonicalize_allergens(req.allergens),
            default_budget=Decimal(str(req.budget)) if req.budget is not None else None,
            city=city,
        )
    )
    db.add(
        Address(
            user_id=user.id,
            label="Default Delivery",
            line1=f"{city} Central Delivery Zone",
            city=city,
            lat=lat,
            lng=lng,
            is_default=True,
        )
    )
    db.add(Cart(user_id=user.id, version=1))
    raw_token, _expires_at = issue_token(db, user, token_type="eval")
    db.commit()

    log_event(
        logger,
        "eval_token_issued",
        user_id=user.id,
        diet=req.diet,
        city=city,
        allergen_count=len(req.allergens),
    )
    return raw_token


def authenticate_bearer_token(db: Session, raw_token: str | None) -> User:
    if not raw_token or not raw_token.strip():
        log_event(logger, "auth_missing_token")
        raise AuthError(code="MISSING_TOKEN", message="Bearer token is required.")

    digest = hash_token(raw_token.strip())
    stmt = (
        select(AuthToken)
        .options(
            joinedload(AuthToken.user).joinedload(User.profile),
            joinedload(AuthToken.user).joinedload(User.addresses),
            joinedload(AuthToken.user).joinedload(User.preferences),
        )
        .where(AuthToken.token_hash == digest)
    )
    token_row = db.scalars(stmt).unique().first()
    if token_row is None:
        log_event(logger, "auth_invalid_token")
        raise AuthError(code="INVALID_TOKEN", message="Invalid bearer token.")

    now = datetime.now(UTC)
    if token_row.revoked_at is not None:
        log_event(logger, "auth_revoked_token", user_id=token_row.user_id)
        raise AuthError(code="TOKEN_REVOKED", message="Bearer token has been revoked.")

    if _ensure_utc(token_row.expires_at) <= now:
        log_event(logger, "auth_expired_token", user_id=token_row.user_id)
        raise AuthError(code="TOKEN_EXPIRED", message="Bearer token has expired.")

    if token_row.user is None:
        raise NotFoundError(code="USER_NOT_FOUND", message="Authenticated user no longer exists.")

    if _should_refresh_last_used(token_row, now):
        token_row.last_used_at = now
        db.commit()
        if db.expire_on_commit:
            return load_user_full(db, token_row.user_id)
    return token_row.user


def authenticate_bearer_token_user_id(db: Session, raw_token: str | None) -> str:
    """Authenticate a bearer token and return the owning user_id without hydrating
    unused profile/address/preference graphs (used by /mcp ASGI middleware before
    tool execution opens its own transactional session)."""
    if not raw_token or not raw_token.strip():
        log_event(logger, "auth_missing_token")
        raise AuthError(code="MISSING_TOKEN", message="Bearer token is required.")

    digest = hash_token(raw_token.strip())
    row = db.execute(
        select(AuthToken, User.id)
        .outerjoin(User, User.id == AuthToken.user_id)
        .where(AuthToken.token_hash == digest)
    ).first()
    if row is None:
        log_event(logger, "auth_invalid_token")
        raise AuthError(code="INVALID_TOKEN", message="Invalid bearer token.")

    token_row, user_exists = row
    now = datetime.now(UTC)
    if token_row.revoked_at is not None:
        log_event(logger, "auth_revoked_token", user_id=token_row.user_id)
        raise AuthError(code="TOKEN_REVOKED", message="Bearer token has been revoked.")

    if _ensure_utc(token_row.expires_at) <= now:
        log_event(logger, "auth_expired_token", user_id=token_row.user_id)
        raise AuthError(code="TOKEN_EXPIRED", message="Bearer token has expired.")

    if user_exists is None:
        raise NotFoundError(code="USER_NOT_FOUND", message="Authenticated user no longer exists.")

    uid = token_row.user_id
    if _should_refresh_last_used(token_row, now):
        token_row.last_used_at = now
        db.commit()
    return uid


def revoke_bearer_token(db: Session, raw_token: str) -> None:
    digest = hash_token(raw_token.strip())
    token_row = db.scalar(select(AuthToken).where(AuthToken.token_hash == digest))
    if token_row is not None and token_row.revoked_at is None:
        token_row.revoked_at = datetime.now(UTC)
        db.commit()


def load_user_full(db: Session, user_id: str) -> User:
    stmt = (
        select(User)
        .options(
            joinedload(User.profile),
            joinedload(User.addresses),
            joinedload(User.preferences),
        )
        .where(User.id == user_id)
    )
    user = db.scalars(stmt).unique().first()
    if user is None:
        raise NotFoundError(code="USER_NOT_FOUND", message="Authenticated user no longer exists.")
    return user


def update_user_profile(db: Session, user: User, req: UpdateProfileRequest) -> UserProfileOut:
    if req.full_name is not None:
        user.full_name = req.full_name.strip()
    profile = user.profile
    if req.diet is not None:
        profile.diet = req.diet
    if req.allergens is not None:
        profile.allergens = canonicalize_allergens(req.allergens)
    if req.clear_budget:
        profile.default_budget = None
    elif req.default_budget is not None:
        profile.default_budget = req.default_budget
    if req.city is not None:
        new_city = canonicalize_city(req.city)
        profile.city = new_city
        # Keep default address aligned if user switched cities
        default_addr = next((a for a in user.addresses if a.is_default), None)
        if default_addr is not None and default_addr.city != new_city:
            lat, lng = _default_coords(new_city)
            default_addr.city = new_city
            default_addr.lat = lat
            default_addr.lng = lng
            default_addr.line1 = f"{new_city} City Center"

    db.commit()
    loaded = load_user_full(db, user.id)
    return build_user_profile_out(loaded)


def add_user_address(db: Session, user: User, req: AddressCreate) -> AddressOut:
    city = canonicalize_city(req.city)
    default_lat, default_lng = _default_coords(city)
    lat = req.lat if req.lat is not None else default_lat
    lng = req.lng if req.lng is not None else default_lng

    if req.is_default:
        for existing in user.addresses:
            existing.is_default = False

    addr = Address(
        user_id=user.id,
        label=req.label.strip(),
        line1=req.line1.strip(),
        city=city,
        lat=lat,
        lng=lng,
        is_default=req.is_default or len(user.addresses) == 0,
    )
    db.add(addr)
    db.commit()
    db.refresh(addr)
    return AddressOut.model_validate(addr)


def upsert_user_preference(db: Session, user: User, req: UserPreferenceUpsert) -> UserPreferenceOut:
    pref = db.scalar(
        select(UserPreference).where(
            UserPreference.user_id == user.id,
            UserPreference.key == req.key.strip(),
        )
    )
    if pref is None:
        pref = UserPreference(
            user_id=user.id,
            key=req.key.strip(),
            value=req.value.strip(),
            source=req.source,
        )
        db.add(pref)
    else:
        pref.value = req.value.strip()
        pref.source = req.source
    db.commit()
    db.refresh(pref)
    return UserPreferenceOut.model_validate(pref)
