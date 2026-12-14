import json
import logging
import ssl
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select

from app.core.encryption import CredentialCipher
from app.integrations.gitlab.client import _is_tls_error
from app.models import AuditLog, GitLabSettings, UserRole
from app.services.gitlab_settings import PAT_PURPOSE
from tests.conftest import TEST_GITLAB_URL, USER_PASSWORD, create_user, csrf, login

# 测试用假值，刻意不使用 glpat- 前缀，避免被密钥扫描误判为真实 Token。
TOKEN = "fake-pat-fixture-primary-9876"
OTHER_TOKEN = "fake-pat-fixture-other-5432"
USER_URL = f"{TEST_GITLAB_URL}/api/v4/user"
BASE = "/api/v1/settings/gitlab"


async def _put(client: httpx.AsyncClient, token: str) -> httpx.Response:
    return await client.put(BASE, json={"token": token}, headers=csrf(client))


async def _test(client: httpx.AsyncClient, token: str | None = None) -> httpx.Response:
    body = {"token": token} if token is not None else None
    return await client.post(f"{BASE}/test", json=body, headers=csrf(client))


async def _assert_no_secret_in_audit(db: Any, *secrets: str) -> None:
    async with db() as session:
        logs = (await session.scalars(select(AuditLog))).all()
    dumped = json.dumps([log.detail for log in logs])
    for secret in secrets:
        assert secret not in dumped


async def test_unconfigured_settings(admin_client: httpx.AsyncClient) -> None:
    response = await admin_client.get(BASE)
    assert response.status_code == 200
    assert response.json() == {
        "base_url": TEST_GITLAB_URL,
        "configured": False,
        "token_hint": None,
        "last_test_at": None,
        "last_test_result": None,
        "updated_by": None,
        "updated_at": None,
    }


async def test_save_token_is_encrypted_and_masked(
    admin_client: httpx.AsyncClient, db: Any, app: Any
) -> None:
    response = await _put(admin_client, f"  {TOKEN}  ")
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is True
    assert body["token_hint"] == "****9876"
    assert body["updated_by"] == "admin"
    assert body["last_test_result"] is None
    assert TOKEN not in response.text

    get = await admin_client.get(BASE)
    assert get.json() == body
    assert TOKEN not in get.text

    async with db() as session:
        row = await session.get(GitLabSettings, 1)
    assert row is not None
    assert TOKEN not in row.encrypted_pat
    cipher: CredentialCipher = app.state.cipher
    assert cipher.decrypt(row.encrypted_pat, purpose=PAT_PURPOSE) == TOKEN

    async with db() as session:
        log = await session.scalar(
            select(AuditLog).where(AuditLog.action == "gitlab_settings.update")
        )
    assert log is not None
    await _assert_no_secret_in_audit(db, TOKEN)


@pytest.mark.parametrize("token", ["short", "glpat with space", "x" * 513, "   "])
async def test_save_token_validation(admin_client: httpx.AsyncClient, token: str) -> None:
    response = await _put(admin_client, token)
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    if token.strip():
        assert token not in response.text


async def test_test_saved_token_success_updates_status(
    admin_client: httpx.AsyncClient, db: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await _put(admin_client, TOKEN)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(USER_URL).respond(200, json={"id": 7, "username": "devops-bot"})
        response = await _test(admin_client)
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["result"] == "SUCCESS"
    assert body["gitlab_username"] == "devops-bot"
    assert "Webhook" in body["message"]
    assert route.calls.last.request.headers["PRIVATE-TOKEN"] == TOKEN
    assert TOKEN not in str(route.calls.last.request.url)

    status = (await admin_client.get(BASE)).json()
    assert status["last_test_result"] == "SUCCESS"
    assert status["last_test_at"] is not None
    assert TOKEN not in caplog.text
    await _assert_no_secret_in_audit(db, TOKEN)


def _raise_tls(request: httpx.Request) -> httpx.Response:
    # Same message shape httpx produces for a failed certificate verification.
    raise httpx.ConnectError(
        "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate",
        request=request,
    )


def test_tls_error_detected_through_exception_chain() -> None:
    try:
        try:
            raise ssl.SSLCertVerificationError("verify failed")
        except ssl.SSLError as inner:
            raise httpx.ConnectError("connect failed") from inner
    except httpx.ConnectError as exc:
        assert _is_tls_error(exc)
    assert not _is_tls_error(httpx.ConnectError("connection refused"))


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"status_code": 401, "json": {"message": "401 Unauthorized"}}, "INVALID_TOKEN"),
        ({"status_code": 403, "json": {"message": "403 Forbidden"}}, "INSUFFICIENT_PERMISSION"),
        ({"status_code": 500}, "UNEXPECTED_RESPONSE"),
        ({"status_code": 200, "text": "<html>login</html>"}, "UNEXPECTED_RESPONSE"),
        ({"status_code": 200, "json": {"unexpected": True}}, "UNEXPECTED_RESPONSE"),
        ({"side_effect": httpx.ConnectTimeout("timeout")}, "TIMEOUT"),
        ({"side_effect": httpx.ReadTimeout("timeout")}, "TIMEOUT"),
        ({"side_effect": httpx.ConnectError("refused")}, "NETWORK_ERROR"),
        ({"side_effect": _raise_tls}, "TLS_ERROR"),
    ],
)
async def test_test_result_mapping(
    admin_client: httpx.AsyncClient, db: Any, kwargs: dict[str, Any], expected: str
) -> None:
    await _put(admin_client, TOKEN)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(USER_URL)
        if "side_effect" in kwargs:
            route.side_effect = kwargs["side_effect"]
        else:
            route.return_value = httpx.Response(**kwargs)
        response = await _test(admin_client)
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert body["result"] == expected
    assert body["gitlab_username"] is None
    assert TOKEN not in response.text
    assert (await admin_client.get(BASE)).json()["last_test_result"] == expected
    await _assert_no_secret_in_audit(db, TOKEN)


