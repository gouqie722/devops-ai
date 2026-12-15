"""Worker execution of environment promotions (controlled MR merge) and artifact deploys."""

import contextlib
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncssh
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.encryption import CredentialCipher
from app.core.errors import AppError
from app.core.task_logs import TaskLog
from app.integrations import build_runner, dev_deploy
from app.integrations.build_runner import PipelineFailure
from app.integrations.gitlab.client import GitLabClient, GitLabError, GitLabErrorKind
from app.models import (
    Artifact,
    Deployment,
    DeploymentAttempt,
    DeploymentStatus,
    Environment,
    EnvironmentName,
    Iteration,
    MergeRequest,
    OperationType,
    Project,
    ReleasedIteration,
    Server,
    TagStatus,
    Task,
    TaskKind,
)
from app.services import (
    gitlab_settings,
    pipeline_runner,
    project,
    release,
    repository,
    task_queue,
)
from app.services.pipeline_runner import (
    Executor,
    Factory,
    PipelineLimits,
    credentials,
    require_lease,
    set_stage,
    target_snapshot,
)

logger = logging.getLogger(__name__)
WAIT_FOR_RULES = timedelta(seconds=30)
WAIT_FOR_CHECK = timedelta(seconds=10)
CHECKING = {"unchecked", "checking", "preparing", "approvals_syncing"}
TAG_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def gitlab_context(settings: Settings) -> gitlab_settings.GitLabContext:
    return gitlab_settings.GitLabContext(
        settings.gitlab_base_url, CredentialCipher(settings.encryption_key_bytes)
    )


async def load(
    session: AsyncSession, task: Task
) -> tuple[Project, Deployment, Environment, Iteration | None]:
    owner = await project.lock_project(session, task.project_id)
    deployment = (
        await session.get(Deployment, task.deployment_id, populate_existing=True)
        if task.deployment_id
        else None
    )
    env = await session.get(Environment, task.environment_id, populate_existing=True)
    if deployment is None or env is None:
        raise PipelineFailure("DEPLOYMENT_RECORD_MISSING")
    iteration = (
        await session.get(Iteration, deployment.iteration_id, populate_existing=True)
        if deployment.iteration_id
        else None
    )
    return owner, deployment, env, iteration


async def check_normal(
    session: AsyncSession,
    owner: Project,
    deployment: Deployment,
    env: Environment,
    iteration: Iteration | None,
    allowed: tuple[DeploymentStatus, ...],
) -> None:
    if deployment.status not in allowed:
        raise PipelineFailure("DEPLOYMENT_SUPERSEDED")
    problem = await release.normal_problem(session, owner, deployment, iteration, env)
    if problem:
        raise PipelineFailure(problem)


# ---------------------------------------------------------------------------
# PROMOTE: fast-forward the next environment branch to the frozen candidate
# ---------------------------------------------------------------------------


def mergeable(remote: dict[str, Any]) -> bool:
    if remote.get("draft") or remote.get("work_in_progress"):
        return False
    detailed = remote.get("detailed_merge_status")
    if detailed is not None:
        return bool(detailed == "mergeable")
    return remote.get("merge_status") == "can_be_merged" and not remote.get("has_conflicts")


def matches(remote: dict[str, Any], source: str, target: str) -> bool:
    return (
        type(remote.get("iid")) is int
        and remote.get("source_branch") == source
        and remote.get("target_branch") == target
    )


