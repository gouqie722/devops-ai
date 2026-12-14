"""Single global GitLab Personal Access Token: save/replace, clear, metadata and connection test.

The PAT is stored only as AES-GCM ciphertext and is never returned, logged or audited.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import CredentialCipher
from app.core.errors import Conflict
from app.integrations.gitlab.client import GitLabClient, GitLabError, GitLabErrorKind
from app.models import GITLAB_SETTINGS_ID, AuditResult, GitLabSettings, User
from app.schemas.gitlab_settings import GitLabSettingsOut, GitLabTestOut, GitLabTestResult
from app.services import audit

logger = logging.getLogger(__name__)

PAT_PURPOSE = b"gitlab_settings.pat"
_RESOURCE = "gitlab_settings"

_MESSAGES = {
    GitLabTestResult.SUCCESS: (
        "连接成功，已验证 GitLab 账号身份（不代表具备合并或 Webhook 管理权限）"
    ),
    GitLabTestResult.INVALID_TOKEN: "Token 无效、已过期或已被撤销",
    GitLabTestResult.INSUFFICIENT_PERMISSION: "Token 权限不足，无法读取当前用户信息",
    GitLabTestResult.NETWORK_ERROR: "无法连接 GitLab 服务",
    GitLabTestResult.TIMEOUT: "连接 GitLab 超时",
    GitLabTestResult.TLS_ERROR: "GitLab TLS 证书校验失败",
    GitLabTestResult.UNEXPECTED_RESPONSE: "GitLab 返回了非预期的响应",
}


@dataclass(frozen=True, slots=True)
class GitLabContext:
    base_url: str
    cipher: CredentialCipher


async def saved_token(session: AsyncSession, ctx: GitLabContext) -> str:
    settings = await session.get(GitLabSettings, GITLAB_SETTINGS_ID)
    if settings is None:
        raise Conflict("GITLAB_NOT_CONFIGURED", "尚未配置 GitLab Personal Access Token")
    return ctx.cipher.decrypt(settings.encrypted_pat, purpose=PAT_PURPOSE)


async def saved_client(session: AsyncSession, ctx: GitLabContext) -> GitLabClient:
    return GitLabClient(ctx.base_url, await saved_token(session, ctx))


def token_hint(token: str) -> str:
    return "****" + token[-4:] if len(token) >= 8 else "****"


async def get_settings_view(session: AsyncSession, base_url: str) -> GitLabSettingsOut:
    row = await session.execute(
        select(GitLabSettings, User.username)
        .outerjoin(User, User.id == GitLabSettings.updated_by)
        .where(GitLabSettings.id == GITLAB_SETTINGS_ID)
    )
    found = row.one_or_none()
    if found is None:
        return GitLabSettingsOut(
            base_url=base_url,
            configured=False,
            token_hint=None,
            last_test_at=None,
            last_test_result=None,
            updated_by=None,
            updated_at=None,
        )
    settings, username = found
    return GitLabSettingsOut(
        base_url=base_url,
        configured=True,
        token_hint=settings.token_hint,
        last_test_at=settings.last_test_at,
        last_test_result=(
            GitLabTestResult(settings.last_test_result) if settings.last_test_result else None
        ),
        updated_by=username,
        updated_at=settings.updated_at,
    )


async def save_token(
    session: AsyncSession, ctx: GitLabContext, token: str, *, actor: User
) -> GitLabSettingsOut:
    hint = token_hint(token)
    values = {
        "encrypted_pat": ctx.cipher.encrypt(token, purpose=PAT_PURPOSE),
        "token_hint": hint,
        "last_test_at": None,
        "last_test_result": None,
        "updated_by": actor.id,
        "updated_at": datetime.now(UTC),
    }
    stmt = insert(GitLabSettings).values(id=GITLAB_SETTINGS_ID, **values)
    await session.execute(stmt.on_duplicate_key_update(values))
    audit.record(
        session,
        action="gitlab_settings.update",
        resource_type=_RESOURCE,
        resource_id=str(GITLAB_SETTINGS_ID),
        result=AuditResult.SUCCESS,
        actor_user_id=actor.id,
        detail={"token_hint": hint},
    )
    await session.commit()
    return await get_settings_view(session, ctx.base_url)


async def clear_token(session: AsyncSession, *, actor: User) -> None:
    # Phase 3 adds: refuse while related GitLab tasks are in flight (tasks table not yet present).
    result = await session.execute(
        delete(GitLabSettings).where(GitLabSettings.id == GITLAB_SETTINGS_ID)
    )
    existed = cast(CursorResult[Any], result).rowcount > 0
    audit.record(
        session,
        action="gitlab_settings.clear",
        resource_type=_RESOURCE,
        resource_id=str(GITLAB_SETTINGS_ID),
        result=AuditResult.SUCCESS,
        actor_user_id=actor.id,
        detail={"was_configured": existed},
    )
    await session.commit()


async def run_connection_test(
    session: AsyncSession, ctx: GitLabContext, token: str | None, *, actor: User
) -> GitLabTestOut:
    use_saved = token is None
    encrypted: str | None = None
    if token is None:
        encrypted = await session.scalar(
            select(GitLabSettings.encrypted_pat).where(GitLabSettings.id == GITLAB_SETTINGS_ID)
        )
        if encrypted is None:
            raise Conflict("GITLAB_NOT_CONFIGURED", "尚未配置 GitLab Personal Access Token")
        token = ctx.cipher.decrypt(encrypted, purpose=PAT_PURPOSE)
    # Do not hold a transaction open during the external call.
    await session.commit()

    username: str | None = None
    try:
        gitlab_user = await GitLabClient(ctx.base_url, token).get_current_user()
        result = GitLabTestResult.SUCCESS
        username = gitlab_user.username
    except GitLabError as exc:
        if exc.kind in (
            GitLabErrorKind.CONFLICT,
            GitLabErrorKind.NOT_FOUND,
            GitLabErrorKind.RATE_LIMITED,
        ):
            result = GitLabTestResult.UNEXPECTED_RESPONSE
        else:
            result = GitLabTestResult(exc.kind.value)
        logger.info("gitlab connection test failed: %s", exc)
    tested_at = datetime.now(UTC)

    if use_saved:
        # Only record the result if the tested token is still the saved one.
        await session.execute(
            update(GitLabSettings)
            .where(
                GitLabSettings.id == GITLAB_SETTINGS_ID,
                GitLabSettings.encrypted_pat == encrypted,
            )
            .values(
                last_test_at=tested_at,
                last_test_result=result.value,
                updated_at=GitLabSettings.updated_at,
            )
        )
    audit.record(
        session,
        action="gitlab_settings.test",
        resource_type=_RESOURCE,
        resource_id=str(GITLAB_SETTINGS_ID),
        result=AuditResult.SUCCESS if result is GitLabTestResult.SUCCESS else AuditResult.FAILURE,
        actor_user_id=actor.id,
        detail={"token_source": "saved" if use_saved else "provided", "result": result.value},
    )
    await session.commit()
    return GitLabTestOut(
        success=result is GitLabTestResult.SUCCESS,
        result=result,
        message=_MESSAGES[result],
        gitlab_username=username,
        tested_at=tested_at,
    )
