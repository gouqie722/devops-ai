import secrets
import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict, NotFound
from app.integrations.gitlab.client import GitLabError, GitLabErrorKind
from app.models import AuditResult, Environment, Project, ProjectMember, User, UserRole
from app.schemas.common import Page, PageParams
from app.schemas.delivery import BranchOut, InitializeProject, MemberOut, ProjectOut, ProjectUpdate
from app.services import audit, authorization, gitlab_settings, repository

WEBHOOK_SECRET_PURPOSE = b"projects.webhook"


def secret_purpose(project_id: uuid.UUID) -> bytes:
    return WEBHOOK_SECRET_PURPOSE + project_id.bytes


def record_change(
    session: AsyncSession,
    actor: User,
    project: Project,
    action: str,
    **detail: Any,
) -> None:
    audit.record(
        session,
        action=action,
        resource_type="project",
        resource_id=str(project.id),
        result=AuditResult.SUCCESS,
        actor_user_id=actor.id,
        detail=detail,
    )


async def lock_project(session: AsyncSession, project_id: uuid.UUID) -> Project:
    project = await session.scalar(
        select(Project)
        .where(Project.id == project_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if project is None:
        raise NotFound("项目不存在")
    return project


async def list_projects(session: AsyncSession, actor: User, page: PageParams) -> Page[ProjectOut]:
    query = select(Project)
    if actor.role != UserRole.ADMIN:
        query = query.join(ProjectMember).where(ProjectMember.user_id == actor.id)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = await session.scalars(
        query.order_by(Project.created_at.desc(), Project.id)
        .offset(page.offset)
        .limit(page.page_size)
    )
    return Page(
        items=[ProjectOut.model_validate(row) for row in rows],
        total=total or 0,
        page=page.page,
        page_size=page.page_size,
    )


async def list_environments(session: AsyncSession, project_id: uuid.UUID) -> list[Environment]:
    rows = await session.scalars(select(Environment).where(Environment.project_id == project_id))
    by_name = {row.name: row for row in rows}
    return [by_name[name] for name in repository.ENV_BRANCHES if name in by_name]


def refresh_readiness(project: Project, environments: list[Environment]) -> None:
    issues = (project.repository_checks or {}).get("issues", [])
    if issues or not project.release_baseline_sha or not project.gitlab_hook_id:
        project.readiness_status = "PENDING"
    elif (
        not project.build_config
        or len(environments) != 4
        or any(
            not all((row.server_id, row.deploy_path, row.runtime_config, row.health_url))
            for row in environments
        )
    ):
        project.readiness_status = "PENDING"
    else:
        project.readiness_status = "READY"
    if project.blocked_reason:
        project.readiness_status = "BLOCKED"


async def import_project(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
    url: str,
) -> Project:
    authorization.ensure_role(actor, UserRole.ADMIN)
    path = repository.repository_path(url, ctx.base_url)
    client = await gitlab_settings.saved_client(session, ctx)
    await session.commit()
    async with repository.gitlab_errors():
        metadata = await client.get_project(path)
        project_id = metadata.get("id")
        name = metadata.get("name")
        remote_url = metadata.get("http_url_to_repo")
        default_branch = metadata.get("default_branch")
        description = metadata.get("description")
        if not (
            type(project_id) is int
            and project_id > 0
            and isinstance(name, str)
            and 1 <= len(name) <= 255
            and isinstance(remote_url, str)
            and (
                default_branch is None
                or (isinstance(default_branch, str) and len(default_branch) <= 255)
            )
            and (description is None or isinstance(description, str))
        ):
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE)
        try:
            canonical_path = repository.repository_path(remote_url, ctx.base_url)
        except AppError:
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE) from None
        canonical_url = f"{ctx.base_url}/{canonical_path}.git"
        if len(canonical_url) > 512:
            raise AppError(422, "INVALID_REPOSITORY_URL", "规范化后的仓库地址超过长度限制")
        if await session.scalar(select(Project.id).where(Project.gitlab_project_id == project_id)):
            raise Conflict("PROJECT_ALREADY_IMPORTED", "该仓库已导入")
        await session.commit()
        branches = await repository.inspect_branches(client, project_id)
        checks = await repository.repository_checks(client, project_id, metadata, branches)
        try:
            tree = await client.list_tree(project_id) if default_branch else []
        except GitLabError as exc:
            if exc.kind != GitLabErrorKind.NOT_FOUND:
                raise
            tree = []
    project = Project(
        id=uuid.uuid4(),
        gitlab_project_id=project_id,
        repository_url=canonical_url,
        name=name,
        description=description,
        default_branch=default_branch,
        repository_checks=checks,
        readiness_status="PENDING",
    )
    project.project_type, template = repository.recommend_build(tree)
    project.build_config = template.model_dump() if template else None
    session.add(project)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise Conflict("PROJECT_ALREADY_IMPORTED", "该仓库已导入") from None
    session.add_all(
        [
            Environment(project_id=project.id, name=name, branch_name=branch)
            for name, branch in repository.ENV_BRANCHES.items()
        ]
    )
    record_change(session, actor, project, "project.import")
    await session.commit()
    return project


