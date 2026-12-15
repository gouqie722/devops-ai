"""Phase 4 promotions, confirmations, approvals and the unique release fact.

The Phase 3 per-task ``deployments`` rows become ``deployment_attempts``; ``deployments``
now holds deployment requests (SPEC §16.1) and each request may have several attempts.

Revision ID: 0004_phase4_release
Revises: 0003_phase3_cicd
"""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME

from alembic import op

revision = "0004_phase4_release"
down_revision = "0003_phase3_cicd"
branch_labels = None
depends_on = None

OPTIONS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}
NEW_TABLES = ("deployment_attempts", "iteration_validations", "approvals", "released_iterations")


def uuid_field(name, target=None, *, nullable=False, **options):
    args = (sa.ForeignKey(target),) if target else ()
    return sa.Column(name, sa.CHAR(36), *args, nullable=nullable, **options)


def clock(name, *, nullable=False):
    return sa.Column(name, DATETIME(fsp=6), nullable=nullable)


def create(name, *columns, updated=False, primary=True):
    timestamps = [clock("created_at")]
    if updated:
        timestamps.append(clock("updated_at"))
    key = [uuid_field("id", primary_key=True)] if primary else []
    op.create_table(name, *key, *timestamps, *columns, **OPTIONS)


def add_reference(table, column, target="artifacts"):
    op.add_column(table, uuid_field(column, nullable=True))
    op.create_foreign_key(f"fk_{table}_{column}_{target}", table, target, [column], ["id"])


def drop_reference(table, column, target="artifacts"):
    op.drop_constraint(f"fk_{table}_{column}_{target}", table, type_="foreignkey")
    op.drop_column(table, column)


