"""Phase 31 per-tenant encrypted BYOK Secrets Vault endpoints (zero-plaintext)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select

from services.auth_service.routers.tenants import (
    CallerClaims,
    ensure_utc,
    get_caller_claims,
    require_tenant_member,
)
from services.auth_service.tenant_models import TenantSecretModel
from services.auth_service.vault_crypto import encrypt_secret, mask_secret, secret_fingerprint
from shared.events_topics import TOPIC_SAAS_SECRET_ROTATED
from shared.schemas_phase31_saas import (
    VaultRotateRequest,
    VaultSecretListResponse,
    VaultSecretMetadata,
    VaultSecretUpsertRequest,
)

_VAULT_WRITE_ROLES = frozenset({"owner", "admin"})
HITL_POLICY_NAME = "saas_secret_rotate"
router = APIRouter(prefix="/api/v1/tenants/{tenant_id}/secrets", tags=["saas-vault"])


def _to_metadata(row: TenantSecretModel) -> VaultSecretMetadata:
    return VaultSecretMetadata(
        tenant_id=row.tenant_id, provider=row.provider, masked_preview=row.masked_preview,
        fingerprint_sha256=row.fingerprint_sha256, key_version=row.key_version,
        updated_at=ensure_utc(row.updated_at).isoformat(),
    )


def _raise_hitl_required() -> None:
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "error_code": "HITL_APPROVAL_REQUIRED",
            "policy": HITL_POLICY_NAME,
            "risk_level": "HIGH",
            "allow_auto_approve": False,
            "detail": f"Explicit HITL approval is required under policy '{HITL_POLICY_NAME}'.",
        },
    )


def _get_secret_row(session: Any, tenant_id: str, provider: str) -> TenantSecretModel | None:
    return session.scalar(
        select(TenantSecretModel).where(
            TenantSecretModel.tenant_id == tenant_id, TenantSecretModel.provider == provider
        )
    )


@router.put("", response_model=VaultSecretMetadata)
def upsert_secret(
    tenant_id: str, payload: VaultSecretUpsertRequest, caller: CallerClaims = Depends(get_caller_claims)
) -> VaultSecretMetadata:
    from services.auth_service import main as auth_main

    now = datetime.now(UTC)
    ciphertext = encrypt_secret(tenant_id, payload.secret_value)
    masked = mask_secret(payload.secret_value)
    fingerprint = secret_fingerprint(payload.secret_value)

    with auth_main.get_auth_session() as session:
        require_tenant_member(session, tenant_id, caller, allowed_roles=_VAULT_WRITE_ROLES)
        row = _get_secret_row(session, tenant_id, payload.provider)
        if row is None:
            row = TenantSecretModel(
                secret_id=f"sec_{uuid4().hex[:12]}", tenant_id=tenant_id, provider=payload.provider,
                ciphertext=ciphertext, masked_preview=masked, fingerprint_sha256=fingerprint,
                key_version=1, updated_by=caller.user_id, created_at=now, updated_at=now,
            )
            session.add(row)
        else:
            row.ciphertext, row.masked_preview, row.fingerprint_sha256 = ciphertext, masked, fingerprint
            row.key_version += 1
            row.updated_by, row.updated_at = caller.user_id, now
        session.commit()
        session.refresh(row)
        return _to_metadata(row)


@router.get("", response_model=VaultSecretListResponse)
def list_secrets_metadata(tenant_id: str, caller: CallerClaims = Depends(get_caller_claims)) -> VaultSecretListResponse:
    from services.auth_service import main as auth_main

    with auth_main.get_auth_session() as session:
        require_tenant_member(session, tenant_id, caller)
        rows = list(
            session.scalars(
                select(TenantSecretModel)
                .where(TenantSecretModel.tenant_id == tenant_id)
                .order_by(TenantSecretModel.provider.asc())
            )
        )
        items = [_to_metadata(row) for row in rows]
        return VaultSecretListResponse(tenant_id=tenant_id, count=len(items), secrets=items)


@router.post("/{provider}/rotate", response_model=VaultSecretMetadata)
async def rotate_secret(
    tenant_id: str, provider: str, payload: VaultRotateRequest, caller: CallerClaims = Depends(get_caller_claims)
) -> VaultSecretMetadata:
    from services.auth_service import main as auth_main

    with auth_main.get_auth_session() as session:
        require_tenant_member(session, tenant_id, caller, allowed_roles=_VAULT_WRITE_ROLES)
        if not payload.hitl_approved:
            _raise_hitl_required()
        row = _get_secret_row(session, tenant_id, provider)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error_code": "SECRET_NOT_FOUND", "detail": f"Secret for provider '{provider}' not found."},
            )
        row.ciphertext = encrypt_secret(tenant_id, payload.new_secret_value)
        row.masked_preview = mask_secret(payload.new_secret_value)
        row.fingerprint_sha256 = secret_fingerprint(payload.new_secret_value)
        row.key_version += 1
        row.updated_by, row.updated_at = caller.user_id, datetime.now(UTC)
        session.commit()
        session.refresh(row)
        metadata = _to_metadata(row)

    event_payload: dict[str, Any] = {
        "tenant_id": tenant_id, "provider": provider, "action": "rotated",
        "key_version": metadata.key_version, "masked_preview": metadata.masked_preview,
        "fingerprint_sha256": metadata.fingerprint_sha256, "approval_id": payload.approval_id,
        "actor_user_id": caller.user_id, "timestamp": metadata.updated_at,
    }
    await auth_main.event_bus.publish(TOPIC_SAAS_SECRET_ROTATED, event_payload, key=f"{tenant_id}:{provider}")
    return metadata


@router.delete("/{provider}")
async def delete_secret(
    tenant_id: str,
    provider: str,
    hitl_approved: bool = Query(default=False),
    approval_id: str | None = Query(default=None),
    x_hitl_approved: str | None = Header(default=None, alias="X-HITL-Approved"),
    caller: CallerClaims = Depends(get_caller_claims),
) -> dict[str, Any]:
    from services.auth_service import main as auth_main

    approved = hitl_approved or str(x_hitl_approved or "").strip().lower() in ("true", "1", "yes")
    with auth_main.get_auth_session() as session:
        require_tenant_member(session, tenant_id, caller, allowed_roles=_VAULT_WRITE_ROLES)
        if not approved:
            _raise_hitl_required()
        row = _get_secret_row(session, tenant_id, provider)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error_code": "SECRET_NOT_FOUND", "detail": f"Secret for provider '{provider}' not found."},
            )
        prev_version = row.key_version
        session.delete(row)
        session.commit()

    await auth_main.event_bus.publish(
        TOPIC_SAAS_SECRET_ROTATED,
        {
            "tenant_id": tenant_id, "provider": provider, "action": "deleted",
            "key_version": prev_version, "approval_id": approval_id,
            "actor_user_id": caller.user_id, "timestamp": datetime.now(UTC).isoformat(),
        },
        key=f"{tenant_id}:{provider}",
    )
    return {"deleted": True, "tenant_id": tenant_id, "provider": provider, "action": "deleted"}
