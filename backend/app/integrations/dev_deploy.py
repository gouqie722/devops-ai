"""SFTP artifact delivery with pinned SSH and guarded atomic activation."""

import asyncio
import contextlib
import shlex
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePosixPath

import asyncssh
import httpx

from app.core.task_logs import TaskLog
from app.integrations.build_runner import PipelineFailure, sha256
from app.integrations.ssh import open_pinned_connection
from app.models.delivery import Environment, Server
from app.models.pipeline import Artifact, Task
from app.schemas.delivery import RuntimeConfig

BeforeActivate = Callable[[], Awaitable[None]]
Q = shlex.quote


def root_path(environment: Environment) -> str:
    path = PurePosixPath(environment.deploy_path or "")
    if not path.is_absolute() or path == PurePosixPath("/") or ".." in path.parts:
        raise PipelineFailure("INVALID_DEPLOY_PATH")
    return str(path)


async def remote(
    conn: asyncssh.SSHClientConnection,
    script: str,
    log: TaskLog,
    *,
    capture: bool = False,
) -> str:
    result = await conn.run("sh -ec " + Q(script), check=False, timeout=45)
    stdout = str(result.stdout or "")
    for line in (stdout + "\n" + str(result.stderr or "")).splitlines():
        await log.emit(line)
    if result.exit_status != 0:
        raise PipelineFailure("REMOTE_COMMAND_FAILED")
    return stdout.strip() if capture else ""


async def healthy(url: str, log: TaskLog) -> bool:
    async with httpx.AsyncClient(timeout=4, follow_redirects=False, trust_env=False) as client:
        for attempt in range(3):
            try:
                status = (await client.get(url)).status_code
                await log.emit(f"Health check: HTTP {status}")
                if 200 <= status < 300:
                    return True
            except httpx.HTTPError:
                await log.emit("Health check: connection failed")
            if attempt < 2:
                await asyncio.sleep(2)
    return False


def restart_command(config: RuntimeConfig) -> str:
    return f"systemctl restart -- {Q(config.service_name)}" if config.service_name else ":"


def activation(
    root: str,
    released: str,
    temporary_link: str,
    task_id: str,
    order: int,
    restart: str,
) -> str:
    current = root + "/current"
    fence = root + "/.devops-order"
    return "\n".join(
        (
            f"exec 9>{Q(root + '/.devops-lock')}",
            "flock -x 9",
            f"last=$(cat -- {Q(fence)} 2>/dev/null || printf '0')",
            f'test "$last" -le {order}',
            f"test -d {Q(released)}",
            f"printf '%s\\n' {order} > {Q(fence + '.' + task_id)}",
            f"mv -Tf -- {Q(fence + '.' + task_id)} {Q(fence)}",
            f"ln -s -- {Q(released)} {Q(temporary_link)}",
            f"mv -Tf -- {Q(temporary_link)} {Q(current)}",
            restart,
            "printf '%s\\n' 'Activated release'",
        )
    )