def attempt_columns(*, with_request):
    columns = [
        uuid_field("task_id", "tasks.id", unique=True),
        uuid_field("artifact_id", "artifacts.id"),
        uuid_field("previous_artifact_id", "artifacts.id", nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("recovery_result", sa.Text()),
        sa.Column("target_snapshot", sa.JSON(), nullable=False),
    ]
    if with_request:
        columns.append(uuid_field("deployment_id", nullable=True))
    return columns


def upgrade():
    if not op.get_context().as_sql and set(NEW_TABLES).intersection(
        sa.inspect(op.get_bind()).get_table_names()
    ):
        raise RuntimeError("Existing table name conflicts with Phase 4 migration")

    # 1. Move per-task execution records to deployment_attempts.
    create("deployment_attempts", *attempt_columns(with_request=True), updated=True)
    op.execute(
        "INSERT INTO deployment_attempts (id, created_at, updated_at, task_id, artifact_id, "
        "previous_artifact_id, status, recovery_result, target_snapshot) "
        "SELECT id, created_at, updated_at, task_id, artifact_id, previous_artifact_id, "
        "status, recovery_result, target_snapshot FROM deployments"
    )
    op.drop_table("deployments")

    # 2. Deployment requests.
    create(
        "deployments",
        uuid_field("project_id", "projects.id"),
        uuid_field("iteration_id", "iterations.id", nullable=True),
        uuid_field("environment_id", "environments.id"),
        uuid_field("artifact_id", "artifacts.id", nullable=True),
        sa.Column("candidate_revision", sa.Integer()),
        sa.Column("operation_type", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        uuid_field("previous_artifact_id", "artifacts.id", nullable=True),
        sa.Column("expected_commit_sha", sa.String(64)),
        uuid_field("requested_by", "users.id", nullable=True),
        sa.Column("reason", sa.Text()),
        sa.Column("error_code", sa.String(48)),
        sa.Column("recovery_result", sa.Text()),
        updated=True,
    )
    op.create_index(
        "ix_deployments_iteration_env", "deployments", ["iteration_id", "environment_id"]
    )
    op.create_index("ix_deployments_project_status", "deployments", ["project_id", "status"])

    # 3. Tasks know their kind and request; operational rollbacks have no iteration.
    op.add_column("tasks", sa.Column("kind", sa.String(16), server_default="DEV", nullable=False))
    op.add_column("tasks", uuid_field("deployment_id", nullable=True))
    op.create_foreign_key(
        "fk_tasks_deployment_id_deployments", "tasks", "deployments", ["deployment_id"], ["id"]
    )
    op.alter_column("tasks", "iteration_id", existing_type=sa.CHAR(36), nullable=True)

    # Backfill one DEV request per existing Phase 3 task (attempt ids are reused when present).
    op.execute(
        "INSERT INTO deployments (id, created_at, updated_at, project_id, iteration_id, "
        "environment_id, artifact_id, candidate_revision, operation_type, status, "
        "previous_artifact_id, expected_commit_sha, requested_by, error_code, recovery_result) "
        "SELECT COALESCE(a.id, t.id), t.created_at, t.updated_at, t.project_id, "
        "t.iteration_id, t.environment_id, COALESCE(a.artifact_id, t.artifact_id), NULL, "
        "'NORMAL', CASE WHEN t.status IN ('PENDING', 'QUEUED', 'RUNNING', 'CANCELING') "
        "THEN 'DEPLOYING' ELSE t.status END, a.previous_artifact_id, t.commit_sha, "
        "t.requested_by, t.error_code, a.recovery_result "
        "FROM tasks t LEFT JOIN deployment_attempts a ON a.task_id = t.id"
    )
    op.execute(
        "UPDATE tasks t LEFT JOIN deployment_attempts a ON a.task_id = t.id "
        "SET t.deployment_id = COALESCE(a.id, t.id)"
    )
    op.execute("UPDATE deployment_attempts SET deployment_id = id")
    op.alter_column(
        "deployment_attempts", "deployment_id", existing_type=sa.CHAR(36), nullable=False
    )
    op.create_foreign_key(
        "fk_deployment_attempts_deployment_id_deployments",
        "deployment_attempts",
        "deployments",
        ["deployment_id"],
        ["id"],
    )

    # 4. Candidate and release facts.
    op.add_column(
        "iterations",
        sa.Column("candidate_revision", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("iterations", sa.Column("candidate_commit_sha", sa.String(64)))
    add_reference("iterations", "candidate_artifact_id")
    op.add_column("iterations", sa.Column("released_commit_sha", sa.String(64)))
    add_reference("iterations", "released_artifact_id")
    op.add_column("iterations", clock("released_at", nullable=True))
    add_reference("projects", "current_production_artifact_id")
    add_reference("merge_requests", "deployment_id", "deployments")

    create(
        "iteration_validations",
        uuid_field("iteration_id", "iterations.id"),
        sa.Column("candidate_revision", sa.Integer(), nullable=False),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        uuid_field("artifact_id", "artifacts.id"),
        uuid_field("confirmed_by", "users.id"),
        clock("confirmed_at"),
        sa.Column("reason", sa.Text()),
        clock("invalidated_at", nullable=True),
    )
    op.create_index(
        "ix_iteration_validations_revision",
        "iteration_validations",
        ["iteration_id", "candidate_revision"],
    )
    create(
        "approvals",
        uuid_field("deployment_id", "deployments.id", unique=True),
        sa.Column("operation_type", sa.String(16), nullable=False),
        uuid_field("requested_by", "users.id"),
        uuid_field("approved_by", "users.id", nullable=True),
        sa.Column("candidate_revision", sa.Integer()),
        uuid_field("artifact_id", "artifacts.id"),
        sa.Column("expected_commit_sha", sa.String(64), nullable=False),
        sa.Column("production_baseline_sha", sa.String(64)),
        uuid_field("production_artifact_id", "artifacts.id", nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        clock("expires_at"),
        clock("decided_at", nullable=True),
        sa.Column("reason", sa.Text()),
        sa.CheckConstraint(
            "approved_by IS NULL OR approved_by <> requested_by", name="separate_approver"
        ),
        updated=True,
    )
    create(
        "released_iterations",
        uuid_field("released_iteration_id", "iterations.id", primary_key=True),
        uuid_field("project_id", "projects.id"),
        uuid_field("deployment_id", "deployments.id", unique=True),
        uuid_field("artifact_id", "artifacts.id"),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        clock("released_at"),
        sa.Column("tag_name", sa.String(128), nullable=False),
        sa.Column("tag_status", sa.String(16), nullable=False),
        clock("tag_checked_at", nullable=True),
        primary=False,
    )


def downgrade():
    for table in ("released_iterations", "approvals", "iteration_validations"):
        op.drop_table(table)
    drop_reference("merge_requests", "deployment_id", "deployments")
    drop_reference("projects", "current_production_artifact_id")
    op.drop_column("iterations", "released_at")
    drop_reference("iterations", "released_artifact_id")
    op.drop_column("iterations", "released_commit_sha")
    drop_reference("iterations", "candidate_artifact_id")
    op.drop_column("iterations", "candidate_commit_sha")
    op.drop_column("iterations", "candidate_revision")

    # Phase 3 only knows DEV tasks that belong to an iteration.
    for statement in (
        "DELETE FROM outbox_events WHERE task_id IN "
        "(SELECT id FROM tasks WHERE kind <> 'DEV' OR iteration_id IS NULL)",
        "DELETE FROM builds WHERE task_id IN "
        "(SELECT id FROM tasks WHERE kind <> 'DEV' OR iteration_id IS NULL)",
        "DELETE FROM deployment_attempts WHERE task_id IN "
        "(SELECT id FROM tasks WHERE kind <> 'DEV' OR iteration_id IS NULL)",
        "DELETE FROM tasks WHERE kind <> 'DEV' OR iteration_id IS NULL",
    ):
        op.execute(statement)
    op.drop_constraint("fk_tasks_deployment_id_deployments", "tasks", type_="foreignkey")
    op.drop_column("tasks", "deployment_id")
    op.drop_column("tasks", "kind")
    op.alter_column("tasks", "iteration_id", existing_type=sa.CHAR(36), nullable=False)

    op.drop_constraint(
        "fk_deployment_attempts_deployment_id_deployments",
        "deployment_attempts",
        type_="foreignkey",
    )
    op.drop_table("deployments")
    create("deployments", *attempt_columns(with_request=False), updated=True)
    op.execute(
        "INSERT INTO deployments (id, created_at, updated_at, task_id, artifact_id, "
        "previous_artifact_id, status, recovery_result, target_snapshot) "
        "SELECT id, created_at, updated_at, task_id, artifact_id, previous_artifact_id, "
        "status, recovery_result, target_snapshot FROM deployment_attempts"
    )
    op.drop_table("deployment_attempts")
