"""Password hashing and opaque bearer-token primitives.

Design:
- Passwords: Argon2id via argon2-cffi.
- Bearer tokens: opaque, 256-bit random (secrets.token_urlsafe(32)).
  Only the SHA-256 digest is stored in the database, so a DB leak does not
  leak usable tokens. Tokens are revocable (delete/flag the row) and expire.
- Confirmation IDs: same generator, separate prefix, stored server-side.
"""

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()

TOKEN_PREFIX = "tg_"
CONFIRMATION_PREFIX = "cnf_"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def generate_token() -> str:
    """Return a new opaque bearer token (shown to the client exactly once)."""
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def generate_confirmation_id() -> str:
    return CONFIRMATION_PREFIX + secrets.token_urlsafe(24)


def hash_token(token: str) -> str:
    """Deterministic digest used for DB lookup. Never store raw tokens."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def redact(token: str | None) -> str:
    """Safe representation for logs."""
    if not token:
        return "<none>"
    return f"{token[:4]}…<redacted>"
