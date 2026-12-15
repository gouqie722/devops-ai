"""Shared fixtures.

Database tests run against a real MySQL database given by ``TEST_DATABASE_URL``
(environment or the repository ``.env``). They are skipped with an explicit reason when it
is not configured or not reachable. Redis uses ``TEST_REDIS_URL`` / ``REDIS_URL``.

The database may be shared with other systems (and with local development). Tests only
touch this platform's tables: ``alembic downgrade base`` drops just the tables created by
our migrations (version table ``devops_ai_alembic_version``) and each test empties only
``PLATFORM_TABLES`` with ``DELETE``. Afterwards, restore the development data with
``scripts/restore-dev-db.ps1``.
"""

import base64
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from dotenv import dotenv_values

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent

_file_env = (
    {k: v for k, v in dotenv_values(ROOT_DIR / ".env").items() if v is not None}
    if (ROOT_DIR / ".env").exists()
    else {}
)


def _env(name: str) -> str | None:
    return os.environ.get(name) or _file_env.get(name)


TEST_DATABASE_URL = _env("TEST_DATABASE_URL")
TEST_REDIS_URL = _env("TEST_REDIS_URL") or _env("REDIS_URL") or "redis://127.0.0.1:6379/15"
TEST_GITLAB_URL = "https://gitlab.test.local"
UNREACHABLE_DB_URL = "mysql+asyncmy://nobody:nothing@127.0.0.1:1/none?charset=utf8mb4"
UNREACHABLE_REDIS_URL = "redis://127.0.0.1:1/0"

# Environment for the process (and subprocesses such as alembic / CLI). Explicit values win
# over the developer .env, so tests never touch the development database.
TEST_ENV = {
    "APP_ENV": "test",
    "DATABASE_URL": TEST_DATABASE_URL or UNREACHABLE_DB_URL,
    "REDIS_URL": TEST_REDIS_URL,
    "APP_SECRET_KEY": "test-app-secret-key-0123456789abcdefghijklmnop",
    "CREDENTIAL_ENCRYPTION_KEY": base64.urlsafe_b64encode(bytes(range(32))).decode(),
    "GITLAB_BASE_URL": TEST_GITLAB_URL,
    "PUBLIC_BASE_URL": "http://testserver",
}
os.environ.update(TEST_ENV)

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import UserRole  # noqa: E402
from app.schemas.user import UserCreate  # noqa: E402
from app.services import user as user_service  # noqa: E402

# Children before parents so DELETE never violates a foreign key.
PLATFORM_TABLES = (
    "servers",
    "audit_logs",
    "gitlab_settings",
    "project_members",
    "projects",
    "users",
)


def make_settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


def run_alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env={**os.environ, **TEST_ENV},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.fixture(scope="session")
def migrated_db() -> str:
    if os.environ.get("SKIP_DATABASE_TESTS") == "1":
        pytest.skip("SKIP_DATABASE_TESTS=1: 跳过会修改 MySQL 表或数据的测试")
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL 未配置：跳过需要真实 MySQL 的测试")
    down = run_alembic("downgrade", "base")
    if down.returncode != 0:
        pytest.skip(f"MySQL 测试库不可用：{down.stderr.strip().splitlines()[-1:]}")
    up = run_alembic("upgrade", "head")
    assert up.returncode == 0, up.stderr
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
async def app(migrated_db: str) -> AsyncIterator[Any]:
    application = create_app(make_settings())
    yield application
    await application.state.redis.aclose()
    await application.state.engine.dispose()


@pytest.fixture
async def db(app: Any) -> AsyncIterator[Any]:
    """Empty this platform's tables before each test and yield the session factory."""
    from sqlalchemy import text

    async with app.state.engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE projects SET active_iteration_id = NULL, "
                "current_production_artifact_id = NULL"
            )
        )
        await conn.execute(text("UPDATE environments SET current_artifact_id = NULL"))
        await conn.execute(
            text("UPDATE iterations SET candidate_artifact_id = NULL, released_artifact_id = NULL")
        )
        for table in (
            "released_iterations",
            "approvals",
            "iteration_validations",
            "deployment_attempts",
            "builds",
            "outbox_events",
            "merge_requests",
            "tasks",
            "deployments",
            "artifacts",
            "webhook_events",
            "environments",
        ):
            await conn.execute(text(f"DELETE FROM `{table}`"))  # noqa: S608 - fixed names
        # FIX rows reference their original release through a restrictive self FK.
        while (
            await conn.execute(
                text(
                    "DELETE FROM iterations WHERE type = 'FIX' AND id NOT IN "
                    "(SELECT source_iteration_id FROM (SELECT DISTINCT source_iteration_id "
                    "FROM iterations WHERE source_iteration_id IS NOT NULL) AS sources)"
                )
            )
        ).rowcount:
            pass
        await conn.execute(text("DELETE FROM iterations"))
        for table in PLATFORM_TABLES:
            await conn.execute(text(f"DELETE FROM `{table}`"))  # noqa: S608 - fixed names
    yield app.state.sessionmaker


@pytest.fixture
async def client(app: Any, db: Any) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture
async def make_client(app: Any, db: Any) -> AsyncIterator[Any]:
    """Factory for additional independent clients (separate cookie jars)."""
    clients: list[httpx.AsyncClient] = []

    def factory() -> httpx.AsyncClient:
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
        clients.append(c)
        return c

    yield factory
    for c in clients:
        await c.aclose()


async def create_user(
    sessionmaker: Any, username: str, password: str, role: UserRole = UserRole.ADMIN
) -> Any:
    async with sessionmaker() as session:
        return await user_service.create_user(
            session, UserCreate(username=username, password=password, role=role), actor=None
        )


async def login(client: httpx.AsyncClient, username: str, password: str) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("devops_csrf") or ""}


ADMIN_PASSWORD = "admin-password-1"
USER_PASSWORD = "user-password-1"


@pytest.fixture
async def admin_client(client: httpx.AsyncClient, db: Any) -> httpx.AsyncClient:
    await create_user(db, "admin", ADMIN_PASSWORD, UserRole.ADMIN)
    response = await login(client, "admin", ADMIN_PASSWORD)
    assert response.status_code == 200, response.text
    return client
