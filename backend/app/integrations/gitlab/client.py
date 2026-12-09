"""GitLab REST client bound to the single configured instance and the single global PAT.

Phase 1 only needs ``get_current_user`` (connection test). The token is sent exclusively
in the ``PRIVATE-TOKEN`` header to ``GITLAB_BASE_URL``; redirects are never followed and
TLS verification is always on.
"""

import ssl
from dataclasses import dataclass
from enum import StrEnum

import httpx

DEFAULT_TIMEOUT_SECONDS = 10.0


class GitLabErrorKind(StrEnum):
    INVALID_TOKEN = "INVALID_TOKEN"  # noqa: S105 - result code, not a secret
    INSUFFICIENT_PERMISSION = "INSUFFICIENT_PERMISSION"
    NETWORK_ERROR = "NETWORK_ERROR"
    TIMEOUT = "TIMEOUT"
    TLS_ERROR = "TLS_ERROR"
    UNEXPECTED_RESPONSE = "UNEXPECTED_RESPONSE"


class GitLabError(Exception):
    """Classified GitLab failure. The message never contains the token."""

    def __init__(self, kind: GitLabErrorKind, status_code: int | None = None) -> None:
        super().__init__(
            kind.value if status_code is None else f"{kind.value} (HTTP {status_code})"
        )
        self.kind = kind
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class GitLabUser:
    id: int
    username: str


def _is_tls_error(exc: BaseException) -> bool:
    # httpx wraps the ssl error raised by httpcore; check both the chain and the message.
    if "[SSL" in str(exc) or "CERTIFICATE_VERIFY_FAILED" in str(exc):
        return True
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, ssl.SSLError):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


class GitLabClient:
    def __init__(
        self, base_url: str, token: str, *, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def __repr__(self) -> str:
        return f"GitLabClient(base_url={self._base_url!r})"

    async def _get(self, path: str) -> httpx.Response:
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url + "/api/v4",
                headers={"PRIVATE-TOKEN": self._token, "Accept": "application/json"},
                timeout=self._timeout,
                follow_redirects=False,
                verify=True,
            ) as client:
                return await client.get(path)
        except httpx.TimeoutException as exc:
            raise GitLabError(GitLabErrorKind.TIMEOUT) from exc
        except httpx.TransportError as exc:
            kind = (
                GitLabErrorKind.TLS_ERROR if _is_tls_error(exc) else GitLabErrorKind.NETWORK_ERROR
            )
            raise GitLabError(kind) from exc

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        if response.status_code == 401:
            raise GitLabError(GitLabErrorKind.INVALID_TOKEN, 401)
        if response.status_code == 403:
            raise GitLabError(GitLabErrorKind.INSUFFICIENT_PERMISSION, 403)
        if response.status_code != 200:
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE, response.status_code)

    async def get_current_user(self) -> GitLabUser:
        response = await self._get("/user")
        self._raise_for_status(response)
        try:
            data = response.json()
        except ValueError as exc:
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE, 200) from exc
        if not isinstance(data, dict):
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE, 200)
        user_id, username = data.get("id"), data.get("username")
        if not isinstance(user_id, int) or not isinstance(username, str) or not username:
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE, 200)
        return GitLabUser(id=user_id, username=username)
