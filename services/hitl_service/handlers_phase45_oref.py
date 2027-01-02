"""Phase 45 HITL v2 execution handlers for Pikud HaOref alert subscriptions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.hitl_service.config import get_hitl_settings
from shared.rbac_phase45_oref import PHASE45_OREF_WRITE_ROLES
from shared.schemas_phase45_oref import (
    FORBIDDEN,
    OREF_HITL_REJECTED,
    OREF_INVALID_INPUT,
    OREF_SUBSCRIBE_ACTION,
    OREF_UNSUBSCRIBE_ACTION,
    OREF_UPSTREAM_UNAVAILABLE,
    SAFETY_DISCLAIMER,
    mask_chat_id,
    wrap_untrusted_oref,
)

EXECUTED_PHASE45_OREF_ACTIONS: list[dict[str, Any]] = []
_EXECUTED_BY_IDEM_KEY: dict[str, dict[str, Any]] = {}
MAX_EXECUTED_PHASE45_OREF_ACTIONS = 1000
_PHASE45_OREF_LEDGER_SIGNER = AuditLedgerSigner()
_BLOCKED_STATUSES = frozenset({"pending", "rejected", "expired", "denied", "cancelled", "canceled", "failed"})


def get_phase45_oref_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign Phase 45 Oref HITL receipts."""
    return _PHASE45_OREF_LEDGER_SIGNER


def reset_phase45_oref_state() -> None:
    """Clear in-memory execution history and idempotency cache (tests only)."""
    EXECUTED_PHASE45_OREF_ACTIONS.clear()
    _EXECUTED_BY_IDEM_KEY.clear()


def _error(status_code: int, code: str, message: str) -> HTTPException:
    detail = {"ok": False, "error_code": code, "message": message, "executed_write": False, "safety_disclaimer": SAFETY_DISCLAIMER}
    return HTTPException(status_code=status_code, detail=detail)


def _norm_role(payload: dict[str, Any]) -> str:
    raw = payload.get("_auth_role") or payload.get("caller_role") or payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer"
    return str(raw).strip().lower()


def _tenant_id(payload: dict[str, Any]) -> str:
    return str(payload.get("tenant_id") or "default").strip() or "default"


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except ValueError:
        return None


def _assert_approved(payload: dict[str, Any]) -> None:
    """Block explicitly unapproved, rejected, or expired proposals."""
    if payload.get("approved") is False or payload.get("expired") is True:
        raise _error(403, OREF_HITL_REJECTED, "Proposal is not approved or has expired.")
    status = str(payload.get("status") or payload.get("proposal_status") or payload.get("approval_status") or "").strip().lower()
    if status in _BLOCKED_STATUSES or (status and status not in {"approved", "executed"}):
        raise _error(403, OREF_HITL_REJECTED, f"Proposal status '{status}' cannot execute write.")
    expires_at = _parse_iso_utc(payload.get("expires_at"))
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise _error(403, OREF_HITL_REJECTED, "Proposal has expired and cannot execute write.")
    if "approved_by" in payload and not str(payload.get("approved_by") or "").strip():
        raise _error(403, OREF_HITL_REJECTED, "Proposal missing valid approver identity.")


def _call_oref_subscription_api(
    action_type: str, city: str, tenant_id: str, payload: dict[str, Any],
    *, transport: httpx.BaseTransport | None = None,
) -> list[str]:
    cfg = get_hitl_settings()
    base_url = (cfg.oref_alerts_service_url or "").strip().rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise _error(503, OREF_UPSTREAM_UNAVAILABLE, "Invalid oref_alerts_service_url.")
    timeout = max(1.0, min(float(cfg.oref_alerts_timeout_seconds), 15.0))
    headers = {"X-Tenant-ID": tenant_id}
    try:
        with httpx.Client(timeout=timeout, transport=transport) as http:
            if action_type == OREF_SUBSCRIBE_ACTION:
                body: dict[str, Any] = {"city": city}
                for key in ("profile_name", "chat_id"):
                    if payload.get(key):
                        body[key] = str(payload[key]).strip()
                resp = http.post(f"{base_url}/api/v1/oref/subscriptions", json=body, headers=headers)
            else:
                resp = http.delete(f"{base_url}/api/v1/oref/subscriptions/{quote(city, safe='')}", headers=headers)
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise _error(503, OREF_UPSTREAM_UNAVAILABLE, f"oref-alerts-service call failed: {exc}") from exc
    subs = data.get("subscriptions") if isinstance(data, dict) else None
    return [str(s) for s in subs] if isinstance(subs, list) else []


