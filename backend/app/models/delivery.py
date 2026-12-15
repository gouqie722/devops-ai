import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    MYSQL_TABLE_OPTIONS,
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class EnvironmentName(StrEnum):
    DEV = "DEV"
    TEST = "TEST"
    UAT = "UAT"
    PROD = "PROD"


class IterationType(StrEnum):
    NORMAL = "NORMAL"
    FIX = "FIX"


class IterationStatus(StrEnum):
    DEVELOPING = "DEVELOPING"
    WAITING_TEST = "WAITING_TEST"
    TESTING = "TESTING"
    ACCEPTANCE = "ACCEPTANCE"
    RELEASED = "RELEASED"
    CANCELED = "CANCELED"


class Server(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "servers"
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    name: Mapped[str] = mapped_column(String(255))
    host: Mapped[str] = mapped_column(String(253))
    port: Mapped[int]
    username: Mapped[str] = mapped_column(String(128))
    encrypted_private_key: Mapped[str] = mapped_column(Text)
    encrypted_passphrase: Mapped[str | None] = mapped_column(Text)
    host_key_fingerprint: Mapped[str] = mapped_column(String(64))


class Environment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "environments"
    __table_args__ = (
        UniqueConstraint("project_id", "name"),
        CheckConstraint(
            "(name = 'DEV' AND branch_name = 'dev') OR "
            "(name = 'TEST' AND branch_name = 'test') OR "
            "(name = 'UAT' AND branch_name = 'uat') OR "
            "(name = 'PROD' AND branch_name = 'master')",
            name="fixed_branch",
        ),
        MYSQL_TABLE_OPTIONS,
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[EnvironmentName] = mapped_column(
        Enum(EnvironmentName, native_enum=False, length=8)
    )
    branch_name: Mapped[str] = mapped_column(String(8))
    server_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("servers.id"))
    deploy_path: Mapped[str | None] = mapped_column(String(512))
    runtime_config: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    health_url: Mapped[str | None] = mapped_column(String(2048))
    current_commit_sha: Mapped[str | None] = mapped_column(String(64))
    current_artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifacts.id"))


class Iteration(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "iterations"
    __table_args__ = (
        UniqueConstraint("project_id", "version"),
        UniqueConstraint("project_id", "id"),
        CheckConstraint(
            "(type = 'FIX' AND source_iteration_id IS NOT NULL AND fix_reason IS NOT NULL) OR "
            "(type = 'NORMAL' AND source_iteration_id IS NULL AND fix_reason IS NULL)",
            name="fix_source",
        ),
        MYSQL_TABLE_OPTIONS,
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    name: Mapped[str] = mapped_column(String(255))
    version: Mapped[str] = mapped_column(String(64))
    type: Mapped[IterationType] = mapped_column(
        Enum(
            IterationType,
            native_enum=False,
            create_constraint=True,
            name="iteration_type",
            length=8,
        )
    )
    status: Mapped[IterationStatus] = mapped_column(
        Enum(
            IterationStatus,
            native_enum=False,
            create_constraint=True,
            name="iteration_status",
            length=16,
        ),
        default=IterationStatus.DEVELOPING,
    )
    description: Mapped[str | None] = mapped_column(Text)
    source_iteration_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("iterations.id"))
    fix_reason: Mapped[str | None] = mapped_column(Text)
    base_commit_sha: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    # Frozen candidate; every freeze increments the revision so old confirmations expire.
    candidate_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    candidate_commit_sha: Mapped[str | None] = mapped_column(String(64))
    candidate_artifact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("artifacts.id", use_alter=True)
    )
    released_commit_sha: Mapped[str | None] = mapped_column(String(64))
    released_artifact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("artifacts.id", use_alter=True)
    )
    released_at: Mapped[datetime | None]


class MergeRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "merge_requests"
    __table_args__ = (UniqueConstraint("project_id", "gitlab_mr_iid"), MYSQL_TABLE_OPTIONS)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    iteration_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("iterations.id"))
    gitlab_mr_iid: Mapped[int] = mapped_column(BigInteger)
    source_branch: Mapped[str] = mapped_column(String(255))
    target_branch: Mapped[str] = mapped_column(String(255))
    expected_source_sha: Mapped[str | None] = mapped_column(String(64))
    expected_target_sha: Mapped[str | None] = mapped_column(String(64))
    merged_commit_sha: Mapped[str | None] = mapped_column(String(64))
    candidate_revision: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(16))
    # Set only for environment promotion MRs created or adopted by the platform.
    deployment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("deployments.id", use_alter=True)
    )


class WebhookEvent(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "webhook_events"
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    external_event_id: Mapped[uuid.UUID | None]
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), server_default="PENDING")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
