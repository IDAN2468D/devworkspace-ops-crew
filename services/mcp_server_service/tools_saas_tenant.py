"""MCP Gateway tools #72 (saas_tenant_provision) & #73 (saas_vault_manage) — Phase 31."""

from __future__ import annotations

import re
import threading
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from services.auth_service.db import get_auth_session, init_auth_db
from services.auth_service.tenant_models import TenantMemberModel, TenantModel, TenantSecretModel
from shared.events_topics import TOPIC_SAAS_SECRET_ROTATED, TOPIC_SAAS_TENANT_PROVISIONED
from shared.rbac import check_tool_rbac

_DB_INIT_LOCK = threading.Lock()
_DB_INITIALIZED = False


def _get_session_factory(session_factory: Any) -> Any:
    global _DB_INITIALIZED
    if session_factory is not None:
        return session_factory
    if not _DB_INITIALIZED:
        with _DB_INIT_LOCK:
            if not _DB_INITIALIZED:
                init_auth_db()
                _DB_INITIALIZED = True
    return get_auth_session

_READ_ROLES = frozenset({"viewer", "operator", "developer", "admin"})
_WRITE_ROLES = frozenset({"developer", "admin"})
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_PROVIDER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")


def _check_access(tool_name: str, caller_role: str, role: str | None, trigger_source: str) -> tuple[str | None, dict[str, Any] | None]:
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, reason = check_tool_rbac(rbac_role, tool_name, trigger_source=trigger_source)
    if not allowed or norm_role not in _READ_ROLES:
        return None, {
            "ok": False, "status_code": 403, "error_code": "FORBIDDEN",
            "detail": reason if not allowed else f"role_forbidden:{norm_role}:{tool_name}",
        }
    return norm_role, None


def _err(status_code: int, error_code: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "status_code": status_code, "error_code": error_code, "detail": detail}


