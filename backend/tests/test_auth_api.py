from typing import Any

import httpx
from sqlalchemy import select

from app.models import AuditLog, User, UserRole
from tests.conftest import ADMIN_PASSWORD, USER_PASSWORD, create_user, csrf, login


def _cookie_headers(response: httpx.Response) -> dict[str, str]:
    result = {}
    for header in response.headers.get_list("set-cookie"):
        name = header.split("=", 1)[0]
        result[name] = header.lower()
    return result


async def test_login_sets_cookies_and_returns_user(client: httpx.AsyncClient, db: Any) -> None:
    await create_user(db, "Admin", ADMIN_PASSWORD)
    response = await login(client, "admin", ADMIN_PASSWORD)  # case-insensitive username
    assert response.status_code == 200
    user = response.json()["user"]
    assert user["username"] == "Admin"
    assert user["role"] == "ADMIN"
    assert user["enabled"] is True
    assert set(user) == {"id", "username", "role", "enabled", "created_at", "updated_at"}

    cookies = _cookie_headers(response)
    session_cookie, csrf_cookie = cookies["devops_session"], cookies["devops_csrf"]
    assert "httponly" in session_cookie
    assert "httponly" not in csrf_cookie
    for header in (session_cookie, csrf_cookie):
        assert "samesite=lax" in header
        assert "path=/" in header
        assert "max-age=28800" in header
        assert "secure" not in header  # APP_ENV=test
    assert ADMIN_PASSWORD not in response.text

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["id"] == user["id"]


async def test_login_failures_are_indistinguishable(client: httpx.AsyncClient, db: Any) -> None:
    await create_user(db, "alice", USER_PASSWORD, UserRole.DEVELOPER)
    await create_user(db, "bob", USER_PASSWORD, UserRole.VIEWER)
    async with db() as session:
        bob = await session.scalar(select(User).where(User.username == "bob"))
        bob.enabled = False
        await session.commit()

    bodies = []
    for username, password in (
        ("alice", "wrong-password"),
        ("nobody", USER_PASSWORD),
        ("bob", USER_PASSWORD),
    ):
        response = await login(client, username, password)
        assert response.status_code == 401
        body = response.json()
        assert body["code"] == "INVALID_CREDENTIALS"
        assert body["trace_id"] == response.headers["x-trace-id"]
        assert "set-cookie" not in response.headers
        bodies.append((body["code"], body["message"]))
    assert len(set(bodies)) == 1

    async with db() as session:
        logs = (
            await session.scalars(select(AuditLog).where(AuditLog.action == "auth.login"))
        ).all()
    assert len(logs) == 3
    assert all(log.result == "FAILURE" for log in logs)
    assert {log.detail["reason"] for log in logs} == {"bad_password", "unknown_user", "disabled"}
    assert all(log.trace_id for log in logs)
    for log in logs:
        assert USER_PASSWORD not in str(log.detail)
        assert "wrong-password" not in str(log.detail)


async def test_login_success_is_audited(admin_client: httpx.AsyncClient, db: Any) -> None:
    async with db() as session:
        log = await session.scalar(select(AuditLog).where(AuditLog.action == "auth.login"))
    assert log is not None
    assert log.result == "SUCCESS"
    assert log.actor_user_id is not None


async def test_me_requires_session(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"

    client.cookies.set("devops_session", "forged.token.value")
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"


async def test_disabled_user_session_is_rejected(admin_client: httpx.AsyncClient, db: Any) -> None:
    async with db() as session:
        admin = await session.scalar(select(User).where(User.username == "admin"))
        admin.enabled = False
        await session.commit()
    response = await admin_client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "AUTH_REQUIRED"


async def test_logout_requires_csrf_and_clears_cookies(admin_client: httpx.AsyncClient) -> None:
    response = await admin_client.post("/api/v1/auth/logout")
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_FAILED"

    response = await admin_client.post("/api/v1/auth/logout", headers=csrf(admin_client))
    assert response.status_code == 204
    cookies = _cookie_headers(response)
    assert "max-age=0" in cookies["devops_session"]
    assert "max-age=0" in cookies["devops_csrf"]

    response = await admin_client.get("/api/v1/auth/me")
    assert response.status_code == 401


async def test_logout_without_session_is_noop(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/auth/logout")
    assert response.status_code == 204


async def test_csrf_enforced_on_state_changing_requests(
    admin_client: httpx.AsyncClient, make_client: Any
) -> None:
    body = {"username": "carol", "password": USER_PASSWORD, "role": "VIEWER"}

    response = await admin_client.post("/api/v1/users", json=body)
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_FAILED"

    response = await admin_client.post(
        "/api/v1/users", json=body, headers={"X-CSRF-Token": "wrong"}
    )
    assert response.status_code == 403

    # Header equal to a forged cookie but not to the value bound into the session token.
    session_token = admin_client.cookies.get("devops_session")
    raw = make_client()
    response = await raw.post(
        "/api/v1/users",
        json=body,
        headers={
            "Cookie": f"devops_session={session_token}; devops_csrf=forged-value",
            "X-CSRF-Token": "forged-value",
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_FAILED"

    # GET requests do not need the header.
    assert (await admin_client.get("/api/v1/users")).status_code == 200

    response = await admin_client.post("/api/v1/users", json=body, headers=csrf(admin_client))
    assert response.status_code == 201


async def test_validation_error_format_hides_input(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"username": "", "password": "secret-pass-value"}
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["details"] and {"loc", "msg"} == set(body["details"][0])
    assert "secret-pass-value" not in response.text
