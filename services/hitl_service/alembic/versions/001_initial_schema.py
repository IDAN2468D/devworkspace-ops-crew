"""Initial hitl_service schema.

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
    if not inspector.has_table("pending_actions"):
        op.create_table(
            "pending_actions",
            sa.Column("action_id", sa.String(length=36), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), nullable=False, server_default="default"),
            sa.Column("agent_name", sa.String(length=80), nullable=False),
            sa.Column("action_type", sa.String(length=64), nullable=False),
            sa.Column("risk_level", sa.String(length=16), nullable=False, server_default="MEDIUM"),
            sa.Column("summary", sa.Text(), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("decision_note", sa.Text(), nullable=True),
            sa.Column("execution_result", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    existing_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("pending_actions")}
    for idx_name, cols in (
        ("ix_pending_actions_tenant_id", ["tenant_id"]),
        ("ix_pending_actions_action_type", ["action_type"]),
        ("ix_pending_actions_risk_level", ["risk_level"]),
        ("ix_pending_actions_status", ["status"]),
    ):
        if idx_name not in existing_indexes:
            op.create_index(idx_name, "pending_actions", cols)


def downgrade() -> None:
    op.drop_index("ix_pending_actions_status", table_name="pending_actions")
    op.drop_index("ix_pending_actions_risk_level", table_name="pending_actions")
    op.drop_index("ix_pending_actions_action_type", table_name="pending_actions")
    op.drop_index("ix_pending_actions_tenant_id", table_name="pending_actions")
    op.drop_table("pending_actions")
