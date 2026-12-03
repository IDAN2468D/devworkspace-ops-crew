"""Initial scheduler_service schema.

Revision ID: 001_initial_schema
Revises:
Create Date: 2026-12-03 10:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("scheduled_jobs"):
        op.create_table(
            "scheduled_jobs",
            sa.Column("job_id", sa.String(length=120), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), nullable=False, server_default="default"),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("job_type", sa.String(length=64), nullable=False),
            sa.Column("interval_minutes", sa.Integer(), nullable=False, server_default="60"),
            sa.Column("cron_expression", sa.String(length=120), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_status", sa.String(length=32), nullable=True),
            sa.Column("last_result", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    job_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("scheduled_jobs")}
    if "ix_scheduled_jobs_tenant_id" not in job_indexes:
        op.create_index("ix_scheduled_jobs_tenant_id", "scheduled_jobs", ["tenant_id"])
    if "ix_scheduled_jobs_job_type" not in job_indexes:
        op.create_index("ix_scheduled_jobs_job_type", "scheduled_jobs", ["job_type"])

    if not inspector.has_table("job_runs"):
        op.create_table(
            "job_runs",
            sa.Column("run_id", sa.String(length=36), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), nullable=False, server_default="default"),
            sa.Column(
                "job_id",
                sa.String(length=120),
                sa.ForeignKey("scheduled_jobs.job_id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("result", sa.JSON(), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
        )
    run_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("job_runs")}
    for idx_name, cols in (
        ("ix_job_runs_tenant_id", ["tenant_id"]),
        ("ix_job_runs_job_id", ["job_id"]),
        ("ix_job_runs_status", ["status"]),
    ):
        if idx_name not in run_indexes:
            op.create_index(idx_name, "job_runs", cols)


def downgrade() -> None:
    op.drop_index("ix_job_runs_status", table_name="job_runs")
    op.drop_index("ix_job_runs_job_id", table_name="job_runs")
    op.drop_index("ix_job_runs_tenant_id", table_name="job_runs")
    op.drop_table("job_runs")
    op.drop_index("ix_scheduled_jobs_job_type", table_name="scheduled_jobs")
    op.drop_index("ix_scheduled_jobs_tenant_id", table_name="scheduled_jobs")
    op.drop_table("scheduled_jobs")
