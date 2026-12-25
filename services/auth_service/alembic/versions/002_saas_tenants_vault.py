"""Phase 31 SaaS multi-tenant workspaces, invites, and BYOK Vault tables.

Revision ID: 002_saas_tenants_vault
Revises: 001_initial_schema
Create Date: 2026-12-25 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "002_saas_tenants_vault"
down_revision: str | None = "001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ensure_index(inspector: sa.Inspector, table: str, name: str, cols: list[str], *, unique: bool = False) -> None:
    existing = {idx["name"] for idx in inspector.get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, cols, unique=unique)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("tenants"):
        op.create_table(
            "tenants",
            sa.Column("tenant_id", sa.String(length=64), primary_key=True),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("slug", sa.String(length=63), nullable=False),
            sa.Column("plan_tier", sa.String(length=32), nullable=False, server_default="free"),
            sa.Column("owner_user_id", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    _ensure_index(sa.inspect(bind), "tenants", "ix_tenants_slug", ["slug"], unique=True)

    if not sa.inspect(bind).has_table("tenant_members"):
        op.create_table(
            "tenant_members",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(length=64), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=True),
            sa.Column("role", sa.String(length=32), nullable=False, server_default="developer"),
            sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("tenant_id", "user_id", name="uq_tenant_members_tenant_user"),
        )
    insp = sa.inspect(bind)
    _ensure_index(insp, "tenant_members", "ix_tenant_members_tenant_id", ["tenant_id"])
    _ensure_index(insp, "tenant_members", "ix_tenant_members_user_id", ["user_id"])

    if not sa.inspect(bind).has_table("tenant_invites"):
        op.create_table(
            "tenant_invites",
            sa.Column("invite_id", sa.String(length=64), primary_key=True),
            sa.Column("invite_token", sa.String(length=128), nullable=False),
            sa.Column("tenant_id", sa.String(length=64), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE"), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False, server_default="developer"),
            sa.Column("invited_by", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("accepted_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    insp = sa.inspect(bind)
    _ensure_index(insp, "tenant_invites", "ix_tenant_invites_invite_token", ["invite_token"], unique=True)
    _ensure_index(insp, "tenant_invites", "ix_tenant_invites_tenant_id", ["tenant_id"])

    if not sa.inspect(bind).has_table("tenant_secrets"):
        op.create_table(
            "tenant_secrets",
            sa.Column("secret_id", sa.String(length=64), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(length=64), nullable=False),
            sa.Column("ciphertext", sa.Text(), nullable=False),
            sa.Column("masked_preview", sa.String(length=64), nullable=False),
            sa.Column("fingerprint_sha256", sa.String(length=64), nullable=False),
            sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("updated_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("tenant_id", "provider", name="uq_tenant_secrets_tenant_provider"),
        )
    insp = sa.inspect(bind)
    _ensure_index(insp, "tenant_secrets", "ix_tenant_secrets_tenant_id", ["tenant_id"])
    _ensure_index(insp, "tenant_secrets", "ix_tenant_secrets_provider", ["provider"])


def downgrade() -> None:
    op.drop_table("tenant_secrets")
    op.drop_table("tenant_invites")
    op.drop_table("tenant_members")
    op.drop_table("tenants")
