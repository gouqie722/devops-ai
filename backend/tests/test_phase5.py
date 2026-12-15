"""Phase 5: per-language build templates, the PYTHON release preparation step, and the
read-only approval / environment-history endpoints used by the frontend.

Build templates and the prepare script are checked as text only; no Docker build, Maven,
Gradle, SSH deployment or target-host venv creation is executed here.
"""

import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest

from app.integrations.dev_deploy import prepare_command
from app.main import create_app
from app.models import Approval, ApprovalStatus, User, UserRole
from app.models.base import utcnow
from app.schemas.delivery import RuntimeConfig
from app.services.approvals import approval_actions
from app.services.repository import recommend_build
from tests.conftest import ROOT_DIR, make_settings


def tree(*names: str) -> list[dict[str, Any]]:
    return [{"name": name, "type": "blob"} for name in names]


@pytest.mark.parametrize(
    ("names", "kind", "artifact", "fragments"),
    [
        (
            ("package.json", "package-lock.json", "vite.config.ts"),
            "STATIC",
            "dist",
            ("npm ci", "npm run build"),
        ),
        (
            ("package.json", "package-lock.json", "server.js"),
            "NODE",
            ".",
            ("npm ci", "npm prune --omit=dev", "rm -rf node_modules/.bin"),
        ),
        (("package.json", "server.js"), "NODE", ".", ("npm install", "npm prune --omit=dev")),
        (
            ("requirements.txt", "app.py"),
            "PYTHON",
            ".",
            ("--wheel-dir wheelhouse -r requirements.txt", "compileall"),
        ),
        (("pyproject.toml",), "PYTHON", ".", ("--wheel-dir wheelhouse .", "compileall")),
        (("pom.xml",), "JAVA", "devops-dist", ("mvn -B package", "devops-dist/app.jar")),
        (
            ("build.gradle.kts",),
            "JAVA",
            "devops-dist",
            ("gradle --no-daemon build", "-plain.jar", "devops-dist/app.jar"),
        ),
        (("index.html",), "STATIC", ".", ("test -f index.html",)),
    ],
)
def test_recommend_build_templates(
    names: tuple[str, ...], kind: str, artifact: str, fragments: tuple[str, ...]
) -> None:
    project_type, config = recommend_build(tree(*names))
    assert project_type == kind
    assert config is not None
    assert config.artifact_path == artifact
    commands = f"{config.install_command or ''}\n{config.build_command}"
    for fragment in fragments:
        assert fragment in commands


def test_recommend_build_unknown_repository() -> None:
    assert recommend_build(tree("README.md")) == (None, None)
    assert recommend_build([{"name": "package.json", "type": "tree"}]) == (None, None)


@pytest.mark.parametrize(
    ("directory", "kind"),
    [("react-dev", "STATIC"), ("python", "PYTHON"), ("node", "NODE"), ("java", "JAVA")],
)
def test_example_projects_are_recognized(directory: str, kind: str) -> None:
    root = ROOT_DIR / "examples" / directory
    if not root.is_dir():
        pytest.skip(f"examples/{directory} 不存在")
    names = [entry.name for entry in root.iterdir() if entry.is_file()]
    assert recommend_build(tree(*names))[0] == kind


def test_prepare_command_only_for_python() -> None:
    release = "/opt/apps/my app/releases/" + str(uuid.uuid4())
    script = prepare_command(RuntimeConfig(adapter="PYTHON", port=8101), release)
    assert script is not None
    assert "python3 -m venv" in script
    assert "--no-index" in script
    assert ".devops-prepared" in script
    assert f"'{release}/.venv'" in script
    assert f"'{release}/wheelhouse'/*.whl" in script
    for adapter in ("STATIC", "NODE", "JAVA"):
        assert prepare_command(RuntimeConfig.model_validate({"adapter": adapter}), release) is None


def user(role: UserRole) -> User:
    return User(id=uuid.uuid4(), username=f"u-{role.value.lower()}", role=role)


def pending(requested_by: uuid.UUID, status: ApprovalStatus = ApprovalStatus.PENDING) -> Approval:
    return Approval(
        id=uuid.uuid4(),
        requested_by=requested_by,
        status=status,
        expires_at=utcnow() + timedelta(hours=1),
    )


def test_approval_actions_separate_applicant_and_approver() -> None:
    applicant, other, developer = (
        user(UserRole.ADMIN),
        user(UserRole.ADMIN),
        user(UserRole.DEVELOPER),
    )
    approval = pending(applicant.id)
    assert approval_actions(approval, applicant) == []
    assert approval_actions(approval, other) == ["approve", "reject"]
    assert approval_actions(approval, developer) == []
    for status in (ApprovalStatus.APPROVED, ApprovalStatus.REJECTED, ApprovalStatus.INVALIDATED):
        assert approval_actions(pending(applicant.id, status), other) == []


def test_phase5_routes_registered() -> None:
    paths = create_app(make_settings()).openapi()["paths"]
    assert "get" in paths["/api/v1/approvals"]
    assert "get" in paths["/api/v1/environments/{environment_id}/deployments"]


async def test_phase5_read_endpoints(admin_client: httpx.AsyncClient) -> None:
    response = await admin_client.get("/api/v1/approvals")
    assert response.status_code == 200, response.text
    assert response.json() == []
    missing = await admin_client.get(f"/api/v1/environments/{uuid.uuid4()}/deployments")
    assert missing.status_code == 404, missing.text
