import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core.errors import Conflict
from app.models import AuditLog, User, UserRole
from app.schemas.user import UserUpdate
from app.services import user as user_service
from tests.conftest import USER_PASSWORD, create_user, csrf, login


async def _me(client: httpx.AsyncClient) -> dict[str, Any]:
    return (await client.get("/api/v1/auth/me")).json()


async def test_admin_lists_users_with_pagination(admin_client: httpx.AsyncClient, db: Any) -> None:
    for i in range(3):
        await create_user(db, f"user{i}", USER_PASSWORD, UserRole.VIEWER)
    response = await admin_client.get("/api/v1/users", params={"page": 2, "page_size": 2})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 4
    assert body["page"] == 2
    assert body["page_size"] == 2
    assert len(body["items"]) == 2
    assert all("password_hash" not in item for item in body["items"])

    response = await admin_client.get("/api/v1/users", params={"page_size": 101})
    assert response.status_code == 422


async def test_create_user_and_duplicate(admin_client: httpx.AsyncClient, db: Any) -> None:
    body = {"username": "Alice", "password": USER_PASSWORD, "role": "DEVELOPER"}
    response = await admin_client.post("/api/v1/users", json=body, headers=csrf(admin_client))
    assert response.status_code == 201
    created = response.json()
    assert created["username"] == "Alice"
    assert created["role"] == "DEVELOPER"
    assert USER_PASSWORD not in response.text

    dup = {"username": "alice", "password": USER_PASSWORD, "role": "VIEWER"}
    response = await admin_client.post("/api/v1/users", json=dup, headers=csrf(admin_client))
    assert response.status_code == 409
    assert response.json()["code"] == "USERNAME_EXISTS"

    async with db() as session:
        log = await session.scalar(
            select(AuditLog).where(
                AuditLog.action == "user.create", AuditLog.resource_id == created["id"]
            )
        )
    assert log is not None
    assert log.actor_user_id is not None
    assert USER_PASSWORD not in str(log.detail)


@pytest.mark.parametrize(
    "body",
    [
        {"username": "ab", "password": USER_PASSWORD, "role": "VIEWER"},
        {"username": "bad name", "password": USER_PASSWORD, "role": "VIEWER"},
        {"username": "x" * 65, "password": USER_PASSWORD, "role": "VIEWER"},
        {"username": "valid", "password": "short", "role": "VIEWER"},
        {"username": "valid", "password": USER_PASSWORD, "role": "ROOT"},
    ],
)
async def test_create_user_validation(
    admin_client: httpx.AsyncClient, body: dict[str, str]
) -> None:
    response = await admin_client.post("/api/v1/users", json=body, headers=csrf(admin_client))
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert body["password"] not in response.text


@pytest.mark.parametrize("role", [UserRole.DEVELOPER, UserRole.VIEWER])
async def test_non_admin_cannot_manage_users(
    client: httpx.AsyncClient, db: Any, role: UserRole
) -> None:
    await create_user(db, "member", USER_PASSWORD, role)
    assert (await login(client, "member", USER_PASSWORD)).status_code == 200
    response = await client.get("/api/v1/users")
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"
    response = await client.post(
        "/api/v1/users",
        json={"username": "x-user", "password": USER_PASSWORD, "role": "ADMIN"},
        headers=csrf(client),
    )
    assert response.status_code == 403


async def test_update_user_role_status_and_password(
    admin_client: httpx.AsyncClient, make_client: Any, db: Any
) -> None:
    target = await create_user(db, "dave", USER_PASSWORD, UserRole.VIEWER)
    response = await admin_client.put(
        f"/api/v1/users/{target.id}",
        json={"role": "DEVELOPER", "password": "new-password-9"},
        headers=csrf(admin_client),
    )
    assert response.status_code == 200
    assert response.json()["role"] == "DEVELOPER"
    other = make_client()
    assert (await login(other, "dave", USER_PASSWORD)).status_code == 401
    assert (await login(other, "dave", "new-password-9")).status_code == 200

    response = await admin_client.put(
        f"/api/v1/users/{target.id}", json={"enabled": False}, headers=csrf(admin_client)
    )
    assert response.status_code == 200
    assert response.json()["enabled"] is False
    # Existing session of the disabled user stops working immediately.
    assert (await other.get("/api/v1/auth/me")).status_code == 401

    async with db() as session:
        logs = (
            await session.scalars(select(AuditLog).where(AuditLog.action == "user.update"))
        ).all()
    assert len(logs) == 2
    assert any(log.detail["changes"].get("password_changed") for log in logs)
    assert "new-password-9" not in str([log.detail for log in logs])


async def test_update_unknown_user(admin_client: httpx.AsyncClient) -> None:
    response = await admin_client.put(
        f"/api/v1/users/{uuid.uuid4()}", json={"enabled": False}, headers=csrf(admin_client)
    )
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


async def test_admin_cannot_disable_or_demote_self(admin_client: httpx.AsyncClient) -> None:
    me = await _me(admin_client)
    for body in ({"enabled": False}, {"role": "DEVELOPER"}):
        response = await admin_client.put(
            f"/api/v1/users/{me['id']}", json=body, headers=csrf(admin_client)
        )
        assert response.status_code == 409
        assert response.json()["code"] == "CANNOT_MODIFY_SELF"
    response = await admin_client.put(
        f"/api/v1/users/{me['id']}",
        json={"password": "admin-new-pass-1", "role": "ADMIN", "enabled": True},
        headers=csrf(admin_client),
    )
    assert response.status_code == 200


async def test_admin_can_demote_other_admin(admin_client: httpx.AsyncClient, db: Any) -> None:
    other = await create_user(db, "admin2", USER_PASSWORD, UserRole.ADMIN)
    response = await admin_client.put(
        f"/api/v1/users/{other.id}", json={"role": "VIEWER"}, headers=csrf(admin_client)
    )
    assert response.status_code == 200


async def test_last_enabled_admin_is_protected(db: Any) -> None:
    admin = await create_user(db, "only-admin", USER_PASSWORD, UserRole.ADMIN)
    developer = await create_user(db, "dev", USER_PASSWORD, UserRole.DEVELOPER)
    for change in (UserUpdate(enabled=False), UserUpdate(role=UserRole.VIEWER)):
        async with db() as session:
            actor = await session.get(User, developer.id)
            with pytest.raises(Conflict) as info:
                await user_service.update_user(session, admin.id, change, actor=actor)
            assert info.value.code == "LAST_ADMIN"
    async with db() as session:
        refreshed = await session.get(User, admin.id)
        assert refreshed.enabled is True
        assert refreshed.role == UserRole.ADMIN
