"""Run a leased task with heartbeats; DEV build-and-deploy execution."""

import asyncio
import contextlib
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.encryption import CredentialCipher
from app.core.errors import AppError
from app.core.task_logs import TaskLog
from app.integrations import build_runner, dev_deploy
from app.integrations.build_runner import PipelineFailure
from app.integrations.gitlab.client import GitLabClient
from app.models import Deployment, Environment, Server
from app.models.pipeline import Artifact, Build, DeploymentAttempt, Task
from app.services import dev_pipeline, gitlab_settings, project, release, repository, task_queue
from app.services.servers import _server_purpose

Factory = async_sessionmaker[AsyncSession]


@dataclass(frozen=True, slots=True)
class PipelineLimits:
    build: asyncio.Semaphore
    deploy: asyncio.Semaphore
    control: asyncio.Semaphore


Executor = Callable[[Factory, Settings, Task, TaskLog, PipelineLimits], Coroutine[Any, Any, None]]


def credentials(cipher: CredentialCipher, server: Server) -> tuple[str, str | None]:
    key = cipher.decrypt(server.encrypted_private_key, purpose=_server_purpose(server.id, b"key"))
    passphrase = (
        cipher.decrypt(
            server.encrypted_passphrase, purpose=_server_purpose(server.id, b"passphrase")
        )
        if server.encrypted_passphrase
        else None
    )
    return key, passphrase


def target_snapshot(env: Environment, server: Server) -> dict[str, str]:
    return {
        "server_id": str(server.id),
        "server_updated_at": server.updated_at.isoformat(),
        "environment_updated_at": env.updated_at.isoformat(),
    }


async def require_lease(session: AsyncSession, task_id: uuid.UUID, token: uuid.UUID | None) -> Task:
    row = await session.get(Task, task_id, with_for_update=True, populate_existing=True)
    if (
        row is None
        or row.lease_token != token
        or row.lease_until is None
        or row.lease_until <= datetime.now(UTC)
        or row.status not in ("RUNNING", "CANCELING")
    ):
        raise PipelineFailure("LEASE_LOST")
    return row


async def heartbeat(factory: Factory, task: Task) -> None:
    """Extend the lease; returns quietly once the executor itself released the lease."""
    while True:
        await asyncio.sleep(3)
        async with factory() as session:
            try:
                row = await require_lease(session, task.id, task.lease_token)
            except PipelineFailure:
                current = await session.get(Task, task.id, populate_existing=True)
                if (
                    current is not None
                    and current.lease_token is None
                    and current.status not in ("RUNNING", "CANCELING")
                ):
                    return
                raise
            if row.status == "CANCELING":
                raise PipelineFailure("TASK_CANCELED")
            row.lease_until = datetime.now(UTC) + task_queue.LEASE
            await session.commit()


async def set_stage(factory: Factory, task: Task, stage: str) -> Task:
    async with factory() as session:
        row = await require_lease(session, task.id, task.lease_token)
        if row.status == "CANCELING":
            raise PipelineFailure("TASK_CANCELED")
        row.stage = stage
        await session.commit()
        return row


async def rejected_or_failed(factory: Factory, task: Task, failure: PipelineFailure) -> str:
    async with factory() as session:
        owner = await project.lock_project(session, task.project_id)
        try:
            row = await require_lease(session, task.id, task.lease_token)
        except PipelineFailure:
            return "LEASE_LOST"
        build = await session.scalar(select(Build).where(Build.task_id == row.id))
        attempt = await session.scalar(
            select(DeploymentAttempt).where(DeploymentAttempt.task_id == row.id)
        )
        row.error_code = failure.code
        if failure.uncertain or (
            row.stage == "ACTIVATE" and failure.code != "DEPLOY_FAILED_ROLLED_BACK"
        ):
            row.status = "UNKNOWN"
            await task_queue.block_unknown(session, owner, row)
        elif row.status == "CANCELING" or failure.code in ("TASK_CANCELED", "DEV_SUPERSEDED"):
            row.status = "CANCELED"
        elif failure.retryable and row.attempts < task_queue.MAX_ATTEMPTS:
            task_queue.retry(session, row, failure.code)
        else:
            row.status = "FAILED"
        if build and build.status == "RUNNING":
            build.status = row.status
            if build.steps and build.steps[-1]["status"] == "RUNNING":
                build.steps = [*build.steps[:-1], {**build.steps[-1], "status": row.status}]
        if attempt and attempt.status == "RUNNING":
            attempt.status = row.status
            if failure.code == "DEPLOY_FAILED_ROLLED_BACK":
                attempt.recovery_result = "ROLLED_BACK"
        row.lease_token = None
        row.lease_until = None
        await release.sync_request(session, row)
        if failure.code == "DEPLOY_FAILED_ROLLED_BACK" and row.deployment_id:
            request = await session.get(Deployment, row.deployment_id)
            if request is not None:
                request.recovery_result = "ROLLED_BACK"
        await session.commit()
        return row.status


