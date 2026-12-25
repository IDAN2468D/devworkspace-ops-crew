"""Phase 31 shared Pydantic schemas for multi-tenant onboarding and BYOK Secrets Vault."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

TenantRole = Literal["owner", "admin", "developer", "viewer"]
InviteStatus = Literal["pending", "accepted", "expired", "revoked"]


class TenantCreateRequest(BaseModel):
    """Request payload to provision a new isolated SaaS tenant workspace."""

    name: str = Field(..., min_length=2, max_length=120)
    slug: str = Field(..., min_length=2, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")


class TenantMemberRecord(BaseModel):
    """Membership entry binding a user to a tenant with a scoped RBAC role."""

    user_id: str = Field(..., min_length=1, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    role: TenantRole
    joined_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class TenantRecord(BaseModel):
    """Public metadata for a provisioned tenant workspace."""

    tenant_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=2, max_length=120)
    slug: str = Field(..., min_length=2, max_length=63)
    plan_tier: str = Field(default="free", max_length=32)
    owner_user_id: str = Field(..., min_length=1, max_length=64)
    creator_role: TenantRole = "owner"
    status: str = Field(default="active", max_length=32)
    members: list[TenantMemberRecord] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class TenantInviteRequest(BaseModel):
    """Request payload to invite a teammate to a tenant workspace (72h TTL)."""

    email: str = Field(..., min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: TenantRole = "developer"


class TenantInviteRecord(BaseModel):
    """Created or inspected workspace invitation metadata."""

    invite_id: str = Field(..., min_length=1, max_length=64)
    invite_token: str = Field(..., min_length=8, max_length=128)
    tenant_id: str = Field(..., min_length=1, max_length=64)
    email: str = Field(..., max_length=255)
    role: TenantRole
    status: InviteStatus = "pending"
    invited_by: str = Field(..., min_length=1, max_length=64)
    expires_at: str
    accepted_at: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class TenantInviteAcceptResponse(BaseModel):
    """Confirmation returned after accepting a valid workspace invitation."""

    accepted: bool = True
    invite_id: str
    tenant_id: str
    user_id: str
    role: TenantRole
    accepted_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class VaultSecretUpsertRequest(BaseModel):
    """Write-only payload for storing an encrypted BYOK provider secret."""

    provider: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]{1,63}$")
    secret_value: str = Field(..., min_length=4, max_length=4096)


class VaultSecretMetadata(BaseModel):
    """Zero-plaintext metadata representation of a stored tenant BYOK secret."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(..., min_length=1, max_length=64)
    provider: str = Field(..., min_length=2, max_length=64)
    masked_preview: str = Field(..., min_length=3, max_length=64)
    fingerprint_sha256: str = Field(..., min_length=16, max_length=64)
    key_version: int = Field(..., ge=1)
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class VaultSecretListResponse(BaseModel):
    """List wrapper containing strictly masked BYOK secret metadata."""

    tenant_id: str
    count: int = 0
    secrets: list[VaultSecretMetadata] = Field(default_factory=list)


class VaultRotateRequest(BaseModel):
    """HITL-gated secret rotation payload (policy: saas_secret_rotate)."""

    model_config = ConfigDict(populate_by_name=True)

    new_secret_value: str = Field(
        ...,
        min_length=4,
        max_length=4096,
        validation_alias=AliasChoices("new_secret_value", "secret_value"),
    )
    hitl_approved: bool = False
    approval_id: str | None = Field(default=None, max_length=128)
    reason: str = Field(default="", max_length=300)
