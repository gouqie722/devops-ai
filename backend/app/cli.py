"""Administrative commands.

Usage:
    python -m app.cli create-admin --username <name> [--password-stdin]
"""

import argparse
import asyncio
import getpass
import sys
import uuid

from pydantic import ValidationError

from app.core.config import ConfigError, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.core.encryption import CredentialCipher
from app.core.errors import AppError
from app.models import AuditSource, UserRole
from app.schemas.user import UserCreate
from app.services import gitlab_settings, repository, webhooks
from app.services import user as user_service


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Password: ")
    second = getpass.getpass("Repeat password: ")
    if first != second:
        raise SystemExit("error: passwords do not match")
    return first


async def _create_admin(data: UserCreate) -> None:
    engine = create_engine(get_settings())
    try:
        async with create_sessionmaker(engine)() as session:
            user = await user_service.create_user(
                session, data, actor=None, source=AuditSource.SYSTEM
            )
        print(f"created admin user {user.username} ({user.id})")
    finally:
        await engine.dispose()


def create_admin(args: argparse.Namespace) -> int:
    get_settings()  # fail on missing configuration before prompting for a password
    password = _read_password(args.password_stdin)
    try:
        data = UserCreate(username=args.username, password=password, role=UserRole.ADMIN)
    except ValidationError as exc:
        for err in exc.errors(include_input=False, include_url=False):
            field = ".".join(str(p) for p in err["loc"])
            print(f"error: {field}: {err['msg']}", file=sys.stderr)
        return 2
    try:
        asyncio.run(_create_admin(data))
    except AppError as exc:
        print(f"error: {exc.code}: {exc.message}", file=sys.stderr)
        return 1
    return 0


async def _reconcile_mrs(project_id: uuid.UUID) -> int:
    settings = get_settings()
    engine = create_engine(settings)
    try:
        async with create_sessionmaker(engine)() as session:
            client = await gitlab_settings.saved_client(
                session,
                gitlab_settings.GitLabContext(
                    settings.gitlab_base_url,
                    CredentialCipher(settings.encryption_key_bytes),
                ),
            )
            async with repository.gitlab_errors():
                return await webhooks.reconcile_pending_merge_requests(session, client, project_id)
    finally:
        await engine.dispose()


def reconcile_mrs(args: argparse.Namespace) -> int:
    try:
        count = asyncio.run(_reconcile_mrs(args.project_id))
    except AppError as exc:
        print(f"error: {exc.code}: {exc.message}", file=sys.stderr)
        return 1
    print(f"Checked {count} webhook events or pending merge requests")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p_admin = sub.add_parser("create-admin", help="create an ADMIN user")
    p_admin.add_argument("--username", required=True)
    p_admin.add_argument(
        "--password-stdin", action="store_true", help="read the password from the first stdin line"
    )
    p_admin.set_defaults(func=create_admin)
    p_reconcile = sub.add_parser(
        "reconcile-mrs", help="verify a project's pending GitLab MR records"
    )
    p_reconcile.add_argument("project_id", type=uuid.UUID)
    p_reconcile.set_defaults(func=reconcile_mrs)
    args = parser.parse_args(argv)
    try:
        result: int = args.func(args)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return result


if __name__ == "__main__":
    sys.exit(main())
