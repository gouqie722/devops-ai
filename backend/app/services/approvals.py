"""Production release and production rollback approvals (applicant ≠ approver)."""

import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict, NotFound
from app.models import (
    Approval,
    ApprovalStatus,
    Deployment,
    DeploymentStatus,
    EnvironmentName,
    Iteration,
    IterationStatus,
    OperationType,
    Project,
    User,
    UserRole,
    ValidationStage,
)
from app.schemas.release import DeploymentOut, PendingApprovalOut
from app.services import authorization
from app.services.project import lock_project
from app.services.release import (
    WRITERS,
    approval_for,
    approval_problem,
    deployment_view,
    environment,
    locked_iteration,
    new_request,
    now,
    queue_deploy,
    queue_promotion,
    record,
    require_stage,
    runs_candidate,
    stage_request,
    valid_validation,
)

APPROVAL_TTL = timedelta(hours=24)


def new_approval(deployment: Deployment, project: Project, actor: User) -> Approval:
    if deployment.artifact_id is None or deployment.expected_commit_sha is None:
        raise Conflict("ARTIFACT_MISSING", "部署申请缺少产物")
    return Approval(
        id=uuid.uuid4(),
        deployment_id=deployment.id,
        operation_type=deployment.operation_type,
        requested_by=actor.id,
        candidate_revision=deployment.candidate_revision,
        artifact_id=deployment.artifact_id,
        expected_commit_sha=deployment.expected_commit_sha,
        production_baseline_sha=project.release_baseline_sha,
        production_artifact_id=project.current_production_artifact_id,
        status=ApprovalStatus.PENDING,
        expires_at=now() + APPROVAL_TTL,
    )


def approval_actions(approval: Approval, actor: User) -> list[str]:
    if (
        actor.role == UserRole.ADMIN
        and approval.status == ApprovalStatus.PENDING
        and approval.requested_by != actor.id
    ):
        return ["approve", "reject"]
    return []


async def list_pending(
    session: AsyncSession, actor: User, project_id: uuid.UUID | None
) -> list[PendingApprovalOut]:
    authorization.ensure_role(actor, UserRole.ADMIN)
    query = (
        select(Deployment, Approval, Project)
        .join(Approval, Approval.deployment_id == Deployment.id)
        .join(Project, Project.id == Deployment.project_id)
        .where(
            Deployment.status == DeploymentStatus.AWAITING_APPROVAL,
            Approval.status == ApprovalStatus.PENDING,
        )
    )
    if project_id is not None:
        query = query.where(Deployment.project_id == project_id)
    rows = (
        await session.execute(
            query.order_by(Deployment.created_at.desc(), Deployment.id.desc()).limit(100)
        )
    ).all()
    result: list[PendingApprovalOut] = []
    for deployment, approval, project in rows:
        base = await deployment_view(session, deployment)
        iteration = (
            await session.get(Iteration, deployment.iteration_id)
            if deployment.iteration_id
            else None
        )
        result.append(
            PendingApprovalOut(
                **base.model_dump(),
                project_name=project.name,
                iteration_name=iteration.name if iteration else None,
                iteration_version=iteration.version if iteration else None,
                allowed_actions=approval_actions(approval, actor),
            )
        )
    return result


async def request_release(
    session: AsyncSession, actor: User, iteration_id: uuid.UUID
) -> DeploymentOut:
    iteration, project = await locked_iteration(session, actor, iteration_id, *WRITERS)
    require_stage(iteration, project, IterationStatus.ACCEPTANCE)
    prod = await environment(session, project.id, EnvironmentName.PROD)
    existing = await stage_request(session, iteration, prod)
    if existing is not None and existing.status != DeploymentStatus.FAILED:
        await session.commit()
        return await deployment_view(session, existing)
    if await valid_validation(session, iteration, ValidationStage.TEST) is None or (
        await valid_validation(session, iteration, ValidationStage.ACCEPTANCE) is None
    ):
        raise Conflict("ACCEPTANCE_REQUIRED", "须先完成当前候选版本的测试与验收确认")
    uat = await environment(session, project.id, EnvironmentName.UAT)
    if not runs_candidate(uat, iteration):
        raise Conflict("UAT_NOT_RUNNING_CANDIDATE", "UAT 当前未运行本迭代候选产物")
    if project.current_production_artifact_id != prod.current_artifact_id:
        raise Conflict("PRODUCTION_STATE_MISMATCH", "生产实际运行版本与记录不一致，请先核验")
    if existing is not None:
        problem = approval_problem(
            await approval_for(session, existing.id),
            existing,
            project,
            prod,
            iteration,
            acceptance_valid=True,
            require_approved=True,
        )
        if problem is None:
            raise Conflict("RETRY_AVAILABLE", "上一次生产部署的审批仍有效，请重试该部署申请")
        existing.status = DeploymentStatus.SUPERSEDED
    deployment = new_request(iteration, prod, actor, DeploymentStatus.AWAITING_APPROVAL)
    session.add(deployment)
    await session.flush()
    approval = new_approval(deployment, project, actor)
    session.add(approval)
    record(
        session,
        "release.request",
        "deployment",
        deployment.id,
        actor,
        iteration_id=iteration.id,
        candidate_revision=iteration.candidate_revision,
        approval_id=approval.id,
    )
    await session.commit()
    return await deployment_view(session, deployment)


