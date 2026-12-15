"""Phase 4: promotions, confirmations, approvals, the unique release and baseline guards.

GitLab is replaced by an in-memory fake and SSH activation by a stub that only runs the
pre-activation checks. These tests verify the platform's state machine, not a real GitLab,
SSH server or Docker host.
"""

import asyncio
import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.integrations.gitlab.client import GitLabClient, GitLabError, GitLabErrorKind
from app.models import (
    Approval,
    ApprovalStatus,
    Artifact,
    Deployment,
    DeploymentStatus,
    Environment,
    EnvironmentName,
    Iteration,
    IterationStatus,
    IterationType,
    IterationValidation,
    MergeRequest,
    OperationType,
    Project,
    ReleasedIteration,
    Server,
    TagStatus,
    Task,
    User,
    UserRole,
    WebhookEvent,
)
from app.models.base import utcnow
from app.services import dev_webhooks, promotion, release, task_queue
from app.services.pipeline_runner import PipelineLimits
from tests.conftest import ADMIN_PASSWORD, create_user, csrf, login

BASE = "https://gitlab.test.local"
BASELINE = "b" * 40
CANDIDATE = "c" * 40


# ---------------------------------------------------------------------------
# Unit checks (no database)
# ---------------------------------------------------------------------------


def make_approval(**overrides: Any) -> tuple[Approval, Deployment, Project, Environment, Iteration]:
    artifact = uuid.uuid4()
    iteration = Iteration(
        id=uuid.uuid4(),
        status=IterationStatus.ACCEPTANCE,
        candidate_revision=2,
        candidate_artifact_id=artifact,
    )
    deployment = Deployment(
        id=uuid.uuid4(),
        operation_type=OperationType.NORMAL,
        artifact_id=artifact,
        expected_commit_sha=CANDIDATE,
    )
    project = Project(release_baseline_sha=BASELINE, current_production_artifact_id=None)
    prod = Environment(name=EnvironmentName.PROD, current_artifact_id=None)
    approval = Approval(
        status=ApprovalStatus.APPROVED,
        artifact_id=artifact,
        expected_commit_sha=CANDIDATE,
        candidate_revision=2,
        production_baseline_sha=BASELINE,
        production_artifact_id=None,
        expires_at=utcnow() + timedelta(hours=1),
    )
    for key, value in overrides.items():
        setattr(approval, key, value)
    return approval, deployment, project, prod, iteration


def problem(*args: Any, **flags: bool) -> str | None:
    approval, deployment, project, prod, iteration = args
    return release.approval_problem(
        approval,
        deployment,
        project,
        prod,
        iteration,
        acceptance_valid=flags.get("acceptance_valid", True),
        require_approved=flags.get("require_approved", True),
    )


def test_approval_binds_candidate_and_production_baseline() -> None:
    assert problem(*make_approval()) is None
    assert problem(*make_approval(status=ApprovalStatus.PENDING)) == "生产审批尚未通过"
    assert problem(*make_approval(expires_at=utcnow() - timedelta(seconds=1))) == "生产审批已过期"
    assert problem(*make_approval(candidate_revision=1)) == "候选版本已变化"
    assert (
        problem(*make_approval(production_baseline_sha="d" * 40)) == "生产基线或实际运行版本已变化"
    )
    changed = make_approval()
    changed[3].current_artifact_id = uuid.uuid4()  # PROD now runs something else
    assert problem(*changed) == "生产基线或实际运行版本已变化"
    assert problem(*make_approval(), acceptance_valid=False) == "验收确认已失效"


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ({"detailed_merge_status": "mergeable"}, True),
        ({"detailed_merge_status": "not_approved"}, False),
        ({"detailed_merge_status": "mergeable", "draft": True}, False),
        ({"merge_status": "can_be_merged"}, True),
        ({"merge_status": "can_be_merged", "has_conflicts": True}, False),
    ],
)
def test_merge_only_when_gitlab_rules_allow(remote: dict[str, Any], expected: bool) -> None:
    assert promotion.mergeable(remote) is expected


def test_release_tag_name() -> None:
    assert release.tag_name("1.3.0") == "v1.3.0"
    assert release.tag_name("v2.0") == "v2.0"


