"""Authorize DEV releases and persist the work plus its dispatch event."""

import hashlib
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.core.trace import get_trace_id
from app.integrations.gitlab.client import GitLabClient
from app.models import (
    AuditResult,
    Deployment,
    DeploymentStatus,
    Environment,
    EnvironmentName,
    Iteration,
    IterationStatus,
    MergeRequest,
    OperationType,
    Project,
    TaskKind,
    User,
    UserRole,
)
from app.models.pipeline import OPEN_DEPLOYMENT, OutboxEvent, Task
from app.schemas.delivery import BuildConfig
from app.services import audit, authorization, gitlab_settings, repository
from app.services.project import lock_project

TERMINAL = frozenset({"SUCCESS", "FAILED", "CANCELED", "UNKNOWN"})
AUTO_MARKER = "[deploy dev]"


def wants_dev_release(message: object) -> bool:
    return isinstance(message, str) and any(
        line.strip().casefold() == AUTO_MARKER for line in message.splitlines()
    )


async def assert_native_ci_off(client: GitLabClient, project_id: int) -> None:
    metadata = await client.get_project(project_id)
    level = metadata.get("builds_access_level")
    if level != "disabled" and not (level is None and metadata.get("jobs_enabled") is False):
        raise Conflict("NATIVE_CI_ENABLED", "请先在此项目停用 GitLab 原生 CI/CD")


async def verified_head(client: GitLabClient, remote_id: int) -> str:
    await assert_native_ci_off(client, remote_id)
    branches = await repository.inspect_branches(client, remote_id)
    dev = next((branch for branch in branches if branch.name == "dev"), None)
    if dev is None or not dev.head or not dev.protected or not dev.safe:
        raise Conflict("DEV_BRANCH_UNSAFE", "DEV 分支不存在或缺少所需的分支保护")
    return dev.head


async def load_dev_target(
    session: AsyncSession,
    project: Project,
    iteration_id: uuid.UUID,
) -> Environment:
    iteration = await session.get(Iteration, iteration_id, populate_existing=True)
    if project.blocked_reason or (
        iteration is None
        or project.active_iteration_id != iteration.id
        or iteration.project_id != project.id
        or iteration.status != IterationStatus.DEVELOPING
    ):
        raise Conflict(
            "DEV_CHANNEL_UNAVAILABLE", "DEV 部署需要处于开发中的活动迭代和可用的发布通道"
        )
    env = await session.scalar(
        select(Environment).where(
            Environment.project_id == project.id, Environment.name == EnvironmentName.DEV
        )
    )
    if (
        env is None
        or not env.server_id
        or not env.deploy_path
        or not env.runtime_config
        or not env.health_url
        or not project.build_config
        or not project.release_baseline_sha
    ):
        raise Conflict("DEV_NOT_CONFIGURED", "请配置构建、DEV 服务器、健康检查和项目初始基线")
    return env