async def ensure_head(client: GitLabClient, remote_id: int, commit: str) -> None:
    async with repository.gitlab_errors():
        head = await dev_pipeline.verified_head(client, remote_id)
    if head != commit:
        raise PipelineFailure("DEV_SUPERSEDED")


async def execute(
    factory: Factory,
    settings: Settings,
    task: Task,
    log: TaskLog,
    limits: PipelineLimits,
) -> None:
    if task.iteration_id is None or task.deployment_id is None:
        raise PipelineFailure("DEV_TASK_INVALID")
    iteration_id, request_id = task.iteration_id, task.deployment_id
    cipher = CredentialCipher(settings.encryption_key_bytes)
    ctx = gitlab_settings.GitLabContext(settings.gitlab_base_url, cipher)
    async with factory() as session:
        owner = await project.lock_project(session, task.project_id)
        env = await dev_pipeline.load_dev_target(session, owner, iteration_id)
        server = await session.get(Server, env.server_id)
        if server is None:
            raise PipelineFailure("DEV_SERVER_MISSING")
        snapshot = target_snapshot(env, server)
        token = await gitlab_settings.saved_token(session, ctx)
        gitlab = GitLabClient(ctx.base_url, token)
        existing = await session.scalar(
            select(Artifact).where(
                Artifact.project_id == task.project_id,
                Artifact.build_input_hash == task.build_input_hash,
            )
        )
        await session.commit()
    await ensure_head(gitlab, owner.gitlab_project_id, task.commit_sha)
    async with factory() as session:
        row = await require_lease(session, task.id, task.lease_token)
        if row.status == "CANCELING":
            raise PipelineFailure("TASK_CANCELED")
        row.stage = "BUILD"
        build = await session.scalar(select(Build).where(Build.task_id == task.id))
        if build is None:
            build = Build(task_id=task.id, status="RUNNING", steps=[])
            session.add(build)
        else:
            build.status, build.steps = "RUNNING", []
        await session.commit()
        build_id = build.id

    async def step(name: str, status: str) -> None:
        async with factory() as session:
            row = await require_lease(session, task.id, task.lease_token)
            if row.status == "CANCELING":
                raise PipelineFailure("TASK_CANCELED")
            rec = await session.get(Build, build_id)
            if rec is None:
                raise PipelineFailure("BUILD_RECORD_MISSING")
            steps = list(rec.steps)
            described = {"name": name, "status": status, "at": datetime.now(UTC).isoformat()}
            if steps and steps[-1]["name"] == name:
                described["started_at"] = steps.pop()["at"]
            steps.append(described)
            rec.steps = steps
            await session.commit()
        event = "task.step.started" if status == "RUNNING" else "task.step.completed"
        await log.emit(f"{name} {status}", event=event, step=name, status=status)

    artifact = existing
    if artifact is None:
        async with limits.build:
            artifact = await build_runner.build(
                task,
                ctx.base_url,
                owner.repository_url,
                token,
                settings.artifact_root,
                settings.build_docker_network,
                log,
                step,
                build_id,
            )
    else:
        await step("ReuseArtifact", "SUCCESS")

    async with factory() as session:
        row = await require_lease(session, task.id, task.lease_token)
        if row.status == "CANCELING":
            raise PipelineFailure("TASK_CANCELED")
        if existing is None:
            session.add(artifact)
            await session.flush()
        record = await session.get(Build, build_id)
        if record is None:
            raise PipelineFailure("BUILD_RECORD_MISSING")
        record.artifact_id, record.status = artifact.id, "SUCCESS"
        row.artifact_id, row.stage = artifact.id, "PREPARE"
        request = await session.get(Deployment, request_id)
        if request is None:
            raise PipelineFailure("DEPLOYMENT_RECORD_MISSING")
        request.artifact_id = artifact.id
        request.previous_artifact_id = env.current_artifact_id
        attempt = await session.scalar(
            select(DeploymentAttempt).where(DeploymentAttempt.task_id == task.id)
        )
        if attempt is None:
            attempt = DeploymentAttempt(
                task_id=task.id, deployment_id=request_id, artifact_id=artifact.id, status="RUNNING"
            )
            session.add(attempt)
        else:
            attempt.artifact_id, attempt.status = artifact.id, "RUNNING"
        attempt.target_snapshot = snapshot
        attempt.previous_artifact_id = env.current_artifact_id
        await session.commit()
        attempt_id = attempt.id

    async def before_activate() -> None:
        await ensure_head(gitlab, owner.gitlab_project_id, task.commit_sha)
        async with factory() as session:
            current_owner = await project.lock_project(session, task.project_id)
            row = await require_lease(session, task.id, task.lease_token)
            if row.status == "CANCELING":
                raise PipelineFailure("TASK_CANCELED")
            current_env = await dev_pipeline.load_dev_target(session, current_owner, iteration_id)
            current_server = await session.get(
                Server, current_env.server_id, populate_existing=True
            )
            if current_server is None or target_snapshot(current_env, current_server) != snapshot:
                raise PipelineFailure("DEV_TARGET_CHANGED")
            row.stage = "ACTIVATE"
            await session.commit()
        await log.emit("Activate release through SSH", step="Activate")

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
    async with factory() as session:
        current_owner = await project.lock_project(session, task.project_id)
        row = await require_lease(session, task.id, task.lease_token)
        current = await session.get(Environment, env.id)
        request = await session.get(Deployment, request_id)
        attempt = await session.get(DeploymentAttempt, attempt_id)
        if current is None or request is None or attempt is None:
            raise PipelineFailure("DEPLOY_RECORD_MISSING", uncertain=True)
        await release.record_success(session, current_owner, request, attempt, current, artifact)
        row.status, row.stage = "SUCCESS", "COMPLETE"
        row.lease_token, row.lease_until = None, None
        await session.commit()
    await log.emit("DEV deployment successful", event="task.completed", status="SUCCESS")


async def run(
    factory: Factory,
    settings: Settings,
    task: Task,
    limits: PipelineLimits,
    executor: Executor,
) -> None:
    log = TaskLog(settings.log_root, task.id)
    await log.emit(
        f"{task.kind} task attempt {task.attempts}", event="task.status", status="RUNNING"
    )
    running = asyncio.create_task(executor(factory, settings, task, log, limits))
    ticking = asyncio.create_task(heartbeat(factory, task))
    try:
        done, _ = await asyncio.wait((running, ticking), return_when=asyncio.FIRST_COMPLETED)
        if running not in done:
            await ticking  # raises when the lease was lost or the task is being canceled
        await running
    except Exception as exc:
        if not running.done():
            running.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running
        if isinstance(exc, PipelineFailure):
            failure = exc
        elif isinstance(exc, AppError):
            failure = PipelineFailure(exc.code, retryable=exc.status_code in (502, 503, 504))
        else:
            failure = PipelineFailure("PIPELINE_INTERNAL_ERROR")
        status = await rejected_or_failed(factory, task, failure)
        await log.emit(failure.code, event="task.failed", status=status)
    finally:
        for job in (running, ticking):
            if not job.done():
                job.cancel()
        await asyncio.gather(running, ticking, return_exceptions=True)