async def ensure_merge_request(
    client: GitLabClient,
    remote_id: int,
    source: str,
    target: str,
    known_iid: int | None,
    title: str,
) -> dict[str, Any]:
    """Reuse the recorded or an open MR before creating one (creation may have timed out)."""
    if known_iid is not None:
        remote = await client.get_merge_request(remote_id, known_iid)
        if matches(remote, source, target) and remote.get("state") in ("opened", "merged"):
            return remote

    async def find() -> dict[str, Any] | None:
        rows = await client.list_merge_requests(
            remote_id, state="opened", source_branch=source, target_branch=target
        )
        return next((row for row in rows if matches(row, source, target)), None)

    found = await find()
    if found is not None:
        return found
    try:
        created = await client.create_merge_request(remote_id, source, target, title)
    except GitLabError as exc:
        if exc.kind not in (GitLabErrorKind.CONFLICT, GitLabErrorKind.TIMEOUT):
            raise
        found = await find()
        if found is None:
            raise
        return found
    if not matches(created, source, target):
        raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE)
    # Creation returns before GitLab computes mergeability; read it back.
    return await client.get_merge_request(remote_id, created["iid"])


async def merge(client: GitLabClient, remote_id: int, iid: int, sha: str) -> bool:
    try:
        await client.merge(remote_id, iid, sha)
        return True
    except GitLabError as exc:
        if exc.kind == GitLabErrorKind.CONFLICT:
            return False  # GitLab rules not yet satisfied (or sha moved: next poll detects it)
        if exc.kind not in (
            GitLabErrorKind.TIMEOUT,
            GitLabErrorKind.NETWORK_ERROR,
            GitLabErrorKind.UNEXPECTED_RESPONSE,
        ):
            raise
    # Outcome unknown: GitLab is the source of truth.
    remote = await client.get_merge_request(remote_id, iid)
    if remote.get("state") == "merged":
        return True
    raise GitLabError(GitLabErrorKind.TIMEOUT)


async def record_mr(
    factory: Factory,
    task: Task,
    deployment: Deployment,
    remote: dict[str, Any],
    source: str,
    target: str,
    target_head: str | None,
) -> None:
    async with factory() as session:
        await project.lock_project(session, task.project_id)
        await require_lease(session, task.id, task.lease_token)
        row = await session.scalar(
            select(MergeRequest).where(
                MergeRequest.project_id == task.project_id,
                MergeRequest.gitlab_mr_iid == remote["iid"],
            )
        )
        if row is None:
            row = MergeRequest(
                id=uuid.uuid4(),
                project_id=task.project_id,
                gitlab_mr_iid=remote["iid"],
                source_branch=source,
                target_branch=target,
                status=str(remote.get("state", "opened"))[:16],
            )
            session.add(row)
        row.iteration_id = deployment.iteration_id
        row.deployment_id = deployment.id
        row.candidate_revision = deployment.candidate_revision
        row.expected_source_sha = deployment.expected_commit_sha
        row.expected_target_sha = target_head
        await session.commit()


