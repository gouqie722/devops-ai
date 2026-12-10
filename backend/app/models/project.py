"""Projects (Phase 1 minimal columns) and project membership.

Remaining SPEC §16.1 columns (project_type, build_config, active_iteration_id, ...) are
added by the Phase 2 migration.
"""

import uuid

from sqlalchemy import BigInteger, ForeignKey, String, Text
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
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    gitlab_project_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    repository_url: Mapped[str] = mapped_column(String(512))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)


class ProjectMember(CreatedAtMixin, Base):
    __tablename__ = "project_members"
    __table_args__ = (MYSQL_TABLE_OPTIONS,)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
