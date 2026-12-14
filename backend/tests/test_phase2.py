import asyncio
import json
import uuid
from typing import Any
from unittest.mock import AsyncMock

import asyncssh
import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.core.encryption import CredentialCipher
from app.core.errors import AppError
from app.integrations.gitlab.client import GitLabClient, GitLabError, GitLabErrorKind
from app.integrations.ssh import PinnedHostClient
from app.models import Project, WebhookEvent
from app.services import repository, webhooks
from app.services.project import secret_purpose
from tests.conftest import csrf

BASE = "https://gitlab.test.local"
SHA = "a" * 40
OTHER_SHA = "b" * 40


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.test.local.evil.example/git/team/app",
        "https://gitlab.test.local:444/git/team/app",
        "https://user@gitlab.test.local/git/team/app",
        "https://gitlab.test.local/git2/team/app",
        "https://gitlab.test.local/git/team/%2e%2e/app",
        "https://gitlab.test.local/git/team/app?other=1",
    ],
)
def test_repository_url_rejects_other_instances_and_unsafe_paths(url: str) -> None:
    with pytest.raises(AppError):
        repository.repository_path(url, BASE + "/git")


def test_repository_url_resolves_nested_groups_and_default_port() -> None:
    assert (
        repository.repository_path(
            "https://GITLAB.TEST.LOCAL:443/git/group/nested/app.git/", BASE + "/git"
        )
        == "group/nested/app"
    )


async def test_protection_and_fast_forward_checks() -> None:
    client = AsyncMock(spec=GitLabClient)
    client.list_branches.return_value = [
        {"name": name, "protected": True, "commit": {"id": SHA if name == "dev" else OTHER_SHA}}
        for name in repository.ENV_BRANCHES.values()
    ]
    client.list_protected_branches.return_value = [
        {"name": name, "allow_force_push": False, "push_access_levels": [{"access_level": 0}]}
        for name in repository.ENV_BRANCHES.values()
    ] + [{"name": "de*", "allow_force_push": False, "push_access_levels": [{"access_level": 30}]}]
    client.merge_base.return_value = None
    branches = await repository.inspect_branches(client, 42)
    assert [branch.safe for branch in branches] == [False, True, True, True]
    checks = await repository.repository_checks(client, 42, {"merge_method": "ff"}, branches)
    assert len(checks["issues"]) == 2
    client.merge_base.assert_awaited_once_with(42, SHA, OTHER_SHA)


async def test_gitlab_client_encodes_project_path_and_never_follows_redirect() -> None:
    async with respx.mock() as mock:
        route = mock.get(f"{BASE}/git/api/v4/projects/team%2Fsub%2Fapp").respond(
            302, headers={"Location": "https://elsewhere.example/api"}
        )
        with pytest.raises(GitLabError) as exc_info:
            await GitLabClient(f"{BASE}/git", "test-pat").get_project("team/sub/app")
        assert exc_info.value.kind == GitLabErrorKind.UNEXPECTED_RESPONSE
        assert route.calls.last.request.headers["PRIVATE-TOKEN"] == "test-pat"
        assert len(mock.calls) == 1


async def test_gitlab_error_distinguishes_rate_limit() -> None:
    async with respx.mock() as mock:
        mock.get(f"{BASE}/api/v4/projects/42").respond(429)
        with pytest.raises(GitLabError) as exc_info:
            await GitLabClient(BASE, "test-pat").get_project(42)
        assert exc_info.value.kind == GitLabErrorKind.RATE_LIMITED


def test_pinned_host_rejects_other_key() -> None:
    trusted = asyncssh.generate_private_key("ssh-ed25519")
    unexpected = asyncssh.generate_private_key("ssh-ed25519")
    client = PinnedHostClient(trusted.get_fingerprint())
    assert client.validate_host_public_key("test.invalid", "127.0.0.1", 22, trusted)
    assert not client.validate_host_public_key("test.invalid", "127.0.0.1", 22, unexpected)


def merge_event() -> dict[str, Any]:
    return {
        "object_kind": "merge_request",
        "project": {"id": 42},
        "object_attributes": {
            "state": "merged",
            "iid": 3,
            "target_branch": "dev",
            "source_branch": "feature/foo",
            "last_commit": {"id": SHA},
        },
        "secret_like_data": "discard this",
    }


