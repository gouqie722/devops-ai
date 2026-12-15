"""MySQL owns execution leases. Redis carries wake-up notifications."""

import uuid
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Deployment,
    DeploymentStatus,
    Environment,
    OperationType,
    Project,
    TaskKind,
)
from app.models.pipeline import Build, DeploymentAttempt, OutboxEvent, Task
from app.services import release
from app.services.dev_pipeline import TERMINAL
from app.services.project import lock_project

STREAM = "cicd:queue:dev"
GROUP = "cicd-dev-workers"
LEASE = timedelta(seconds=45)
REDELIVER_AFTER = timedelta(seconds=60)
MAX_ATTEMPTS = 3


async def dispatch(session: AsyncSession, redis: Redis) -> None:
    now = datetime.now(UTC)
    rows = list(
        await session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.delivered_at.is_(None), OutboxEvent.available_at <= now)
            .order_by(OutboxEvent.created_at)
            .limit(20)
            .with_for_update(skip_locked=True)
        )
    )
    for row in rows:
        await redis.xadd(STREAM, {"task_id": str(row.task_id)})
        row.delivered_at = now
        await session.execute(
            update(Task)
            .where(Task.id == row.task_id, Task.status.in_(("PENDING", "QUEUED")))
            .values(dispatched_at=now, status="QUEUED")
        )
    await session.commit()


async def block_unknown(session: AsyncSession, owner: Project, task: Task) -> None:
    env = await session.get(Environment, task.environment_id)
    if env is not None:
        owner.blocked_reason = release.unknown_block(env.name)
        owner.readiness_status = "BLOCKED"


async def recover(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    expired = list(
        await session.scalars(
            select(Task.id)
            .where(Task.status.in_(("RUNNING", "CANCELING")), Task.lease_until < now)
            .limit(50)
        )
    )
    await session.commit()
    for task_id in expired:
        current = await session.get(Task, task_id)
        if current is None:
            continue
        owner = await lock_project(session, current.project_id)
        await session.refresh(current, with_for_update=True)
        if (
            current.status not in ("RUNNING", "CANCELING")
            or not current.lease_until
            or current.lease_until >= now
        ):
            await session.commit()
            continue
        build = await session.scalar(select(Build).where(Build.task_id == task_id))
        attempt = await session.scalar(
            select(DeploymentAttempt).where(DeploymentAttempt.task_id == task_id)
        )
        if current.stage == "ACTIVATE":
            # A lost worker may have switched the release: verify before anything else.
            current.status, current.error_code = "UNKNOWN", "DEPLOY_LEASE_EXPIRED"
            await block_unknown(session, owner, current)
            if attempt:
                attempt.status = "UNKNOWN"
        elif current.status == "CANCELING":
            current.status = "CANCELED"
        elif current.attempts < MAX_ATTEMPTS:
            # A promotion always re-reads the MR before merging, so retrying is safe.
            retry(session, current, "WORKER_LOST")
        else:
            current.status, current.error_code = "FAILED", "WORKER_LOST"
        if build and build.status == "RUNNING":
            build.status = current.status
        if attempt and attempt.status == "RUNNING":
            attempt.status = current.status
        current.lease_token = None
        current.lease_until = None
        await release.sync_request(session, current)
        await session.commit()

    waiting = list(
        await session.scalars(
            select(Task)
            .where(
                Task.status.in_(("PENDING", "QUEUED")),
                Task.available_at <= now,
                or_(Task.dispatched_at.is_(None), Task.dispatched_at < now - REDELIVER_AFTER),
            )
            .order_by(Task.created_at)
            .limit(30)
            .with_for_update(skip_locked=True)
        )
    )
    for task in waiting:
        existing = await session.scalar(
            select(OutboxEvent.id)
            .where(OutboxEvent.task_id == task.id, OutboxEvent.delivered_at.is_(None))
            .limit(1)
        )
        if existing is None:
            session.add(OutboxEvent(task_id=task.id, available_at=now))
    await session.commit()


def retry(session: AsyncSession, task: Task, code: str) -> None:
    task.status, task.error_code = "PENDING", code
    task.available_at = datetime.now(UTC) + timedelta(seconds=5 * (2**task.attempts))
    task.dispatched_at = None
    session.add(OutboxEvent(task_id=task.id, available_at=task.available_at))


def reschedule(session: AsyncSession, task: Task, delay: timedelta, stage: str) -> None:
    """Poll again later without spending a failure retry (waiting on GitLab merge rules)."""
    task.status, task.stage, task.error_code = "PENDING", stage, None
    task.attempts = max(task.attempts - 1, 0)
    task.available_at = datetime.now(UTC) + delay
    task.dispatched_at = None
    task.lease_token, task.lease_until = None, None
    session.add(OutboxEvent(task_id=task.id, available_at=task.available_at))


async def abandon(session: AsyncSession, task: Task, code: str) -> None:
    task.status, task.error_code = "CANCELED", code
    if task.deployment_id is not None:
        deployment = await session.get(Deployment, task.deployment_id, with_for_update=True)
        if deployment is not None and deployment.status in (
            DeploymentStatus.PENDING,
            DeploymentStatus.WAITING_MERGE,
            DeploymentStatus.DEPLOYING,
        ):
            failed = task.kind != TaskKind.DEV and code == "PROJECT_BLOCKED"
            deployment.status = DeploymentStatus.FAILED if failed else DeploymentStatus.CANCELED
            deployment.error_code = code
    await session.commit()


async def claim(session: AsyncSession, task_id: uuid.UUID) -> Task | None:
    task = await session.get(Task, task_id)
    if task is None or task.status in TERMINAL:
        return None
    owner = await lock_project(session, task.project_id)
    await session.refresh(task, with_for_update=True)
    now = datetime.now(UTC)
    if task.status not in ("PENDING", "QUEUED") or task.available_at > now:
        return None
    deployment = (
        await session.get(Deployment, task.deployment_id, populate_existing=True)
        if task.deployment_id
        else None
    )
    if task.kind == TaskKind.DEV:
        if owner.blocked_reason or owner.active_iteration_id != task.iteration_id:
            await abandon(session, task, "DEV_CHANNEL_UNAVAILABLE")
            return None
    elif deployment is None or deployment.status in (
        DeploymentStatus.SUPERSEDED,
        DeploymentStatus.CANCELED,
        DeploymentStatus.REJECTED,
    ):
        await abandon(session, task, "DEPLOYMENT_SUPERSEDED")
        return None
    elif deployment.operation_type == OperationType.NORMAL and (
        owner.blocked_reason or owner.active_iteration_id != task.iteration_id
    ):
        await abandon(session, task, "PROJECT_BLOCKED")
        return None
    running = await session.scalar(
        select(Task.id)
        .where(Task.project_id == task.project_id, Task.status.in_(("RUNNING", "CANCELING")))
        .limit(1)
    )
    if running is not None:
        return None
    if task.kind != TaskKind.PROMOTE:
        unknown = await session.scalar(
            select(Task.id)
            .where(Task.environment_id == task.environment_id, Task.status == "UNKNOWN")
            .limit(1)
        )
        if unknown is not None:
            await abandon(session, task, "ENVIRONMENT_STATE_UNKNOWN")
            return None
    task.lease_token = uuid.uuid4()
    task.lease_until = now + LEASE
    task.attempts += 1
    task.status, task.stage, task.error_code = "RUNNING", "PRECHECK", None
    await session.commit()
    return task