async def test_redirect_is_not_followed(admin_client: httpx.AsyncClient) -> None:
    await _put(admin_client, TOKEN)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(USER_URL).respond(302, headers={"Location": "https://evil.example/steal"})
        evil = mock.get("https://evil.example/steal").respond(200, json={"id": 1, "username": "x"})
        response = await _test(admin_client)
    assert response.json()["result"] == "UNEXPECTED_RESPONSE"
    assert route.call_count == 1
    assert evil.call_count == 0


async def test_test_provided_token_does_not_touch_saved_status(
    admin_client: httpx.AsyncClient, db: Any
) -> None:
    await _put(admin_client, TOKEN)
    with respx.mock() as mock:
        route = mock.get(USER_URL).respond(200, json={"id": 8, "username": "other-bot"})
        response = await _test(admin_client, OTHER_TOKEN)
    assert response.json()["success"] is True
    assert route.calls.last.request.headers["PRIVATE-TOKEN"] == OTHER_TOKEN
    status = (await admin_client.get(BASE)).json()
    assert status["last_test_result"] is None
    assert status["token_hint"] == "****9876"
    await _assert_no_secret_in_audit(db, TOKEN, OTHER_TOKEN)


async def test_test_without_configuration_conflicts(admin_client: httpx.AsyncClient) -> None:
    response = await _test(admin_client)
    assert response.status_code == 409
    assert response.json()["code"] == "GITLAB_NOT_CONFIGURED"


async def test_replace_resets_test_status(admin_client: httpx.AsyncClient) -> None:
    await _put(admin_client, TOKEN)
    with respx.mock() as mock:
        mock.get(USER_URL).respond(200, json={"id": 7, "username": "devops-bot"})
        await _test(admin_client)
    response = await _put(admin_client, OTHER_TOKEN)
    body = response.json()
    assert body["token_hint"] == "****5432"
    assert body["last_test_result"] is None
    assert body["last_test_at"] is None


async def test_clear_token(admin_client: httpx.AsyncClient, db: Any) -> None:
    await _put(admin_client, TOKEN)
    response = await admin_client.delete(BASE, headers=csrf(admin_client))
    assert response.status_code == 204
    assert (await admin_client.get(BASE)).json()["configured"] is False
    response = await admin_client.delete(BASE, headers=csrf(admin_client))
    assert response.status_code == 204
    assert (await _test(admin_client)).json()["code"] == "GITLAB_NOT_CONFIGURED"
    async with db() as session:
        logs = (
            await session.scalars(
                select(AuditLog).where(AuditLog.action == "gitlab_settings.clear")
            )
        ).all()
    assert len(logs) == 2
    await _assert_no_secret_in_audit(db, TOKEN)


@pytest.mark.parametrize("role", [UserRole.DEVELOPER, UserRole.VIEWER])
async def test_non_admin_cannot_access_gitlab_settings(
    client: httpx.AsyncClient, db: Any, role: UserRole
) -> None:
    await create_user(db, "member", USER_PASSWORD, role)
    await login(client, "member", USER_PASSWORD)
    assert (await client.get(BASE)).status_code == 403
    response = await _put(client, TOKEN)
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"
    assert (await _test(client, TOKEN)).status_code == 403
    assert (await client.delete(BASE, headers=csrf(client))).status_code == 403


async def test_gitlab_settings_require_login(client: httpx.AsyncClient) -> None:
    response = await client.get(BASE)
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"
