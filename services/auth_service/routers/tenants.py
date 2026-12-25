"""Phase 31 SaaS multi-tenant workspace provisioning and invitation endpoints."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Cookie, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.auth_service.tenant_models import TenantInviteModel, TenantMemberModel, TenantModel
from shared.auth_utils import DEFAULT_ROLE, DEFAULT_TENANT_ID, decode_jwt_token
from shared.events_topics import TOPIC_SAAS_TENANT_PROVISIONED
from shared.schemas_phase31_saas import (
    TenantCreateRequest,
    TenantInviteAcceptResponse,
    TenantInviteRecord,
    TenantInviteRequest,
    TenantMemberRecord,
    TenantRecord,
)

INVITE_TTL_HOURS = 72
_bearer = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/api/v1/tenants", tags=["saas-tenants"])


@dataclass(frozen=True)
class CallerClaims:
    user_id: str
    email: str | None
    role: str
    tenant_id: str


def ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _err(code: int, error_code: str, detail: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"error_code": error_code, "detail": detail})


def get_caller_claims(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    ops_session: str | None = Cookie(default=None),
) -> CallerClaims:
    from services.auth_service import main as auth_main

    raw_token = credentials.credentials if credentials and credentials.credentials else ops_session
    if not raw_token:
        raise _err(status.HTTP_401_UNAUTHORIZED, "AUTH_REQUIRED", "Missing Bearer token or ops_session cookie.")
    decoded = decode_jwt_token(raw_token, auth_main.settings.jwt_secret_key, auth_main.settings.jwt_algorithm)
    user_id = str(decoded.get("sub") or "").strip()
    if not user_id:
        raise _err(status.HTTP_401_UNAUTHORIZED, "AUTH_REQUIRED", "Invalid token subject.")
    return CallerClaims(
        user_id=user_id, email=decoded.get("email"),
        role=str(decoded.get("role") or DEFAULT_ROLE).strip().lower(),
        tenant_id=str(decoded.get("tenant_id") or DEFAULT_TENANT_ID).strip(),
    )


def get_tenant_membership(session: Session, tenant_id: str, user_id: str) -> TenantMemberModel | None:
    return session.scalar(
        select(TenantMemberModel).where(
            TenantMemberModel.tenant_id == tenant_id, TenantMemberModel.user_id == user_id
        )
    )


def require_tenant_member(
    session: Session, tenant_id: str, caller: CallerClaims, *, allowed_roles: frozenset[str] | None = None
) -> TenantMemberModel:
    member = get_tenant_membership(session, tenant_id, caller.user_id)
    if member is None:
        raise _err(status.HTTP_403_FORBIDDEN, "TENANT_ACCESS_DENIED", f"Access denied to tenant '{tenant_id}'.")
    if allowed_roles is not None and member.role not in allowed_roles:
        raise _err(status.HTTP_403_FORBIDDEN, "INSUFFICIENT_ROLE", f"Role '{member.role}' cannot perform this action.")
    return member


@router.post("", response_model=TenantRecord, status_code=status.HTTP_201_CREATED)
async def create_tenant(payload: TenantCreateRequest, caller: CallerClaims = Depends(get_caller_claims)) -> TenantRecord:
    from services.auth_service import main as auth_main

    if caller.role == "viewer":
        raise _err(status.HTTP_403_FORBIDDEN, "INSUFFICIENT_ROLE", "Viewers cannot provision tenants.")
    now = datetime.now(UTC)
    tenant_id = f"t_{payload.slug.replace('-', '_')}"
    with auth_main.get_auth_session() as session:
        if session.scalar(select(TenantModel).where(TenantModel.slug == payload.slug)) is not None:
            raise _err(status.HTTP_409_CONFLICT, "TENANT_SLUG_CONFLICT", f"Slug '{payload.slug}' already exists.")
        if session.get(TenantModel, tenant_id) is not None:
            tenant_id = f"{tenant_id}_{uuid4().hex[:6]}"
        session.add_all([
            TenantModel(
                tenant_id=tenant_id, name=payload.name.strip(), slug=payload.slug, plan_tier="free",
                owner_user_id=caller.user_id, status="active", created_at=now, updated_at=now,
            ),
            TenantMemberModel(
                id=f"tm_{uuid4().hex[:12]}", tenant_id=tenant_id,
                user_id=caller.user_id, email=caller.email, role="owner", joined_at=now,
            ),
        ])
        session.commit()
    await auth_main.event_bus.publish(
        TOPIC_SAAS_TENANT_PROVISIONED,
        {"tenant_id": tenant_id, "slug": payload.slug, "plan_tier": "free", "owner_user_id": caller.user_id, "created_at": now.isoformat()},
        key=tenant_id,
    )
    member_rec = TenantMemberRecord(user_id=caller.user_id, email=caller.email, role="owner", joined_at=now.isoformat())
    return TenantRecord(
        tenant_id=tenant_id, name=payload.name.strip(), slug=payload.slug, plan_tier="free",
        owner_user_id=caller.user_id, creator_role="owner", status="active", members=[member_rec], created_at=now.isoformat(),
    )


@router.get("/{tenant_id}", response_model=TenantRecord)
def get_tenant(tenant_id: str, caller: CallerClaims = Depends(get_caller_claims)) -> TenantRecord:
    from services.auth_service import main as auth_main

    with auth_main.get_auth_session() as session:
        require_tenant_member(session, tenant_id, caller)
        tenant = session.get(TenantModel, tenant_id)
        if tenant is None:
            raise _err(status.HTTP_404_NOT_FOUND, "TENANT_NOT_FOUND", "Tenant not found.")
        rows = list(session.scalars(select(TenantMemberModel).where(TenantMemberModel.tenant_id == tenant_id)))
        members = [
            TenantMemberRecord(user_id=m.user_id, email=m.email, role=m.role, joined_at=ensure_utc(m.joined_at).isoformat())
            for m in rows
        ]
        return TenantRecord(
            tenant_id=tenant.tenant_id, name=tenant.name, slug=tenant.slug, plan_tier=tenant.plan_tier,
            owner_user_id=tenant.owner_user_id, creator_role="owner", status=tenant.status,
            members=members, created_at=ensure_utc(tenant.created_at).isoformat(),
        )


@router.post("/{tenant_id}/invites", response_model=TenantInviteRecord, status_code=status.HTTP_201_CREATED)
def create_invite(tenant_id: str, payload: TenantInviteRequest, caller: CallerClaims = Depends(get_caller_claims)) -> TenantInviteRecord:
    from services.auth_service import main as auth_main

    with auth_main.get_auth_session() as session:
        member = require_tenant_member(session, tenant_id, caller, allowed_roles=frozenset({"owner", "admin", "developer"}))
        if payload.role in ("owner", "admin") and member.role not in ("owner", "admin"):
            raise _err(status.HTTP_403_FORBIDDEN, "INSUFFICIENT_ROLE", "Only owner/admin can invite owner or admin roles.")
        now = datetime.now(UTC)
        expires_at = now + timedelta(hours=INVITE_TTL_HOURS)
        invite = TenantInviteModel(
            invite_id=f"inv_{uuid4().hex[:12]}", invite_token=f"tinv_{secrets.token_urlsafe(24)}",
            tenant_id=tenant_id, email=payload.email.strip().lower(), role=payload.role,
            invited_by=caller.user_id, status="pending", expires_at=expires_at, created_at=now,
        )
        session.add(invite)
        session.commit()
        return TenantInviteRecord(
            invite_id=invite.invite_id, invite_token=invite.invite_token, tenant_id=tenant_id,
            email=invite.email, role=invite.role, status="pending", invited_by=caller.user_id,
            expires_at=expires_at.isoformat(), created_at=now.isoformat(),
        )


@router.post("/invites/{invite_token}/accept", response_model=TenantInviteAcceptResponse)
def accept_invite(invite_token: str, caller: CallerClaims = Depends(get_caller_claims)) -> TenantInviteAcceptResponse:
    from services.auth_service import main as auth_main

    now = datetime.now(UTC)
    with auth_main.get_auth_session() as session:
        invite = session.scalar(select(TenantInviteModel).where(TenantInviteModel.invite_token == invite_token))
        if invite is None:
            raise _err(status.HTTP_404_NOT_FOUND, "INVITE_NOT_FOUND", "Invite not found.")
        if invite.status != "pending" or invite.accepted_at is not None or ensure_utc(invite.expires_at) <= now:
            if invite.status == "pending" and ensure_utc(invite.expires_at) <= now:
                invite.status = "expired"
                session.commit()
            raise _err(status.HTTP_410_GONE, "INVITE_EXPIRED_OR_USED", "Invite is expired or already accepted.")
        existing_member = get_tenant_membership(session, invite.tenant_id, caller.user_id)
        if existing_member is None:
            session.add(TenantMemberModel(
                id=f"tm_{uuid4().hex[:12]}", tenant_id=invite.tenant_id,
                user_id=caller.user_id, email=caller.email or invite.email, role=invite.role, joined_at=now,
            ))
        else:
            existing_member.role = invite.role
        invite.status, invite.accepted_at, invite.accepted_by = "accepted", now, caller.user_id
        session.commit()
        return TenantInviteAcceptResponse(
            accepted=True, invite_id=invite.invite_id, tenant_id=invite.tenant_id,
            user_id=caller.user_id, role=invite.role, accepted_at=now.isoformat(),
        )
