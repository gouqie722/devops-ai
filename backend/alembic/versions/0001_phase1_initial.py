"""Phase 1 initial schema: users, projects (minimal), project_members, gitlab_settings, audit_logs

MySQL 8.0.16+ (InnoDB, utf8mb4). UUIDs are CHAR(36); timestamps are DATETIME(6) holding UTC
written by the application.

Revision ID: 0001_phase1_initial
Revises:
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "0001_phase1_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_OPTIONS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}


def _uuid(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.CHAR(36), nullable=nullable)


def _timestamp(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, mysql.DATETIME(fsp=6), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "users",
        _uuid("id"),
        sa.Column("username", sa.String(64, collation="utf8mb4_0900_as_ci"), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint(
            "role IN ('ADMIN', 'DEVELOPER', 'VIEWER')", name=op.f("ck_users_user_role")
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("username", name="uq_users_username"),
        **TABLE_OPTIONS,
    )

    op.create_table(
        "projects",
        _uuid("id"),
        sa.Column("gitlab_project_id", sa.BigInteger(), nullable=False),
        sa.Column("repository_url", sa.String(512), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_projects"),
        sa.UniqueConstraint("gitlab_project_id", name="uq_projects_gitlab_project_id"),
        **TABLE_OPTIONS,
    )

    op.create_table(
        "project_members",
        _uuid("project_id"),
        _uuid("user_id"),
        _timestamp("created_at"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_project_members_project_id_projects",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_project_members_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("project_id", "user_id", name="pk_project_members"),
        **TABLE_OPTIONS,
    )
    op.create_index("ix_project_members_user_id", "project_members", ["user_id"])

    op.create_table(
        "gitlab_settings",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("encrypted_pat", sa.Text(), nullable=False),
        sa.Column("token_hint", sa.String(16), nullable=False),
        _timestamp("last_test_at", nullable=True),
        sa.Column("last_test_result", sa.String(32), nullable=True),
        _uuid("updated_by", nullable=True),
        _timestamp("updated_at"),
        sa.CheckConstraint("id = 1", name=op.f("ck_gitlab_settings_singleton")),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name="fk_gitlab_settings_updated_by_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_gitlab_settings"),
        **TABLE_OPTIONS,
    )

    op.create_table(
        "audit_logs",
        _uuid("id"),
        _uuid("actor_user_id", nullable=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=True),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=True),
        sa.Column("detail", sa.JSON(), server_default=sa.text("(JSON_OBJECT())"), nullable=False),
        _timestamp("created_at"),
        sa.CheckConstraint(
            "source IN ('USER', 'AGENT', 'SYSTEM', 'WEBHOOK')",
            name=op.f("ck_audit_logs_audit_source"),
        ),
        sa.CheckConstraint(
            "result IN ('SUCCESS', 'FAILURE')", name=op.f("ck_audit_logs_audit_result")
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name="fk_audit_logs_actor_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
        **TABLE_OPTIONS,
    )
    op.create_index("ix_audit_logs_actor_user_id", "audit_logs", ["actor_user_id"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    op.create_index("ix_audit_logs_resource", "audit_logs", ["resource_type", "resource_id"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])


def downgrade() -> None:
    # Drops only the tables created above (children first); nothing else in the database.
    op.drop_table("audit_logs")
    op.drop_table("gitlab_settings")
    op.drop_table("project_members")
    op.drop_table("projects")
    op.drop_table("users")