async def _locked_approval(
    session: AsyncSession, actor: User, deployment_id: uuid.UUID
) -> tuple[Deployment, Approval, Project]:
    authorization.ensure_role(actor, UserRole.ADMIN)
    deployment = await session.get(Deployment, deployment_id)
    if deployment is None:
        raise NotFound("部署申请不存在")
    await authorization.require_project_access(session, actor, deployment.project_id)
    project = await lock_project(session, deployment.project_id)
    await session.refresh(deployment, with_for_update=True)
    approval = await approval_for(session, deployment.id)
    if approval is None:
        raise Conflict("APPROVAL_NOT_REQUIRED", "该部署申请不需要审批")
    await session.refresh(approval, with_for_update=True)
    if approval.requested_by == actor.id:
        raise AppError(403, "SELF_APPROVAL_FORBIDDEN", "申请人不能审批自己的申请")
    return deployment, approval, project


async def approve(session: AsyncSession, actor: User, deployment_id: uuid.UUID) -> DeploymentOut:
    deployment, approval, project = await _locked_approval(session, actor, deployment_id)
    if approval.status == ApprovalStatus.APPROVED and approval.approved_by == actor.id:
        await session.commit()
        return await deployment_view(session, deployment)
    if (
        approval.status != ApprovalStatus.PENDING
        or deployment.status != DeploymentStatus.AWAITING_APPROVAL
    ):
        raise Conflict("APPROVAL_NOT_PENDING", "该审批已处理或已失效")
    prod = await environment(session, project.id, EnvironmentName.PROD)
    iteration = (
        await session.get(Iteration, deployment.iteration_id, with_for_update=True)
        if deployment.iteration_id
        else None
    )
    acceptance = (
        await valid_validation(session, iteration, ValidationStage.ACCEPTANCE)
        if iteration is not None
        else None
    )
    problem = approval_problem(
        approval,
        deployment,
        project,
        prod,
        iteration,
        acceptance_valid=acceptance is not None
        or deployment.operation_type == OperationType.ROLLBACK,
        require_approved=False,
    )
    if problem is None and deployment.operation_type == OperationType.NORMAL:
        assert iteration is not None  # noqa: S101 - approval_problem checked it
        try:
            require_stage(iteration, project, IterationStatus.ACCEPTANCE)
        except Conflict as exc:
            problem = exc.message
    if problem is not None:
        approval.status, approval.decided_at = ApprovalStatus.INVALIDATED, now()
        deployment.status, deployment.error_code = DeploymentStatus.SUPERSEDED, "APPROVAL_INVALID"
        record(session, "approval.invalidate", "approval", approval.id, actor, reason=problem)
        await session.commit()
        raise Conflict("APPROVAL_INVALID", f"审批已失效：{problem}")
    approval.status, approval.approved_by, approval.decided_at = (
        ApprovalStatus.APPROVED,
        actor.id,
        now(),
    )
    if deployment.operation_type == OperationType.NORMAL:
        deployment.status = DeploymentStatus.PENDING
        await queue_promotion(session, deployment, actor)
    else:
        deployment.status = DeploymentStatus.DEPLOYING
        await queue_deploy(session, deployment, actor, trigger="MANUAL")
    record(
        session,
        "approval.approve",
        "approval",
        approval.id,
        actor,
        deployment_id=deployment.id,
        operation_type=deployment.operation_type,
    )
    await session.commit()
    return await deployment_view(session, deployment)


async def reject(
    session: AsyncSession, actor: User, deployment_id: uuid.UUID, reason: str
) -> DeploymentOut:
    deployment, approval, _ = await _locked_approval(session, actor, deployment_id)
    if approval.status == ApprovalStatus.REJECTED:
        await session.commit()
        return await deployment_view(session, deployment)
    if approval.status != ApprovalStatus.PENDING:
        raise Conflict("APPROVAL_NOT_PENDING", "该审批已处理或已失效")
    approval.status, approval.approved_by = ApprovalStatus.REJECTED, actor.id
    approval.decided_at, approval.reason = now(), reason
    deployment.status = DeploymentStatus.REJECTED
    record(session, "approval.reject", "approval", approval.id, actor, reason=reason)
    await session.commit()
    return await deployment_view(session, deployment)
