"""DEV operations, project-scoped task records and replayable log streaming."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, SettingsDep
from app.api.v1.settings_gitlab import GitLabCtx
from app.core.errors import NotFound
from app.core.task_logs import read_events
from app.models import Iteration, ProjectMember, User, UserRole
from app.models.pipeline import Artifact, Build, Deployment, Task
from app.services import authorization, dev_pipeline

router = APIRouter(tags=["cicd"])
Offset = Annotated[int, Query(ge=0)]


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    iteration_id: uuid.UUID
    commit_sha: str
    status: str
    stage: str | None
    trigger: str
    attempts: int
    error_code: str | None
    artifact_id: uuid.UUID | None
    created_at: datetime


async def authorized_task(session: DbSession, user: User, task_id: uuid.UUID) -> Task:
    task = await session.get(Task, task_id)
    if task is None:
        raise NotFound("任务不存在")
    await authorization.require_project_access(session, user, task.project_id)
    return task


@router.post("/iterations/{iteration_id}/deployments", status_code=202, response_model=TaskOut)
async def deploy(
    iteration_id: uuid.UUID, session: DbSession, user: CurrentUser, ctx: GitLabCtx
) -> Task:
    return await dev_pipeline.request_manual(session, user, ctx, iteration_id)


@router.get("/tasks")
async def tasks(
    session: DbSession,
    user: CurrentUser,
    project_id: uuid.UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    statement = select(Task)
    if user.role != UserRole.ADMIN:
        statement = statement.join(
            ProjectMember, ProjectMember.project_id == Task.project_id
        ).where(
            ProjectMember.user_id == user.id,
        )
    if project_id is not None:
        statement = statement.where(Task.project_id == project_id)
    total = await session.scalar(select(func.count()).select_from(statement.subquery()))
    rows = await session.scalars(
        statement.order_by(Task.created_at.desc(), Task.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {"items": [TaskOut.model_validate(item) for item in rows], "total": total or 0}


@router.get("/tasks/{task_id}")
async def task_details(task_id: uuid.UUID, session: DbSession, user: CurrentUser) -> dict[str, Any]:
    task = await authorized_task(session, user, task_id)
    build = await session.scalar(select(Build).where(Build.task_id == task.id))
    deploy = await session.scalar(select(Deployment).where(Deployment.task_id == task.id))
    return {
        **TaskOut.model_validate(task).model_dump(mode="json"),
        "build": {"id": build.id, "status": build.status, "steps": build.steps} if build else None,
        "deployment": {"id": deploy.id, "status": deploy.status, "recovery": deploy.recovery_result}
        if deploy
        else None,
    }


@router.post("/tasks/{task_id}/cancel", response_model=TaskOut)
async def cancel(task_id: uuid.UUID, session: DbSession, user: CurrentUser) -> Task:
    return await dev_pipeline.cancel(session, user, task_id)


@router.get("/tasks/{task_id}/logs")
async def logs(
    task_id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
    settings: SettingsDep,
    offset: Offset = 0,
) -> dict[str, Any]:
    await authorized_task(session, user, task_id)
    entries, cursor = await asyncio.to_thread(read_events, settings.log_root, task_id, offset)
    return {"items": entries, "offset": cursor}


@router.get("/tasks/{task_id}/events")
async def events(
    task_id: uuid.UUID,
    request: Request,
    session: DbSession,
    user: CurrentUser,
    settings: SettingsDep,
    offset: Offset = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    task = await authorized_task(session, user, task_id)
    view = TaskOut.model_validate(task)
    await session.commit()
    cursor = (
        int(last_event_id)
        if last_event_id
        and last_event_id.isascii()
        and last_event_id.isdigit()
        and len(last_event_id) <= 18
        else offset
    )

    async def stream() -> AsyncIterator[str]:
        nonlocal cursor
        factory = request.app.state.sessionmaker
        previous: str | None = None
        empty_terminal = False
        while not await request.is_disconnected():
            entries, cursor = await asyncio.to_thread(
                read_events, settings.log_root, task_id, cursor
            )
            for entry in entries:
                data = json.dumps(entry, ensure_ascii=False)
                yield f"id: {entry['id']}\nevent: {entry['event']}\ndata: {data}\n\n"
            async with factory() as poll:
                status, error = (
                    await poll.execute(
                        select(Task.status, Task.error_code).where(Task.id == task_id)
                    )
                ).one()
            if previous != status:
                data = json.dumps({"status": status, "error_code": error}, ensure_ascii=False)
                yield f"event: task.status\ndata: {data}\n\n"
                previous = status
            if status in dev_pipeline.TERMINAL and not entries:
                if empty_terminal:
                    yield "event: task.closed\ndata: {}\n\n"
                    break
                empty_terminal = True
            if not entries:
                yield ": heartbeat\n\n"
                await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Task-Status": view.status,
        },
    )


@router.get("/projects/{project_id}/artifacts")
async def artifacts(
    project_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> list[dict[str, Any]]:
    await authorization.require_project_access(session, user, project_id)
    rows = await session.scalars(
        select(Artifact)
        .where(Artifact.project_id == project_id)
        .order_by(Artifact.created_at.desc())
        .limit(100)
    )
    return [row.manifest for row in rows]


@router.get("/artifacts/{artifact_id}")
async def artifact(artifact_id: uuid.UUID, session: DbSession, user: CurrentUser) -> dict[str, Any]:
    row = await session.get(Artifact, artifact_id)
    if row is None:
        raise NotFound("产物不存在")
    await authorization.require_project_access(session, user, row.project_id)
    return row.manifest


@router.get("/projects/{project_id}/builds")
async def builds(
    project_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> list[dict[str, Any]]:
    await authorization.require_project_access(session, user, project_id)
    rows = await session.execute(
        select(Build, Task.commit_sha)
        .join(Task, Task.id == Build.task_id)
        .where(Task.project_id == project_id)
        .order_by(Build.created_at.desc())
        .limit(100)
    )
    return [
        {"id": row.id, "task_id": row.task_id, "status": row.status, "commit_sha": sha}
        for row, sha in rows
    ]


@router.get("/builds/{build_id}")
async def get_build(build_id: uuid.UUID, session: DbSession, user: CurrentUser) -> dict[str, Any]:
    row = await session.get(Build, build_id)
    if row is None:
        raise NotFound("构建不存在")
    await authorized_task(session, user, row.task_id)
    return {
        "id": row.id,
        "task_id": row.task_id,
        "status": row.status,
        "steps": row.steps,
        "artifact_id": row.artifact_id,
    }


@router.get("/iterations/{iteration_id}/deployments")
async def iteration_deployments(
    iteration_id: uuid.UUID,
    session: DbSession,
    user: CurrentUser,
) -> list[dict[str, Any]]:
    iteration = await session.get(Iteration, iteration_id)
    if iteration is None:
        raise NotFound("迭代不存在")
    await authorization.require_project_access(session, user, iteration.project_id)
    rows = await session.execute(
        select(Task, Deployment)
        .outerjoin(Deployment, Deployment.task_id == Task.id)
        .where(Task.iteration_id == iteration_id)
        .order_by(Task.created_at.desc())
        .limit(100)
    )
    return [
        {
            **TaskOut.model_validate(row).model_dump(mode="json"),
            "deployment_id": deployed.id if deployed else None,
        }
        for row, deployed in rows
    ]
