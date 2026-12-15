"""GitLab REST client bound to the single configured instance and the single global PAT.

The token is sent exclusively in the ``PRIVATE-TOKEN`` header to
``GITLAB_BASE_URL``; redirects are never followed and
TLS verification is always on.
"""

import ssl
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_TIMEOUT_SECONDS = 10.0


class GitLabErrorKind(StrEnum):
    INVALID_TOKEN = "INVALID_TOKEN"  # noqa: S105 - result code, not a secret
    INSUFFICIENT_PERMISSION = "INSUFFICIENT_PERMISSION"
    NETWORK_ERROR = "NETWORK_ERROR"
    TIMEOUT = "TIMEOUT"
    TLS_ERROR = "TLS_ERROR"
    UNEXPECTED_RESPONSE = "UNEXPECTED_RESPONSE"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"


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

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> httpx.Response:
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url + "/api/v4",
                headers={"PRIVATE-TOKEN": self._token, "Accept": "application/json"},
                timeout=self._timeout,
                follow_redirects=False,
                verify=True,
            ) as client:
                response = await client.request(method, path, params=params, json=payload)
        except httpx.TimeoutException:
            raise GitLabError(GitLabErrorKind.TIMEOUT) from None
        except httpx.TransportError as exc:
            kind = (
                GitLabErrorKind.TLS_ERROR if _is_tls_error(exc) else GitLabErrorKind.NETWORK_ERROR
            )
            raise GitLabError(kind) from None
        self._raise_for_status(response)
        return response

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        if response.status_code == 401:
            raise GitLabError(GitLabErrorKind.INVALID_TOKEN, 401)
        if response.status_code == 403:
            raise GitLabError(GitLabErrorKind.INSUFFICIENT_PERMISSION, 403)
        if not response.is_success:
            kind = {
                404: GitLabErrorKind.NOT_FOUND,
                405: GitLabErrorKind.CONFLICT,
                406: GitLabErrorKind.CONFLICT,
                409: GitLabErrorKind.CONFLICT,
                422: GitLabErrorKind.CONFLICT,
                429: GitLabErrorKind.RATE_LIMITED,
            }.get(response.status_code, GitLabErrorKind.UNEXPECTED_RESPONSE)
            raise GitLabError(kind, response.status_code)

    async def _object(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        response = await self._request(method, path, **kwargs)
        try:
            value = response.json()
        except ValueError:
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE) from None
        if not isinstance(value, dict):
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE)
        return value

    async def _list(self, path: str, **params: Any) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        page = 1
        while True:
            response = await self._request(
                "GET",
                path,
                params={**params, "page": page, "per_page": 100},
            )
            try:
                values = response.json()
            except ValueError:
                raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE) from None
            if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
                raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE)
            entries.extend(values)
            if not response.headers.get("X-Next-Page") and len(values) < 100:
                return entries
            page += 1

    async def get_current_user(self) -> GitLabUser:
        data = await self._object("GET", "/user")
        user_id, username = data.get("id"), data.get("username")
        if not isinstance(user_id, int) or not isinstance(username, str) or not username:
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE, 200)
        return GitLabUser(id=user_id, username=username)

    async def list_groups(self) -> list[dict[str, Any]]:
        return await self._list("/groups", all_available="false")

    async def create_group(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._object("POST", "/groups", payload=payload)

    async def create_project(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._object("POST", "/projects", payload=payload)

    async def get_project(self, project: int | str) -> dict[str, Any]:
        return await self._object("GET", f"/projects/{quote(str(project), safe='')}")

    async def list_tree(self, project: int) -> list[dict[str, Any]]:
        return await self._list(f"/projects/{project}/repository/tree")

    async def get_file(self, project: int, path: str, ref: str) -> dict[str, Any]:
        return await self._object(
            "GET",
            f"/projects/{project}/repository/files/{quote(path, safe='')}",
            params={"ref": ref},
        )

    async def list_branches(self, project: int) -> list[dict[str, Any]]:
        return await self._list(f"/projects/{project}/repository/branches")

    async def list_protected_branches(self, project: int) -> list[dict[str, Any]]:
        return await self._list(f"/projects/{project}/protected_branches")

    async def create_branch(self, project: int, branch: str, ref: str) -> dict[str, Any]:
        return await self._object(
            "POST",
            f"/projects/{project}/repository/branches",
            payload={"branch": branch, "ref": ref},
        )

    async def get_commit(self, project: int, ref: str) -> dict[str, Any]:
        return await self._object(
            "GET", f"/projects/{project}/repository/commits/{quote(ref, safe='')}"
        )

    async def merge_base(self, project: int, source: str, target: str) -> str | None:
        try:
            data = await self._object(
                "GET",
                f"/projects/{project}/repository/merge_base",
                params={"refs[]": [source, target]},
            )
        except GitLabError as exc:
            if exc.kind == GitLabErrorKind.NOT_FOUND:
                return None
            raise
        sha = data.get("id")
        return sha if isinstance(sha, str) else None

    async def get_merge_request(self, project: int, iid: int) -> dict[str, Any]:
        return await self._object("GET", f"/projects/{project}/merge_requests/{iid}")

    async def list_merge_request_commits(self, project: int, iid: int) -> list[dict[str, Any]]:
        return await self._list(f"/projects/{project}/merge_requests/{iid}/commits")

    async def list_merge_requests(self, project: int, **filters: Any) -> list[dict[str, Any]]:
        return await self._list(f"/projects/{project}/merge_requests", **filters)

    async def create_merge_request(
        self,
        project: int,
        source: str,
        target: str,
        title: str,
    ) -> dict[str, Any]:
        return await self._object(
            "POST",
            f"/projects/{project}/merge_requests",
            payload={
                "source_branch": source,
                "target_branch": target,
                "title": title,
                "remove_source_branch": False,
                "squash": False,
            },
        )

    async def merge(self, project: int, iid: int, sha: str) -> dict[str, Any]:
        return await self._object(
            "PUT",
            f"/projects/{project}/merge_requests/{iid}/merge",
            payload={"sha": sha, "squash": False, "should_remove_source_branch": False},
        )

    async def close_merge_request(self, project: int, iid: int) -> dict[str, Any]:
        return await self._object(
            "PUT",
            f"/projects/{project}/merge_requests/{iid}",
            payload={"state_event": "close"},
        )

    async def same_tree(self, project: int, first: str, second: str) -> bool:
        """True when the two commits have identical file trees (direct diff is empty)."""
        if first == second:
            return True
        data = await self._object(
            "GET",
            f"/projects/{project}/repository/compare",
            params={"from": first, "to": second, "straight": "true"},
        )
        diffs = data.get("diffs")
        if not isinstance(diffs, list):
            raise GitLabError(GitLabErrorKind.UNEXPECTED_RESPONSE)
        return not diffs

    async def get_tag(self, project: int, name: str) -> dict[str, Any] | None:
        try:
            return await self._object(
                "GET", f"/projects/{project}/repository/tags/{quote(name, safe='')}"
            )
        except GitLabError as exc:
            if exc.kind == GitLabErrorKind.NOT_FOUND:
                return None
            raise

    async def list_hooks(self, project: int) -> list[dict[str, Any]]:
        return await self._list(f"/projects/{project}/hooks")

    async def save_hook(
        self,
        project: int,
        url: str,
        secret: str,
        hook_id: int | None,
    ) -> dict[str, Any]:
        path = f"/projects/{project}/hooks"
        return await self._object(
            "POST" if hook_id is None else "PUT",
            path if hook_id is None else f"{path}/{hook_id}",
            payload={
                "url": url,
                "token": secret,
                "push_events": True,
                "merge_requests_events": True,
                "enable_ssl_verification": True,
            },
        )

    async def create_tag(self, project: int, name: str, sha: str) -> dict[str, Any]:
        return await self._object(
            "POST", f"/projects/{project}/repository/tags", payload={"tag_name": name, "ref": sha}
        )
