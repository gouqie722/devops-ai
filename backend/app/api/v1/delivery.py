import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import AdminUser, CurrentUser, DbSession, get_cipher
from app.api.v1.projects import Pagination
from app.core.encryption import CredentialCipher
from app.core.errors import AppError
from app.schemas.common import Page
from app.schemas.delivery import (
    EnvironmentOut,
    EnvironmentUpdate,
    IterationOut,
    MergeRequestOut,
    ServerIn,
    ServerOut,
)
from app.services import iteration, release, servers, webhooks

router = APIRouter(tags=["delivery"])
CipherDep = Annotated[CredentialCipher, Depends(get_cipher)]


@router.get("/iterations/{iteration_id}")
async def get_iteration(
    iteration_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> IterationOut:
    return await release.get_iteration(session, user, iteration_id)


@router.post("/iterations/{iteration_id}/activate")
async def activate(iteration_id: uuid.UUID, session: DbSession, user: CurrentUser) -> IterationOut:
    await iteration.activate(session, user, iteration_id)
    return await release.get_iteration(session, user, iteration_id)


@router.get("/merge-requests/{mr_id}")
async def get_merge_request(
    mr_id: uuid.UUID, session: DbSession, user: CurrentUser
) -> MergeRequestOut:
    return await webhooks.get_merge_request(session, user, mr_id)


@router.post("/webhooks/gitlab/{project_id}", status_code=202)
async def gitlab_webhook(
    project_id: uuid.UUID,
    request: Request,
    session: DbSession,
    cipher: CipherDep,
) -> dict[str, bool]:
    project = await webhooks.authorize_hook(
        session, cipher, project_id, request.headers.get("X-Gitlab-Token")
    )
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > webhooks.MAX_BODY:
            raise AppError(413, "WEBHOOK_TOO_LARGE", "Webhook 请求超出大小限制")
        body.extend(chunk)
    accepted = await webhooks.receive(
        session,
        project,
        request.headers.get("X-Gitlab-Event", ""),
        bytes(body),
        request.headers.get("X-Gitlab-Event-UUID"),
    )
    return {"accepted": accepted}


@router.get("/servers")
async def list_servers(session: DbSession, user: AdminUser, page: Pagination) -> Page[ServerOut]:
    return await servers.list_servers(session, user, page)


@router.post("/servers", status_code=201)
async def create_server(
    body: ServerIn, session: DbSession, user: AdminUser, cipher: CipherDep
) -> ServerOut:
    return ServerOut.model_validate(await servers.save_server(session, user, cipher, body))


@router.put("/servers/{server_id}")
async def update_server(
    server_id: uuid.UUID,
    body: ServerIn,
    session: DbSession,
    user: AdminUser,
    cipher: CipherDep,
) -> ServerOut:
    return ServerOut.model_validate(
        await servers.save_server(session, user, cipher, body, server_id)
    )


@router.post("/servers/{server_id}/test", status_code=204)
async def test_server(
    server_id: uuid.UUID, session: DbSession, user: AdminUser, cipher: CipherDep
) -> None:
    await servers.test_server(session, user, cipher, server_id)


@router.put("/environments/{environment_id}")
async def update_environment(
    environment_id: uuid.UUID,
    body: EnvironmentUpdate,
    session: DbSession,
    user: AdminUser,
) -> EnvironmentOut:
    return EnvironmentOut.model_validate(
        await servers.update_environment(session, user, environment_id, body)
    )