async def update_project(
    session: AsyncSession,
    actor: User,
    project_id: uuid.UUID,
    body: ProjectUpdate,
) -> Project:
    authorization.ensure_role(actor, UserRole.ADMIN)
    project = await lock_project(session, project_id)
    for path in (body.build_config.workdir, body.build_config.artifact_path):
        if (
            path.startswith("/")
            or any(char in path for char in ("\\", ":", "\x00"))
            or ".." in path.split("/")
        ):
            raise AppError(422, "INVALID_BUILD_PATH", "构建目录和产物路径必须位于仓库目录内")
    project.project_type = body.project_type
    project.build_config = body.build_config.model_dump()
    refresh_readiness(project, await list_environments(session, project.id))
    record_change(session, actor, project, "project.update")
    await session.commit()
    return project


async def read_branches(
    session: AsyncSession,
    actor: User,
    project_id: uuid.UUID,
    ctx: gitlab_settings.GitLabContext,
) -> list[BranchOut]:
    project = await authorization.require_project_access(session, actor, project_id)
    client = await gitlab_settings.saved_client(session, ctx)
    await session.commit()
    async with repository.gitlab_errors():
        return await repository.inspect_branches(client, project.gitlab_project_id)


async def initialize(
    session: AsyncSession,
    actor: User,
    project_id: uuid.UUID,
    ctx: gitlab_settings.GitLabContext,
    public_url: str,
    body: InitializeProject,
) -> Project:
    authorization.ensure_role(actor, UserRole.ADMIN)
    changes = body.create_missing_branches or body.configure_webhook or body.baseline_sha
    if changes and not body.confirm:
        raise AppError(422, "INITIALIZATION_CONFIRMATION_REQUIRED", "请确认初始化操作")
    if bool(body.baseline_sha) != bool(body.baseline_mode):
        raise AppError(422, "BASELINE_CONFIRMATION_REQUIRED", "请提供基线 SHA 及确认类型")

    project = await lock_project(session, project_id)
    client = await gitlab_settings.saved_client(session, ctx)
    remote_id = project.gitlab_project_id
    async with repository.gitlab_errors():
        metadata = await client.get_project(remote_id)
        branches = await repository.inspect_branches(client, remote_id)
        master = next(branch.head for branch in branches if branch.name == "master")
        if body.baseline_sha and project.release_baseline_sha not in (None, body.baseline_sha):
            raise Conflict("BASELINE_ALREADY_CONFIRMED", "初始基线已确认，基线变更须执行协调核验")
        baseline = project.release_baseline_sha or body.baseline_sha
        can_create_master = bool(
            master is None
            and body.create_missing_branches
            and body.baseline_sha
            and body.baseline_mode == "VERIFIED_PRODUCTION"
        )
        if can_create_master and baseline:
            commit = await client.get_commit(remote_id, baseline)
            if commit.get("id") != baseline:
                raise Conflict("BASELINE_MISMATCH", "GitLab 未返回所确认的生产 Commit")
        elif body.baseline_sha and body.baseline_sha != master:
            raise Conflict("BASELINE_MISMATCH", "确认的基线必须与当前 master HEAD 一致")
        if body.create_missing_branches:
            if not baseline or (baseline != master and not can_create_master):
                raise Conflict("BASELINE_REQUIRED", "缺失分支须从已确认的初始或实际生产基线创建")
            for branch in reversed(branches):
                if branch.head is None:
                    await client.create_branch(remote_id, branch.name, baseline)
            branches = await repository.inspect_branches(client, remote_id)

        if body.configure_webhook or project.gitlab_hook_id is not None:
            hook_url = f"{public_url}/api/v1/webhooks/gitlab/{project.id}"
            registered_hooks = await client.list_hooks(remote_id)
            hooks = [hook for hook in registered_hooks if hook.get("url") == hook_url]
            if len(hooks) > 1:
                raise Conflict("DUPLICATE_GITLAB_HOOK", "GitLab 中有多个相同回调地址的 Webhook")
            hook = hooks[0] if hooks else {}
            found_id = hook.get("id")
            hook_id = found_id if type(found_id) is int and found_id > 0 else None
            if body.configure_webhook:
                if (
                    hook_id is None
                    and project.gitlab_hook_id is not None
                    and any(item.get("id") == project.gitlab_hook_id for item in registered_hooks)
                ):
                    hook_id = project.gitlab_hook_id
                secret = (
                    ctx.cipher.decrypt(
                        project.encrypted_webhook_secret, purpose=secret_purpose(project.id)
                    )
                    if project.encrypted_webhook_secret
                    else secrets.token_urlsafe(32)
                )
                result = await client.save_hook(remote_id, hook_url, secret, hook_id)
                saved_id = result.get("id")
                if type(saved_id) is not int or saved_id <= 0:
                    raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE)
                project.gitlab_hook_id = saved_id
                project.encrypted_webhook_secret = ctx.cipher.encrypt(
                    secret, purpose=secret_purpose(project.id)
                )
            elif (
                hook_id != project.gitlab_hook_id
                or not hook.get("push_events")
                or not hook.get("merge_requests_events")
                or not hook.get("enable_ssl_verification")
            ):
                project.gitlab_hook_id = None
        project.repository_checks = await repository.repository_checks(
            client, remote_id, metadata, branches
        )
    if project.release_baseline_sha is None and body.baseline_sha:
        project.release_baseline_sha = body.baseline_sha
        if body.baseline_mode == "VERIFIED_PRODUCTION":
            project.current_production_commit_sha = body.baseline_sha
    latest_master = next(branch.head for branch in branches if branch.name == "master")
    if project.release_baseline_sha and latest_master != project.release_baseline_sha:
        project.blocked_reason = "master HEAD 与已确认生产基线不一致，等待管理员协调"
    refresh_readiness(project, await list_environments(session, project.id))
    record_change(
        session,
        actor,
        project,
        "project.initialize",
        baseline_sha=body.baseline_sha,
        baseline_mode=body.baseline_mode,
        create_missing_branches=body.create_missing_branches,
        configure_webhook=body.configure_webhook,
    )
    await session.commit()
    return project


