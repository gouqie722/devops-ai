import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import EnvironmentName


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ReasonIn(Input):
    reason: str = Field(min_length=1, max_length=2000)


class RollbackIn(Input):
    artifact_id: uuid.UUID
    reason: str = Field(min_length=1, max_length=2000)


class ReconcileIn(Input):
    confirm: bool
    reason: str = Field(min_length=1, max_length=2000)


class ApprovalOut(Output):
    id: uuid.UUID
    operation_type: str
    status: str
    requested_by: uuid.UUID
    approved_by: uuid.UUID | None
    candidate_revision: int | None
    artifact_id: uuid.UUID
    expected_commit_sha: str
    production_baseline_sha: str | None
    production_artifact_id: uuid.UUID | None
    expires_at: datetime
    decided_at: datetime | None
    reason: str | None


class DeploymentOut(Output):
    id: uuid.UUID
    project_id: uuid.UUID
    iteration_id: uuid.UUID | None
    environment_id: uuid.UUID
    environment: EnvironmentName
    operation_type: str
    status: str
    candidate_revision: int | None
    artifact_id: uuid.UUID | None
    previous_artifact_id: uuid.UUID | None
    expected_commit_sha: str | None
    requested_by: uuid.UUID | None
    reason: str | None
    error_code: str | None
    recovery_result: str | None
    created_at: datetime
    updated_at: datetime
    task_id: uuid.UUID | None = None
    merge_request_id: uuid.UUID | None = None
    approval: ApprovalOut | None = None


class PendingApprovalOut(DeploymentOut):
    project_name: str
    iteration_name: str | None = None
    iteration_version: str | None = None
    allowed_actions: list[str] = Field(default_factory=list)


class DeploymentTaskOut(Output):
    id: uuid.UUID
    kind: str
    status: str
    stage: str | None
    attempts: int
    error_code: str | None
    created_at: datetime


class DeploymentDetail(DeploymentOut):
    tasks: list[DeploymentTaskOut] = Field(default_factory=list)


class ValidationOut(Output):
    id: uuid.UUID
    stage: str
    result: str
    candidate_revision: int
    commit_sha: str
    artifact_id: uuid.UUID
    confirmed_by: uuid.UUID
    confirmed_at: datetime
    reason: str | None


class StageOut(BaseModel):
    environment: EnvironmentName
    branch: str
    current_artifact_id: uuid.UUID | None
    current_commit_sha: str | None
    deployment: DeploymentOut | None


class StageResultOut(BaseModel):
    iteration_id: uuid.UUID
    iteration_status: str
    candidate_revision: int
    deployment_id: uuid.UUID | None
    deployment_status: str | None
    message: str


class ReconcileOut(BaseModel):
    project_id: uuid.UUID
    release_baseline_sha: str
    production_commit_sha: str | None
    tree_matches_production: bool
    readiness_status: str
