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
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("pending_actions")}
    existing_indexes = {idx["name"] for idx in inspector.get_indexes("pending_actions")}
    existing_uniques = {uc["name"] for uc in inspector.get_unique_constraints("pending_actions")}

    columns_to_add = [
        ("dry_run_preview", sa.Column("dry_run_preview", sa.JSON(), nullable=True)),
        ("idempotency_key", sa.Column("idempotency_key", sa.String(length=128), nullable=True)),
        (
            "decision_idempotency_key",
            sa.Column("decision_idempotency_key", sa.String(length=128), nullable=True),
        ),
        ("ttl_seconds", sa.Column("ttl_seconds", sa.Integer(), nullable=True)),
        ("expires_at", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)),
        ("undone_at", sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True)),
    ]

    with op.batch_alter_table("pending_actions", schema=None) as batch_op:
        for col_name, col_obj in columns_to_add:
            if col_name not in existing_cols:
                batch_op.add_column(col_obj)
        if "uq_pending_actions_tenant_idempotency" not in existing_uniques:
            batch_op.create_unique_constraint(
                "uq_pending_actions_tenant_idempotency",
                ["tenant_id", "idempotency_key"],
            )
        for idx_name, cols in (
            ("ix_pending_actions_idempotency_key", ["idempotency_key"]),
            ("ix_pending_actions_decision_idempotency_key", ["decision_idempotency_key"]),
            ("ix_pending_actions_expires_at", ["expires_at"]),
        ):
            if idx_name not in existing_indexes:
                batch_op.create_index(idx_name, cols)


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
