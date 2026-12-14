"""Persist DEV pipelines, artifacts, and reliable dispatch.

Revision ID: 0003_phase3_cicd
Revises: 0002_phase2_projects
"""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

from alembic import op

revision = "0003_phase3_cicd"
down_revision = "0002_phase2_projects"
branch_labels = None
depends_on = None

OPTIONS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}
TABLES = ("artifacts", "tasks", "outbox_events", "builds", "deployments")


def uuid_field(name, target=None, *, nullable=False, **options):
    args = (sa.ForeignKey(target),) if target else ()
    return sa.Column(name, sa.CHAR(36), *args, nullable=nullable, **options)


def clock(name, *, nullable=False):
    return sa.Column(name, DATETIME(fsp=6), nullable=nullable)


def create(name, *columns, updated=False):
    timestamps = [clock("created_at")]
    if updated:
        timestamps.append(clock("updated_at"))
    op.create_table(name, uuid_field("id", primary_key=True), *timestamps, *columns, **OPTIONS)


def upgrade():
    if not op.get_context().as_sql and set(TABLES).intersection(
        sa.inspect(op.get_bind()).get_table_names()
    ):
        raise RuntimeError("Existing table name conflicts with Phase 3 migration")
    create(
        "artifacts",
        uuid_field("project_id", "projects.id"),
        uuid_field("iteration_id", "iterations.id"),
        sa.Column("build_input_hash", sa.String(64), nullable=False),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        sa.Column("git_tree_sha", sa.String(64), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.UniqueConstraint("project_id", "build_input_hash"),
    )
    create(
        "tasks",
        uuid_field("project_id", "projects.id"),
        uuid_field("iteration_id", "iterations.id"),
        uuid_field("environment_id", "environments.id"),
        uuid_field("requested_by", "users.id", nullable=True),
        uuid_field("artifact_id", "artifacts.id", nullable=True),
        uuid_field("lease_token", nullable=True),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        sa.Column("build_input_hash", sa.String(64), nullable=False),
        sa.Column("build_config", sa.JSON(), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False, unique=True),
        sa.Column("trace_id", sa.String(64)),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("stage", sa.String(32)),
        sa.Column("attempts", sa.Integer(), nullable=False),
        clock("available_at"),
        clock("lease_until", nullable=True),
        clock("dispatched_at", nullable=True),
        sa.Column("error_code", sa.String(48)),
        updated=True,
    )
    op.create_index("ix_tasks_project_status", "tasks", ["project_id", "status"])
    op.create_index("ix_tasks_redelivery", "tasks", ["status", "available_at"])
    create(
        "outbox_events",
        uuid_field("task_id", "tasks.id"),
        clock("available_at"),
        clock("delivered_at", nullable=True),
    )
    op.create_index("ix_outbox_delivery", "outbox_events", ["delivered_at", "available_at"])
    create(
        "builds",
        uuid_field("task_id", "tasks.id", unique=True),
        uuid_field("artifact_id", "artifacts.id", nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        updated=True,
    )
    create(
        "deployments",
        uuid_field("task_id", "tasks.id", unique=True),
        uuid_field("artifact_id", "artifacts.id"),
        uuid_field("previous_artifact_id", "artifacts.id", nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("recovery_result", sa.Text()),
        sa.Column("target_snapshot", sa.JSON(), nullable=False),
        updated=True,
    )
    op.add_column("environments", uuid_field("current_artifact_id", nullable=True))
    op.create_foreign_key(
        "fk_environments_current_artifact_id_artifacts",
        "environments",
        "artifacts",
        ["current_artifact_id"],
        ["id"],
    )


def downgrade():
    op.drop_constraint(
        "fk_environments_current_artifact_id_artifacts", "environments", type_="foreignkey"
    )
    op.drop_column("environments", "current_artifact_id")
    for table in reversed(TABLES):
        op.drop_table(table)