@respx.mock
async def test_promotion_reuses_open_mr_after_create_conflict() -> None:
    client = GitLabClient(BASE, "fake-pat-fixture-0001")
    listing = respx.get(f"{BASE}/api/v4/projects/7/merge_requests").mock(
        side_effect=[
            httpx.Response(200, json=[]),
            httpx.Response(200, json=[{"iid": 4, "source_branch": "dev", "target_branch": "test"}]),
        ]
    )
    create = respx.post(f"{BASE}/api/v4/projects/7/merge_requests").mock(
        return_value=httpx.Response(409, json={"message": ["Another open MR exists"]})
    )
    found = await promotion.ensure_merge_request(client, 7, "dev", "test", None, "t")
    assert found["iid"] == 4
    assert listing.call_count == 2
    sent = json.loads(create.calls[0].request.content)
    assert sent["squash"] is False and sent["remove_source_branch"] is False


@respx.mock
async def test_merge_timeout_is_resolved_by_reading_gitlab() -> None:
    client = GitLabClient(BASE, "fake-pat-fixture-0001")
    respx.put(f"{BASE}/api/v4/projects/7/merge_requests/4/merge").mock(
        side_effect=httpx.ReadTimeout("slow")
    )
    state = respx.get(f"{BASE}/api/v4/projects/7/merge_requests/4").mock(
        return_value=httpx.Response(200, json={"iid": 4, "state": "merged"})
    )
    assert await promotion.merge(client, 7, 4, CANDIDATE) is True
    state.mock(return_value=httpx.Response(200, json={"iid": 4, "state": "opened"}))
    with pytest.raises(GitLabError) as exc:
        await promotion.merge(client, 7, 4, CANDIDATE)
    assert exc.value.kind == GitLabErrorKind.TIMEOUT


@respx.mock
async def test_same_tree_uses_direct_compare() -> None:
    client = GitLabClient(BASE, "fake-pat-fixture-0001")
    route = respx.get(f"{BASE}/api/v4/projects/7/repository/compare").mock(
        return_value=httpx.Response(200, json={"diffs": []})
    )
    assert await client.same_tree(7, BASELINE, CANDIDATE) is True
    assert route.calls[0].request.url.params["straight"] == "true"
    route.mock(return_value=httpx.Response(200, json={"diffs": [{"new_path": "a"}]}))
    assert await client.same_tree(7, BASELINE, CANDIDATE) is False
    assert await client.same_tree(7, BASELINE, BASELINE) is True


async def test_unregistered_environment_push_blocks_project() -> None:
    owner = Project(id=uuid.uuid4(), release_baseline_sha=BASELINE)
    event = WebhookEvent(payload={"ref": "refs/heads/master", "after": "e" * 40})
    session = AsyncMock()
    session.scalars.return_value = []
    assert await dev_webhooks.environment_push(session, owner, event) == "UNVERIFIED_PUSH"
    assert owner.blocked_reason == "master 分支出现未登记的变更，等待管理员协调"
    clean = Project(id=uuid.uuid4(), release_baseline_sha=BASELINE)
    baseline = WebhookEvent(payload={"ref": "refs/heads/test", "after": BASELINE})
    assert await dev_webhooks.environment_push(session, clean, baseline) == "PROCESSED"
    assert clean.blocked_reason is None


async def test_promotion_merge_requires_registered_request() -> None:
    owner = Project(id=uuid.uuid4())
    session = AsyncMock()
    session.get.return_value = None
    stray = MergeRequest(status="merged", target_branch="master", merged_commit_sha=CANDIDATE)
    assert await dev_webhooks.promotion_merge(session, owner, stray) == "UNREGISTERED_MR"
    assert owner.readiness_status == "BLOCKED"


# ---------------------------------------------------------------------------
# Database flow (real MySQL, fake GitLab, stubbed SSH activation)
# ---------------------------------------------------------------------------


