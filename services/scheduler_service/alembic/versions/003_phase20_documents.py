"""Phase 20 Postgres table: ingested_documents.

Revision ID: 003_phase20_documents
Revises: 002_phase10_tables
Create Date: 2026-12-21 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "003_phase20_documents"
down_revision: str | None = "002_phase10_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("ingested_documents"):
        op.create_table(
            "ingested_documents",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("tenant_id", sa.String(length=128), nullable=False, server_default="default"),
            sa.Column("filename", sa.String(length=256), nullable=False, server_default=""),
            sa.Column("content_type", sa.String(length=128), nullable=False, server_default="application/pdf"),
            sa.Column("doc_type", sa.String(length=32), nullable=False, server_default="generic"),
            sa.Column("sha256", sa.String(length=64), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("extracted_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("structured_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("source", sa.String(length=64), nullable=False, server_default="api"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("ingested_documents")}
    if "ix_ingested_documents_tenant_type" not in indexes:
        op.create_index(
            "ix_ingested_documents_tenant_type",
            "ingested_documents",
            ["tenant_id", "doc_type"],
        )
    if "uq_ingested_documents_tenant_sha256" not in indexes:
        op.create_index(
            "uq_ingested_documents_tenant_sha256",
            "ingested_documents",
            ["tenant_id", "sha256"],
            unique=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("ingested_documents"):
        indexes = {idx["name"] for idx in inspector.get_indexes("ingested_documents")}
        if "uq_ingested_documents_tenant_sha256" in indexes:
            op.drop_index("uq_ingested_documents_tenant_sha256", table_name="ingested_documents")
        if "ix_ingested_documents_tenant_type" in indexes:
            op.drop_index("ix_ingested_documents_tenant_type", table_name="ingested_documents")
        op.drop_table("ingested_documents")