def saas_tenant_provision(
    action: str = "get_workspace",
    tenant_id: str = "default",
    name: str = "",
    slug: str = "",
    email: str = "",
    invite_role: str = "developer",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
    *,
    session_factory: Any = None,
    event_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Inspect/provision isolated SaaS tenant workspaces or prepare 72h teammate invites."""
    norm_role, denied = _check_access("saas_tenant_provision", caller_role, role, trigger_source)
    if denied is not None or norm_role is None:
        return denied or _err(403, "FORBIDDEN", "Access denied.")

    act = (action or "get_workspace").strip().lower()
    tid = (tenant_id or "default").strip()
    make_session = _get_session_factory(session_factory)

    if act == "get_workspace":
        with make_session() as session:
            tenant = session.get(TenantModel, tid)
            if tenant is None:
                return _err(404, "TENANT_NOT_FOUND", f"Tenant '{tid}' not found.")
            members = list(session.scalars(select(TenantMemberModel).where(TenantMemberModel.tenant_id == tid)))
            return {
                "ok": True, "read_only": True, "tenant_id": tenant.tenant_id,
                "name": tenant.name, "slug": tenant.slug, "plan_tier": tenant.plan_tier,
                "member_count": len(members),
            }

    if act == "provision_workspace":
        if norm_role not in _WRITE_ROLES:
            return _err(403, "FORBIDDEN", f"role_forbidden:{norm_role}:provision_workspace")
        clean_slug = slug.strip().lower()
        if not name.strip() or not _SLUG_RE.match(clean_slug):
            return _err(422, "INVALID_TENANT_INPUT", "Valid name and lowercase slug are required.")
        new_tid = f"t_{clean_slug.replace('-', '_')}"
        now = datetime.now(UTC)
        with make_session() as session:
            if session.scalar(select(TenantModel).where(TenantModel.slug == clean_slug)) is not None:
                return _err(409, "TENANT_SLUG_CONFLICT", f"Slug '{clean_slug}' already exists.")
            session.add(TenantModel(
                tenant_id=new_tid, name=name.strip(), slug=clean_slug, plan_tier="free",
                owner_user_id=f"mcp:{norm_role}", status="active", created_at=now, updated_at=now,
            ))
            session.add(TenantMemberModel(
                id=f"tm_{uuid4().hex[:12]}", tenant_id=new_tid,
                user_id=f"mcp:{norm_role}", email=email or None, role="owner", joined_at=now,
            ))
            session.commit()
        payload = {"tenant_id": new_tid, "slug": clean_slug, "plan_tier": "free", "created_at": now.isoformat()}
        if event_sink is not None:
            event_sink.append({"topic": TOPIC_SAAS_TENANT_PROVISIONED, "payload": payload})
        return {"ok": True, "read_only": False, "event_topic": TOPIC_SAAS_TENANT_PROVISIONED, **payload}

    if act == "propose_invite":
        if norm_role not in _WRITE_ROLES:
            return _err(403, "FORBIDDEN", f"role_forbidden:{norm_role}:propose_invite")
        if "@" not in email:
            return _err(422, "INVALID_EMAIL", "Valid invite email is required.")
        target_role = invite_role if invite_role in ("owner", "admin", "developer", "viewer") else "developer"
        return {
            "ok": True, "read_only": False, "hitl_required": False, "tenant_id": tid,
            "email": email.strip().lower(), "invite_role": target_role, "ttl_hours": 72,
        }

    return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'. Allowed: get_workspace, provision_workspace, propose_invite.")


def saas_vault_manage(
    action: str = "list_secrets_metadata",
    tenant_id: str = "default",
    provider: str = "",
    reason: str = "",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
    *,
    session_factory: Any = None,
    event_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """List masked BYOK Vault metadata (Read-Only) or propose HITL-gated rotate/delete."""
    norm_role, denied = _check_access("saas_vault_manage", caller_role, role, trigger_source)
    if denied is not None or norm_role is None:
        return denied or _err(403, "FORBIDDEN", "Access denied.")

    act = (action or "list_secrets_metadata").strip().lower()
    tid = (tenant_id or "default").strip()
    make_session = _get_session_factory(session_factory)

    if act == "list_secrets_metadata":
        with make_session() as session:
            rows = list(
                session.scalars(
                    select(TenantSecretModel)
                    .where(TenantSecretModel.tenant_id == tid)
                    .order_by(TenantSecretModel.provider.asc())
                )
            )
            secrets_meta = [
                {
                    "tenant_id": r.tenant_id,
                    "provider": r.provider,
                    "masked_preview": r.masked_preview,
                    "fingerprint_sha256": r.fingerprint_sha256,
                    "key_version": r.key_version,
                }
                for r in rows
            ]
        return {"ok": True, "read_only": True, "tenant_id": tid, "count": len(secrets_meta), "secrets": secrets_meta}

    if act in ("propose_secret_rotate", "propose_secret_delete"):
        if norm_role not in _WRITE_ROLES:
            return _err(403, "FORBIDDEN", f"role_forbidden:{norm_role}:{act}")
        clean_provider = provider.strip().lower()
        if not _PROVIDER_RE.match(clean_provider):
            return _err(422, "INVALID_PROVIDER", "Valid provider identifier is required.")
        operation = "rotate" if act == "propose_secret_rotate" else "delete"
        draft = {
            "ok": True,
            "hitl_required": True,
            "executed": False,
            "allow_auto_approve": False,
            "approval_action": "saas_secret_rotate",
            "risk_level": "HIGH",
            "ttl_seconds": 900,
            "approval_id": f"hitl_vault_{uuid4().hex[:10]}",
            "tenant_id": tid,
            "provider": clean_provider,
            "operation": operation,
            "reason": reason.strip(),
            "event_topic": TOPIC_SAAS_SECRET_ROTATED,
        }
        if event_sink is not None:
            event_sink.append({"topic": TOPIC_SAAS_SECRET_ROTATED, "payload": draft})
        return draft

    return _err(
        400, "INVALID_ACTION",
        f"Unsupported action '{act}'. Allowed: list_secrets_metadata, propose_secret_rotate, propose_secret_delete.",
    )
