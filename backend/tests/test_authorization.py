import uuid
from typing import Any

import pytest

from app.core.errors import Forbidden, NotFound
from app.models import Project, ProjectMember, User, UserRole
from app.services.authorization import ensure_role, require_project_access
from tests.conftest import USER_PASSWORD, create_user


async def _project(db: Any, gitlab_id: int) -> Project:
    async with db() as session:
        project = Project(
            gitlab_project_id=gitlab_id,
            repository_url=f"https://gitlab.test.local/team/p{gitlab_id}.git",
            name=f"p{gitlab_id}",
        )
        session.add(project)
        await session.commit()
        return project


async def test_require_project_access(db: Any) -> None:
    admin = await create_user(db, "admin", USER_PASSWORD, UserRole.ADMIN)
    dev = await create_user(db, "dev", USER_PASSWORD, UserRole.DEVELOPER)
    viewer = await create_user(db, "viewer", USER_PASSWORD, UserRole.VIEWER)
    p1 = await _project(db, 101)
    p2 = await _project(db, 102)
    async with db() as session:
        session.add_all(
            [
                ProjectMember(project_id=p1.id, user_id=dev.id),
                ProjectMember(project_id=p2.id, user_id=viewer.id),
            ]
        )
        await session.commit()

    async with db() as session:
        users = {
            u.username: u for u in [await session.get(User, x.id) for x in (admin, dev, viewer)]
        }
        # ADMIN: every project.
        assert (await require_project_access(session, users["admin"], p1.id)).id == p1.id
        assert (await require_project_access(session, users["admin"], p2.id)).id == p2.id
        # Members only.
        assert (await require_project_access(session, users["dev"], p1.id)).id == p1.id
        assert (await require_project_access(session, users["viewer"], p2.id)).id == p2.id
        with pytest.raises(Forbidden):
            await require_project_access(session, users["dev"], p2.id)
        with pytest.raises(Forbidden):
            await require_project_access(session, users["viewer"], p1.id)
        # Unknown project.
        for name in ("admin", "dev"):
            with pytest.raises(NotFound):
                await require_project_access(session, users[name], uuid.uuid4())


def test_ensure_role() -> None:
    user = User(username="u", password_hash="x", role=UserRole.VIEWER, enabled=True)
    ensure_role(user, UserRole.VIEWER, UserRole.ADMIN)
    with pytest.raises(Forbidden):
        ensure_role(user, UserRole.ADMIN)
