"""Iteration release flow: stage confirmations, promotion requests and their invariants.

Every rule about which stage may move where lives here (or in ``approvals``/``rollback``);
API routes and Worker handlers only call these functions.
"""

import contextlib
import hashlib
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict, NotFound
from app.core.trace import get_trace_id
from app.integrations import dev_deploy
from app.integrations.gitlab.client import GitLabError
from app.models import (
    Approval,
    ApprovalStatus,
    Artifact,
    AuditResult,
    AuditSource,
    Deployment,
    DeploymentAttempt,
    DeploymentStatus,
    Environment,
    EnvironmentName,
    Iteration,
    IterationStatus,
    IterationValidation,
    MergeRequest,
    OperationType,
    OutboxEvent,
    Project,
    ReleasedIteration,
    TagStatus,
    Task,
    TaskKind,
    User,
    UserRole,
    ValidationResult,
    ValidationStage,
)
from app.models.pipeline import OPEN_DEPLOYMENT
from app.schemas.common import Page, PageParams
from app.schemas.delivery import IterationOut
from app.schemas.release import (
    ApprovalOut,
    DeploymentDetail,
    DeploymentOut,
    DeploymentTaskOut,
    StageOut,
    StageResultOut,
    ValidationOut,
)
from app.services import audit, authorization, dev_pipeline, gitlab_settings, repository
from app.services.iteration import view as base_view
from app.services.project import lock_project

WRITERS = (UserRole.ADMIN, UserRole.DEVELOPER)
UNFINISHED_TASK = ("PENDING", "QUEUED", "RUNNING", "CANCELING", "UNKNOWN")
EXECUTING_TASK = ("RUNNING", "CANCELING", "UNKNOWN")
# Source branch of the promotion that targets each environment.
PROMOTION_SOURCE = {
    EnvironmentName.TEST: "dev",
    EnvironmentName.UAT: "test",
    EnvironmentName.PROD: "uat",
}
# Iteration states in which a NORMAL promotion/deploy to the environment may proceed.
STAGE_STATUSES = {
    EnvironmentName.TEST: (IterationStatus.WAITING_TEST, IterationStatus.TESTING),
    EnvironmentName.UAT: (IterationStatus.TESTING,),
    EnvironmentName.PROD: (IterationStatus.ACCEPTANCE,),
}
TERMINAL_ITERATION = (IterationStatus.RELEASED, IterationStatus.CANCELED)
ROLLBACK_BLOCK = "生产已回滚，等待管理员基线协调"
UNALIGNED_BLOCK = "上线后环境分支未与生产版本对齐，等待管理员协调"
CANCELED_BLOCK = "已取消迭代的代码可能已进入环境分支，等待管理员协调"


def unknown_block(environment: EnvironmentName) -> str:
    return f"{environment} 部署状态待核验"


def now() -> datetime:
    return datetime.now(UTC)


def tag_name(version: str) -> str:
    return version if version.startswith("v") else "v" + version


# ---------------------------------------------------------------------------
# Shared lookups and invariants
# ---------------------------------------------------------------------------


async def locked_iteration(
    session: AsyncSession, actor: User, iteration_id: uuid.UUID, *roles: UserRole
) -> tuple[Iteration, Project]:
    authorization.ensure_role(actor, *roles)
    iteration = await session.get(Iteration, iteration_id)
    if iteration is None:
        raise NotFound("迭代不存在")
    await authorization.require_project_access(session, actor, iteration.project_id)
    project = await lock_project(session, iteration.project_id)
    await session.refresh(iteration, with_for_update=True)
    return iteration, project