async def promote(
    factory: Factory, settings: Settings, task: Task, log: TaskLog, limits: PipelineLimits
) -> None:
    ctx = gitlab_context(settings)
    allowed = (DeploymentStatus.PENDING, DeploymentStatus.WAITING_MERGE)
    async with factory() as session:
        owner, deployment, env, iteration = await load(session, task)
        await check_normal(session, owner, deployment, env, iteration, allowed)
        assert iteration is not None  # noqa: S101 - check_normal verified it
        token = await gitlab_settings.saved_token(session, ctx)
        known = await session.scalar(
            select(MergeRequest.gitlab_mr_iid)
            .where(MergeRequest.deployment_id == deployment.id)
            .order_by(MergeRequest.updated_at.desc())
            .limit(1)
        )
        remote_id, baseline = owner.gitlab_project_id, owner.release_baseline_sha
        title = f"[DevOps AI] {env.name} {iteration.version} (候选 #{iteration.candidate_revision})"
        await session.commit()
    client = GitLabClient(ctx.base_url, token)
    source, target = release.PROMOTION_SOURCE[env.name], env.branch_name
    candidate = deployment.expected_commit_sha or ""
    await log.emit(f"Promote {source} -> {target} at {candidate}", step="Promote")
    async with limits.control, repository.gitlab_errors():
        branches = {
            item.name: item for item in await repository.inspect_branches(client, remote_id)
        }
        src, tgt = branches[source], branches[target]
        if tgt.head is None or not tgt.protected or not tgt.safe:
            raise PipelineFailure("TARGET_BRANCH_UNSAFE")
        if (
            env.name == EnvironmentName.PROD
            and baseline
            and await client.merge_base(remote_id, candidate, baseline) != baseline
        ):
            raise PipelineFailure("BASELINE_NOT_INHERITED")
        merged = tgt.head == candidate
        if not merged:
            if src.head != candidate:
                raise PipelineFailure("SOURCE_CHANGED")
            if await client.merge_base(remote_id, candidate, tgt.head) != tgt.head:
                raise PipelineFailure("TARGET_NOT_FAST_FORWARD")
            remote = await ensure_merge_request(client, remote_id, source, target, known, title)
            await record_mr(factory, task, deployment, remote, source, target, tgt.head)
            await log.emit(f"Merge request !{remote['iid']} {remote.get('state')}")
            if remote.get("state") == "merged":
                merged = True
            elif remote.get("sha") != candidate:
                raise PipelineFailure("SOURCE_CHANGED")
            elif mergeable(remote):
                await set_stage(factory, task, "MERGE")
                merged = await merge(client, remote_id, remote["iid"], candidate)
            if not merged:
                status = remote.get("detailed_merge_status") or remote.get("merge_status")
                await log.emit(f"Waiting for GitLab merge rules: {status}")
                await wait_for_merge(
                    factory, task, WAIT_FOR_CHECK if status in CHECKING else WAIT_FOR_RULES
                )
                return
        head = repository.commit_sha((await client.get_commit(remote_id, target)).get("id"))
    if head != candidate:
        raise PipelineFailure("MERGE_RESULT_MISMATCH")
    async with factory() as session:
        owner, deployment, env, iteration = await load(session, task)
        row = await require_lease(session, task.id, task.lease_token)
        await check_normal(session, owner, deployment, env, iteration, allowed)
        mr = await session.scalar(
            select(MergeRequest)
            .where(MergeRequest.deployment_id == deployment.id)
            .order_by(MergeRequest.updated_at.desc())
            .limit(1)
        )
        if mr is not None:
            mr.status, mr.merged_commit_sha = "merged", candidate
        deployment.status = DeploymentStatus.DEPLOYING
        await release.queue_deploy(session, deployment, None)
        release.record(
            session, "promotion.merged", "deployment", deployment.id, None, target=target
        )
        row.status, row.stage = "SUCCESS", "COMPLETE"
        row.lease_token, row.lease_until = None, None
        await session.commit()
    await log.emit(f"{target} now at candidate; deployment queued", event="task.completed")


async def wait_for_merge(factory: Factory, task: Task, delay: timedelta) -> None:
    async with factory() as session:
        await project.lock_project(session, task.project_id)
        row = await require_lease(session, task.id, task.lease_token)
        deployment = await session.get(Deployment, task.deployment_id, with_for_update=True)
        if deployment is not None and deployment.status == DeploymentStatus.PENDING:
            deployment.status = DeploymentStatus.WAITING_MERGE
        task_queue.reschedule(session, row, delay, "WAITING_MERGE")
        await session.commit()


# ---------------------------------------------------------------------------
# DEPLOY: activate an existing artifact (promotion target or rollback)
# ---------------------------------------------------------------------------


async def check_deploy(
    session: AsyncSession,
    owner: Project,
    deployment: Deployment,
    env: Environment,
    iteration: Iteration | None,
) -> None:
    if deployment.operation_type == OperationType.NORMAL:
        await check_normal(
            session, owner, deployment, env, iteration, (DeploymentStatus.DEPLOYING,)
        )
        return
    if deployment.status != DeploymentStatus.DEPLOYING:
        raise PipelineFailure("DEPLOYMENT_SUPERSEDED")
    problem = await release.rollback_problem(session, owner, deployment, env)
    if problem:
        raise PipelineFailure(problem)


