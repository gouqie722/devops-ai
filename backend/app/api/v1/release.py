"""Stage confirmations, promotion requests, approvals and rollbacks (SPEC §17.3)."""

import uuid

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.api.v1.settings_gitlab import GitLabCtx
from app.schemas.release import (
    DeploymentDetail,
    DeploymentOut,
    PendingApprovalOut,
    ReasonIn,
    RollbackIn,
    StageResultOut,
)
from app.services import approvals, release, rollback

router = APIRouter(tags=["release"])


@router.post("/iterations/{iteration_id}/complete-development", status_code=202)
async def complete_development(
    iteration_id: uuid.UUID, session: DbSession, user: CurrentUser, ctx: GitLabCtx
) -> StageResultOut:
    return await release.complete_development(session, user, ctx, iteration_id)


@router.post("/iterations/{iteration_id}/return-to-development")
async def return_to_development(
    iteration_id: uuid.UUID, body: ReasonIn, session: DbSession, user: CurrentUser, ctx: GitLabCtx
) -> StageResultOut:
    return await release.return_to_development(session, user, ctx, iteration_id, body.reason)


@router.post("/iterations/{iteration_id}/pass-test", status_code=202)
async def pass_test(
    iteration_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> StageResultOut:
    return await release.pass_test(session, user, iteration_id)


@router.post("/iterations/{iteration_id}/reject-test")
async def reject_test(
    iteration_id: uuid.UUID, body: ReasonIn, session: DbSession, user: CurrentUser, ctx: GitLabCtx
) -> StageResultOut:
    return await release.return_to_development(
        session, user, ctx, iteration_id, body.reason, "REJECT_TEST"
    )


@router.post("/iterations/{iteration_id}/pass-acceptance")
async def pass_acceptance(
    iteration_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> StageResultOut:
    return await release.pass_acceptance(session, user, iteration_id)


@router.post("/iterations/{iteration_id}/reject-acceptance")
async def reject_acceptance(
    iteration_id: uuid.UUID, body: ReasonIn, session: DbSession, user: CurrentUser, ctx: GitLabCtx
) -> StageResultOut:
    return await release.return_to_development(
        session, user, ctx, iteration_id, body.reason, "REJECT_ACCEPTANCE"
    )


@router.post("/iterations/{iteration_id}/request-release", status_code=202)
async def request_release(
    iteration_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> DeploymentOut:
    return await approvals.request_release(session, user, iteration_id)


@router.post("/iterations/{iteration_id}/cancel")
async def cancel(
    iteration_id: uuid.UUID, body: ReasonIn, session: DbSession, user: CurrentUser, ctx: GitLabCtx
) -> StageResultOut:
    return await release.cancel_iteration(session, user, ctx, iteration_id, body.reason)


@router.get("/iterations/{iteration_id}/deployments")
async def iteration_deployments(
    iteration_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> list[DeploymentOut]:
    return await release.list_iteration_deployments(session, user, iteration_id)


@router.get("/deployments/{deployment_id}")
async def deployment(
    deployment_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> DeploymentDetail:
    return await release.get_deployment(session, user, deployment_id)


@router.get("/approvals")
async def pending_approvals(
    session: DbSession, user: CurrentUser, project_id: uuid.UUID | None = None
) -> list[PendingApprovalOut]:
    return await approvals.list_pending(session, user, project_id)


@router.post("/deployments/{deployment_id}/approve", status_code=202)
async def approve(deployment_id: uuid.UUID, session: DbSession, user: CurrentUser) -> DeploymentOut:
    return await approvals.approve(session, user, deployment_id)


@router.post("/deployments/{deployment_id}/reject")
async def reject(
    deployment_id: uuid.UUID, body: ReasonIn, session: DbSession, user: CurrentUser
) -> DeploymentOut:
    return await approvals.reject(session, user, deployment_id, body.reason)


@router.post("/deployments/{deployment_id}/retry", status_code=202)
async def retry(deployment_id: uuid.UUID, session: DbSession, user: CurrentUser) -> DeploymentOut:
    return await release.retry_deployment(session, user, deployment_id)


@router.post("/merge-requests/{mr_id}/merge", status_code=202)
async def merge(mr_id: uuid.UUID, session: DbSession, user: CurrentUser) -> DeploymentOut:
    return await release.merge_now(session, user, mr_id)


@router.get("/environments/{environment_id}/deployments")
async def environment_deployments(
    environment_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> list[DeploymentOut]:
    return await release.list_environment_deployments(session, user, environment_id)


@router.post("/environments/{environment_id}/rollback", status_code=202)
async def request_rollback(
    environment_id: uuid.UUID, body: RollbackIn, session: DbSession, user: CurrentUser
) -> DeploymentOut:
    return await rollback.request_rollback(session, user, environment_id, body)