def build_phase45_oref_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate sanitized dry-run preview for Phase 45 Oref subscription HITL actions."""
    tid, city = _tenant_id(payload), str(payload.get("city") or "").strip()
    profile_name = str(payload.get("profile_name") or "").strip() or None
    verb = "Subscribe" if action_type == OREF_SUBSCRIBE_ACTION else "Unsubscribe"
    return {
        "kind": f"phase45_{action_type}", "action_type": action_type, "tenant_id": tid, "city": city,
        "profile_name": profile_name, "chat_id_masked": mask_chat_id(payload.get("chat_id")),
        "untrusted_data": wrap_untrusted_oref(city), "guard_allowed": bool(city),
        "guard_reason": "ok" if city else "missing_city", "risk_level": "MEDIUM",
        "allow_auto_approve": False, "ttl_seconds": 900, "executed_write": False, "ledger_sign_required": True,
        "summary_line": f"[Oref {verb} MEDIUM] tenant='{tid}' city='{city}' (ttl=900s, allow_auto_approve=False)",
    }


def _execute_oref_action(
    action_type: str, payload: dict[str, Any], *, transport: httpx.BaseTransport | None = None
) -> dict[str, Any]:
    if _norm_role(payload) not in PHASE45_OREF_WRITE_ROLES:
        raise _error(403, FORBIDDEN, f"{action_type} requires operator, developer, or admin role.")
    _assert_approved(payload)
    city = str(payload.get("city") or "").strip()
    if not city:
        raise _error(400, OREF_INVALID_INPUT, f"{action_type} requires a non-empty city.")
    tid = _tenant_id(payload)
    has_idem = bool(str(payload.get("idempotency_key") or "").strip() or payload.get("proposal_id"))
    proposal_id = str(payload.get("proposal_id") or f"orefprop_{uuid4().hex[:10]}").strip()
    cache_key = f"{tid}:{action_type}:{str(payload.get('idempotency_key') or '').strip() or proposal_id}"
    if has_idem and cache_key in _EXECUTED_BY_IDEM_KEY:
        return {**_EXECUTED_BY_IDEM_KEY[cache_key], "idempotent_replay": True}

    preview_raw = payload.get("dry_run_preview") or build_phase45_oref_dry_run_preview(action_type, payload)
    preview_str = preview_raw.strip() if isinstance(preview_raw, str) else str(preview_raw.get("summary_line") or preview_raw)
    subs = _call_oref_subscription_api(action_type, city, tid, payload, transport=transport)
    chat_masked, profile_name = mask_chat_id(payload.get("chat_id")), str(payload.get("profile_name") or "").strip() or None
    ref_id = f"p45_{uuid4().hex[:10]}"
    receipt = _PHASE45_OREF_LEDGER_SIGNER.append_receipt(
        tid, ref_id,
        {"action_id": ref_id, "action_type": action_type, "proposal_id": proposal_id, "risk_level": "MEDIUM",
         "tenant_id": tid, "city": city, "profile_name": profile_name, "chat_id_masked": chat_masked,
         "subscriptions": subs, "dry_run_preview": preview_str},
    )
    entry: dict[str, Any] = {
        "ok": True, "mode": "live", "action_type": action_type, "execution_ref": ref_id, "proposal_id": proposal_id,
        "tenant_id": tid, "city": city, "profile_name": profile_name, "chat_id_masked": chat_masked,
        "subscriptions": subs, "executed_write": True, "risk_level": "MEDIUM", "allow_auto_approve": False,
        "ttl_seconds": 900, "ledger_sign_required": True, "audit_receipt_id": receipt.receipt_id,
        "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json"),
        "idempotent_replay": False, "untrusted_data": wrap_untrusted_oref(city),
        "safety_disclaimer": SAFETY_DISCLAIMER, "executed_at": datetime.now(UTC).isoformat(),
    }
    if has_idem:
        _EXECUTED_BY_IDEM_KEY[cache_key] = entry
    EXECUTED_PHASE45_OREF_ACTIONS.append(entry)
    if len(EXECUTED_PHASE45_OREF_ACTIONS) > MAX_EXECUTED_PHASE45_OREF_ACTIONS:
        del EXECUTED_PHASE45_OREF_ACTIONS[:-MAX_EXECUTED_PHASE45_OREF_ACTIONS]
    return entry


def execute_oref_subscribe_city(payload: dict[str, Any], *, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """Execute MEDIUM-risk HITL city subscription update against oref-alerts-service."""
    return _execute_oref_action(OREF_SUBSCRIBE_ACTION, payload, transport=transport)


def execute_oref_unsubscribe_city(payload: dict[str, Any], *, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """Execute MEDIUM-risk HITL city unsubscription update against oref-alerts-service."""
    return _execute_oref_action(OREF_UNSUBSCRIBE_ACTION, payload, transport=transport)


PHASE45_OREF_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    OREF_SUBSCRIBE_ACTION: execute_oref_subscribe_city,
    OREF_UNSUBSCRIBE_ACTION: execute_oref_unsubscribe_city,
}

__all__ = [
    "EXECUTED_PHASE45_OREF_ACTIONS", "MAX_EXECUTED_PHASE45_OREF_ACTIONS", "PHASE45_OREF_HANDLERS",
    "build_phase45_oref_dry_run_preview", "execute_oref_subscribe_city",
    "execute_oref_unsubscribe_city", "get_phase45_oref_ledger_signer", "reset_phase45_oref_state",
]