async def branches_aligned(client: GitLabClient, remote_id: int, commit: str) -> bool:
    try:
        branches = await repository.inspect_branches(client, remote_id)
    except GitLabError:
        return False
    return all(branch.head == commit for branch in branches)


async def deploy(
    factory: Factory, settings: Settings, task: Task, log: TaskLog, limits: PipelineLimits
) -> None:
    ctx = gitlab_context(settings)
    async with factory() as session:
        owner, deployment, env, iteration = await load(session, task)
        await check_deploy(session, owner, deployment, env, iteration)
        server = await session.get(Server, env.server_id) if env.server_id else None
        artifact = await session.get(Artifact, deployment.artifact_id)
        if server is None or not env.deploy_path or not env.health_url or not env.runtime_config:
            raise PipelineFailure("ENVIRONMENT_NOT_CONFIGURED")
        if artifact is None:
            raise PipelineFailure("ARTIFACT_MISSING")
        normal = deployment.operation_type == OperationType.NORMAL
        token = await gitlab_settings.saved_token(session, ctx) if normal else None
        snapshot = target_snapshot(env, server)
        row = await require_lease(session, task.id, task.lease_token)
        row.stage, row.artifact_id = "PREPARE", artifact.id
        attempt = await session.scalar(
            select(DeploymentAttempt).where(DeploymentAttempt.task_id == task.id)
        )
        if attempt is None:
            attempt = DeploymentAttempt(
                task_id=task.id,
                deployment_id=deployment.id,
                artifact_id=artifact.id,
                status="RUNNING",
                target_snapshot=snapshot,
            )
            session.add(attempt)
        attempt.status, attempt.target_snapshot = "RUNNING", snapshot
        attempt.previous_artifact_id = env.current_artifact_id
        remote_id, branch = owner.gitlab_project_id, env.branch_name
        await session.commit()
        attempt_id, deployment_id = attempt.id, deployment.id
    client = GitLabClient(ctx.base_url, token) if token else None
    await log.emit(f"Deploy artifact {artifact.id} to {env.name}", step="Prepare")

    async def branch_still_candidate() -> None:
        if client is None:
            return
        async with repository.gitlab_errors():
            head = repository.commit_sha((await client.get_commit(remote_id, branch)).get("id"))
        if head != artifact.commit_sha:
            raise PipelineFailure("BRANCH_CHANGED")

    await branch_still_candidate()

    async def before_activate() -> None:
        await branch_still_candidate()
        async with factory() as session:
            current_owner, current, current_env, current_iteration = await load(session, task)
            row = await require_lease(session, task.id, task.lease_token)
            if row.status == "CANCELING":
                raise PipelineFailure("TASK_CANCELED")
            await check_deploy(session, current_owner, current, current_env, current_iteration)
            current_server = await session.get(Server, server.id, populate_existing=True)
            if current_server is None or target_snapshot(current_env, current_server) != snapshot:
                raise PipelineFailure("DEPLOY_TARGET_CHANGED")
            row.stage = "ACTIVATE"
            await session.commit()
        await log.emit("Activate release through SSH", step="Activate")

    cipher = CredentialCipher(settings.encryption_key_bytes)
    key, passphrase = credentials(cipher, server)
    log.secrets.update(key.splitlines())
    if passphrase:
        log.secrets.add(passphrase)
    async with limits.deploy:
        await dev_deploy.deploy(
            task,
            env,
            server,
            key,
            passphrase,
            artifact,
            build_runner.artifact_path(settings.artifact_root, artifact),
            log,
            before_activate,
        )
    aligned = None
    if client is not None and env.name == EnvironmentName.PROD:
        aligned = await branches_aligned(client, remote_id, artifact.commit_sha)
    async with factory() as session:
        current_owner = await project.lock_project(session, task.project_id)
        row = await require_lease(session, task.id, task.lease_token)
        current_env = await session.get(Environment, env.id)
        request = await session.get(Deployment, deployment_id)
        stored = await session.get(DeploymentAttempt, attempt_id)
        if current_env is None or request is None or stored is None:
            raise PipelineFailure("DEPLOY_RECORD_MISSING", uncertain=True)
        await release.record_success(
            session, current_owner, request, stored, current_env, artifact, branches_aligned=aligned
        )
        row.status, row.stage = "SUCCESS", "COMPLETE"
        row.lease_token, row.lease_until = None, None
        await session.commit()
    await log.emit(f"{env.name} deployment successful", event="task.completed", status="SUCCESS")


