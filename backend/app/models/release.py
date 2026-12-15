"""Stage confirmations, production approvals and the unique release fact."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    MYSQL_TABLE_OPTIONS,
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class ValidationStage(StrEnum):
    TEST = "TEST"
    ACCEPTANCE = "ACCEPTANCE"


class ValidationResult(StrEnum):
    PASSED = "PASSED"
    REJECTED = "REJECTED"


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    INVALIDATED = "INVALIDATED"


class TagStatus(StrEnum):
    PENDING = "PENDING"
    CREATED = "CREATED"
    FAILED = "FAILED"
    CONFLICT = "CONFLICT"


class IterationValidation(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "iteration_validations"
    __table_args__ = (
        Index("ix_iteration_validations_revision", "iteration_id", "candidate_revision"),
        MYSQL_TABLE_OPTIONS,
    )

    iteration_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iterations.id"))
    candidate_revision: Mapped[int]
    stage: Mapped[str] = mapped_column(String(16))
    result: Mapped[str] = mapped_column(String(16))
    commit_sha: Mapped[str] = mapped_column(String(64))
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifacts.id"))
    confirmed_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    confirmed_at: Mapped[datetime]
    reason: Mapped[str | None] = mapped_column(Text)
    invalidated_at: Mapped[datetime | None]


class Approval(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Production approval bound to an exact candidate and the production state it replaces."""

    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(
            "approved_by IS NULL OR approved_by <> requested_by", name="separate_approver"
        ),
        MYSQL_TABLE_OPTIONS,
    )

    deployment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("deployments.id"), unique=True)
    operation_type: Mapped[str] = mapped_column(String(16))
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    candidate_revision: Mapped[int | None]
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifacts.id"))
    expected_commit_sha: Mapped[str] = mapped_column(String(64))
    production_baseline_sha: Mapped[str | None] = mapped_column(String(64))
    production_artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifacts.id"))
    status: Mapped[str] = mapped_column(String(16))
    expires_at: Mapped[datetime]
    decided_at: Mapped[datetime | None]
    reason: Mapped[str | None] = mapped_column(Text)


class ReleasedIteration(CreatedAtMixin, Base):
    """At most one row per iteration: the first successful formal PROD release."""

    __tablename__ = "released_iterations"
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    released_iteration_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("iterations.id"), primary_key=True
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    deployment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("deployments.id"), unique=True)
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifacts.id"))
    commit_sha: Mapped[str] = mapped_column(String(64))
    released_at: Mapped[datetime]
    tag_name: Mapped[str] = mapped_column(String(128))
    tag_status: Mapped[str] = mapped_column(String(16))
    tag_checked_at: Mapped[datetime | None]
