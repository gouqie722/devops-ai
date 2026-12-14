"""FastAPI dependencies: settings, DB session, Redis, current user, CSRF and role checks."""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, cast

from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.encryption import CredentialCipher
from app.core.errors import AuthRequired, CsrfFailed
from app.core.security import (
    CSRF_COOKIE,
    CSRF_HEADER,
    SESSION_COOKIE,
    SessionClaims,
    csrf_matches,
    decode_session_token,
)
from app.models import User, UserRole
from app.services import authorization
from app.services.auth import load_active_user

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_engine(request: Request) -> AsyncEngine:
    return cast(AsyncEngine, request.app.state.engine)


def get_redis(request: Request) -> Redis:
    return cast(Redis, request.app.state.redis)


def get_cipher(request: Request) -> CredentialCipher:
    return cast(CredentialCipher, request.app.state.cipher)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    factory = cast(async_sessionmaker[AsyncSession], request.app.state.sessionmaker)
    async with factory() as session:
        yield session


SettingsDep = Annotated[Settings, Depends(get_settings)]
DbSession = Annotated[AsyncSession, Depends(get_db)]


def read_session_claims(request: Request, settings: Settings) -> SessionClaims | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return decode_session_token(token, secret=settings.app_secret_key.get_secret_value())


def check_csrf(request: Request, claims: SessionClaims) -> None:
    if request.method in _SAFE_METHODS:
        return
    if not csrf_matches(
        request.headers.get(CSRF_HEADER), request.cookies.get(CSRF_COOKIE), claims.csrf
    ):
        raise CsrfFailed()


async def get_current_user(request: Request, settings: SettingsDep, session: DbSession) -> User:
    """Authenticate via the session cookie, reload the user from the database every request,
    and enforce CSRF double-submit for state-changing methods."""
    claims = read_session_claims(request, settings)
    if claims is None:
        raise AuthRequired()
    user = await load_active_user(session, claims.user_id)
    if user is None:
        raise AuthRequired()
    check_csrf(request, claims)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: UserRole) -> Callable[[User], Awaitable[User]]:
    async def dependency(user: CurrentUser) -> User:
        authorization.ensure_role(user, *roles)
        return user

    return dependency


AdminUser = Annotated[User, Depends(require_role(UserRole.ADMIN))]
