"""Isolated Git checkout and Docker execution for a specific DEV commit."""

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import tarfile
import tempfile
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePosixPath
from typing import Any

from app.core.task_logs import TaskLog
from app.models.base import utcnow
from app.models.pipeline import Artifact, Task
from app.schemas.delivery import BuildConfig
from app.services.repository import commit_sha, repository_path

Step = Callable[[str, str], Awaitable[None]]
EXCLUDED = {".git", ".ssh", ".aws", ".npmrc", ".netrc", ".docker", ".devops-artifact"}
PRIVATE_FILE = re.compile(r"^(?:id_(?:rsa|ed25519|ecdsa|dsa)|.+\.(?:pem|key|p12|pfx))$", re.I)


class PipelineFailure(Exception):
    def __init__(self, code: str, *, retryable: bool = False, uncertain: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.uncertain = uncertain


async def command(
    *argv: str,
    log: TaskLog | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    time_limit: float = 60,
    check: bool = True,
) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            limit=1024 * 1024,
        )
    except OSError:
        raise PipelineFailure("EXECUTABLE_UNAVAILABLE") from None
    if process.stdout is None:
        raise PipelineFailure("COMMAND_OUTPUT_UNAVAILABLE")
    data: list[str] = []
    try:
        async with asyncio.timeout(time_limit):
            async for line in process.stdout:
                text = line.decode("utf-8", errors="replace").strip()
                if log:
                    await log.emit(text)
                elif len(data) < 100:
                    data.append(text[:8000])
            code = await process.wait()
    except TimeoutError, ValueError:
        raise PipelineFailure("COMMAND_TIMEOUT_OR_OUTPUT_LIMIT", retryable=True) from None
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    if check and code:
        raise PipelineFailure("COMMAND_FAILED")
    return "\n".join(data)


def secret_name(name: str) -> bool:
    return (
        name in EXCLUDED
        or name == ".env"
        or name.startswith(".env.")
        or bool(PRIVATE_FILE.fullmatch(name))
    )


def clean_source(root: Path) -> None:
    for parent, dirs, files in os.walk(root, topdown=True, followlinks=False):
        for name in dirs[:]:
            target = Path(parent) / name
            if target.is_symlink():
                target.unlink()
                dirs.remove(name)
            elif secret_name(name):
                shutil.rmtree(target)
                dirs.remove(name)
        for name in files:
            target = Path(parent) / name
            if target.is_symlink() or secret_name(name):
                target.unlink()


def rel_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise PipelineFailure("INVALID_BUILD_PATH")
    return str(path)


async def checkout(
    source: Path,
    scratch: Path,
    url: str,
    base_url: str,
    sha: str,
    token: str,
    log: TaskLog,
) -> str:
    repository_path(url, base_url)
    if not commit_sha(sha):
        raise PipelineFailure("INVALID_COMMIT")
    askpass = scratch / "git-askpass"
    askpass.write_text(
        '#!/bin/sh\ncase "$1" in *Username*) printf "%s\\n" oauth2;; '
        '*) printf "%s\\n" "$DEVOPS_GIT_CHECKOUT_TOKEN";; esac\n',
        encoding="utf-8",
        newline="\n",
    )
    askpass.chmod(stat.S_IRUSR | stat.S_IXUSR)
    git_env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in {"PATH", "SYSTEMROOT", "TMP", "TEMP"}
    }
    git_env.update(
        {
            "GIT_ASKPASS": str(askpass),
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "DEVOPS_GIT_CHECKOUT_TOKEN": token,
            "LC_ALL": "C",
        }
    )
    await asyncio.to_thread(source.mkdir)
    log.secrets.add(token)
    await command("git", "init", "--quiet", cwd=source, env=git_env)
    await command(
        "git",
        "-c",
        "http.followRedirects=false",
        "-c",
        "credential.helper=",
        "fetch",
        "--no-tags",
        "--depth=1",
        url,
        sha,
        cwd=source,
        env=git_env,
        log=log,
        time_limit=180,
    )
    await command("git", "checkout", "--quiet", "--detach", "FETCH_HEAD", cwd=source, env=git_env)
    head = await command("git", "rev-parse", "HEAD", cwd=source, env=git_env)
    tree = await command("git", "rev-parse", "HEAD^{tree}", cwd=source, env=git_env)
    if head != sha or not commit_sha(tree):
        raise PipelineFailure("CHECKOUT_COMMIT_MISMATCH")
    await asyncio.to_thread(clean_source, source)
    return tree


def tar_filter(member: tarfile.TarInfo) -> tarfile.TarInfo | None:
    if any(secret_name(part) for part in PurePosixPath(member.name).parts):
        return None
    if not (member.isfile() or member.isdir()):
        raise PipelineFailure("UNSAFE_ARTIFACT_ENTRY")
    member.mode &= 0o755
    member.uid = member.gid = 0
    member.uname = member.gname = ""
    return member


