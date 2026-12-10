"""Singleton table holding the one global GitLab Personal Access Token (encrypted)."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import MYSQL_TABLE_OPTIONS, Base, utcnow

GITLAB_SETTINGS_ID = 1


class GitLabSettings(Base):
    __tablename__ = "gitlab_settings"
    __table_args__ = (CheckConstraint("id = 1", name="singleton"), MYSQL_TABLE_OPTIONS)

    id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False, default=GITLAB_SETTINGS_ID
    )
    encrypted_pat: Mapped[str] = mapped_column(Text)
    token_hint: Mapped[str] = mapped_column(String(16))
    last_test_at: Mapped[datetime | None]
    last_test_result: Mapped[str | None] = mapped_column(String(32))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
