"""Administrator verification that lifts a baseline block. The platform never rewrites Git."""

import uuid
from itertools import pairwise

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict
from app.models import (
    Deployment,
    Iteration,
    IterationStatus,
    Task,
    User,
    UserRole,
)
from app.models.pipeline import OPEN_DEPLOYMENT
from app.schemas.release import ReconcileIn, ReconcileOut
from app.services import authorization, gitlab_settings, project, repository
from app.services.release import TERMINAL_ITERATION, UNFINISHED_TASK, record


async def _preconditions(session: AsyncSession, owner_id: uuid.UUID) -> Iteration | None:
    pending = await session.scalar(
        select(Task.id)
        .where(Task.project_id == owner_id, Task.status.in_(UNFINISHED_TASK))
        .limit(1)
    )
    if pending is not None:
        raise Conflict("TASK_IN_PROGRESS", "存在未完成或结果待核验的任务，须先处理")
    open_request = await session.scalar(
        select(Deployment.id)
        .where(Deployment.project_id == owner_id, Deployment.status.in_(tuple(OPEN_DEPLOYMENT)))
        .limit(1)
    )
    if open_request is not None:
        raise Conflict("DEPLOYMENT_IN_PROGRESS", "存在未完成的部署申请或审批，须先处理")
    owner = await project.lock_project(session, owner_id)
    active = (
        await session.get(Iteration, owner.active_iteration_id)
        if owner.active_iteration_id
        else None
    )
    if active is not None and active.status in TERMINAL_ITERATION:
        return None
    if active is not None and active.status != IterationStatus.DEVELOPING:
        raise Conflict("ITERATION_NOT_DEVELOPING", "占用通道的迭代须先退回开发后才能协调基线")
    return active


async def reconcile(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
    project_id: uuid.UUID,
    body: ReconcileIn,
) -> ReconcileOut:
    authorization.ensure_role(actor, UserRole.ADMIN)
    if not body.confirm:
        raise AppError(422, "RECONCILE_CONFIRMATION_REQUIRED", "请确认已在 GitLab 中完成分支协调")
    owner = await project.lock_project(session, project_id)
    active = await _preconditions(session, owner.id)
    production = owner.current_production_commit_sha or owner.release_baseline_sha
    if production is None:
        raise Conflict("BASELINE_REQUIRED", "项目尚未确认初始基线")
    client = await gitlab_settings.saved_client(session, ctx)
    remote_id = owner.gitlab_project_id
    await session.commit()

    async with repository.gitlab_errors():
        metadata = await client.get_project(remote_id)
        branches = await repository.inspect_branches(client, remote_id)
        heads = {branch.name: branch.head for branch in branches}
        if any(head is None for head in heads.values()):
            raise Conflict("BRANCH_MISSING", "四个环境分支须全部存在")
        master = heads["master"]
        assert master is not None  # noqa: S101 - checked above
        same_tree = await client.same_tree(remote_id, production, master)
        if not same_tree:
            raise Conflict("PRODUCTION_TREE_MISMATCH", "master 代码树与实际生产版本不一致")
        chain = [heads[name] for name in ("master", "uat", "test", "dev")]
        if active is None:
            if len(set(chain)) != 1:
                raise Conflict("BRANCHES_NOT_ALIGNED", "无活动迭代时四个环境分支须指向同一 Commit")
        else:
            for older, newer in pairwise(chain):
                assert older is not None and newer is not None  # noqa: S101
                if older != newer and await client.merge_base(remote_id, newer, older) != older:
                    raise Conflict(
                        "BRANCHES_NOT_FAST_FORWARD", "环境分支须满足 master ⊑ uat ⊑ test ⊑ dev"
                    )
        checks = await repository.repository_checks(client, remote_id, metadata, branches)

    owner = await project.lock_project(session, project_id)
    current = await _preconditions(session, owner.id)
    if (current.id if current else None) != (active.id if active else None):
        raise Conflict("RECONCILE_STATE_CHANGED", "协调期间项目状态发生变化，请重新核验")
    if owner.active_iteration_id is not None and current is None:
        owner.active_iteration_id = None
    previous = owner.blocked_reason
    owner.release_baseline_sha = master
    owner.blocked_reason = None
    owner.repository_checks = checks
    project.refresh_readiness(owner, await project.list_environments(session, owner.id))
    record(
        session,
        "project.reconcile",
        "project",
        owner.id,
        actor,
        reason=body.reason,
        previous_block=previous,
        production_commit_sha=production,
        release_baseline_sha=master,
        tree_matches_production=same_tree,
        heads=",".join(f"{name}={head}" for name, head in heads.items()),
    )
    await session.commit()
    return ReconcileOut(
        project_id=owner.id,
        release_baseline_sha=master,
        production_commit_sha=owner.current_production_commit_sha,
        tree_matches_production=same_tree,
        readiness_status=owner.readiness_status,
    )
