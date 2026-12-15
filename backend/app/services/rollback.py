"""Restore a previously successful artifact on one environment (no rebuild, no new release)."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.models import (
    Artifact,
    Deployment,
    DeploymentAttempt,
    DeploymentStatus,
    Environment,
    EnvironmentName,
    Iteration,
    IterationStatus,
    OperationType,
    User,
)
from app.models.pipeline import OPEN_DEPLOYMENT
from app.schemas.release import DeploymentOut, RollbackIn
from app.services import authorization
from app.services.approvals import new_approval
from app.services.project import lock_project
from app.services.release import (
    WRITERS,
    deployment_view,
    queue_deploy,
    record,
    require_idle,
)

# Non-production environments that currently carry the active candidate's validation.
IN_VALIDATION = {
    EnvironmentName.TEST: (
        IterationStatus.WAITING_TEST,
        IterationStatus.TESTING,
        IterationStatus.ACCEPTANCE,
    ),
    EnvironmentName.UAT: (IterationStatus.TESTING, IterationStatus.ACCEPTANCE),
}


async def request_rollback(
    session: AsyncSession, actor: User, environment_id: uuid.UUID, body: RollbackIn
) -> DeploymentOut:
    authorization.ensure_role(actor, *WRITERS)
    env = await session.get(Environment, environment_id)
    if env is None:
        raise NotFound("环境不存在")
    await authorization.require_project_access(session, actor, env.project_id)
    project = await lock_project(session, env.project_id)
    await session.refresh(env, with_for_update=True)
    artifact = await session.get(Artifact, body.artifact_id)
    if artifact is None or artifact.project_id != project.id:
        raise NotFound("产物不存在")
    if artifact.id == env.current_artifact_id:
        raise Conflict("ARTIFACT_ALREADY_RUNNING", "该产物已是环境当前运行版本")
    if not (env.server_id and env.deploy_path and env.runtime_config and env.health_url):
        raise Conflict("ENVIRONMENT_NOT_CONFIGURED", "环境部署配置不完整")
    deployed_here = await session.scalar(
        select(DeploymentAttempt.id)
        .join(Deployment, Deployment.id == DeploymentAttempt.deployment_id)
        .where(
            Deployment.environment_id == env.id,
            DeploymentAttempt.artifact_id == artifact.id,
            DeploymentAttempt.status == "SUCCESS",
        )
        .limit(1)
    )
    if deployed_here is None:
        raise Conflict("ARTIFACT_NOT_DEPLOYED_HERE", "只能回滚到该环境历史上成功部署过的产物")
    await require_idle(session, project.id)
    active = (
        await session.get(Iteration, project.active_iteration_id)
        if project.active_iteration_id
        else None
    )
    if active is not None and active.status in IN_VALIDATION.get(env.name, ()):
        raise Conflict(
            "ENVIRONMENT_IN_VALIDATION", "该环境正在承载当前迭代的验证，请先将迭代退回开发"
        )
    open_request = await session.scalar(
        select(Deployment.id)
        .where(Deployment.environment_id == env.id, Deployment.status.in_(tuple(OPEN_DEPLOYMENT)))
        .limit(1)
    )
    if open_request is not None:
        raise Conflict("DEPLOYMENT_IN_PROGRESS", "该环境存在未完成的部署申请")
    production = env.name == EnvironmentName.PROD
    if production and project.current_production_artifact_id != env.current_artifact_id:
        raise Conflict("PRODUCTION_STATE_MISMATCH", "生产实际运行版本与记录不一致，请先核验")
    deployment = Deployment(
        id=uuid.uuid4(),
        project_id=project.id,
        iteration_id=None,
        environment_id=env.id,
        artifact_id=artifact.id,
        candidate_revision=None,
        operation_type=OperationType.ROLLBACK,
        status=DeploymentStatus.AWAITING_APPROVAL if production else DeploymentStatus.DEPLOYING,
        previous_artifact_id=env.current_artifact_id,
        expected_commit_sha=artifact.commit_sha,
        requested_by=actor.id,
        reason=body.reason,
    )
    session.add(deployment)
    await session.flush()
    if production:
        session.add(new_approval(deployment, project, actor))
    else:
        await queue_deploy(session, deployment, actor, trigger="MANUAL")
    record(
        session,
        "deployment.rollback.request",
        "deployment",
        deployment.id,
        actor,
        environment=env.name,
        artifact_id=artifact.id,
        previous_artifact_id=env.current_artifact_id,
        reason=body.reason,
    )
    await session.commit()
    return await deployment_view(session, deployment)