class FakeGitLab:
    def __init__(self) -> None:
        self.heads = {"dev": CANDIDATE, "test": BASELINE, "uat": BASELINE, "master": BASELINE}
        self.order = {BASELINE: 0, CANDIDATE: 1}
        self.mrs: dict[int, dict[str, Any]] = {}
        self.tags: dict[str, str] = {}
        self.closed: list[int] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for name in (
            "get_project",
            "list_branches",
            "list_protected_branches",
            "merge_base",
            "list_merge_requests",
            "create_merge_request",
            "get_merge_request",
            "merge",
            "get_commit",
            "close_merge_request",
            "get_tag",
            "create_tag",
        ):
            method = getattr(self, name)

            async def call(_client: GitLabClient, *args: Any, _m: Any = method, **kw: Any) -> Any:
                return await _m(*args, **kw)

            monkeypatch.setattr(GitLabClient, name, call)

    async def get_project(self, _project: Any) -> dict[str, Any]:
        return {"builds_access_level": "disabled", "merge_method": "ff"}

    async def list_branches(self, _project: int) -> list[dict[str, Any]]:
        return [
            {"name": name, "protected": True, "commit": {"id": head}}
            for name, head in self.heads.items()
        ]

    async def list_protected_branches(self, _project: int) -> list[dict[str, Any]]:
        return [
            {"name": name, "allow_force_push": False, "push_access_levels": [{"access_level": 0}]}
            for name in self.heads
        ]

    async def merge_base(self, _project: int, first: str, second: str) -> str | None:
        if first not in self.order or second not in self.order:
            return None
        return min(first, second, key=self.order.__getitem__)

    async def list_merge_requests(self, _project: int, **filters: Any) -> list[dict[str, Any]]:
        return [
            mr
            for mr in self.mrs.values()
            if mr["state"] == filters.get("state", mr["state"])
            and mr["source_branch"] == filters.get("source_branch", mr["source_branch"])
            and mr["target_branch"] == filters.get("target_branch", mr["target_branch"])
        ]

    async def create_merge_request(
        self, _project: int, source: str, target: str, _title: str
    ) -> dict[str, Any]:
        iid = len(self.mrs) + 1
        self.mrs[iid] = {
            "iid": iid,
            "source_branch": source,
            "target_branch": target,
            "state": "opened",
            "sha": self.heads[source],
            "detailed_merge_status": "mergeable",
        }
        return dict(self.mrs[iid])

    async def get_merge_request(self, _project: int, iid: int) -> dict[str, Any]:
        return dict(self.mrs[iid])

    async def merge(self, _project: int, iid: int, sha: str) -> dict[str, Any]:
        mr = self.mrs[iid]
        if mr["sha"] != sha:
            raise GitLabError(GitLabErrorKind.CONFLICT, 409)
        self.heads[mr["target_branch"]] = sha
        mr["state"] = "merged"
        return dict(mr)

    async def get_commit(self, _project: int, ref: str) -> dict[str, Any]:
        return {"id": self.heads.get(ref, ref)}

    async def close_merge_request(self, _project: int, iid: int) -> dict[str, Any]:
        self.closed.append(iid)
        self.mrs[iid]["state"] = "closed"
        return dict(self.mrs[iid])

    async def get_tag(self, _project: int, name: str) -> dict[str, Any] | None:
        return {"commit": {"id": self.tags[name]}} if name in self.tags else None

    async def create_tag(self, _project: int, name: str, sha: str) -> dict[str, Any]:
        self.tags[name] = sha
        return {"name": name}


@pytest.fixture
def gitlab(monkeypatch: pytest.MonkeyPatch) -> FakeGitLab:
    fake = FakeGitLab()
    fake.install(monkeypatch)
    monkeypatch.setattr(release.dev_deploy, "healthy", AsyncMock(return_value=True))

    async def activate(*args: Any) -> None:
        await args[8]()  # before_activate: the platform's last checks before switching

    monkeypatch.setattr(promotion.dev_deploy, "deploy", activate)
    monkeypatch.setattr(promotion, "credentials", lambda *_: ("fixture-key", None))
    return fake


async def seed(db: Any) -> tuple[uuid.UUID, uuid.UUID]:
    async with db() as session:
        admin = await session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None
        project = Project(
            id=uuid.uuid4(),
            gitlab_project_id=42,
            repository_url=f"{BASE}/team/app.git",
            name="App",
            project_type="STATIC",
            build_config={"image": "node:22", "build_command": "true", "artifact_path": "dist"},
            readiness_status="READY",
            release_baseline_sha=BASELINE,
            current_production_commit_sha=BASELINE,
            gitlab_hook_id=1,
        )
        server = Server(
            name="target",
            host="203.0.113.10",
            port=22,
            username="deploy",
            encrypted_private_key="unused",
            host_key_fingerprint="SHA256:" + "A" * 43,
        )
        session.add_all([project, server])
        await session.flush()
        environments = {}
        for name, branch in (("DEV", "dev"), ("TEST", "test"), ("UAT", "uat"), ("PROD", "master")):
            environments[name] = Environment(
                project_id=project.id,
                name=EnvironmentName(name),
                branch_name=branch,
                server_id=server.id,
                deploy_path=f"/opt/apps/app/{branch}",
                runtime_config={"adapter": "STATIC"},
                health_url=f"https://{branch}.app.test/health",
            )
        session.add_all(environments.values())
        iteration = Iteration(
            id=uuid.uuid4(),
            project_id=project.id,
            name="1.0.0",
            version="1.0.0",
            type=IterationType.NORMAL,
            created_by=admin.id,
            base_commit_sha=BASELINE,
        )
        session.add(iteration)
        await session.flush()
        artifact = Artifact(
            project_id=project.id,
            iteration_id=iteration.id,
            build_input_hash="f" * 64,
            commit_sha=CANDIDATE,
            git_tree_sha="1" * 40,
            sha256="2" * 64,
            size=10,
            manifest={},
        )
        session.add(artifact)
        await session.flush()
        environments["DEV"].current_artifact_id = artifact.id
        environments["DEV"].current_commit_sha = CANDIDATE
        project.active_iteration_id = iteration.id
        await session.commit()
        return project.id, iteration.id