# ---------------------------------------------------------------------------
# Background reconciliation run by the outbox process
# ---------------------------------------------------------------------------


async def reconcile_unknown(factory: Factory, settings: Settings) -> None:
    """Resolve interrupted activations only after reading the target's actual release."""
    cutoff = datetime.now(UTC) - timedelta(seconds=45)
    async with factory() as session:
        candidates = list(
            await session.scalars(
                select(Task.id)
                .where(Task.status == "UNKNOWN", Task.updated_at < cutoff)
                .order_by(Task.updated_at)
                .limit(3)
            )
        )
    for task_id in candidates:
        with contextlib.suppress(AppError, PipelineFailure, OSError, TimeoutError, asyncssh.Error):
            await reconcile_one(factory, settings, task_id)


async def reconcile_one(factory: Factory, settings: Settings, task_id: uuid.UUID) -> None:
    async with factory() as session:
        task = await session.get(Task, task_id)
        if task is None or task.status != "UNKNOWN" or task.artifact_id is None:
            return
        task.updated_at = datetime.now(UTC)
        env = await session.get(Environment, task.environment_id)
        artifact = await session.get(Artifact, task.artifact_id)
        attempt = await session.scalar(
            select(DeploymentAttempt).where(DeploymentAttempt.task_id == task_id)
        )
        server = await session.get(Server, env.server_id) if env and env.server_id else None
        owner = await session.get(Project, task.project_id)
        previous = (
            await session.get(Artifact, attempt.previous_artifact_id)
            if attempt and attempt.previous_artifact_id
            else None
        )
        await session.commit()
        if not env or not artifact or not attempt or not server or not owner:
            return
        if target_snapshot(env, server) != attempt.target_snapshot:
            return
    log = TaskLog(settings.log_root, task_id)
    key, passphrase = credentials(CredentialCipher(settings.encryption_key_bytes), server)
    found = await dev_deploy.active_release(env, server, key, passphrase, log)
    if found is None or not await dev_deploy.healthy(env.health_url or "", log):
        return
    activated = found == (artifact.id, artifact.sha256)
    if not activated and (previous is None or found != (previous.id, previous.sha256)):
        return  # neither the new nor the previous release: leave it for an administrator
    aligned = None
    if activated and env.name == EnvironmentName.PROD and task.kind == TaskKind.DEPLOY:
        ctx = gitlab_context(settings)
        async with factory() as session:
            token = await gitlab_settings.saved_token(session, ctx)
        aligned = await branches_aligned(
            GitLabClient(ctx.base_url, token), owner.gitlab_project_id, artifact.commit_sha
        )
    async with factory() as session:
        owner = await project.lock_project(session, task.project_id)
        found_task = await session.get(Task, task_id, with_for_update=True)
        current = await session.get(Environment, env.id)
        current_server = await session.get(Server, server.id)
        stored = await session.get(DeploymentAttempt, attempt.id)
        request = await session.get(Deployment, stored.deployment_id) if stored else None
        if (
            found_task is None
            or found_task.status != "UNKNOWN"
            or current is None
            or current_server is None
            or stored is None
            or request is None
            or target_snapshot(current, current_server) != stored.target_snapshot
        ):
            return
        if activated:
            found_task.status, found_task.stage, found_task.error_code = "SUCCESS", "COMPLETE", None
            stored.recovery_result = request.recovery_result = "REMOTE_VERIFIED"
            await release.record_success(
                session, owner, request, stored, current, artifact, branches_aligned=aligned
            )
        else:
            found_task.status, found_task.error_code = "FAILED", "DEPLOY_NOT_ACTIVATED"
            stored.status, stored.recovery_result = "FAILED", "REMOTE_VERIFIED_PREVIOUS"
            request.status, request.error_code = DeploymentStatus.FAILED, "DEPLOY_NOT_ACTIVATED"
            request.recovery_result = "REMOTE_VERIFIED_PREVIOUS"
        if owner.blocked_reason == release.unknown_block(current.name):
            owner.blocked_reason = None
            project.refresh_readiness(owner, await project.list_environments(session, owner.id))
        await session.commit()
    outcome = "activated release" if activated else "previous release still active"
    await log.emit(
        f"Remote verification: {outcome}",
        event="task.completed" if activated else "task.failed",
        status="SUCCESS" if activated else "FAILED",
    )


