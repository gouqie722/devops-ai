"""Execute a leased task and finalize build and deployment records."""

import asyncio
import contextlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import asyncssh
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.encryption import CredentialCipher
from app.core.errors import AppError
from app.core.task_logs import TaskLog
from app.integrations import build_runner, dev_deploy
from app.integrations.build_runner import PipelineFailure
from app.integrations.gitlab.client import GitLabClient
from app.models import Environment, Server
from app.models.pipeline import Artifact, Build, Deployment, Task
from app.services import dev_pipeline, gitlab_settings, project, repository, task_queue
from app.services.servers import _server_purpose

Factory = async_sessionmaker[AsyncSession]


@dataclass(frozen=True, slots=True)
class PipelineLimits:
    build: asyncio.Semaphore
    deploy: asyncio.Semaphore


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
    while True:
        await asyncio.sleep(3)
        async with factory() as session:
            row = await require_lease(session, task.id, task.lease_token)
            if row.status == "CANCELING":
                raise PipelineFailure("TASK_CANCELED")
            row.lease_until = datetime.now(UTC) + task_queue.LEASE
            await session.commit()


async def rejected_or_failed(factory: Factory, task: Task, failure: PipelineFailure) -> str:
    async with factory() as session:
        owner = await project.lock_project(session, task.project_id)
        try:
            row = await require_lease(session, task.id, task.lease_token)
        except PipelineFailure:
            return "LEASE_LOST"
        build = await session.scalar(select(Build).where(Build.task_id == row.id))
        deployment = await session.scalar(select(Deployment).where(Deployment.task_id == row.id))
        row.error_code = failure.code
        if failure.uncertain or (
            row.stage == "ACTIVATE" and failure.code != "DEPLOY_FAILED_ROLLED_BACK"
        ):
            row.status = "UNKNOWN"
            owner.blocked_reason = "DEV 部署状态待核验"
            owner.readiness_status = "BLOCKED"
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
        if deployment and deployment.status == "RUNNING":
            deployment.status = row.status
            if failure.code == "DEPLOY_FAILED_ROLLED_BACK":
                deployment.recovery_result = "ROLLED_BACK"
        row.lease_token = None
        row.lease_until = None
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
    cipher = CredentialCipher(settings.encryption_key_bytes)
    ctx = gitlab_settings.GitLabContext(settings.gitlab_base_url, cipher)
    async with factory() as session:
        owner = await project.lock_project(session, task.project_id)
        env = await dev_pipeline.load_dev_target(session, owner, task.iteration_id)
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
        deployment = await session.scalar(select(Deployment).where(Deployment.task_id == task.id))
        if deployment is None:
            deployment = Deployment(task_id=task.id, artifact_id=artifact.id, status="RUNNING")
            session.add(deployment)
        else:
            deployment.artifact_id, deployment.status = artifact.id, "RUNNING"
        deployment.target_snapshot = snapshot
        deployment.previous_artifact_id = env.current_artifact_id
        await session.commit()
        deployment_id = deployment.id

    async def before_activate() -> None:
        await ensure_head(gitlab, owner.gitlab_project_id, task.commit_sha)
        async with factory() as session:
            current_owner = await project.lock_project(session, task.project_id)
            row = await require_lease(session, task.id, task.lease_token)
            if row.status == "CANCELING":
                raise PipelineFailure("TASK_CANCELED")
            current_env = await dev_pipeline.load_dev_target(
                session, current_owner, task.iteration_id
            )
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
        await project.lock_project(session, task.project_id)
        row = await require_lease(session, task.id, task.lease_token)
        current = await session.get(Environment, env.id)
        deployment = await session.get(Deployment, deployment_id)
        if current is None or deployment is None:
            raise PipelineFailure("DEPLOY_RECORD_MISSING", uncertain=True)
        current.current_commit_sha, current.current_artifact_id = task.commit_sha, artifact.id
        deployment.status = "SUCCESS"
        row.status, row.stage = "SUCCESS", "COMPLETE"
        row.lease_token, row.lease_until = None, None
        await session.commit()
    await log.emit("DEV deployment successful", event="task.completed", status="SUCCESS")


async def run(factory: Factory, settings: Settings, task: Task, limits: PipelineLimits) -> None:
    log = TaskLog(settings.log_root, task.id)
    await log.emit(f"DEV task attempt {task.attempts}", event="task.status", status="RUNNING")
    running = asyncio.create_task(execute(factory, settings, task, log, limits))
    ticking = asyncio.create_task(heartbeat(factory, task))
    try:
        done, _ = await asyncio.wait((running, ticking), return_when=asyncio.FIRST_COMPLETED)
        if running in done:
            await running
        else:
            await ticking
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


async def reconcile_unknown(factory: Factory, settings: Settings) -> None:
    """Confirm a healthy, exact remote release after an interrupted activation."""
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
        deployment = await session.scalar(select(Deployment).where(Deployment.task_id == task_id))
        server = await session.get(Server, env.server_id) if env and env.server_id else None
        await session.commit()
        if not env or not artifact or not deployment or not server:
            return
        if target_snapshot(env, server) != deployment.target_snapshot:
            return
    log = TaskLog(settings.log_root, task_id)
    cipher = CredentialCipher(settings.encryption_key_bytes)
    key, passphrase = credentials(cipher, server)
    if not await dev_deploy.verify_activation(env, server, key, passphrase, artifact, log):
        return
    async with factory() as session:
        owner = await project.lock_project(session, task.project_id)
        found = await session.get(Task, task_id, with_for_update=True)
        current = await session.get(Environment, env.id)
        current_server = await session.get(Server, server.id)
        stored_deploy = await session.get(Deployment, deployment.id)
        if (
            found is None
            or found.status != "UNKNOWN"
            or current is None
            or current_server is None
            or stored_deploy is None
            or target_snapshot(current, current_server) != stored_deploy.target_snapshot
        ):
            return
        found.status, found.stage, found.error_code = "SUCCESS", "COMPLETE", None
        current.current_commit_sha, current.current_artifact_id = task.commit_sha, artifact.id
        stored_deploy.status, stored_deploy.recovery_result = "SUCCESS", "REMOTE_VERIFIED"
        if owner.blocked_reason == "DEV 部署状态待核验":
            owner.blocked_reason = None
            project.refresh_readiness(owner, await project.list_environments(session, owner.id))
        await session.commit()
    await log.emit(
        "DEV release recovered by remote verification", event="task.completed", status="SUCCESS"
    )
