import uuid
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import CredentialCipher, DecryptionError
from app.core.errors import AppError, Conflict, NotFound
from app.integrations import ssh
from app.models import AuditResult, Environment, Server, User, UserRole
from app.schemas.common import Page, PageParams
from app.schemas.delivery import EnvironmentUpdate, ServerIn, ServerOut
from app.services import audit, authorization, project


async def list_servers(session: AsyncSession, actor: User, page: PageParams) -> Page[ServerOut]:
    authorization.ensure_role(actor, UserRole.ADMIN)
    total = await session.scalar(select(func.count()).select_from(Server))
    rows = await session.scalars(
        select(Server).order_by(Server.name, Server.id).offset(page.offset).limit(page.page_size)
    )
    return Page(
        items=[ServerOut.model_validate(row) for row in rows],
        total=total or 0,
        page=page.page,
        page_size=page.page_size,
    )


def _server_purpose(server_id: uuid.UUID, field: bytes) -> bytes:
    return b"servers." + field + b":" + server_id.bytes


async def save_server(
    session: AsyncSession,
    actor: User,
    cipher: CredentialCipher,
    body: ServerIn,
    server_id: uuid.UUID | None = None,
) -> Server:
    authorization.ensure_role(actor, UserRole.ADMIN)
    if server_id is None:
        server = Server(id=uuid.uuid4())
        session.add(server)
    else:
        found = await session.get(Server, server_id, with_for_update=True)
        if found is None:
            raise NotFound("服务器不存在")
        server = found
    if body.private_key:
        value = body.private_key.get_secret_value()
        passphrase = body.passphrase.get_secret_value() if body.passphrase else None
        ssh.read_key(value, passphrase)
        server.encrypted_private_key = cipher.encrypt(
            value, purpose=_server_purpose(server.id, b"key")
        )
        server.encrypted_passphrase = (
            cipher.encrypt(passphrase, purpose=_server_purpose(server.id, b"passphrase"))
            if passphrase
            else None
        )
    elif server_id is None or body.passphrase is not None:
        raise AppError(422, "SSH_KEY_REQUIRED", "新增服务器或更换口令时须提供私钥")
    server.name = body.name
    server.host = body.host
    server.port = body.port
    server.username = body.username
    server.host_key_fingerprint = body.host_key_fingerprint
    audit.record(
        session,
        action="server.create" if server_id is None else "server.update",
        resource_type="server",
        resource_id=str(server.id),
        actor_user_id=actor.id,
        result=AuditResult.SUCCESS,
    )
    await session.commit()
    return server


async def test_server(
    session: AsyncSession,
    actor: User,
    cipher: CredentialCipher,
    server_id: uuid.UUID,
) -> None:
    authorization.ensure_role(actor, UserRole.ADMIN)
    server = await session.get(Server, server_id)
    if server is None:
        raise NotFound("服务器不存在")
    await session.commit()
    result = AuditResult.FAILURE
    try:
        try:
            value = cipher.decrypt(
                server.encrypted_private_key, purpose=_server_purpose(server.id, b"key")
            )
            passphrase = (
                cipher.decrypt(
                    server.encrypted_passphrase, purpose=_server_purpose(server.id, b"passphrase")
                )
                if server.encrypted_passphrase
                else None
            )
        except DecryptionError:
            raise Conflict("SSH_CREDENTIAL_UNAVAILABLE", "已保存的 SSH 凭据无法解密") from None
        key = ssh.read_key(value, passphrase)
        await ssh.check_connection(
            server.host, server.port, server.username, key, server.host_key_fingerprint
        )
        result = AuditResult.SUCCESS
    finally:
        audit.record(
            session,
            action="server.test",
            resource_type="server",
            resource_id=str(server.id),
            actor_user_id=actor.id,
            result=result,
        )
        await session.commit()


async def update_environment(
    session: AsyncSession,
    actor: User,
    environment_id: uuid.UUID,
    body: EnvironmentUpdate,
) -> Environment:
    authorization.ensure_role(actor, UserRole.ADMIN)
    environment = await session.get(Environment, environment_id)
    if environment is None:
        raise NotFound("环境不存在")
    owner = await project.lock_project(session, environment.project_id)
    server = await session.get(Server, body.server_id, with_for_update=True)
    if server is None:
        raise NotFound("服务器不存在")
    path = PurePosixPath(body.deploy_path)
    if (
        not path.is_absolute()
        or path == PurePosixPath("/")
        or body.deploy_path.startswith("//")
        or ".." in path.parts
        or any(char in body.deploy_path for char in ("\\", chr(0)))
    ):
        raise AppError(422, "INVALID_DEPLOY_PATH", "应用根目录须为具体的 POSIX 绝对路径")
    try:
        url = urlsplit(body.health_url)
        _ = url.port
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.fragment
        ):
            raise ValueError
    except ValueError:
        raise AppError(422, "INVALID_HEALTH_URL", "健康检查地址须为有效的 HTTP(S) URL") from None

    config = body.runtime_config
    if config.adapter != "STATIC" and not all(
        (config.entrypoint, config.port, config.service_name)
    ):
        raise AppError(
            422, "INCOMPLETE_RUNTIME_CONFIG", "动态应用须配置运行入口、端口和 systemd 服务"
        )

    await session.refresh(environment)
    existing = await session.scalars(
        select(Environment)
        .join(Server)
        .where(Server.host == server.host, Environment.id != environment_id)
    )
    for other in existing:
        if other.deploy_path and (
            path.is_relative_to(other.deploy_path)
            or PurePosixPath(other.deploy_path).is_relative_to(path)
        ):
            raise Conflict("ENVIRONMENT_PATH_CONFLICT", "同一主机的环境部署目录不能重叠")
        runtime = other.runtime_config or {}
        if (config.port is not None and config.port == runtime.get("port")) or (
            config.service_name and config.service_name == runtime.get("service_name")
        ):
            raise Conflict("ENVIRONMENT_RUNTIME_CONFLICT", "同一主机的环境端口和服务名称必须独立")

    environment.server_id = server.id
    environment.deploy_path = str(path)
    environment.health_url = body.health_url
    environment.runtime_config = config.model_dump()
    project.refresh_readiness(owner, await project.list_environments(session, owner.id))
    project.record_change(
        session, actor, owner, "environment.update", environment_id=str(environment.id)
    )
    await session.commit()
    return environment