async def create_pending_tags(factory: Factory, settings: Settings) -> None:
    """Tag released commits; failures are retried here and never trigger a redeploy."""
    cutoff = datetime.now(UTC) - timedelta(minutes=5)
    async with factory() as session:
        rows = list(
            await session.scalars(
                select(ReleasedIteration)
                .where(
                    ReleasedIteration.tag_status.in_((TagStatus.PENDING, TagStatus.FAILED)),
                    (ReleasedIteration.tag_checked_at.is_(None))
                    | (ReleasedIteration.tag_checked_at < cutoff),
                )
                .limit(5)
            )
        )
        if not rows:
            return
        token = await gitlab_settings.saved_token(session, gitlab_context(settings))
        owners = {row.project_id: await session.get(Project, row.project_id) for row in rows}
        await session.commit()
    client = GitLabClient(settings.gitlab_base_url, token)
    for row in rows:
        owner = owners.get(row.project_id)
        if owner is None:
            continue
        status = TagStatus.FAILED
        if not TAG_PATTERN.fullmatch(row.tag_name):
            status = TagStatus.CONFLICT
        else:
            try:
                existing = await client.get_tag(owner.gitlab_project_id, row.tag_name)
                if existing is None:
                    await client.create_tag(owner.gitlab_project_id, row.tag_name, row.commit_sha)
                    status = TagStatus.CREATED
                else:
                    commit = existing.get("commit") or {}
                    same = isinstance(commit, dict) and commit.get("id") == row.commit_sha
                    status = TagStatus.CREATED if same else TagStatus.CONFLICT
            except GitLabError as exc:
                logger.warning("Release tag %s deferred: %s", row.tag_name, exc.kind)
        async with factory() as session:
            stored = await session.get(
                ReleasedIteration, row.released_iteration_id, with_for_update=True
            )
            if stored is not None and stored.tag_status in (TagStatus.PENDING, TagStatus.FAILED):
                stored.tag_status, stored.tag_checked_at = status, datetime.now(UTC)
                if status != TagStatus.CREATED:
                    release.record(
                        session,
                        "release.tag." + status.lower(),
                        "iteration",
                        stored.released_iteration_id,
                        None,
                        tag=stored.tag_name,
                    )
            await session.commit()


EXECUTORS: dict[str, Executor] = {
    TaskKind.DEV: pipeline_runner.execute,
    TaskKind.PROMOTE: promote,
    TaskKind.DEPLOY: deploy,
}


async def run(factory: Factory, settings: Settings, task: Task, limits: PipelineLimits) -> None:
    executor = EXECUTORS.get(task.kind)
    if executor is None:
        logger.error("Unknown task kind %s", task.kind)
        return
    await pipeline_runner.run(factory, settings, task, limits, executor)