async def enqueue(
    session: AsyncSession,
    project: Project,
    iteration_id: uuid.UUID,
    sha: str,
    *,
    actor: User | None,
    merge_request: MergeRequest | None = None,
) -> Task:
    """The caller holds the project row lock and commits with the triggering event."""
    env = await load_dev_target(session, project, iteration_id)
    if merge_request is not None:
        if (
            merge_request.status != "merged"
            or merge_request.project_id != project.id
            or merge_request.target_branch != "dev"
            or merge_request.merged_commit_sha != sha
            or merge_request.source_branch in repository.ENV_BRANCHES.values()
            or merge_request.iteration_id not in (None, iteration_id)
        ):
            raise Conflict("DEV_COMMIT_UNVERIFIED", "此提交未通过 DEV 合并校验")
        merge_request.iteration_id = iteration_id
    config = BuildConfig.model_validate(project.build_config).model_dump()
    digest = hashlib.sha256(
        json.dumps([sha, config, project.project_type], sort_keys=True).encode()
    ).hexdigest()
    previous = await session.scalar(
        select(Task)
        .where(Task.iteration_id == iteration_id, Task.build_input_hash == digest)
        .order_by(Task.created_at.desc(), Task.id.desc())
        .limit(1)
    )
    if previous is not None and (
        actor is None or previous.status not in ("SUCCESS", "FAILED", "CANCELED")
    ):
        return previous
    key = hashlib.sha256(
        f"{iteration_id}:{digest}:{previous.id if previous else 'initial'}".encode()
    ).hexdigest()
    request = Deployment(
        id=uuid.uuid4(),
        project_id=project.id,
        iteration_id=iteration_id,
        environment_id=env.id,
        operation_type=OperationType.NORMAL,
        status=DeploymentStatus.DEPLOYING,
        previous_artifact_id=env.current_artifact_id,
        expected_commit_sha=sha,
        requested_by=actor.id if actor else None,
    )
    session.add(request)
    await session.flush()
    task = Task(
        id=uuid.uuid4(),
        kind=TaskKind.DEV,
        project_id=project.id,
        iteration_id=iteration_id,
        environment_id=env.id,
        deployment_id=request.id,
        requested_by=actor.id if actor else None,
        commit_sha=sha,
        build_input_hash=digest,
        build_config=config,
        idempotency_key=key,
        trace_id=get_trace_id(),
        trigger="MANUAL" if actor else "WEBHOOK",
        status="PENDING",
        available_at=datetime.now(UTC),
        attempts=0,
    )
    session.add(task)
    await session.flush()
    session.add(OutboxEvent(task_id=task.id, available_at=task.available_at))
    audit.record(
        session,
        action="dev.deploy.request",
        resource_type="task",
        resource_id=str(task.id),
        actor_user_id=task.requested_by,
        result=AuditResult.SUCCESS,
    )
    return task


async def request_manual(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
    iteration_id: uuid.UUID,
) -> Task:
    authorization.ensure_role(actor, UserRole.ADMIN, UserRole.DEVELOPER)
    iteration = await session.get(Iteration, iteration_id)
    if iteration is None:
        raise NotFound("迭代不存在")
    owner = await authorization.require_project_access(session, actor, iteration.project_id)
    await load_dev_target(session, owner, iteration.id)
    client = await gitlab_settings.saved_client(session, ctx)
    await session.commit()
    async with repository.gitlab_errors():
        sha = await verified_head(client, owner.gitlab_project_id)
    project = await lock_project(session, owner.id)
    await authorization.require_project_access(session, actor, project.id)
    mr = await session.scalar(
        select(MergeRequest)
        .where(
            MergeRequest.project_id == project.id,
            MergeRequest.status == "merged",
            MergeRequest.target_branch == "dev",
            MergeRequest.merged_commit_sha == sha,
        )
        .order_by(MergeRequest.updated_at.desc())
        .limit(1)
    )
    if sha != project.release_baseline_sha and mr is None:
        raise Conflict("DEV_COMMIT_UNVERIFIED", "DEV HEAD 尚未通过 GitLab MR 校验")
    task = await enqueue(session, project, iteration.id, sha, actor=actor, merge_request=mr)
    await session.commit()
    return task


async def cancel(session: AsyncSession, actor: User, task_id: uuid.UUID) -> Task:
    authorization.ensure_role(actor, UserRole.ADMIN, UserRole.DEVELOPER)
    task = await session.get(Task, task_id)
    if task is None:
        raise NotFound("任务不存在")
    await lock_project(session, task.project_id)
    await authorization.require_project_access(session, actor, task.project_id)
    await session.refresh(task, with_for_update=True)
    if task.status in ("PENDING", "QUEUED"):
        task.status, task.error_code = "CANCELED", "TASK_CANCELED"
        request = await session.get(Deployment, task.deployment_id) if task.deployment_id else None
        if request is not None and request.status in OPEN_DEPLOYMENT:
            request.status, request.error_code = DeploymentStatus.CANCELED, "TASK_CANCELED"
    elif task.status == "RUNNING" and task.stage not in ("ACTIVATE", "MERGE"):
        task.status = "CANCELING"
    elif task.status not in ("CANCELING", "CANCELED"):
        raise Conflict("TASK_NOT_CANCELABLE", "当前阶段不能安全地取消任务")
    await session.commit()
    return task