async def deploy(
    task: Task,
    environment: Environment,
    server: Server,
    private_key: str,
    passphrase: str | None,
    artifact: Artifact,
    local: Path,
    log: TaskLog,
    before_activate: BeforeActivate,
) -> None:
    if await asyncio.to_thread(sha256, local) != artifact.sha256:
        raise PipelineFailure("ARTIFACT_CHECKSUM_MISMATCH")
    root = root_path(environment)
    release = root + "/releases/" + str(artifact.id)
    current = root + "/current"
    run_id = f"{task.id.hex}-{uuid.uuid4().hex}"
    upload = root + "/.uploads/" + run_id + ".tar.gz"
    extracted = root + "/releases/.staging-" + run_id
    swap = root + "/.current-" + run_id
    health_url = environment.health_url
    if health_url is None:
        raise PipelineFailure("HEALTH_URL_MISSING")
    restart = restart_command(RuntimeConfig.model_validate(environment.runtime_config))
    order = int(task.created_at.timestamp() * 1_000_000)
    activated = False
    try:
        async with open_pinned_connection(
            server.host,
            server.port,
            server.username,
            private_key,
            passphrase,
            server.host_key_fingerprint,
        ) as conn:
            try:
                await log.emit("Upload artifact through SFTP")
                await remote(
                    conn, f"mkdir -p -- {Q(root + '/.uploads')} {Q(root + '/releases')}", log
                )
                async with conn.start_sftp_client() as sftp:
                    async with asyncio.timeout(300):
                        await sftp.put(local, upload)
                await remote(
                    conn,
                    "\n".join(
                        (
                            f"printf '%s  %s\\n' {Q(artifact.sha256)} {Q(upload)} | sha256sum -c -",
                            f"if test -e {Q(release)}; then",
                            f'  test "$(cat -- {Q(release + "/.devops-artifact")})" '
                            f"= {Q(artifact.sha256)}",
                            "else",
                            f"  mkdir -- {Q(extracted)}",
                            "  tar --extract --gzip --no-same-owner --no-same-permissions "
                            f"-f {Q(upload)} -C {Q(extracted)}",
                            f"  printf '%s\\n' {Q(artifact.sha256)} > "
                            f"{Q(extracted + '/.devops-artifact')}",
                            f"  mv -T -- {Q(extracted)} {Q(release)}",
                            "fi",
                        )
                    ),
                    log,
                )
                previous = await remote(
                    conn, f"readlink -- {Q(current)} || test ! -e {Q(current)}", log, capture=True
                )
                if previous and PurePosixPath(previous).parent != PurePosixPath(root) / "releases":
                    raise PipelineFailure("UNMANAGED_CURRENT_RELEASE")
                await before_activate()
                activated = True
                try:
                    await remote(conn, activation(root, release, swap, run_id, order, restart), log)
                    if await healthy(health_url, log):
                        return
                    raise PipelineFailure("DEV_HEALTH_CHECK_FAILED")
                except PipelineFailure:
                    if previous:
                        recovered = await recover_previous(
                            conn,
                            root,
                            current,
                            release,
                            previous,
                            swap + "-rollback",
                            order,
                            restart,
                            health_url,
                            log,
                        )
                        if recovered:
                            raise PipelineFailure("DEPLOY_FAILED_ROLLED_BACK") from None
                    raise PipelineFailure("DEPLOY_STATE_UNKNOWN", uncertain=True) from None
            finally:
                with contextlib.suppress(Exception):
                    await remote(
                        conn, f"rm -f -- {Q(upload)} {Q(swap)} {Q(swap + '-rollback')}", log
                    )
    except asyncssh.Error, OSError, TimeoutError:
        raise PipelineFailure(
            "DEPLOY_STATE_UNKNOWN" if activated else "SSH_DEPLOY_FAILED",
            retryable=not activated,
            uncertain=activated,
        ) from None


async def recover_previous(
    conn: asyncssh.SSHClientConnection,
    root: str,
    current: str,
    expected: str,
    previous: str,
    swap: str,
    order: int,
    restart: str,
    health_url: str,
    log: TaskLog,
) -> bool:
    await log.emit("Restoring previous release")
    try:
        await remote(
            conn,
            "\n".join(
                (
                    f"exec 9>{Q(root + '/.devops-lock')}",
                    "flock -x 9",
                    f'test "$(cat -- {Q(root + "/.devops-order")})" = {order}',
                    f'test "$(readlink -- {Q(current)})" = {Q(expected)}',
                    f"ln -s -- {Q(previous)} {Q(swap)}",
                    f"mv -Tf -- {Q(swap)} {Q(current)}",
                    restart,
                )
            ),
            log,
        )
        return await healthy(health_url, log)
    except PipelineFailure, asyncssh.Error, OSError, TimeoutError:
        return False


async def verify_activation(
    environment: Environment,
    server: Server,
    private_key: str,
    passphrase: str | None,
    artifact: Artifact,
    log: TaskLog,
) -> bool:
    root = root_path(environment)
    expected = root + "/releases/" + str(artifact.id)
    async with open_pinned_connection(
        server.host,
        server.port,
        server.username,
        private_key,
        passphrase,
        server.host_key_fingerprint,
    ) as conn:
        current = await remote(
            conn, f"readlink -- {Q(root + '/current')} || true", log, capture=True
        )
        if current != expected:
            return False
        digest = await remote(
            conn, f"cat -- {Q(expected + '/.devops-artifact')}", log, capture=True
        )
        return digest == artifact.sha256 and await healthy(environment.health_url or "", log)
