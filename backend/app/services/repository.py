"""GitLab repository identity, inspection and build recommendations."""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from fnmatch import fnmatchcase
from itertools import pairwise
from typing import Any
from urllib.parse import unquote, urlsplit

from app.core.errors import AppError
from app.integrations.gitlab.client import GitLabClient, GitLabError, GitLabErrorKind
from app.models import EnvironmentName
from app.schemas.delivery import BranchOut, BuildConfig, ProjectType

ENV_BRANCHES = dict(zip(EnvironmentName, ("dev", "test", "uat", "master"), strict=True))
SHA_PATTERN = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"


def commit_sha(value: object) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(SHA_PATTERN, value) else None


def repository_path(url: str, base_url: str) -> str:
    def origin(parts: Any) -> tuple[str, str | None, int | None]:
        return (
            parts.scheme,
            parts.hostname,
            parts.port or {"https": 443, "http": 80}.get(parts.scheme),
        )

    try:
        base = urlsplit(base_url)
        raw = urlsplit(url)
        prefix = base.path.rstrip("/") + "/"
        if (
            origin(raw) == origin(base)
            and raw.username is None
            and raw.password is None
            and not raw.query
            and not raw.fragment
            and raw.path.startswith(prefix)
        ):
            path = unquote(raw.path[len(prefix) :].rstrip("/")).removesuffix(".git")
            segments = path.split("/")
            if len(segments) >= 2 and all(
                re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", segment) for segment in segments
            ):
                return path
    except ValueError:
        pass
    raise AppError(422, "INVALID_REPOSITORY_URL", "仓库地址必须属于已配置的 GitLab 实例")


@asynccontextmanager
async def gitlab_errors() -> AsyncIterator[None]:
    try:
        yield
    except GitLabError as exc:
        status, message = {
            GitLabErrorKind.INVALID_TOKEN: (409, "GitLab PAT 无效或已过期"),
            GitLabErrorKind.INSUFFICIENT_PERMISSION: (403, "GitLab PAT 缺少所需权限"),
            GitLabErrorKind.NOT_FOUND: (404, "GitLab 资源不存在或 PAT 无权访问"),
            GitLabErrorKind.CONFLICT: (409, "GitLab 拒绝执行操作，请核对仓库当前状态"),
            GitLabErrorKind.RATE_LIMITED: (503, "GitLab 请求限流，请稍后重试"),
            GitLabErrorKind.TIMEOUT: (504, "GitLab 响应超时"),
            GitLabErrorKind.NETWORK_ERROR: (502, "无法连接 GitLab"),
            GitLabErrorKind.TLS_ERROR: (502, "GitLab TLS 证书校验失败"),
            GitLabErrorKind.UNEXPECTED_RESPONSE: (502, "GitLab 返回了非预期响应"),
        }[exc.kind]
        raise AppError(status, f"GITLAB_{exc.kind.value}", message) from None


async def inspect_branches(client: GitLabClient, project_id: int) -> list[BranchOut]:
    branches = {item.get("name"): item for item in await client.list_branches(project_id)}
    try:
        rules = await client.list_protected_branches(project_id)
    except GitLabError as exc:
        if exc.kind != GitLabErrorKind.INSUFFICIENT_PERMISSION:
            raise
        rules = []
    output = []
    for environment, name in ENV_BRANCHES.items():
        branch = branches.get(name, {})
        commit = branch.get("commit") or {}
        matching = [rule for rule in rules if fnmatchcase(name, str(rule.get("name", "")))]
        push_entries = [
            access for rule in matching for access in rule.get("push_access_levels", ())
        ]
        safe = (
            bool(matching)
            and bool(push_entries)
            and all(rule.get("allow_force_push") is False for rule in matching)
            and all(
                access.get("access_level") == 0
                and not any(access.get(key) for key in ("user_id", "group_id", "deploy_key_id"))
                for access in push_entries
            )
        )
        output.append(
            BranchOut(
                environment=environment,
                name=name,
                head=commit_sha(commit.get("id")),
                protected=branch.get("protected") is True,
                safe=safe,
            )
        )
    return output


async def repository_checks(
    client: GitLabClient,
    project_id: int,
    metadata: dict[str, Any],
    branches: list[BranchOut],
) -> dict[str, Any]:
    issues = []
    for branch in branches:
        if branch.head is None:
            issues.append(f"缺少 {branch.name} 分支")
        elif not branch.protected or not branch.safe:
            issues.append(f"{branch.name} 须配置为禁止直接推送与强推的受保护分支")
    if metadata.get("merge_method") != "ff":
        issues.append("GitLab 合并方法须设置为 Fast-forward")
    if metadata.get("squash_option") == "always":
        issues.append("GitLab 项目须允许 MR 禁用 Squash")
    for source, target in pairwise(branches):
        if source.head and target.head and source.head != target.head:
            if await client.merge_base(project_id, source.head, target.head) != target.head:
                issues.append(f"{source.name} 无法快进晋级到 {target.name}")
    return {"branches": [branch.model_dump(mode="json") for branch in branches], "issues": issues}


def recommend_build(tree: list[dict[str, Any]]) -> tuple[ProjectType | None, BuildConfig | None]:
    names = {item.get("name") for item in tree if item.get("type") == "blob"}
    if "package.json" in names:
        install = "npm ci" if "package-lock.json" in names else "npm install"
        if {"index.html", "vite.config.ts", "vite.config.js"} & names:
            return "STATIC", BuildConfig(
                image="node:22",
                install_command=install,
                build_command="npm run build",
                artifact_path="dist",
            )
        # Ship production dependencies only; .bin symlinks are rejected by the archiver.
        return "NODE", BuildConfig(
            image="node:22",
            install_command=install,
            build_command="npm run build --if-present && npm prune --omit=dev"
            " && rm -rf node_modules/.bin",
            artifact_path=".",
        )
    if "pyproject.toml" in names or "requirements.txt" in names:
        # Wheels are installed offline into a release venv on the target (deploy Prepare step).
        return "PYTHON", BuildConfig(
            image="python:3.15",
            install_command="python -m pip wheel --wheel-dir wheelhouse -r requirements.txt"
            if "requirements.txt" in names
            else "python -m pip wheel --wheel-dir wheelhouse .",
            build_command="python -m compileall -q .",
            artifact_path=".",
        )
    if "pom.xml" in names:
        return "JAVA", BuildConfig(
            image="maven:3-eclipse-temurin-21",
            build_command="mvn -B package && mkdir -p devops-dist"
            " && cp target/*.jar devops-dist/app.jar",
            artifact_path="devops-dist",
        )
    if "build.gradle" in names or "build.gradle.kts" in names:
        return "JAVA", BuildConfig(
            image="gradle:8-jdk21",
            build_command="gradle --no-daemon build && mkdir -p devops-dist"
            " && cp $(ls build/libs/*.jar | grep -v -- -plain.jar) devops-dist/app.jar",
            artifact_path="devops-dist",
        )
    if "index.html" in names:
        return "STATIC", BuildConfig(
            image="node:22", build_command="test -f index.html", artifact_path="."
        )
    return None, None