def artifact_path(root: str, artifact: Artifact) -> Path:
    return Path(root) / str(artifact.project_id) / str(artifact.id) / "artifact.tar.gz"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive(root: str, output: Path, task: Task, tree: str, build_id: uuid.UUID) -> Artifact:
    if not output.is_dir() or output.is_symlink() or not any(output.iterdir()):
        raise PipelineFailure("ARTIFACT_PATH_MISSING")
    artifact_id = uuid.uuid4()
    project_dir = Path(root) / str(task.project_id)
    project_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".archive-", dir=project_dir) as staging:
        stage = Path(staging) / str(artifact_id)
        stage.mkdir()
        tar_path = stage / "artifact.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tar:
            for entry in sorted(output.iterdir()):
                tar.add(entry, arcname=entry.name, filter=tar_filter)
        with tarfile.open(tar_path) as tar:
            if not any(member.isfile() for member in tar):
                raise PipelineFailure("ARTIFACT_EMPTY")
        digest, size = sha256(tar_path), tar_path.stat().st_size
        metadata: dict[str, Any] = {
            "artifact_id": str(artifact_id),
            "project_id": str(task.project_id),
            "iteration_id": str(task.iteration_id),
            "build_id": str(build_id),
            "commit_sha": task.commit_sha,
            "git_tree_sha": tree,
            "build_input_hash": task.build_input_hash,
            "sha256": digest,
            "size": size,
            "runtime": task.build_config["image"],
            "platform": "linux",
            "created_at": utcnow().isoformat(),
        }
        (stage / "manifest.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        stage.rename(project_dir / str(artifact_id))
    return Artifact(
        id=artifact_id,
        project_id=task.project_id,
        iteration_id=task.iteration_id,
        build_input_hash=task.build_input_hash,
        commit_sha=task.commit_sha,
        git_tree_sha=tree,
        sha256=digest,
        size=size,
        manifest=metadata,
    )


async def build(
    task: Task,
    base_url: str,
    url: str,
    token: str,
    artifact_root: str,
    network: str,
    log: TaskLog,
    step: Step,
    build_id: uuid.UUID,
) -> Artifact:
    config = BuildConfig.model_validate(task.build_config)
    workdir, output_dir = rel_path(config.workdir), rel_path(config.artifact_path)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/@-]*", config.image):
        raise PipelineFailure("INVALID_BUILD_IMAGE")
    name = f"devops-build-{task.id.hex}"
    with tempfile.TemporaryDirectory(prefix="devops-build-") as directory:
        scratch = Path(directory)
        source = scratch / "source"
        output = scratch / "output"
        await step("Checkout", "RUNNING")
        tree = await checkout(source, scratch, url, base_url, task.commit_sha, token, log)
        await step("Checkout", "SUCCESS")
        try:
            async with asyncio.timeout(config.timeout_seconds):
                await command("docker", "rm", "--force", name, check=False)
                await command(
                    "docker",
                    "create",
                    "--name",
                    name,
                    "--init",
                    "--security-opt=no-new-privileges",
                    "--cap-drop=ALL",
                    "--pids-limit",
                    "256",
                    "--cpus",
                    str(config.cpu_limit),
                    "--memory",
                    f"{config.memory_mb}m",
                    "--network",
                    network,
                    "--workdir",
                    "/workspace",
                    "--entrypoint",
                    "/bin/sh",
                    config.image,
                    "-c",
                    "sleep 86400",
                    log=log,
                    time_limit=300,
                )
                await command("docker", "start", name, log=log)
                await command("docker", "cp", f"{source}/.", f"{name}:/workspace")
                for title, script in (
                    ("Install", config.install_command),
                    ("Test", config.test_command),
                    ("Build", config.build_command),
                ):
                    if not script:
                        await step(title, "SKIPPED")
                        continue
                    await step(title, "RUNNING")
                    await command(
                        "docker",
                        "exec",
                        "--workdir",
                        f"/workspace/{workdir}",
                        name,
                        "/bin/sh",
                        "-ec",
                        script,
                        log=log,
                        time_limit=config.timeout_seconds,
                    )
                    await step(title, "SUCCESS")
                await step("Package", "RUNNING")
                await command(
                    "docker", "cp", f"{name}:/workspace/{workdir}/{output_dir}", str(output)
                )
                await step("Package", "SUCCESS")
                await step("Archive", "RUNNING")
                result = await asyncio.to_thread(
                    archive, artifact_root, output, task, tree, build_id
                )
                await step("Archive", "SUCCESS")
                return result
        except TimeoutError:
            raise PipelineFailure("BUILD_TIMEOUT") from None
        finally:
            with contextlib.suppress(PipelineFailure):
                await command("docker", "rm", "--force", name, check=False)
