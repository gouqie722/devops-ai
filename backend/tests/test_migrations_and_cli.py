import os
import subprocess
import sys
from typing import Any

from sqlalchemy import select, text

from app.models import AuditLog, User, UserRole
from tests.conftest import BACKEND_DIR, TEST_ENV, run_alembic

PHASE1_TABLES = {"users", "projects", "project_members", "gitlab_settings", "audit_logs"}


async def _tables(app: Any) -> set[str]:
    async with app.state.engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()")
        )
        return {r[0] for r in rows}


async def test_alembic_downgrade_and_upgrade_roundtrip(app: Any, db: Any) -> None:
    await app.state.engine.dispose()  # release pooled connections before DDL
    down = run_alembic("downgrade", "base")
    assert down.returncode == 0, down.stderr
    assert not (await _tables(app)) & PHASE1_TABLES

    up = run_alembic("upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert PHASE1_TABLES <= await _tables(app)

    # Models and migration are in sync.
    check = run_alembic("check")
    assert check.returncode == 0, check.stdout + check.stderr


def _cli(*args: str, stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "app.cli", *args],
        cwd=BACKEND_DIR,
        env={**os.environ, **TEST_ENV},
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


async def test_cli_create_admin(db: Any) -> None:
    password = "cli-admin-password-1"
    result = _cli(
        "create-admin", "--username", "root-admin", "--password-stdin", stdin=password + "\n"
    )
    assert result.returncode == 0, result.stderr
    assert password not in result.stdout + result.stderr

    async with db() as session:
        user = await session.scalar(select(User).where(User.username == "root-admin"))
        assert user is not None
        assert user.role == UserRole.ADMIN
        assert user.password_hash.startswith("$argon2id$")
        log = await session.scalar(select(AuditLog).where(AuditLog.action == "user.create"))
        assert log is not None
        assert log.source == "SYSTEM"

    again = _cli("create-admin", "--username", "ROOT-admin", "--password-stdin", stdin=password)
    assert again.returncode == 1
    assert "USERNAME_EXISTS" in again.stderr

    short = _cli("create-admin", "--username", "other", "--password-stdin", stdin="short\n")
    assert short.returncode == 2
    assert "password" in short.stderr
