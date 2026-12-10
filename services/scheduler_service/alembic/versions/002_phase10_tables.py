"""Phase 10 Postgres tables: kg_edges, playbooks, mcp_tool_pins.

Revision ID: 002_phase10_tables
Revises: 001_initial_schema
Create Date: 2026-12-10 11:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "002_phase10_tables"
down_revision: str | None = "001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("kg_edges"):
        op.create_table(
            "kg_edges",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), nullable=False, server_default="default"),
            sa.Column("source_entity", sa.String(length=255), nullable=False),
            sa.Column("relation", sa.String(length=128), nullable=False),
            sa.Column("target_entity", sa.String(length=255), nullable=False),
            sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
            sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
            sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
        )
    kg_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("kg_edges")}
    if "ix_kg_edges_tenant_source_valid" not in kg_indexes:
        op.create_index(
            "ix_kg_edges_tenant_source_valid",
            "kg_edges",
            ["tenant_id", "source_entity", "valid_to"],
        )

    if not inspector.has_table("playbooks"):
        op.create_table(
            "playbooks",
            sa.Column("playbook_id", sa.String(length=64), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), nullable=False, server_default="default"),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("dag_json", sa.Text(), nullable=False),
            sa.Column("trigger_cron", sa.String(length=120), nullable=True),
            sa.Column("trigger_topic", sa.String(length=128), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    pb_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("playbooks")}
    if "ix_playbooks_tenant_id" not in pb_indexes:
        op.create_index("ix_playbooks_tenant_id", "playbooks", ["tenant_id"])

    if not inspector.has_table("mcp_tool_pins"):
        op.create_table(
            "mcp_tool_pins",
            sa.Column("server_name", sa.String(length=128), primary_key=True),
            sa.Column("tool_name", sa.String(length=128), primary_key=True),
            sa.Column("schema_sha256", sa.String(length=64), nullable=False),
            sa.Column("approved_by", sa.String(length=128), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("mcp_tool_pins"):
        op.drop_table("mcp_tool_pins")
    if inspector.has_table("playbooks"):
        pb_indexes = {idx["name"] for idx in inspector.get_indexes("playbooks")}
        if "ix_playbooks_tenant_id" in pb_indexes:
            op.drop_index("ix_playbooks_tenant_id", table_name="playbooks")
        op.drop_table("playbooks")
    if inspector.has_table("kg_edges"):
        kg_indexes = {idx["name"] for idx in inspector.get_indexes("kg_edges")}
        if "ix_kg_edges_tenant_source_valid" in kg_indexes:
            op.drop_index("ix_kg_edges_tenant_source_valid", table_name="kg_edges")
        op.drop_table("kg_edges")
