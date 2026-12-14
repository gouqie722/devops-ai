"""Credential import and SSH authentication with pinned server identity."""

import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncssh

from app.core.errors import AppError


def read_key(private_key: str, passphrase: str | None) -> asyncssh.SSHKey:
    try:
        return asyncssh.import_private_key(private_key, passphrase)
    except asyncssh.KeyImportError, asyncssh.KeyEncryptionError, ValueError:
        raise AppError(422, "INVALID_SSH_KEY", "SSH 私钥或口令无效") from None


class PinnedHostClient(asyncssh.SSHClient):
    def __init__(self, fingerprint: str) -> None:
        self.fingerprint = fingerprint

    def validate_host_public_key(
        self,
        host: str,
        addr: str,
        port: int,
        key: asyncssh.SSHKey,
    ) -> bool:
        return hmac.compare_digest(key.get_fingerprint("sha256"), self.fingerprint)


@asynccontextmanager
async def _pinned_connection(
    host: str,
    port: int,
    username: str,
    key: asyncssh.SSHKey,
    fingerprint: str,
) -> AsyncIterator[asyncssh.SSHClientConnection]:
    async with asyncssh.connect(
        host,
        port,
        username=username,
        client_keys=[key],
        known_hosts=((), (), (), (), (), (), ()),
        x509_trusted_certs=None,
        client_factory=lambda: PinnedHostClient(fingerprint),
        config=None,
        agent_path=None,
        password_auth=False,
        kbdint_auth=False,
        gss_auth=False,
        connect_timeout=8,
        login_timeout=8,
    ) as conn:
        yield conn


@asynccontextmanager
async def open_pinned_connection(
    host: str,
    port: int,
    username: str,
    private_key: str,
    passphrase: str | None,
    fingerprint: str,
) -> AsyncIterator[asyncssh.SSHClientConnection]:
    async with _pinned_connection(
        host, port, username, read_key(private_key, passphrase), fingerprint
    ) as conn:
        yield conn


async def check_connection(
    host: str,
    port: int,
    username: str,
    key: asyncssh.SSHKey,
    fingerprint: str,
) -> None:
    try:
        async with _pinned_connection(host, port, username, key, fingerprint):
            pass
    except asyncssh.HostKeyNotVerifiable:
        raise AppError(422, "SSH_HOST_KEY_MISMATCH", "SSH 主机指纹不匹配") from None
    except asyncssh.PermissionDenied:
        raise AppError(422, "SSH_AUTH_FAILED", "SSH 私钥认证失败") from None
    except TimeoutError:
        raise AppError(504, "SSH_TIMEOUT", "SSH 连接超时") from None
    except OSError, asyncssh.Error:
        raise AppError(502, "SSH_CONNECTION_FAILED", "无法连接 SSH 服务器") from None
