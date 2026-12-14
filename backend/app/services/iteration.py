import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict, NotFound
from app.models import (
    AuditResult,
    Iteration,
    IterationStatus,
    IterationType,
    Project,
    User,
    UserRole,
)
from app.schemas.common import Page, PageParams
from app.schemas.delivery import IterationIn, IterationOut
from app.services import audit, authorization
from app.services.project import lock_project


def view(iteration: Iteration, project: Project, actor: User) -> IterationOut:
    response = IterationOut.model_validate(iteration)
    response.has_channel = project.active_iteration_id == iteration.id
    if (
        actor.role in (UserRole.ADMIN, UserRole.DEVELOPER)
        and iteration.status == IterationStatus.DEVELOPING
        and project.active_iteration_id is None
        and not project.blocked_reason
    ):
        response.allowed_actions.append("activate")
    return response


async def list_iterations(
    session: AsyncSession,
    actor: User,
    project_id: uuid.UUID,
    page: PageParams,
) -> Page[IterationOut]:
    project = await authorization.require_project_access(session, actor, project_id)
    query = select(Iteration).where(Iteration.project_id == project_id)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = await session.scalars(
        query.order_by(Iteration.created_at.desc(), Iteration.id)
        .offset(page.offset)
        .limit(page.page_size)
    )
    return Page(
        items=[view(row, project, actor) for row in rows],
        total=total or 0,
        page=page.page,
        page_size=page.page_size,
    )


async def get_iteration(
    session: AsyncSession,
    actor: User,
    iteration_id: uuid.UUID,
) -> tuple[Iteration, Project]:
    iteration = await session.get(Iteration, iteration_id)
    if iteration is None:
        raise NotFound("迭代不存在")
    project = await authorization.require_project_access(session, actor, iteration.project_id)
    return iteration, project


async def create_iteration(
    session: AsyncSession,
    actor: User,
    project_id: uuid.UUID,
    body: IterationIn,
) -> IterationOut:
    authorization.ensure_role(actor, UserRole.ADMIN, UserRole.DEVELOPER)
    project = await lock_project(session, project_id)
    await authorization.require_project_access(session, actor, project_id)
    if body.type == IterationType.FIX:
        source = (
            await session.get(Iteration, body.source_iteration_id)
            if body.source_iteration_id
            else None
        )
        if (
            not body.fix_reason
            or source is None
            or source.project_id != project.id
            or source.status != IterationStatus.RELEASED
        ):
            raise AppError(
                422, "INVALID_FIX_SOURCE", "FIX 迭代须关联同一项目的已上线迭代并填写修复原因"
            )
    elif body.source_iteration_id is not None or body.fix_reason is not None:
        raise AppError(422, "INVALID_NORMAL_ITERATION", "NORMAL 迭代无需关联迭代或修复原因")
    iteration = Iteration(
        project_id=project.id,
        created_by=actor.id,
        **body.model_dump(),
        base_commit_sha=project.release_baseline_sha,
    )
    session.add(iteration)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise Conflict("ITERATION_VERSION_EXISTS", "项目中已有该版本") from None
    if project.active_iteration_id is None and not project.blocked_reason:
        project.active_iteration_id = iteration.id
    audit.record(
        session,
        action="iteration.create",
        resource_type="iteration",
        resource_id=str(iteration.id),
        actor_user_id=actor.id,
        result=AuditResult.SUCCESS,
        detail={"has_channel": project.active_iteration_id == iteration.id},
    )
    await session.commit()
    return view(iteration, project, actor)


async def activate(
    session: AsyncSession,
    actor: User,
    iteration_id: uuid.UUID,
) -> IterationOut:
    authorization.ensure_role(actor, UserRole.ADMIN, UserRole.DEVELOPER)
    iteration, _ = await get_iteration(session, actor, iteration_id)
    project = await lock_project(session, iteration.project_id)
    await authorization.require_project_access(session, actor, project.id)
    await session.refresh(iteration)
    if iteration.status != IterationStatus.DEVELOPING:
        raise Conflict("ITERATION_STATE_CONFLICT", "只有开发中的迭代可以占用发布通道")
    if project.active_iteration_id == iteration.id:
        return view(iteration, project, actor)
    if project.blocked_reason:
        raise Conflict("PROJECT_BLOCKED", project.blocked_reason)
    if project.active_iteration_id is not None:
        raise Conflict("RELEASE_CHANNEL_OCCUPIED", "该项目的发布通道已被其他迭代占用")
    project.active_iteration_id = iteration.id
    iteration.base_commit_sha = project.release_baseline_sha
    audit.record(
        session,
        action="iteration.activate",
        resource_type="iteration",
        resource_id=str(iteration.id),
        actor_user_id=actor.id,
        result=AuditResult.SUCCESS,
    )
    await session.commit()
    return view(iteration, project, actor)
