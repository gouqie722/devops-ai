"""Create GitLab groups and repositories with the configured platform credential."""

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.integrations.gitlab.client import GitLabError, GitLabErrorKind
from app.models import AuditResult, User, UserRole
from app.schemas.delivery import ProjectOut
from app.schemas.gitlab_resources import GroupCreate, GroupOut, RepositoryCreate, RepositoryCreated
from app.services import audit, authorization, gitlab_settings, project, repository


async def groups(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
) -> list[GroupOut]:
    authorization.ensure_role(actor, UserRole.ADMIN)
    client = await gitlab_settings.saved_client(session, ctx)
    await session.commit()
    async with repository.gitlab_errors():
        return [GroupOut.model_validate(row) for row in await client.list_groups()]


async def create_group(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
    data: GroupCreate,
) -> GroupOut:
    authorization.ensure_role(actor, UserRole.ADMIN)
    client = await gitlab_settings.saved_client(session, ctx)
    await session.commit()
    async with repository.gitlab_errors():
        group = GroupOut.model_validate(
            await client.create_group(data.model_dump(exclude_none=True))
        )
    audit.record(
        session,
        action="gitlab.group.create",
        resource_type="gitlab_group",
        resource_id=str(group.id),
        actor_user_id=actor.id,
        result=AuditResult.SUCCESS,
    )
    await session.commit()
    return group


async def create_repository(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
    data: RepositoryCreate,
) -> RepositoryCreated:
    authorization.ensure_role(actor, UserRole.ADMIN)
    client = await gitlab_settings.saved_client(session, ctx)
    await session.commit()
    async with repository.gitlab_errors():
        repo = await client.create_project(
            {
                **data.model_dump(exclude_none=True),
                "initialize_with_readme": True,
                "default_branch": "master",
                "merge_method": "ff",
            }
        )
        remote_id, url = repo.get("id"), repo.get("http_url_to_repo")
        if type(remote_id) is not int or not isinstance(url, str):
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE)
        repository.repository_path(url, ctx.base_url)
    response = RepositoryCreated(gitlab_project_id=remote_id, repository_url=url)
    audit.record(
        session,
        action="gitlab.project.create",
        resource_type="gitlab_project",
        resource_id=str(remote_id),
        actor_user_id=actor.id,
        result=AuditResult.SUCCESS,
    )
    try:
        await session.commit()
        imported = await project.import_project(session, actor, ctx, url)
        response.project = ProjectOut.model_validate(imported)
    except AppError as exc:
        await session.rollback()
        response.import_error = exc.message
    except SQLAlchemyError:
        await session.rollback()
        response.import_error = "请使用仓库地址重试导入"
    return response