async def test_webhook_projects_are_authenticated_and_raw_data_is_discarded() -> None:
    session = AsyncMock()
    owner = Project(id=uuid.uuid4(), gitlab_project_id=42)
    cipher = CredentialCipher(bytes(32))
    owner.encrypted_webhook_secret = cipher.encrypt("test-secret", purpose=secret_purpose(owner.id))
    session.get.return_value = owner
    with pytest.raises(AppError, match="Webhook 验证失败"):
        await webhooks.authorize_hook(session, cipher, owner.id, "wrong")
    assert await webhooks.authorize_hook(session, cipher, owner.id, "test-secret") is owner
    data = merge_event()
    data["project"]["id"] = 43
    with pytest.raises(AppError, match="项目不匹配"):
        await webhooks.receive(session, owner, "Merge Request Hook", json.dumps(data).encode())
    session.execute.assert_not_awaited()
    assert await webhooks.receive(
        session, owner, "Merge Request Hook", json.dumps(merge_event()).encode()
    )
    statement = session.execute.await_args.args[0]
    assert "secret_like_data" not in str(statement.compile().params)
    session.commit.assert_awaited_once()


async def test_phase2_project_iteration_channel_and_webhook_round_trip(
    admin_client: httpx.AsyncClient,
    db: Any,
) -> None:
    headers = csrf(admin_client)
    token = await admin_client.put(
        "/api/v1/settings/gitlab", headers=headers, json={"token": "test-pat"}
    )
    assert token.status_code == 200
    with respx.mock() as mock:
        mock.get(f"{BASE}/api/v4/projects/team%2Fapp").respond(
            json={
                "id": 42,
                "name": "App",
                "http_url_to_repo": f"{BASE}/team/app.git",
                "default_branch": "master",
                "merge_method": "ff",
            }
        )
        mock.get(f"{BASE}/api/v4/projects/42/repository/branches").respond(
            json=[
                {"name": name, "protected": True, "commit": {"id": SHA}}
                for name in repository.ENV_BRANCHES.values()
            ]
        )
        mock.get(f"{BASE}/api/v4/projects/42/protected_branches").respond(
            json=[
                {
                    "name": name,
                    "allow_force_push": False,
                    "push_access_levels": [{"access_level": 0}],
                }
                for name in repository.ENV_BRANCHES.values()
            ]
        )
        mock.get(f"{BASE}/api/v4/projects/42/repository/tree").respond(
            json=[
                {"name": "package.json", "type": "blob"},
                {"name": "index.html", "type": "blob"},
            ]
        )
        response = await admin_client.post(
            "/api/v1/projects",
            headers=headers,
            json={"repository_url": f"{BASE}/team/app.git"},
        )
    assert response.status_code == 201, response.json()
    project_id = response.json()["id"]
    assert response.json()["project_type"] == "STATIC"
    path = f"/api/v1/projects/{project_id}"
    environments = (await admin_client.get(f"{path}/environments")).json()
    assert [row["branch_name"] for row in environments] == ["dev", "test", "uat", "master"]

    async def create(version: str) -> httpx.Response:
        return await admin_client.post(
            f"{path}/iterations",
            headers=headers,
            json={"name": version, "version": version},
        )

    first, second = await asyncio.gather(create("1.0"), create("2.0"))
    assert first.status_code == second.status_code == 201
    a, b = first.json(), second.json()
    assert a["status"] == b["status"] == "DEVELOPING"
    assert int(a["has_channel"]) + int(b["has_channel"]) == 1
    waiting = a if not a["has_channel"] else b
    conflict = await admin_client.post(
        f"/api/v1/iterations/{waiting['id']}/activate", headers=headers
    )
    assert conflict.status_code == 409
    assert (await create("1.0")).status_code == 409

    cipher = CredentialCipher(bytes(range(32)))
    owner_id = uuid.UUID(project_id)
    async with db() as session:
        owner = await session.get(Project, owner_id)
        owner.encrypted_webhook_secret = cipher.encrypt(
            "test-secret", purpose=secret_purpose(owner_id)
        )
        await session.commit()
    for _ in range(2):
        saved = await admin_client.post(
            f"/api/v1/webhooks/gitlab/{project_id}",
            json=merge_event(),
            headers={"X-Gitlab-Token": "test-secret", "X-Gitlab-Event": "Merge Request Hook"},
        )
        assert saved.status_code == 202
    async with db() as session:
        assert await session.scalar(select(func.count()).select_from(WebhookEvent)) == 1
