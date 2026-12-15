import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from app.models import EnvironmentName, IterationStatus, IterationType
from app.schemas.release import StageOut, ValidationOut

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Sha = Annotated[str, StringConstraints(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
ProjectType = Literal["STATIC", "PYTHON", "JAVA", "NODE"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProjectImport(Input):
    repository_url: str = Field(min_length=1, max_length=512)


class BuildConfig(Input):
    workdir: str = Field(default=".", min_length=1, max_length=512)
    image: str = Field(min_length=1, max_length=255)
    install_command: str | None = Field(default=None, max_length=2048)
    test_command: str | None = Field(default=None, max_length=2048)
    build_command: str = Field(min_length=1, max_length=2048)
    artifact_path: str = Field(min_length=1, max_length=512)
    timeout_seconds: int = Field(default=1800, gt=0, le=86400)
    cpu_limit: float = Field(default=2, gt=0, le=64)
    memory_mb: int = Field(default=2048, gt=0, le=131072)


class ProjectUpdate(Input):
    project_type: ProjectType
    build_config: BuildConfig


class BranchOut(BaseModel):
    environment: EnvironmentName
    name: str
    head: Sha | None
    protected: bool
    safe: bool


class ProjectOut(Output):
    id: uuid.UUID
    gitlab_project_id: int
    repository_url: str
    name: str
    description: str | None
    default_branch: str | None
    project_type: ProjectType | None
    build_config: BuildConfig | None
    repository_checks: dict[str, Any] | None
    readiness_status: str
    blocked_reason: str | None
    release_baseline_sha: str | None
    current_production_commit_sha: str | None
    current_production_artifact_id: uuid.UUID | None = None
    active_iteration_id: uuid.UUID | None
    gitlab_hook_id: int | None


class InitializeProject(Input):
    confirm: bool = False
    create_missing_branches: bool = False
    configure_webhook: bool = False
    baseline_sha: Sha | None = None
    baseline_mode: Literal["NEW_PROJECT", "VERIFIED_PRODUCTION"] | None = None


class MemberIn(Input):
    user_id: uuid.UUID


class MemberOut(Output):
    id: uuid.UUID
    username: str


class RuntimeConfig(Input):
    adapter: ProjectType
    entrypoint: str | None = Field(default=None, max_length=512)
    port: int | None = Field(default=None, ge=1, le=65535)
    service_name: str | None = Field(
        default=None, pattern=r"^[a-zA-Z0-9@_.-]+\.service$", max_length=255
    )
    external_config_ref: str | None = Field(default=None, max_length=512)


class EnvironmentUpdate(Input):
    server_id: uuid.UUID
    deploy_path: str = Field(min_length=2, max_length=512)
    runtime_config: RuntimeConfig
    health_url: str = Field(min_length=1, max_length=2048)


class EnvironmentOut(Output):
    id: uuid.UUID
    name: EnvironmentName
    branch_name: str
    server_id: uuid.UUID | None
    deploy_path: str | None
    runtime_config: RuntimeConfig | None
    health_url: str | None
    current_commit_sha: str | None
    current_artifact_id: uuid.UUID | None = None


class ServerIn(Input):
    name: Name
    host: str = Field(min_length=1, max_length=253, pattern=r"^[a-zA-Z0-9:.][a-zA-Z0-9.:-]*$")
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=128)
    host_key_fingerprint: str = Field(pattern=r"^SHA256:[a-zA-Z0-9+/]{43}$")
    private_key: SecretStr | None = Field(default=None, min_length=1, max_length=16384)
    passphrase: SecretStr | None = Field(default=None, max_length=1024)


class ServerOut(Output):
    id: uuid.UUID
    name: str
    host: str
    port: int
    username: str
    host_key_fingerprint: str


class IterationIn(Input):
    name: Name
    version: str = Field(min_length=1, max_length=64)
    type: IterationType = IterationType.NORMAL
    description: str | None = Field(default=None, max_length=10000)
    source_iteration_id: uuid.UUID | None = None
    fix_reason: str | None = Field(default=None, min_length=1, max_length=10000)


class IterationOut(Output):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    version: str
    type: IterationType
    description: str | None
    source_iteration_id: uuid.UUID | None
    fix_reason: str | None
    status: IterationStatus
    base_commit_sha: str | None
    created_by: uuid.UUID
    created_at: datetime
    candidate_revision: int = 0
    candidate_commit_sha: str | None = None
    candidate_artifact_id: uuid.UUID | None = None
    released_commit_sha: str | None = None
    released_artifact_id: uuid.UUID | None = None
    released_at: datetime | None = None
    has_channel: bool = False
    allowed_actions: list[str] = Field(default_factory=list)
    # Filled by the iteration detail endpoint (four environment stages).
    stages: list[StageOut] = Field(default_factory=list)
    validations: list[ValidationOut] = Field(default_factory=list)


class MergeRequestOut(Output):
    id: uuid.UUID
    project_id: uuid.UUID
    iteration_id: uuid.UUID | None
    gitlab_mr_iid: int
    source_branch: str
    target_branch: str
    merged_commit_sha: str | None
    status: str
    gitlab_url: str
