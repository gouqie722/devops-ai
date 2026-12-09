from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import AdminUser, DbSession, SettingsDep, get_cipher
from app.core.encryption import CredentialCipher
from app.schemas.gitlab_settings import (
    GitLabSettingsOut,
    GitLabTestIn,
    GitLabTestOut,
    GitLabTokenIn,
)
from app.services import gitlab_settings as gitlab_service

router = APIRouter(prefix="/settings/gitlab", tags=["settings"])


def get_gitlab_context(
    settings: SettingsDep, cipher: Annotated[CredentialCipher, Depends(get_cipher)]
) -> gitlab_service.GitLabContext:
    return gitlab_service.GitLabContext(base_url=settings.gitlab_base_url, cipher=cipher)


GitLabCtx = Annotated[gitlab_service.GitLabContext, Depends(get_gitlab_context)]


@router.get("", response_model=GitLabSettingsOut)
async def get_gitlab_settings(
    session: DbSession, _admin: AdminUser, settings: SettingsDep
) -> GitLabSettingsOut:
    return await gitlab_service.get_settings_view(session, settings.gitlab_base_url)


@router.put("", response_model=GitLabSettingsOut)
async def save_gitlab_token(
    body: GitLabTokenIn, session: DbSession, admin: AdminUser, ctx: GitLabCtx
) -> GitLabSettingsOut:
    return await gitlab_service.save_token(session, ctx, body.token, actor=admin)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def clear_gitlab_token(session: DbSession, admin: AdminUser) -> Response:
    await gitlab_service.clear_token(session, actor=admin)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/test", response_model=GitLabTestOut)
async def test_gitlab_connection(
    session: DbSession, admin: AdminUser, ctx: GitLabCtx, body: GitLabTestIn | None = None
) -> GitLabTestOut:
    token = body.token if body is not None else None
    return await gitlab_service.run_connection_test(session, ctx, token, actor=admin)
