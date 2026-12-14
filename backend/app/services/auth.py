"""Login and session-user resolution."""

import asyncio
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidCredentials
from app.core.security import verify_dummy_password, verify_password
from app.models import AuditResult, User
from app.services import audit


async def find_user_by_username(session: AsyncSession, username: str) -> User | None:
    # users.username uses a case-insensitive collation, so equality ignores letter case.
    return await session.scalar(select(User).where(User.username == username))


async def authenticate(session: AsyncSession, username: str, password: str) -> User:
    """Return the enabled user for valid credentials, otherwise raise ``InvalidCredentials``.

    Missing user, wrong password and disabled user are indistinguishable to the caller.
    Every attempt is audited (the password is never recorded).
    """
    user = await find_user_by_username(session, username)
    if user is None:
        await asyncio.to_thread(verify_dummy_password, password)
        reason = "unknown_user"
    elif not await asyncio.to_thread(verify_password, user.password_hash, password):
        reason = "bad_password"
    elif not user.enabled:
        reason = "disabled"
    else:
        audit.record(
            session,
            action="auth.login",
            resource_type="user",
            resource_id=str(user.id),
            result=AuditResult.SUCCESS,
            actor_user_id=user.id,
            detail={"username": user.username},
        )
        await session.commit()
        return user

    audit.record(
        session,
        action="auth.login",
        resource_type="user",
        resource_id=str(user.id) if user else None,
        result=AuditResult.FAILURE,
        actor_user_id=user.id if user else None,
        detail={"username": username[:64], "reason": reason},
    )
    await session.commit()
    raise InvalidCredentials()


async def load_active_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    user = await session.get(User, user_id)
    if user is None or not user.enabled:
        return None
    return user
