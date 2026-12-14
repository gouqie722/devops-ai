"""Durable DEV execution and immutable artifacts."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    MYSQL_TABLE_OPTIONS,
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_project_status", "project_id", "status"),
        Index("ix_tasks_redelivery", "status", "available_at"),
        MYSQL_TABLE_OPTIONS,
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    iteration_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iterations.id"))
    environment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("environments.id"))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    commit_sha: Mapped[str] = mapped_column(String(64))
    build_input_hash: Mapped[str] = mapped_column(String(64))
    build_config: Mapped[dict[str, Any]] = mapped_column(JSON)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    trigger: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    stage: Mapped[str | None] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime]
    lease_until: Mapped[datetime | None]
    lease_token: Mapped[uuid.UUID | None]
    dispatched_at: Mapped[datetime | None]
    error_code: Mapped[str | None] = mapped_column(String(48))
    artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifacts.id"))


class OutboxEvent(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index("ix_outbox_delivery", "delivered_at", "available_at"),
        MYSQL_TABLE_OPTIONS,
    )

    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id"))
    available_at: Mapped[datetime]
    delivered_at: Mapped[datetime | None]


class Artifact(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "artifacts"
    __table_args__ = (UniqueConstraint("project_id", "build_input_hash"), MYSQL_TABLE_OPTIONS)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    iteration_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("iterations.id"))
    build_input_hash: Mapped[str] = mapped_column(String(64))
    commit_sha: Mapped[str] = mapped_column(String(64))
    git_tree_sha: Mapped[str] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigInteger)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)


class Build(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "builds"
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id"), unique=True)
    artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifacts.id"))
    status: Mapped[str] = mapped_column(String(16))
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON)


class Deployment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "deployments"
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id"), unique=True)
    artifact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("artifacts.id"))
    previous_artifact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("artifacts.id"))
    status: Mapped[str] = mapped_column(String(16))
    recovery_result: Mapped[str | None] = mapped_column(Text)
    target_snapshot: Mapped[dict[str, str]] = mapped_column(JSON)
