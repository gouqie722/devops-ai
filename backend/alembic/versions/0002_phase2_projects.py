"""Phase 2 projects, environments, iterations and GitLab event inbox."""

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "0002_phase2_projects"
down_revision = "0001_phase1_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not op.get_context().as_sql:
        candidates = {"servers", "iterations", "environments", "merge_requests", "webhook_events"}
        existing = candidates.intersection(sa.inspect(op.get_bind()).get_table_names())
        if existing:
            raise RuntimeError(f"Phase 2 同名表已存在，停止迁移: {sorted(existing)}")
    op.add_column("projects", sa.Column("default_branch", sa.String(length=255), nullable=True))
    op.add_column("projects", sa.Column("project_type", sa.String(length=16), nullable=True))
    op.add_column("projects", sa.Column("build_config", sa.JSON(none_as_null=True), nullable=True))
    op.add_column(
        "projects", sa.Column("repository_checks", sa.JSON(none_as_null=True), nullable=True)
    )
    op.add_column("projects", sa.Column("active_iteration_id", sa.CHAR(36), nullable=True))
    op.add_column(
        "projects",
        sa.Column(
            "readiness_status", sa.String(length=16), server_default="PENDING", nullable=False
        ),
    )
    op.add_column("projects", sa.Column("blocked_reason", sa.String(length=255), nullable=True))
    op.add_column(
        "projects", sa.Column("release_baseline_sha", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "projects", sa.Column("current_production_commit_sha", sa.String(length=64), nullable=True)
    )
    op.add_column("projects", sa.Column("encrypted_webhook_secret", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("gitlab_hook_id", sa.BigInteger(), nullable=True))
    op.create_table(
        "servers",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("host", sa.String(length=253), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("encrypted_private_key", sa.Text(), nullable=False),
        sa.Column("encrypted_passphrase", sa.Text(), nullable=True),
        sa.Column("host_key_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_servers")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "iterations",
        sa.Column("project_id", sa.CHAR(36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column(
            "type",
            sa.Enum(
                "NORMAL",
                "FIX",
                name="iteration_type",
                native_enum=False,
                create_constraint=True,
                length=8,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "DEVELOPING",
                "WAITING_TEST",
                "TESTING",
                "ACCEPTANCE",
                "RELEASED",
                "CANCELED",
                name="iteration_status",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("source_iteration_id", sa.CHAR(36), nullable=True),
        sa.Column("fix_reason", sa.Text(), nullable=True),
        sa.Column("base_commit_sha", sa.String(length=64), nullable=True),
        sa.Column("created_by", sa.CHAR(36), nullable=False),
        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.CheckConstraint(
            "(type = 'FIX' AND source_iteration_id IS NOT NULL AND fix_reason IS NOT NULL) OR "
            "(type = 'NORMAL' AND source_iteration_id IS NULL AND fix_reason IS NULL)",
            name=op.f("ck_iterations_fix_source"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_iterations_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_iterations_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["source_iteration_id"],
            ["iterations.id"],
            name=op.f("fk_iterations_source_iteration_id_iterations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_iterations")),
        sa.UniqueConstraint("project_id", "id", name=op.f("uq_iterations_project_id_id")),
        sa.UniqueConstraint("project_id", "version", name=op.f("uq_iterations_project_id_version")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "environments",
        sa.Column("project_id", sa.CHAR(36), nullable=False),
        sa.Column(
            "name",
            sa.Enum(
                "DEV", "TEST", "UAT", "PROD", name="environmentname", native_enum=False, length=8
            ),
            nullable=False,
        ),
        sa.Column("branch_name", sa.String(length=8), nullable=False),
        sa.Column("server_id", sa.CHAR(36), nullable=True),
        sa.Column("deploy_path", sa.String(length=512), nullable=True),
        sa.Column("runtime_config", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("health_url", sa.String(length=2048), nullable=True),
        sa.Column("current_commit_sha", sa.String(length=64), nullable=True),
        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.CheckConstraint(
            "(name = 'DEV' AND branch_name = 'dev') OR "
            "(name = 'TEST' AND branch_name = 'test') OR "
            "(name = 'UAT' AND branch_name = 'uat') OR "
            "(name = 'PROD' AND branch_name = 'master')",
            name=op.f("ck_environments_fixed_branch"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_environments_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["server_id"], ["servers.id"], name=op.f("fk_environments_server_id_servers")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_environments")),
        sa.UniqueConstraint("project_id", "name", name=op.f("uq_environments_project_id_name")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "merge_requests",
        sa.Column("project_id", sa.CHAR(36), nullable=False),
        sa.Column("iteration_id", sa.CHAR(36), nullable=True),
        sa.Column("gitlab_mr_iid", sa.BigInteger(), nullable=False),
        sa.Column("source_branch", sa.String(length=255), nullable=False),
        sa.Column("target_branch", sa.String(length=255), nullable=False),
        sa.Column("expected_source_sha", sa.String(length=64), nullable=True),
        sa.Column("expected_target_sha", sa.String(length=64), nullable=True),
        sa.Column("merged_commit_sha", sa.String(length=64), nullable=True),
        sa.Column("candidate_revision", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(
            ["iteration_id"],
            ["iterations.id"],
            name=op.f("fk_merge_requests_iteration_id_iterations"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_merge_requests_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_merge_requests")),
        sa.UniqueConstraint(
            "project_id", "gitlab_mr_iid", name=op.f("uq_merge_requests_project_id_gitlab_mr_iid")
        ),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_table(
        "webhook_events",
        sa.Column("project_id", sa.CHAR(36), nullable=False),
        sa.Column("external_event_id", sa.CHAR(36), nullable=True),
        sa.Column("dedupe_key", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="PENDING", nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("id", sa.CHAR(36), nullable=False),
        sa.Column("created_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_webhook_events_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_webhook_events")),
        sa.UniqueConstraint("dedupe_key", name=op.f("uq_webhook_events_dedupe_key")),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        mysql_engine="InnoDB",
    )
    op.create_foreign_key(
        "fk_projects_active_iteration",
        "projects",
        "iterations",
        ["id", "active_iteration_id"],
        ["project_id", "id"],
    )

    for environment, branch in (
        ("DEV", "dev"),
        ("TEST", "test"),
        ("UAT", "uat"),
        ("PROD", "master"),
    ):
        op.execute(
            sa.text(
                "INSERT INTO environments (id, project_id, name, branch_name, "
                "created_at, updated_at) SELECT UUID(), id, :environment, :branch, "
                "UTC_TIMESTAMP(6), UTC_TIMESTAMP(6) FROM projects"
            ).bindparams(
                sa.bindparam("environment", environment, literal_execute=False),
                sa.bindparam("branch", branch, literal_execute=False),
            )
        )


def downgrade() -> None:
    op.drop_constraint("fk_projects_active_iteration", "projects", type_="foreignkey")
    op.drop_table("webhook_events")
    op.drop_table("merge_requests")
    op.drop_table("environments")
    op.drop_table("iterations")
    op.drop_table("servers")
    op.drop_column("projects", "gitlab_hook_id")
    op.drop_column("projects", "encrypted_webhook_secret")
    op.drop_column("projects", "current_production_commit_sha")
    op.drop_column("projects", "release_baseline_sha")
    op.drop_column("projects", "blocked_reason")
    op.drop_column("projects", "readiness_status")
    op.drop_column("projects", "active_iteration_id")
    op.drop_column("projects", "repository_checks")
    op.drop_column("projects", "build_config")
    op.drop_column("projects", "project_type")
    op.drop_column("projects", "default_branch")
