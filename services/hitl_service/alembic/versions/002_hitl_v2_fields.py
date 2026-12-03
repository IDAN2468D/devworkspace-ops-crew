"""Add HITL v2 fields: idempotency_key (UNIQUE), dry_run_preview, ttl_seconds, expires_at, undone_at.

Revision ID: 002_hitl_v2_fields
Revises: 001_initial_schema
Create Date: 2026-12-03 10:05:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "002_hitl_v2_fields"
down_revision: str | None = "001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("pending_actions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("dry_run_preview", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("idempotency_key", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("decision_idempotency_key", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("ttl_seconds", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_unique_constraint(
            "uq_pending_actions_tenant_idempotency",
            ["tenant_id", "idempotency_key"],
        )
        batch_op.create_index("ix_pending_actions_idempotency_key", ["idempotency_key"])
        batch_op.create_index("ix_pending_actions_decision_idempotency_key", ["decision_idempotency_key"])
        batch_op.create_index("ix_pending_actions_expires_at", ["expires_at"])


def downgrade() -> None:
    with op.batch_alter_table("pending_actions", schema=None) as batch_op:
        batch_op.drop_index("ix_pending_actions_expires_at")
        batch_op.drop_index("ix_pending_actions_decision_idempotency_key")
        batch_op.drop_index("ix_pending_actions_idempotency_key")
        batch_op.drop_constraint("uq_pending_actions_tenant_idempotency", type_="unique")
        batch_op.drop_column("undone_at")
        batch_op.drop_column("expires_at")
        batch_op.drop_column("ttl_seconds")
        batch_op.drop_column("decision_idempotency_key")
        batch_op.drop_column("idempotency_key")
        batch_op.drop_column("dry_run_preview")
