"""Password hashing (Argon2id), signed session tokens and CSRF helpers."""

import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

SESSION_COOKIE = "devops_session"
CSRF_COOKIE = "devops_csrf"
CSRF_HEADER = "X-CSRF-Token"

_JWT_ALGORITHM = "HS256"
_hasher = PasswordHasher()  # argon2-cffi defaults to Argon2id


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError, VerificationError, InvalidHashError:
        return False


@cache
def _dummy_hash() -> str:
    return _hasher.hash(secrets.token_urlsafe(16))


def verify_dummy_password(password: str) -> None:
    """Spend comparable time when the user does not exist, to reduce timing differences."""
    verify_password(_dummy_hash(), password)


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


@dataclass(frozen=True, slots=True)
class SessionClaims:
    user_id: uuid.UUID
    csrf: str
    expires_at: datetime


def issue_session_token(
    *, user_id: uuid.UUID, csrf: str, secret: str, ttl_seconds: int, now: datetime | None = None
) -> str:
    issued = now or datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "csrf": csrf,
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=_JWT_ALGORITHM)


def decode_session_token(token: str, *, secret: str) -> SessionClaims | None:
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[_JWT_ALGORITHM],
            options={"require": ["sub", "csrf", "iat", "exp"]},
        )
        user_id = uuid.UUID(str(payload["sub"]))
        csrf = payload["csrf"]
        exp = payload["exp"]
    except jwt.PyJWTError, ValueError, KeyError, TypeError:
        return None
    if not isinstance(csrf, str) or not csrf or not isinstance(exp, int):
        return None
    return SessionClaims(user_id=user_id, csrf=csrf, expires_at=datetime.fromtimestamp(exp, UTC))


def csrf_matches(header: str | None, cookie: str | None, claim: str) -> bool:
    if not header or not cookie or not claim:
        return False
    header_b, cookie_b, claim_b = (v.encode("utf-8") for v in (header, cookie, claim))
    return hmac.compare_digest(header_b, cookie_b) and hmac.compare_digest(header_b, claim_b)