async def work(app: Any, tmp_path: Path) -> None:
    """Drive the Worker in-process until no runnable task remains."""
    factory = app.state.sessionmaker
    settings = app.state.settings.model_copy(update={"log_root": str(tmp_path)})
    limits = PipelineLimits(asyncio.Semaphore(1), asyncio.Semaphore(1), asyncio.Semaphore(1))
    for _ in range(10):
        async with factory() as session:
            ids = list(
                await session.scalars(
                    select(Task.id)
                    .where(Task.status.in_(("PENDING", "QUEUED")))
                    .order_by(Task.created_at)
                )
            )
        if not ids:
            return
        for task_id in ids:
            async with factory() as session:
                owned = await task_queue.claim(session, task_id)
            if owned is not None:
                await promotion.run(factory, settings, owned, limits)
    raise AssertionError("tasks did not settle")


async def iteration_state(client: httpx.AsyncClient, iteration_id: uuid.UUID) -> dict[str, Any]:
    response = await client.get(f"/api/v1/iterations/{iteration_id}")
    assert response.status_code == 200, response.text
    return dict(response.json())


async def reach_testing(
    client: httpx.AsyncClient, app: Any, db: Any, tmp_path: Path
) -> tuple[uuid.UUID, uuid.UUID]:
    headers = csrf(client)
    saved = await client.put(
        "/api/v1/settings/gitlab", headers=headers, json={"token": "fake-pat-fixture-0001"}
    )
    assert saved.status_code == 200
    project_id, iteration_id = await seed(db)
    done = await client.post(
        f"/api/v1/iterations/{iteration_id}/complete-development", headers=headers
    )
    assert done.status_code == 202, done.text
    assert done.json()["iteration_status"] == "WAITING_TEST"
    assert done.json()["candidate_revision"] == 1
    again = await client.post(
        f"/api/v1/iterations/{iteration_id}/complete-development", headers=headers
    )
    assert again.json()["deployment_id"] == done.json()["deployment_id"]
    await work(app, tmp_path)
    assert (await iteration_state(client, iteration_id))["status"] == "TESTING"
    return project_id, iteration_id


async def test_full_release_reuses_one_artifact_and_locks_iteration(
    admin_client: httpx.AsyncClient,
    make_client: Any,
    app: Any,
    db: Any,
    gitlab: FakeGitLab,
    tmp_path: Path,
) -> None:
    headers = csrf(admin_client)
    project_id, iteration_id = await reach_testing(admin_client, app, db, tmp_path)
    assert gitlab.heads["test"] == CANDIDATE
    state = await iteration_state(admin_client, iteration_id)
    assert "pass_test" in state["allowed_actions"]

    assert (
        await admin_client.post(f"/api/v1/iterations/{iteration_id}/pass-test", headers=headers)
    ).status_code == 202
    await work(app, tmp_path)
    assert (await iteration_state(admin_client, iteration_id))["status"] == "ACCEPTANCE"
    early = await admin_client.post(
        f"/api/v1/iterations/{iteration_id}/request-release", headers=headers
    )
    assert early.status_code == 409  # acceptance not confirmed yet
    assert (
        await admin_client.post(
            f"/api/v1/iterations/{iteration_id}/pass-acceptance", headers=headers
        )
    ).status_code == 200
    requested = await admin_client.post(
        f"/api/v1/iterations/{iteration_id}/request-release", headers=headers
    )
    assert requested.status_code == 202, requested.text
    deployment = requested.json()
    assert deployment["status"] == "AWAITING_APPROVAL"
    assert gitlab.heads["master"] == BASELINE  # nothing reaches master before approval

    own = await admin_client.post(
        f"/api/v1/deployments/{deployment['id']}/approve", headers=headers
    )
    assert own.status_code == 403
    assert own.json()["code"] == "SELF_APPROVAL_FORBIDDEN"
    await create_user(db, "approver", ADMIN_PASSWORD, UserRole.ADMIN)
    approver = make_client()
    assert (await login(approver, "approver", ADMIN_PASSWORD)).status_code == 200
    approved = await approver.post(
        f"/api/v1/deployments/{deployment['id']}/approve", headers=csrf(approver)
    )
    assert approved.status_code == 202, approved.text
    await work(app, tmp_path)

    final = await iteration_state(admin_client, iteration_id)
    assert final["status"] == "RELEASED"
    assert final["allowed_actions"] == ["create_fix"]
    assert {stage["current_commit_sha"] for stage in final["stages"]} == {CANDIDATE}
    assert len({stage["current_artifact_id"] for stage in final["stages"]}) == 1
    async with db() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        assert project.active_iteration_id is None
        assert project.blocked_reason is None
        assert project.current_production_commit_sha == CANDIDATE
        assert project.release_baseline_sha == CANDIDATE
        assert await session.scalar(select(func.count()).select_from(ReleasedIteration)) == 1
    again = await admin_client.post(
        f"/api/v1/iterations/{iteration_id}/complete-development", headers=headers
    )
    assert again.status_code == 409

    settings = app.state.settings.model_copy(update={"log_root": str(tmp_path)})
    await promotion.create_pending_tags(app.state.sessionmaker, settings)
    assert gitlab.tags == {"v1.0.0": CANDIDATE}
    async with db() as session:
        fact = await session.scalar(select(ReleasedIteration))
        assert fact is not None and fact.tag_status == TagStatus.CREATED