async def environment(
    session: AsyncSession, project_id: uuid.UUID, name: EnvironmentName
) -> Environment:
    row = await session.scalar(
        select(Environment)
        .where(Environment.project_id == project_id, Environment.name == name)
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise Conflict("ENVIRONMENT_MISSING", f"项目缺少 {name} 环境")
    return row


async def project_tasks(
    session: AsyncSession, project_id: uuid.UUID, statuses: Iterable[str]
) -> list[Task]:
    rows = await session.scalars(
        select(Task).where(Task.project_id == project_id, Task.status.in_(tuple(statuses)))
    )
    return list(rows)


async def require_idle(session: AsyncSession, project_id: uuid.UUID) -> None:
    if await project_tasks(session, project_id, UNFINISHED_TASK):
        raise Conflict("TASK_IN_PROGRESS", "项目存在未完成或待核验的任务，请等待其结束")


def require_stage(iteration: Iteration, project: Project, *statuses: IterationStatus) -> None:
    if iteration.status not in statuses:
        raise Conflict("ITERATION_STATE_CONFLICT", f"迭代当前为 {iteration.status}，不能执行该操作")
    if project.active_iteration_id != iteration.id:
        raise Conflict("RELEASE_CHANNEL_REQUIRED", "迭代未占用项目发布通道")
    if project.blocked_reason:
        raise Conflict("PROJECT_BLOCKED", project.blocked_reason)


def runs_candidate(env: Environment, iteration: Iteration) -> bool:
    return (
        env.current_artifact_id is not None
        and env.current_artifact_id == iteration.candidate_artifact_id
        and env.current_commit_sha == iteration.candidate_commit_sha
    )


async def valid_validation(
    session: AsyncSession, iteration: Iteration, stage: ValidationStage
) -> IterationValidation | None:
    row: IterationValidation | None = await session.scalar(
        select(IterationValidation)
        .where(
            IterationValidation.iteration_id == iteration.id,
            IterationValidation.candidate_revision == iteration.candidate_revision,
            IterationValidation.stage == stage,
            IterationValidation.result == ValidationResult.PASSED,
            IterationValidation.invalidated_at.is_(None),
        )
        .order_by(IterationValidation.confirmed_at.desc())
        .limit(1)
    )
    if row is None or row.artifact_id != iteration.candidate_artifact_id:
        return None
    return row


async def stage_request(
    session: AsyncSession, iteration: Iteration, env: Environment
) -> Deployment | None:
    """Latest still-relevant NORMAL request of the current candidate for one environment."""
    row: Deployment | None = await session.scalar(
        select(Deployment)
        .where(
            Deployment.iteration_id == iteration.id,
            Deployment.environment_id == env.id,
            Deployment.operation_type == OperationType.NORMAL,
            Deployment.candidate_revision == iteration.candidate_revision,
            Deployment.status.not_in(
                (DeploymentStatus.SUPERSEDED, DeploymentStatus.CANCELED, DeploymentStatus.REJECTED)
            ),
        )
        .order_by(Deployment.created_at.desc(), Deployment.id.desc())
        .limit(1)
    )
    return row


async def approval_for(session: AsyncSession, deployment_id: uuid.UUID) -> Approval | None:
    row: Approval | None = await session.scalar(
        select(Approval).where(Approval.deployment_id == deployment_id)
    )
    return row


def approval_problem(
    approval: Approval | None,
    deployment: Deployment,
    project: Project,
    prod: Environment,
    iteration: Iteration | None,
    *,
    acceptance_valid: bool,
    require_approved: bool,
) -> str | None:
    """Why an approval no longer covers the deployment, or ``None`` when it still does."""
    if approval is None:
        return "缺少生产审批"
    if require_approved and approval.status != ApprovalStatus.APPROVED:
        return "生产审批尚未通过"
    if approval.expires_at <= now():
        return "生产审批已过期"
    if (
        approval.artifact_id != deployment.artifact_id
        or approval.expected_commit_sha != deployment.expected_commit_sha
    ):
        return "审批与部署申请的产物不一致"
    if (
        project.current_production_artifact_id != approval.production_artifact_id
        or project.release_baseline_sha != approval.production_baseline_sha
        or prod.current_artifact_id != approval.production_artifact_id
    ):
        return "生产基线或实际运行版本已变化"
    if deployment.operation_type == OperationType.NORMAL:
        if (
            iteration is None
            or iteration.status != IterationStatus.ACCEPTANCE
            or iteration.candidate_revision != approval.candidate_revision
            or iteration.candidate_artifact_id != approval.artifact_id
        ):
            return "候选版本已变化"
        if not acceptance_valid:
            return "验收确认已失效"
    return None


async def normal_problem(
    session: AsyncSession,
    project: Project,
    deployment: Deployment,
    iteration: Iteration | None,
    env: Environment,
) -> str | None:
    """Error code when a NORMAL promotion/deploy may no longer proceed."""
    if iteration is None:
        return "ITERATION_MISSING"
    if project.blocked_reason:
        return "PROJECT_BLOCKED"
    if project.active_iteration_id != iteration.id:
        return "RELEASE_CHANNEL_LOST"
    if (
        iteration.candidate_revision != deployment.candidate_revision
        or iteration.candidate_artifact_id != deployment.artifact_id
        or iteration.candidate_commit_sha != deployment.expected_commit_sha
    ):
        return "CANDIDATE_CHANGED"
    if iteration.status not in STAGE_STATUSES.get(env.name, ()):
        return "ITERATION_STATE_CHANGED"
    if env.name in (EnvironmentName.UAT, EnvironmentName.PROD) and not await valid_validation(
        session, iteration, ValidationStage.TEST
    ):
        return "TEST_CONFIRMATION_INVALID"
    if env.name == EnvironmentName.PROD:
        acceptance = await valid_validation(session, iteration, ValidationStage.ACCEPTANCE)
        problem = approval_problem(
            await approval_for(session, deployment.id),
            deployment,
            project,
            env,
            iteration,
            acceptance_valid=acceptance is not None,
            require_approved=True,
        )
        if problem:
            return "APPROVAL_INVALID"
    return None


async def rollback_problem(
    session: AsyncSession, project: Project, deployment: Deployment, env: Environment
) -> str | None:
    if env.current_artifact_id != deployment.previous_artifact_id:
        return "ENVIRONMENT_CHANGED"
    if env.name == EnvironmentName.PROD and approval_problem(
        await approval_for(session, deployment.id),
        deployment,
        project,
        env,
        None,
        acceptance_valid=True,
        require_approved=True,
    ):
        return "APPROVAL_INVALID"
    return None


async def queue_task(
    session: AsyncSession,
    *,
    kind: TaskKind,
    deployment: Deployment,
    commit_sha: str,
    build_input_hash: str,
    actor: User | None,
    trigger: str = "MANUAL",
) -> Task:
    """Persist a task and its dispatch event in the caller's transaction."""
    count = await session.scalar(
        select(func.count()).select_from(Task).where(Task.deployment_id == deployment.id)
    )
    task = Task(
        id=uuid.uuid4(),
        kind=kind,
        project_id=deployment.project_id,
        iteration_id=deployment.iteration_id,
        environment_id=deployment.environment_id,
        deployment_id=deployment.id,
        requested_by=actor.id if actor else None,
        commit_sha=commit_sha,
        build_input_hash=build_input_hash,
        build_config={},
        idempotency_key=hashlib.sha256(f"{kind}:{deployment.id}:{count or 0}".encode()).hexdigest(),
        trace_id=get_trace_id(),
        trigger=trigger,
        status="PENDING",
        available_at=now(),
        attempts=0,
    )
    session.add(task)
    await session.flush()
    session.add(OutboxEvent(task_id=task.id, available_at=task.available_at))
    return task


async def queue_promotion(
    session: AsyncSession, deployment: Deployment, actor: User | None, *, trigger: str = "MANUAL"
) -> Task:
    artifact = await session.get(Artifact, deployment.artifact_id)
    if artifact is None or deployment.expected_commit_sha is None:
        raise Conflict("ARTIFACT_MISSING", "候选产物不存在")
    return await queue_task(
        session,
        kind=TaskKind.PROMOTE,
        deployment=deployment,
        commit_sha=deployment.expected_commit_sha,
        build_input_hash=artifact.build_input_hash,
        actor=actor,
        trigger=trigger,
    )


async def queue_deploy(
    session: AsyncSession, deployment: Deployment, actor: User | None, *, trigger: str = "SYSTEM"
) -> Task:
    artifact = await session.get(Artifact, deployment.artifact_id)
    if artifact is None:
        raise Conflict("ARTIFACT_MISSING", "部署产物不存在")
    return await queue_task(
        session,
        kind=TaskKind.DEPLOY,
        deployment=deployment,
        commit_sha=artifact.commit_sha,
        build_input_hash=artifact.build_input_hash,
        actor=actor,
        trigger=trigger,
    )


def new_request(
    iteration: Iteration, env: Environment, actor: User, status: DeploymentStatus
) -> Deployment:
    return Deployment(
        id=uuid.uuid4(),
        project_id=iteration.project_id,
        iteration_id=iteration.id,
        environment_id=env.id,
        artifact_id=iteration.candidate_artifact_id,
        candidate_revision=iteration.candidate_revision,
        operation_type=OperationType.NORMAL,
        status=status,
        previous_artifact_id=env.current_artifact_id,
        expected_commit_sha=iteration.candidate_commit_sha,
        requested_by=actor.id,
    )


def confirm(
    session: AsyncSession,
    iteration: Iteration,
    actor: User,
    stage: ValidationStage,
    result: ValidationResult,
    reason: str | None = None,
) -> IterationValidation:
    if iteration.candidate_commit_sha is None or iteration.candidate_artifact_id is None:
        raise Conflict("CANDIDATE_MISSING", "迭代尚未冻结候选版本")
    row = IterationValidation(
        id=uuid.uuid4(),
        iteration_id=iteration.id,
        candidate_revision=iteration.candidate_revision,
        stage=stage,
        result=result,
        commit_sha=iteration.candidate_commit_sha,
        artifact_id=iteration.candidate_artifact_id,
        confirmed_by=actor.id,
        confirmed_at=now(),
        reason=reason,
    )
    session.add(row)
    return row


def record(
    session: AsyncSession,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    actor: User | None,
    **detail: object,
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        actor_user_id=actor.id if actor else None,
        result=AuditResult.SUCCESS,
        source=AuditSource.USER if actor else AuditSource.SYSTEM,
        detail={key: str(value) if value is not None else None for key, value in detail.items()},
    )


def result(iteration: Iteration, deployment: Deployment | None, message: str) -> StageResultOut:
    return StageResultOut(
        iteration_id=iteration.id,
        iteration_status=iteration.status,
        candidate_revision=iteration.candidate_revision,
        deployment_id=deployment.id if deployment else None,
        deployment_status=deployment.status if deployment else None,
        message=message,
    )


# ---------------------------------------------------------------------------
# Stage confirmations
# ---------------------------------------------------------------------------


async def complete_development(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
    iteration_id: uuid.UUID,
) -> StageResultOut:
    iteration, project = await locked_iteration(session, actor, iteration_id, *WRITERS)
    if iteration.status == IterationStatus.WAITING_TEST:
        test = await environment(session, project.id, EnvironmentName.TEST)
        existing = await stage_request(session, iteration, test)
        await session.commit()
        if existing is not None:
            return result(iteration, existing, "开发完成已确认，返回已有的 TEST 晋级申请")
        raise Conflict("ITERATION_STATE_CONFLICT", "迭代已处于待测试")
    require_stage(iteration, project, IterationStatus.DEVELOPING)
    dev = await environment(session, project.id, EnvironmentName.DEV)
    snapshot = (dev.current_commit_sha, dev.current_artifact_id)
    if snapshot[0] is None or snapshot[1] is None or not dev.health_url:
        raise Conflict("DEV_NOT_DEPLOYED", "DEV 尚未成功部署当前开发版本")
    await require_idle(session, project.id)
    client = await gitlab_settings.saved_client(session, ctx)
    remote_id, health_url = project.gitlab_project_id, dev.health_url
    await session.commit()

    async with repository.gitlab_errors():
        head = await dev_pipeline.verified_head(client, remote_id)
    if head != snapshot[0]:
        raise Conflict("DEV_HEAD_NOT_DEPLOYED", "dev HEAD 与 DEV 实际运行版本不一致，请先部署")
    if not await dev_deploy.healthy(health_url, None, attempts=1):
        raise Conflict("DEV_UNHEALTHY", "DEV 健康检查未通过")

    iteration, project = await locked_iteration(session, actor, iteration_id, *WRITERS)
    require_stage(iteration, project, IterationStatus.DEVELOPING)
    dev = await environment(session, project.id, EnvironmentName.DEV)
    if (dev.current_commit_sha, dev.current_artifact_id) != snapshot:
        raise Conflict("DEV_CHANGED", "DEV 运行版本在确认期间发生变化，请重试")
    await require_idle(session, project.id)
    artifact = await session.get(Artifact, snapshot[1])
    if artifact is None or artifact.commit_sha != head or artifact.project_id != project.id:
        raise Conflict("ARTIFACT_MISSING", "DEV 当前产物不存在或与 Commit 不一致")
    iteration.candidate_revision += 1
    iteration.candidate_commit_sha = head
    iteration.candidate_artifact_id = artifact.id
    iteration.status = IterationStatus.WAITING_TEST
    test = await environment(session, project.id, EnvironmentName.TEST)
    deployment = new_request(iteration, test, actor, DeploymentStatus.PENDING)
    session.add(deployment)
    await session.flush()
    await queue_promotion(session, deployment, actor)
    record(
        session,
        "iteration.complete_development",
        "iteration",
        iteration.id,
        actor,
        candidate_revision=iteration.candidate_revision,
        commit_sha=head,
        artifact_id=artifact.id,
        deployment_id=deployment.id,
    )
    await session.commit()
    return result(iteration, deployment, "开发完成，已创建 TEST 晋级申请")


async def pass_test(session: AsyncSession, actor: User, iteration_id: uuid.UUID) -> StageResultOut:
    iteration, project = await locked_iteration(session, actor, iteration_id, *WRITERS)
    uat = await environment(session, project.id, EnvironmentName.UAT)
    passed = await valid_validation(session, iteration, ValidationStage.TEST)
    if iteration.status == IterationStatus.TESTING and passed is not None:
        existing = await stage_request(session, iteration, uat)
        if existing is not None:
            await session.commit()
            return result(iteration, existing, "测试已通过，返回已有的 UAT 晋级申请")
    require_stage(iteration, project, IterationStatus.TESTING)
    test = await environment(session, project.id, EnvironmentName.TEST)
    if not runs_candidate(test, iteration):
        raise Conflict("TEST_NOT_RUNNING_CANDIDATE", "TEST 当前未运行本迭代候选产物")
    await require_idle(session, project.id)
    if passed is None:
        passed = confirm(session, iteration, actor, ValidationStage.TEST, ValidationResult.PASSED)
    deployment = new_request(iteration, uat, actor, DeploymentStatus.PENDING)
    session.add(deployment)
    await session.flush()
    await queue_promotion(session, deployment, actor)
    record(
        session,
        "iteration.pass_test",
        "iteration",
        iteration.id,
        actor,
        candidate_revision=iteration.candidate_revision,
        validation_id=passed.id,
        deployment_id=deployment.id,
    )
    await session.commit()
    return result(iteration, deployment, "测试通过，已创建 UAT 晋级申请")


async def pass_acceptance(
    session: AsyncSession, actor: User, iteration_id: uuid.UUID
) -> StageResultOut:
    iteration, project = await locked_iteration(session, actor, iteration_id, *WRITERS)
    if (
        iteration.status == IterationStatus.ACCEPTANCE
        and await valid_validation(session, iteration, ValidationStage.ACCEPTANCE) is not None
    ):
        await session.commit()
        return result(iteration, None, "验收已确认")
    require_stage(iteration, project, IterationStatus.ACCEPTANCE)
    uat = await environment(session, project.id, EnvironmentName.UAT)
    if not runs_candidate(uat, iteration):
        raise Conflict("UAT_NOT_RUNNING_CANDIDATE", "UAT 当前未运行本迭代候选产物")
    await require_idle(session, project.id)
    passed = confirm(session, iteration, actor, ValidationStage.ACCEPTANCE, ValidationResult.PASSED)
    record(
        session,
        "iteration.pass_acceptance",
        "iteration",
        iteration.id,
        actor,
        candidate_revision=iteration.candidate_revision,
        validation_id=passed.id,
    )
    await session.commit()
    return result(iteration, None, "验收通过，可以申请上线")


async def invalidate_candidate(session: AsyncSession, iteration: Iteration, code: str) -> list[int]:
    """Stop everything that relied on the current candidate. Returns MR IIDs to close."""
    moment = now()
    for task in await session.scalars(
        select(Task)
        .where(Task.iteration_id == iteration.id, Task.status.in_(("PENDING", "QUEUED")))
        .with_for_update()
    ):
        task.status, task.error_code = "CANCELED", code
    deployments = list(
        await session.scalars(
            select(Deployment).where(Deployment.iteration_id == iteration.id).with_for_update()
        )
    )
    superseded = []
    for row in deployments:
        if row.status in OPEN_DEPLOYMENT and row.status != DeploymentStatus.UNKNOWN:
            row.status, row.error_code = DeploymentStatus.SUPERSEDED, code
            superseded.append(row.id)
    ids = [row.id for row in deployments]
    if ids:
        for approval in await session.scalars(
            select(Approval)
            .where(
                Approval.deployment_id.in_(ids),
                Approval.status.in_((ApprovalStatus.PENDING, ApprovalStatus.APPROVED)),
            )
            .with_for_update()
        ):
            approval.status, approval.decided_at = ApprovalStatus.INVALIDATED, moment
    for validation in await session.scalars(
        select(IterationValidation).where(
            IterationValidation.iteration_id == iteration.id,
            IterationValidation.invalidated_at.is_(None),
        )
    ):
        validation.invalidated_at = moment
    if not superseded:
        return []
    return list(
        await session.scalars(
            select(MergeRequest.gitlab_mr_iid).where(
                MergeRequest.deployment_id.in_(superseded),
                MergeRequest.status.in_(("opened", "locked")),
            )
        )
    )


async def close_merge_requests(
    session: AsyncSession, ctx: gitlab_settings.GitLabContext, project: Project, iids: list[int]
) -> None:
    """Best effort: a stale MR left open is still refused by the platform if merged."""
    if not iids:
        return
    try:
        client = await gitlab_settings.saved_client(session, ctx)
    except AppError:
        return
    await session.commit()
    for iid in iids:
        with contextlib.suppress(GitLabError):
            await client.close_merge_request(project.gitlab_project_id, iid)


async def production_merged(session: AsyncSession, iteration: Iteration) -> bool:
    found = await session.scalar(
        select(Deployment.id)
        .join(Environment, Environment.id == Deployment.environment_id)
        .outerjoin(MergeRequest, MergeRequest.deployment_id == Deployment.id)
        .where(
            Deployment.iteration_id == iteration.id,
            Deployment.candidate_revision == iteration.candidate_revision,
            Deployment.operation_type == OperationType.NORMAL,
            Environment.name == EnvironmentName.PROD,
            (MergeRequest.status == "merged")
            | Deployment.status.in_((DeploymentStatus.DEPLOYING, DeploymentStatus.UNKNOWN)),
        )
        .limit(1)
    )
    return found is not None


RETURN_RULES = {
    "RETURN": (
        (IterationStatus.WAITING_TEST, IterationStatus.TESTING, IterationStatus.ACCEPTANCE),
        None,
    ),
    "REJECT_TEST": ((IterationStatus.TESTING,), ValidationStage.TEST),
    "REJECT_ACCEPTANCE": ((IterationStatus.ACCEPTANCE,), ValidationStage.ACCEPTANCE),
}


async def return_to_development(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
    iteration_id: uuid.UUID,
    reason: str,
    kind: str = "RETURN",
) -> StageResultOut:
    statuses, stage = RETURN_RULES[kind]
    iteration, project = await locked_iteration(session, actor, iteration_id, *WRITERS)
    if kind == "RETURN" and iteration.status == IterationStatus.DEVELOPING:
        await session.commit()
        return result(iteration, None, "迭代已处于开发中")
    if iteration.status not in statuses:
        raise Conflict("ITERATION_STATE_CONFLICT", f"迭代当前为 {iteration.status}，不能执行该操作")
    if project.active_iteration_id != iteration.id:
        raise Conflict("RELEASE_CHANNEL_REQUIRED", "迭代未占用项目发布通道")
    if await project_tasks(session, project.id, EXECUTING_TASK):
        raise Conflict("TASK_IN_PROGRESS", "存在执行中或结果待核验的任务，请等待结束或核验后再退回")
    if await production_merged(session, iteration):
        raise Conflict(
            "PRODUCTION_BRANCH_MERGED", "master 已合并本候选版本，须先由管理员完成生产基线协调"
        )
    iids = await invalidate_candidate(session, iteration, "ITERATION_RETURNED")
    if stage is not None:
        confirm(session, iteration, actor, stage, ValidationResult.REJECTED, reason)
    previous = iteration.status
    iteration.status = IterationStatus.DEVELOPING
    record(
        session,
        "iteration.return_to_development",
        "iteration",
        iteration.id,
        actor,
        kind=kind,
        previous_status=previous,
        candidate_revision=iteration.candidate_revision,
        reason=reason,
    )
    await session.commit()
    await close_merge_requests(session, ctx, project, iids)
    return result(iteration, None, "已退回开发，旧候选的确认、审批和待执行任务已失效")


async def cancel_iteration(
    session: AsyncSession,
    actor: User,
    ctx: gitlab_settings.GitLabContext,
    iteration_id: uuid.UUID,
    reason: str,
) -> StageResultOut:
    iteration, project = await locked_iteration(session, actor, iteration_id, UserRole.ADMIN)
    if iteration.status == IterationStatus.CANCELED:
        await session.commit()
        return result(iteration, None, "迭代已取消")
    if iteration.status == IterationStatus.RELEASED:
        raise Conflict("ITERATION_STATE_CONFLICT", "已上线迭代不能取消")
    if await project_tasks(session, project.id, EXECUTING_TASK):
        raise Conflict("TASK_IN_PROGRESS", "存在执行中或结果待核验的任务，请等待结束或核验后再取消")
    iids = await invalidate_candidate(session, iteration, "ITERATION_CANCELED")
    iteration.status = IterationStatus.CANCELED
    changed = False
    if project.active_iteration_id == iteration.id:
        project.active_iteration_id = None
        changed = await environment_changed(session, iteration)
        if changed:
            project.blocked_reason = CANCELED_BLOCK
            project.readiness_status = "BLOCKED"
    record(
        session,
        "iteration.cancel",
        "iteration",
        iteration.id,
        actor,
        reason=reason,
        blocked=changed,
    )
    await session.commit()
    await close_merge_requests(session, ctx, project, iids)
    message = "迭代已取消" + ("，项目等待管理员基线协调" if changed else "，发布通道已释放")
    return result(iteration, None, message)


async def environment_changed(session: AsyncSession, iteration: Iteration) -> bool:
    merged = await session.scalar(
        select(MergeRequest.id)
        .where(MergeRequest.iteration_id == iteration.id, MergeRequest.status == "merged")
        .limit(1)
    )
    deployed = await session.scalar(
        select(Deployment.id)
        .where(
            Deployment.iteration_id == iteration.id,
            Deployment.status.in_((DeploymentStatus.SUCCESS, DeploymentStatus.UNKNOWN)),
        )
        .limit(1)
    )
    running = await session.scalar(
        select(Environment.id)
        .join(Artifact, Artifact.id == Environment.current_artifact_id)
        .where(
            Environment.project_id == iteration.project_id, Artifact.iteration_id == iteration.id
        )
        .limit(1)
    )
    return any(value is not None for value in (merged, deployed, running))


# ---------------------------------------------------------------------------
# Worker-side state transitions
# ---------------------------------------------------------------------------


async def record_success(
    session: AsyncSession,
    project: Project,
    deployment: Deployment,
    attempt: DeploymentAttempt,
    env: Environment,
    artifact: Artifact,
    *,
    branches_aligned: bool | None = None,
) -> None:
    """Apply a verified activation; caller holds the project lock and commits."""
    env.current_commit_sha, env.current_artifact_id = artifact.commit_sha, artifact.id
    attempt.status = "SUCCESS"
    deployment.status, deployment.error_code = DeploymentStatus.SUCCESS, None
    detail: dict[str, object] = {"environment": env.name, "artifact_id": artifact.id}
    if deployment.operation_type == OperationType.ROLLBACK:
        if env.name == EnvironmentName.PROD:
            project.current_production_artifact_id = artifact.id
            project.current_production_commit_sha = artifact.commit_sha
            project.blocked_reason, project.readiness_status = ROLLBACK_BLOCK, "BLOCKED"
        record(session, "deployment.rollback.success", "deployment", deployment.id, None, **detail)
        return
    iteration = (
        await session.get(Iteration, deployment.iteration_id, with_for_update=True)
        if deployment.iteration_id
        else None
    )
    if iteration is not None and iteration.candidate_revision == deployment.candidate_revision:
        if env.name == EnvironmentName.TEST and iteration.status == IterationStatus.WAITING_TEST:
            iteration.status = IterationStatus.TESTING
        elif env.name == EnvironmentName.UAT and iteration.status == IterationStatus.TESTING:
            iteration.status = IterationStatus.ACCEPTANCE
        elif env.name == EnvironmentName.PROD and iteration.status == IterationStatus.ACCEPTANCE:
            moment = now()
            session.add(
                ReleasedIteration(
                    released_iteration_id=iteration.id,
                    project_id=project.id,
                    deployment_id=deployment.id,
                    artifact_id=artifact.id,
                    commit_sha=artifact.commit_sha,
                    released_at=moment,
                    tag_name=tag_name(iteration.version),
                    tag_status=TagStatus.PENDING,
                )
            )
            iteration.status = IterationStatus.RELEASED
            iteration.released_commit_sha = artifact.commit_sha
            iteration.released_artifact_id = artifact.id
            iteration.released_at = moment
            project.current_production_artifact_id = artifact.id
            project.current_production_commit_sha = artifact.commit_sha
            project.release_baseline_sha = artifact.commit_sha
            if project.active_iteration_id == iteration.id:
                project.active_iteration_id = None
            if not branches_aligned:
                project.blocked_reason, project.readiness_status = UNALIGNED_BLOCK, "BLOCKED"
        detail["iteration_status"] = iteration.status
    record(session, "deployment.success", "deployment", deployment.id, None, **detail)


async def sync_request(session: AsyncSession, task: Task) -> None:
    """Mirror a finished or abandoned task onto its deployment request."""
    if task.deployment_id is None or task.status in ("PENDING", "QUEUED", "RUNNING"):
        return
    deployment = await session.get(Deployment, task.deployment_id, with_for_update=True)
    if deployment is None or deployment.status not in OPEN_DEPLOYMENT:
        return
    status = {
        "FAILED": DeploymentStatus.FAILED,
        "CANCELED": DeploymentStatus.CANCELED,
        "UNKNOWN": DeploymentStatus.UNKNOWN,
    }.get(task.status)
    if status is not None:
        deployment.status, deployment.error_code = status, task.error_code


async def wake_promotion(session: AsyncSession, deployment: Deployment, actor: User | None) -> Task:
    """Run the controlled merge check now (caller holds the project lock)."""
    task = await session.scalar(
        select(Task)
        .where(
            Task.deployment_id == deployment.id,
            Task.kind == TaskKind.PROMOTE,
            Task.status.in_(("PENDING", "QUEUED", "RUNNING", "CANCELING")),
        )
        .with_for_update()
        .limit(1)
    )
    if task is not None:
        if task.status in ("PENDING", "QUEUED"):
            task.available_at, task.dispatched_at = now(), None
            session.add(OutboxEvent(task_id=task.id, available_at=task.available_at))
        return task
    return await queue_promotion(
        session, deployment, actor, trigger="WEBHOOK" if not actor else "MANUAL"
    )


# ---------------------------------------------------------------------------
# Deployment requests (API)
# ---------------------------------------------------------------------------


async def deployment_view(session: AsyncSession, deployment: Deployment) -> DeploymentOut:
    env = await session.get(Environment, deployment.environment_id)
    if env is None:
        raise NotFound("环境不存在")
    task_id = await session.scalar(
        select(Task.id)
        .where(Task.deployment_id == deployment.id)
        .order_by(Task.created_at.desc(), Task.id.desc())
        .limit(1)
    )
    mr_id = await session.scalar(
        select(MergeRequest.id)
        .where(MergeRequest.deployment_id == deployment.id)
        .order_by(MergeRequest.updated_at.desc())
        .limit(1)
    )
    approval = await approval_for(session, deployment.id)
    return DeploymentOut(
        id=deployment.id,
        project_id=deployment.project_id,
        iteration_id=deployment.iteration_id,
        environment_id=deployment.environment_id,
        environment=env.name,
        operation_type=deployment.operation_type,
        status=deployment.status,
        candidate_revision=deployment.candidate_revision,
        artifact_id=deployment.artifact_id,
        previous_artifact_id=deployment.previous_artifact_id,
        expected_commit_sha=deployment.expected_commit_sha,
        requested_by=deployment.requested_by,
        reason=deployment.reason,
        error_code=deployment.error_code,
        recovery_result=deployment.recovery_result,
        created_at=deployment.created_at,
        updated_at=deployment.updated_at,
        task_id=task_id,
        merge_request_id=mr_id,
        approval=ApprovalOut.model_validate(approval) if approval else None,
    )


async def authorized_deployment(
    session: AsyncSession, actor: User, deployment_id: uuid.UUID
) -> Deployment:
    deployment = await session.get(Deployment, deployment_id)
    if deployment is None:
        raise NotFound("部署申请不存在")
    await authorization.require_project_access(session, actor, deployment.project_id)
    return deployment


async def get_deployment(
    session: AsyncSession, actor: User, deployment_id: uuid.UUID
) -> DeploymentDetail:
    deployment = await authorized_deployment(session, actor, deployment_id)
    base = await deployment_view(session, deployment)
    tasks = await session.scalars(
        select(Task)
        .where(Task.deployment_id == deployment.id)
        .order_by(Task.created_at.desc(), Task.id.desc())
        .limit(50)
    )
    return DeploymentDetail(
        **base.model_dump(),
        tasks=[DeploymentTaskOut.model_validate(task) for task in tasks],
    )


async def list_iteration_deployments(
    session: AsyncSession, actor: User, iteration_id: uuid.UUID
) -> list[DeploymentOut]:
    iteration = await session.get(Iteration, iteration_id)
    if iteration is None:
        raise NotFound("迭代不存在")
    await authorization.require_project_access(session, actor, iteration.project_id)
    rows = await session.scalars(
        select(Deployment)
        .where(Deployment.iteration_id == iteration_id)
        .order_by(Deployment.created_at.desc(), Deployment.id.desc())
        .limit(100)
    )
    return [await deployment_view(session, row) for row in rows]


async def list_environment_deployments(
    session: AsyncSession, actor: User, environment_id: uuid.UUID
) -> list[DeploymentOut]:
    env = await session.get(Environment, environment_id)
    if env is None:
        raise NotFound("环境不存在")
    await authorization.require_project_access(session, actor, env.project_id)
    rows = await session.scalars(
        select(Deployment)
        .where(Deployment.environment_id == environment_id)
        .order_by(Deployment.created_at.desc(), Deployment.id.desc())
        .limit(100)
    )
    return [await deployment_view(session, row) for row in rows]


async def retry_deployment(
    session: AsyncSession, actor: User, deployment_id: uuid.UUID
) -> DeploymentOut:
    authorization.ensure_role(actor, *WRITERS)
    deployment = await authorized_deployment(session, actor, deployment_id)
    project = await lock_project(session, deployment.project_id)
    await session.refresh(deployment, with_for_update=True)
    if deployment.status not in (DeploymentStatus.FAILED, DeploymentStatus.CANCELED):
        raise Conflict("DEPLOYMENT_NOT_RETRYABLE", "只有失败或已取消的部署申请可以重试")
    env = await session.get(Environment, deployment.environment_id, populate_existing=True)
    if env is None:
        raise NotFound("环境不存在")
    if env.name == EnvironmentName.DEV:
        raise Conflict("USE_DEV_DEPLOY", "DEV 请通过迭代的 DEV 部署入口重新部署当前 dev HEAD")
    await require_idle(session, project.id)
    if deployment.operation_type == OperationType.NORMAL:
        iteration = (
            await session.get(Iteration, deployment.iteration_id, with_for_update=True)
            if deployment.iteration_id
            else None
        )
        if iteration is None:
            raise NotFound("迭代不存在")
        require_stage(iteration, project, *STAGE_STATUSES[env.name])
        latest = await stage_request(session, iteration, env)
        if latest is None or latest.id != deployment.id:
            raise Conflict("DEPLOYMENT_SUPERSEDED", "该申请已被更新的申请或新的候选版本替代")
        problem = await normal_problem(session, project, deployment, iteration, env)
        if problem:
            raise Conflict(problem, "部署申请的前置条件已失效，请按当前阶段重新申请")
        deployment.status, deployment.error_code = DeploymentStatus.PENDING, None
        await queue_promotion(session, deployment, actor)
    else:
        problem = await rollback_problem(session, project, deployment, env)
        if problem:
            raise Conflict(problem, "回滚前置条件已失效，请重新申请回滚")
        deployment.status, deployment.error_code = DeploymentStatus.DEPLOYING, None
        await queue_deploy(session, deployment, actor, trigger="MANUAL")
    record(session, "deployment.retry", "deployment", deployment.id, actor)
    await session.commit()
    return await deployment_view(session, deployment)


async def merge_now(session: AsyncSession, actor: User, mr_id: uuid.UUID) -> DeploymentOut:
    """``POST /merge-requests/{id}/merge``: re-run the controlled merge check immediately."""
    authorization.ensure_role(actor, *WRITERS)
    mr = await session.get(MergeRequest, mr_id)
    if mr is None:
        raise NotFound("合并请求不存在")
    await authorization.require_project_access(session, actor, mr.project_id)
    if mr.deployment_id is None:
        raise Conflict("NOT_PROMOTION_MR", "只能合并平台登记的环境晋级 MR")
    await lock_project(session, mr.project_id)
    deployment = await session.get(Deployment, mr.deployment_id, with_for_update=True)
    if deployment is None or deployment.status not in (
        DeploymentStatus.PENDING,
        DeploymentStatus.WAITING_MERGE,
    ):
        raise Conflict("DEPLOYMENT_NOT_WAITING", "该晋级申请当前不在等待合并")
    await wake_promotion(session, deployment, actor)
    record(session, "merge_request.merge.request", "merge_request", mr.id, actor)
    await session.commit()
    return await deployment_view(session, deployment)


# ---------------------------------------------------------------------------
# Iteration description
# ---------------------------------------------------------------------------


async def describe(
    session: AsyncSession, iteration: Iteration, project: Project, actor: User, *, full: bool
) -> IterationOut:
    out = base_view(iteration, project, actor)
    out.allowed_actions = [action for action in out.allowed_actions if action == "activate"]
    environments = {
        row.name: row
        for row in await session.scalars(
            select(Environment).where(Environment.project_id == project.id)
        )
    }
    requests: dict[EnvironmentName, Deployment] = {}
    if iteration.candidate_revision:
        for row in await session.scalars(
            select(Deployment)
            .where(
                Deployment.iteration_id == iteration.id,
                Deployment.candidate_revision == iteration.candidate_revision,
                Deployment.operation_type == OperationType.NORMAL,
            )
            .order_by(Deployment.created_at, Deployment.id)
        ):
            for name, env in environments.items():
                if env.id == row.environment_id:
                    requests[name] = row
    validations = list(
        await session.scalars(
            select(IterationValidation)
            .where(
                IterationValidation.iteration_id == iteration.id,
                IterationValidation.candidate_revision == iteration.candidate_revision,
            )
            .order_by(IterationValidation.confirmed_at)
        )
    )
    valid = {
        row.stage
        for row in validations
        if row.result == ValidationResult.PASSED
        and row.invalidated_at is None
        and row.artifact_id == iteration.candidate_artifact_id
    }
    out.allowed_actions.extend(
        await actions_for(session, iteration, project, actor, environments, requests, valid)
    )
    if full:
        out.validations = [ValidationOut.model_validate(row) for row in validations]
        for name in repository.ENV_BRANCHES:
            stage_env = environments.get(name)
            if stage_env is None:
                continue
            request = requests.get(name)
            out.stages.append(
                StageOut(
                    environment=name,
                    branch=stage_env.branch_name,
                    current_artifact_id=stage_env.current_artifact_id,
                    current_commit_sha=stage_env.current_commit_sha,
                    deployment=await deployment_view(session, request) if request else None,
                )
            )
    return out


async def actions_for(
    session: AsyncSession,
    iteration: Iteration,
    project: Project,
    actor: User,
    environments: dict[EnvironmentName, Environment],
    requests: dict[EnvironmentName, Deployment],
    valid: set[str],
) -> list[str]:
    if actor.role not in WRITERS:
        return []
    actions: list[str] = []
    status = iteration.status
    owner = project.active_iteration_id == iteration.id
    usable = owner and not project.blocked_reason
    admin = actor.role == UserRole.ADMIN
    if status == IterationStatus.RELEASED:
        return ["create_fix"]
    if status == IterationStatus.CANCELED:
        return []

    def failed(name: EnvironmentName) -> bool:
        row = requests.get(name)
        return row is not None and row.status in (
            DeploymentStatus.FAILED,
            DeploymentStatus.CANCELED,
        )

    def running(name: EnvironmentName) -> bool:
        env = environments.get(name)
        return env is not None and runs_candidate(env, iteration)

    if status == IterationStatus.DEVELOPING and usable:
        actions.append("deploy_dev")
        dev = environments.get(EnvironmentName.DEV)
        if dev is not None and dev.current_artifact_id is not None:
            actions.append("complete_development")
    if status in (
        IterationStatus.WAITING_TEST,
        IterationStatus.TESTING,
        IterationStatus.ACCEPTANCE,
    ):
        if owner:
            actions.append("return_to_development")
        if usable and failed(EnvironmentName.TEST) and status == IterationStatus.WAITING_TEST:
            actions.append("retry_test")
    if status == IterationStatus.TESTING and usable:
        if ValidationStage.TEST not in valid and running(EnvironmentName.TEST):
            actions.append("pass_test")
        if ValidationStage.TEST in valid and failed(EnvironmentName.UAT):
            actions.append("retry_uat")
        actions.append("reject_test")
    if status == IterationStatus.ACCEPTANCE and usable:
        if ValidationStage.ACCEPTANCE not in valid and running(EnvironmentName.UAT):
            actions.append("pass_acceptance")
        prod = requests.get(EnvironmentName.PROD)
        if ValidationStage.ACCEPTANCE in valid and (
            prod is None
            or prod.status
            in (DeploymentStatus.REJECTED, DeploymentStatus.SUPERSEDED, DeploymentStatus.CANCELED)
        ):
            actions.append("request_release")
        if prod is not None and prod.status == DeploymentStatus.AWAITING_APPROVAL and admin:
            approval = await approval_for(session, prod.id)
            if approval is not None and approval.requested_by != actor.id:
                actions.append("approve_release")
        if failed(EnvironmentName.PROD):
            actions.append("retry_prod")
        actions.append("reject_acceptance")
    if admin:
        actions.append("cancel")
    return actions


async def list_iterations(
    session: AsyncSession, actor: User, project_id: uuid.UUID, page: PageParams
) -> Page[IterationOut]:
    project = await authorization.require_project_access(session, actor, project_id)
    query = select(Iteration).where(Iteration.project_id == project_id)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = list(
        await session.scalars(
            query.order_by(Iteration.created_at.desc(), Iteration.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
    )
    return Page(
        items=[await describe(session, row, project, actor, full=False) for row in rows],
        total=total or 0,
        page=page.page,
        page_size=page.page_size,
    )


async def get_iteration(
    session: AsyncSession, actor: User, iteration_id: uuid.UUID
) -> IterationOut:
    iteration = await session.get(Iteration, iteration_id)
    if iteration is None:
        raise NotFound("迭代不存在")
    project = await authorization.require_project_access(session, actor, iteration.project_id)
    return await describe(session, iteration, project, actor, full=True)
