import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import AdminUser, CurrentUser, DbSession, SettingsDep
from app.api.v1.settings_gitlab import GitLabCtx
from app.schemas.common import Page, PageParams
from app.schemas.delivery import (
    BranchOut,
    EnvironmentOut,
    InitializeProject,
    IterationIn,
    IterationOut,
    MemberIn,
    MemberOut,
    ProjectImport,
    ProjectOut,
    ProjectUpdate,
)
from app.schemas.release import ReconcileIn, ReconcileOut
from app.services import authorization, iteration, project, reconcile, release

router = APIRouter(prefix="/projects", tags=["projects"])
Pagination = Annotated[PageParams, Query()]


@router.get("")
async def projects(session: DbSession, user: CurrentUser, page: Pagination) -> Page[ProjectOut]:
    return await project.list_projects(session, user, page)


@router.post("", status_code=201, response_model=ProjectOut)
async def import_project(
    body: ProjectImport, session: DbSession, user: AdminUser, ctx: GitLabCtx
) -> ProjectOut:
    return ProjectOut.model_validate(
        await project.import_project(session, user, ctx, body.repository_url)
    )


@router.get("/{project_id}")
async def detail(project_id: uuid.UUID, session: DbSession, user: CurrentUser) -> ProjectOut:
    return ProjectOut.model_validate(
        await authorization.require_project_access(session, user, project_id)
    )


@router.put("/{project_id}")
async def configure(
    project_id: uuid.UUID, body: ProjectUpdate, session: DbSession, user: AdminUser
) -> ProjectOut:
    return ProjectOut.model_validate(await project.update_project(session, user, project_id, body))


@router.post("/{project_id}/initialize")
async def initialize(
    project_id: uuid.UUID,
    body: InitializeProject,
    session: DbSession,
    user: AdminUser,
    ctx: GitLabCtx,
    settings: SettingsDep,
) -> ProjectOut:
    return ProjectOut.model_validate(
        await project.initialize(session, user, project_id, ctx, settings.public_base_url, body)
    )


@router.get("/{project_id}/branches")
async def branches(
    project_id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
    ctx: GitLabCtx,
) -> list[BranchOut]:
    return await project.read_branches(session, user, project_id, ctx)


@router.get("/{project_id}/members")
async def members(
    project_id: uuid.UUID,
    session: DbSession,
    user: AdminUser,
    page: Pagination,
) -> Page[MemberOut]:
    return await project.list_members(session, user, project_id, page)


@router.post("/{project_id}/members", status_code=204)
async def add_member(
    project_id: uuid.UUID, body: MemberIn, session: DbSession, user: AdminUser
) -> None:
    await project.change_member(session, user, project_id, body.user_id, add=True)


@router.delete("/{project_id}/members/{user_id}", status_code=204)
async def remove_member(
    project_id: uuid.UUID, user_id: uuid.UUID, session: DbSession, user: AdminUser
) -> None:
    await project.change_member(session, user, project_id, user_id, add=False)


@router.get("/{project_id}/environments")
async def environments(
    project_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> list[EnvironmentOut]:
    await authorization.require_project_access(session, user, project_id)
    return [
        EnvironmentOut.model_validate(row)
        for row in await project.list_environments(session, project_id)
    ]


@router.get("/{project_id}/iterations")
async def iterations(
    project_id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
    page: Pagination,
) -> Page[IterationOut]:
    return await release.list_iterations(session, user, project_id, page)


@router.post("/{project_id}/iterations", status_code=201)
async def create_iteration(
    project_id: uuid.UUID,
    body: IterationIn,
    session: DbSession,
    user: CurrentUser,
) -> IterationOut:
    created = await iteration.create_iteration(session, user, project_id, body)
    return await release.get_iteration(session, user, created.id)


@router.post("/{project_id}/reconcile")
async def reconcile_project(
    project_id: uuid.UUID,
    body: ReconcileIn,
    session: DbSession,
    user: AdminUser,
    ctx: GitLabCtx,
) -> ReconcileOut:
    return await reconcile.reconcile(session, user, ctx, project_id, body)
