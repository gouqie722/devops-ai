"""Role and project-level authorization rules (SPEC §15).

ADMIN may access every project; DEVELOPER and VIEWER only projects they are members of.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, NotFound
from app.models import Project, ProjectMember, User, UserRole


def ensure_role(user: User, *roles: UserRole) -> None:
    if user.role not in roles:
        raise Forbidden()


async def require_project_access(
    session: AsyncSession, user: User, project_id: uuid.UUID
) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFound("项目不存在")
    if user.role == UserRole.ADMIN:
        return project
    member = await session.scalar(
        select(ProjectMember.user_id).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user.id
        )
    )
    if member is None:
        raise Forbidden("没有该项目的访问权限")
    return project
