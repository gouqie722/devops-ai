"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.models.audit_log import AuditLog, AuditResult, AuditSource
from app.models.base import Base
from app.models.delivery import (
    Environment,
    EnvironmentName,
    Iteration,
    IterationStatus,
    IterationType,
    MergeRequest,
    Server,
    WebhookEvent,
)
from app.models.gitlab_settings import GITLAB_SETTINGS_ID, GitLabSettings
from app.models.pipeline import (
    Artifact,
    Build,
    Deployment,
    DeploymentAttempt,
    DeploymentStatus,
    OperationType,
    OutboxEvent,
    Task,
    TaskKind,
)
from app.models.project import Project, ProjectMember
from app.models.release import (
    Approval,
    ApprovalStatus,
    IterationValidation,
    ReleasedIteration,
    TagStatus,
    ValidationResult,
    ValidationStage,
)
from app.models.user import User, UserRole

__all__ = [
    "GITLAB_SETTINGS_ID",
    "Approval",
    "ApprovalStatus",
    "Artifact",
    "AuditLog",
    "AuditResult",
    "AuditSource",
    "Base",
    "Build",
    "Deployment",
    "DeploymentAttempt",
    "DeploymentStatus",
    "Environment",
    "EnvironmentName",
    "GitLabSettings",
    "Iteration",
    "IterationStatus",
    "IterationType",
    "IterationValidation",
    "MergeRequest",
    "OperationType",
    "OutboxEvent",
    "Project",
    "ProjectMember",
    "ReleasedIteration",
    "Server",
    "TagStatus",
    "Task",
    "TaskKind",
    "User",
    "UserRole",
    "ValidationResult",
    "ValidationStage",
    "WebhookEvent",
]
