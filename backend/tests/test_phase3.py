"""Regression checks for DEV triggers, artifacts and resumable logs."""

import json
import tarfile
import uuid
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
import respx

from app.core.errors import Conflict
from app.core.task_logs import TaskLog, read_events
from app.integrations.build_runner import PipelineFailure, archive, artifact_path, rel_path, sha256
from app.integrations.gitlab.client import GitLabClient
from app.models import MergeRequest, Project, WebhookEvent
from app.models.base import utcnow
from app.models.pipeline import Task
from app.services import dev_webhooks
from app.services.dev_pipeline import assert_native_ci_off, wants_dev_release


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("fix: navigation\n\n[deploy dev]\n", True),
        (" [DEPLOY DEV] ", True),
        ("docs: mention [deploy dev]", False),
        ("[deploy prod]", False),
        (None, False),
    ],
)
def test_explicit_dev_commit_marker(message: str | None, expected: bool) -> None:
    assert wants_dev_release(message) is expected


def test_build_output_cannot_escape_checkout() -> None:
    assert rel_path("client/dist") == "client/dist"
    with pytest.raises(PipelineFailure, match="INVALID_BUILD_PATH"):
        rel_path("../private")


async def test_log_replay_and_secret_redaction(tmp_path: Path) -> None:
    task_id = uuid.uuid4()
    log = TaskLog(str(tmp_path), task_id)
    secret = "fixture-only-secret-value"
    log.secrets.add(secret)
    await log.emit("部署输出 " + secret)
    await log.emit("Health check: HTTP 200")
    first, cursor = read_events(str(tmp_path), task_id, 0, limit=1)
    assert first[0]["message"] == "部署输出 [REDACTED]"
    rest, end = read_events(str(tmp_path), task_id, cursor)
    assert [row["message"] for row in rest] == ["Health check: HTTP 200"]
    assert end > cursor
    assert secret not in log.path.read_text(encoding="utf-8")


def test_archived_artifact_matches_manifest_and_excludes_credentials(tmp_path: Path) -> None:
    output = tmp_path / "dist"
    output.mkdir()
    (output / "index.html").write_text("Hello DEV", encoding="utf-8")
    (output / ".env").write_text("fixture-credential", encoding="utf-8")
    task = Task(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        iteration_id=uuid.uuid4(),
        build_input_hash="a" * 64,
        commit_sha="b" * 40,
        build_config={"image": "node:22"},
    )
    build_id = uuid.uuid4()
    artifact = archive(str(tmp_path / "artifacts"), output, task, "c" * 40, build_id)
    path = artifact_path(str(tmp_path / "artifacts"), artifact)
    assert sha256(path) == artifact.sha256
    manifest = json.loads(path.with_name("manifest.json").read_text(encoding="utf-8"))
    assert manifest["build_id"] == str(build_id)
    assert manifest == artifact.manifest
    with tarfile.open(path) as tar:
        assert tar.getnames() == ["index.html"]


@respx.mock
async def test_native_ci_guard_is_read_only() -> None:
    route = respx.get("https://gitlab.test/api/v4/projects/17").mock(
        return_value=httpx.Response(
            200, json={"builds_access_level": "enabled", "jobs_enabled": False}
        )
    )
    client = GitLabClient("https://gitlab.test", "fixture-pat-value")
    with pytest.raises(Conflict) as exc:
        await assert_native_ci_off(client, 17)
    assert exc.value.code == "NATIVE_CI_ENABLED"
    route.mock(return_value=httpx.Response(200, json={"builds_access_level": "disabled"}))
    await assert_native_ci_off(client, 17)
    assert [call.request.method for call in route.calls] == ["GET", "GET"]


@respx.mock
async def test_gitlab_group_and_repository_use_native_api() -> None:
    client = GitLabClient("https://gitlab.test", "fixture-pat-value")
    groups = respx.post("https://gitlab.test/api/v4/groups").mock(
        return_value=httpx.Response(201, json={"id": 7})
    )
    projects = respx.post("https://gitlab.test/api/v4/projects").mock(
        return_value=httpx.Response(201, json={"id": 17})
    )
    assert await client.create_group({"name": "Demo", "path": "demo", "parent_id": 3}) == {"id": 7}
    payload = {
        "name": "API",
        "path": "api",
        "namespace_id": 7,
        "default_branch": "master",
        "initialize_with_readme": True,
    }
    assert await client.create_project(payload) == {"id": 17}
    assert json.loads(groups.calls[0].request.content)["parent_id"] == 3
    assert json.loads(projects.calls[0].request.content) == payload


async def test_push_recovers_a_missing_merge_request_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    sha = "b" * 40
    owner = Project(id=uuid.uuid4(), gitlab_project_id=17, release_baseline_sha="a" * 40)
    event = WebhookEvent(project_id=owner.id, payload={"after": sha}, created_at=utcnow())
    client = AsyncMock(spec=GitLabClient)
    client.get_commit.return_value = {"id": sha}
    client.list_merge_requests.return_value = [{"iid": 9, "merge_commit_sha": sha}]
    session = AsyncMock()
    session.scalar.return_value = None
    merge = MergeRequest(project_id=owner.id, merged_commit_sha=sha)
    verify = AsyncMock(return_value=merge)
    monkeypatch.setattr(dev_webhooks.webhooks, "verify_merge_request", verify)

    found, status = await dev_webhooks.verified_push(session, client, owner, event)

    assert (found, status) == (merge, "PROCESSED")
    verify.assert_awaited_once_with(session, client, owner.id, 9)
