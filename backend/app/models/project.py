"""Projects and project membership."""

import uuid
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, ForeignKeyConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    MYSQL_TABLE_OPTIONS,
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class Project(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        ForeignKeyConstraint(
            ["id", "active_iteration_id"],
            ["iterations.project_id", "iterations.id"],
            name="fk_projects_active_iteration",
            use_alter=True,
        ),
        MYSQL_TABLE_OPTIONS,
    )

    gitlab_project_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    repository_url: Mapped[str] = mapped_column(String(512))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    default_branch: Mapped[str | None] = mapped_column(String(255))
    project_type: Mapped[str | None] = mapped_column(String(16))
    build_config: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    repository_checks: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    active_iteration_id: Mapped[uuid.UUID | None]
    readiness_status: Mapped[str] = mapped_column(String(16), server_default="PENDING")
    blocked_reason: Mapped[str | None] = mapped_column(String(255))
    release_baseline_sha: Mapped[str | None] = mapped_column(String(64))
    current_production_commit_sha: Mapped[str | None] = mapped_column(String(64))
    current_production_artifact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("artifacts.id", use_alter=True)
    )
    encrypted_webhook_secret: Mapped[str | None] = mapped_column(Text)
    gitlab_hook_id: Mapped[int | None] = mapped_column(BigInteger)


class ProjectMember(CreatedAtMixin, Base):
    __tablename__ = "project_members"
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