async def test_rejecting_test_invalidates_candidate_and_queued_promotion(
    admin_client: httpx.AsyncClient, app: Any, db: Any, gitlab: FakeGitLab, tmp_path: Path
) -> None:
    headers = csrf(admin_client)
    _, iteration_id = await reach_testing(admin_client, app, db, tmp_path)
    passed = await admin_client.post(
        f"/api/v1/iterations/{iteration_id}/pass-test", headers=headers
    )
    assert passed.status_code == 202
    uat_request = passed.json()["deployment_id"]
    rejected = await admin_client.post(
        f"/api/v1/iterations/{iteration_id}/reject-test",
        headers=headers,
        json={"reason": "登录页回归失败"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["iteration_status"] == "DEVELOPING"
    async with db() as session:
        request = await session.get(Deployment, uuid.UUID(uat_request))
        assert request is not None and request.status == DeploymentStatus.SUPERSEDED
        queued = await session.scalar(
            select(Task).where(Task.deployment_id == request.id).order_by(Task.created_at)
        )
        assert queued is not None and queued.status == "CANCELED"
        valid = await session.scalar(
            select(func.count())
            .select_from(IterationValidation)
            .where(
                IterationValidation.iteration_id == iteration_id,
                IterationValidation.invalidated_at.is_(None),
                IterationValidation.result == "PASSED",
            )
        )
        assert valid == 0
    stale = await admin_client.post(f"/api/v1/iterations/{iteration_id}/pass-test", headers=headers)
    assert stale.status_code == 409
    await work(app, tmp_path)
    assert gitlab.heads["uat"] == BASELINE  # the canceled promotion never merged
    refrozen = await admin_client.post(
        f"/api/v1/iterations/{iteration_id}/complete-development", headers=headers
    )
    assert refrozen.status_code == 202
    assert refrozen.json()["candidate_revision"] == 2


async def test_viewer_cannot_confirm_and_unknown_master_push_blocks(
    admin_client: httpx.AsyncClient, make_client: Any, app: Any, db: Any, gitlab: FakeGitLab
) -> None:
    project_id, iteration_id = await seed(db)
    await create_user(db, "viewer", ADMIN_PASSWORD, UserRole.VIEWER)
    viewer = make_client()
    assert (await login(viewer, "viewer", ADMIN_PASSWORD)).status_code == 200
    denied = await viewer.post(
        f"/api/v1/iterations/{iteration_id}/complete-development", headers=csrf(viewer)
    )
    assert denied.status_code == 403
    async with db() as session:
        event = WebhookEvent(
            project_id=project_id,
            dedupe_key="d" * 64,
            kind="push",
            payload={"ref": "refs/heads/master", "before": BASELINE, "after": "e" * 40},
        )
        session.add(event)
        await session.commit()
        await dev_webhooks.process_environment_event(session, event, None)
    async with db() as session:
        project = await session.get(Project, project_id)
        stored = await session.get(WebhookEvent, event.id)
        assert project is not None and project.readiness_status == "BLOCKED"
        assert stored is not None and stored.status == "UNVERIFIED_PUSH"
    blocked = await admin_client.post(
        f"/api/v1/iterations/{iteration_id}/complete-development", headers=csrf(admin_client)
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "PROJECT_BLOCKED"
