"""User management rules: unique usernames, last-admin and self-modification protection."""

import asyncio
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.core.security import hash_password
from app.models import AuditResult, AuditSource, User, UserRole
from app.schemas.common import PageParams
from app.schemas.user import UserCreate, UserUpdate
from app.services import audit
from app.services.auth import find_user_by_username


def _username_exists() -> Conflict:
    return Conflict("USERNAME_EXISTS", "用户名已存在")


async def list_users(session: AsyncSession, params: PageParams) -> tuple[list[User], int]:
    total = await session.scalar(select(func.count()).select_from(User)) or 0
    rows = await session.scalars(
        select(User)
        .order_by(User.created_at, User.id)
        .offset(params.offset)
        .limit(params.page_size)
    )
    return list(rows), total


async def create_user(
    session: AsyncSession,
    data: UserCreate,
    *,
    actor: User | None,
    source: AuditSource = AuditSource.USER,
) -> User:
    if await find_user_by_username(session, data.username) is not None:
        raise _username_exists()
    user = User(
        username=data.username,
        password_hash=await asyncio.to_thread(hash_password, data.password),
        role=data.role,
        enabled=True,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise _username_exists() from None
    audit.record(
        session,
        action="user.create",
        resource_type="user",
        resource_id=str(user.id),
        result=AuditResult.SUCCESS,
        actor_user_id=actor.id if actor else None,
        source=source,
        detail={"username": user.username, "role": user.role.value},
    )
    await session.commit()
    return user


async def _lock_enabled_admin_ids(session: AsyncSession) -> list[uuid.UUID]:
    # Lock enabled admin rows in a stable order so concurrent demotions are serialized
    # without deadlocks; the result reflects rows committed by the transaction we waited for.
    rows = await session.scalars(
        select(User.id)
        .where(User.role == UserRole.ADMIN, User.enabled.is_(True))
        .order_by(User.id)
        .with_for_update()
    )
    return list(rows)


async def update_user(
    session: AsyncSession, user_id: uuid.UUID, data: UserUpdate, *, actor: User
) -> User:
    admin_ids = await _lock_enabled_admin_ids(session)
    user = await session.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise NotFound("用户不存在")

    new_role = data.role if data.role is not None else user.role
    new_enabled = data.enabled if data.enabled is not None else user.enabled

    if user.id == actor.id and (not new_enabled or new_role != user.role):
        raise Conflict("CANNOT_MODIFY_SELF", "不能禁用自己或修改自己的角色")

    was_active_admin = user.role == UserRole.ADMIN and user.enabled
    stays_active_admin = new_role == UserRole.ADMIN and new_enabled
    if (
        was_active_admin
        and not stays_active_admin
        and not any(admin_id != user.id for admin_id in admin_ids)
    ):
        raise Conflict("LAST_ADMIN", "系统必须至少保留一个启用的管理员")

    changes: dict[str, Any] = {}
    if new_role != user.role:
        changes["role"] = {"from": user.role.value, "to": new_role.value}
        user.role = new_role
    if new_enabled != user.enabled:
        changes["enabled"] = {"from": user.enabled, "to": new_enabled}
        user.enabled = new_enabled
    if data.password is not None:
        user.password_hash = await asyncio.to_thread(hash_password, data.password)
        changes["password_changed"] = True

    audit.record(
        session,
        action="user.update",
        resource_type="user",
        resource_id=str(user.id),
        result=AuditResult.SUCCESS,
        actor_user_id=actor.id,
        detail={"username": user.username, "changes": changes},
    )
    await session.commit()
    return user
