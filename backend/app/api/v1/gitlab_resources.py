from fastapi import APIRouter

from app.api.deps import AdminUser, DbSession
from app.api.v1.settings_gitlab import GitLabCtx
from app.schemas.gitlab_resources import GroupCreate, GroupOut, RepositoryCreate, RepositoryCreated
from app.services import gitlab_resources

router = APIRouter(prefix="/gitlab", tags=["gitlab"])


@router.get("/groups")
async def groups(session: DbSession, user: AdminUser, ctx: GitLabCtx) -> list[GroupOut]:
    return await gitlab_resources.groups(session, user, ctx)


@router.post("/groups", status_code=201)
async def create_group(
    body: GroupCreate,
    session: DbSession,
    user: AdminUser,
    ctx: GitLabCtx,
) -> GroupOut:
    return await gitlab_resources.create_group(session, user, ctx, body)


@router.post("/projects", status_code=201)
async def create_project(
    body: RepositoryCreate,
    session: DbSession,
    user: AdminUser,
    ctx: GitLabCtx,
) -> RepositoryCreated:
    return await gitlab_resources.create_repository(session, user, ctx, body)