async def list_members(
    session: AsyncSession,
    actor: User,
    project_id: uuid.UUID,
    page: PageParams,
) -> Page[MemberOut]:
    authorization.ensure_role(actor, UserRole.ADMIN)
    await authorization.require_project_access(session, actor, project_id)
    query = select(User).join(ProjectMember).where(ProjectMember.project_id == project_id)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    users = await session.scalars(
        query.order_by(User.username, User.id).offset(page.offset).limit(page.page_size)
    )
    return Page(
        items=[MemberOut.model_validate(user) for user in users],
        total=total or 0,
        page=page.page,
        page_size=page.page_size,
    )


async def change_member(
    session: AsyncSession,
    actor: User,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    add: bool,
) -> None:
    authorization.ensure_role(actor, UserRole.ADMIN)
    project = await lock_project(session, project_id)
    if add:
        if await session.get(User, user_id) is None:
            raise NotFound("成员用户不存在")
        statement = insert(ProjectMember).values(project_id=project_id, user_id=user_id)
        await session.execute(statement.on_duplicate_key_update(user_id=statement.inserted.user_id))
    else:
        await session.execute(
            delete(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        )
    record_change(
        session,
        actor,
        project,
        "project.member.add" if add else "project.member.remove",
        user_id=str(user_id),
    )
    await session.commit()
