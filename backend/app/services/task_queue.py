"""MySQL owns execution leases. Redis carries wake-up notifications."""

import uuid
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pipeline import Build, Deployment, OutboxEvent, Task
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
        deployment = await session.scalar(select(Deployment).where(Deployment.task_id == task_id))
        if current.stage == "ACTIVATE":
            current.status, current.error_code = "UNKNOWN", "DEPLOY_LEASE_EXPIRED"
            owner.blocked_reason = "DEV 部署状态待核验"
            owner.readiness_status = "BLOCKED"
            if deployment:
                deployment.status = "UNKNOWN"
        elif current.status == "CANCELING":
            current.status = "CANCELED"
        elif current.attempts < MAX_ATTEMPTS:
            retry(session, current, "WORKER_LOST")
        else:
            current.status, current.error_code = "FAILED", "WORKER_LOST"
        if build and build.status == "RUNNING":
            build.status = current.status
        current.lease_token = None
        current.lease_until = None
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


async def claim(session: AsyncSession, task_id: uuid.UUID) -> Task | None:
    task = await session.get(Task, task_id)
    if task is None or task.status in TERMINAL:
        return None
    owner = await lock_project(session, task.project_id)
    await session.refresh(task, with_for_update=True)
    now = datetime.now(UTC)
    if task.status not in ("PENDING", "QUEUED") or task.available_at > now:
        return None
    if owner.blocked_reason or owner.active_iteration_id != task.iteration_id:
        task.status, task.error_code = "CANCELED", "DEV_CHANNEL_UNAVAILABLE"
        await session.commit()
        return None
    running = await session.scalar(
        select(Task.id)
        .where(Task.project_id == task.project_id, Task.status.in_(("RUNNING", "CANCELING")))
        .limit(1)
    )
    if running is not None:
        return None
    task.lease_token = uuid.uuid4()
    task.lease_until = now + LEASE
    task.attempts += 1
    task.status, task.stage, task.error_code = "RUNNING", "PRECHECK", None
    await session.commit()
    return task
