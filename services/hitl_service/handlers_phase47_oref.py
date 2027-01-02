"""Phase 47 HITL v2 execution handler for oref_notify_meeting_pause (MEDIUM, no auto-approve)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from shared.rbac_phase45_oref import PHASE45_OREF_WRITE_ROLES
from shared.schemas_phase45_oref import (
    FORBIDDEN,
    OREF_HITL_REJECTED,
    SAFETY_DISCLAIMER,
    wrap_untrusted_oref,
)
from shared.schemas_phase47_oref import OREF_NOTIFY_MEETING_PAUSE_ACTION

EXECUTED_PHASE47_OREF_ACTIONS: list[dict[str, Any]] = []
_PHASE47_LEDGER_SIGNER = AuditLedgerSigner()
_BLOCKED_STATUSES = frozenset({"pending", "rejected", "expired", "denied", "cancelled", "canceled", "failed"})


def _err(code_http: int, err_code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=code_http,
        detail={"ok": False, "error_code": err_code, "message": message, "executed_write": False, "safety_disclaimer": SAFETY_DISCLAIMER},
    )


def _norm_role(payload: dict[str, Any]) -> str:
    raw = payload.get("_auth_role") or payload.get("caller_role") or payload.get("role") or payload.get("user_role") or "viewer"
    return str(raw).strip().lower()


def build_phase47_oref_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    tid = str(payload.get("tenant_id") or "default").strip() or "default"
    title = str(payload.get("meeting_title") or "פגישה פעילה")[:120]
    draft = str(payload.get("draft_message_he") or "")[:300]
    return {
        "kind": f"phase47_{action_type}",
        "action_type": action_type,
        "tenant_id": tid,
        "meeting_title": title,
        "draft_message_he": draft,
        "untrusted_data": wrap_untrusted_oref(draft or title),
        "guard_allowed": True,
        "risk_level": "MEDIUM",
        "allow_auto_approve": False,
        "ttl_seconds": 900,
        "executed_write": False,
        "ledger_sign_required": True,
    }


def execute_oref_notify_meeting_pause(payload: dict[str, Any]) -> dict[str, Any]:
    """Record signed approval of a meeting-pause notice (no direct third-party send without channel integration)."""
    if _norm_role(payload) not in PHASE45_OREF_WRITE_ROLES:
        raise _err(403, FORBIDDEN, f"{OREF_NOTIFY_MEETING_PAUSE_ACTION} requires operator, developer, or admin role.")
    if payload.get("approved") is False or payload.get("expired") is True:
        raise _err(403, OREF_HITL_REJECTED, "Proposal is not approved or has expired.")
    status = str(payload.get("status") or payload.get("proposal_status") or "").strip().lower()
    if status in _BLOCKED_STATUSES or (status and status not in {"approved", "executed"}):
        raise _err(403, OREF_HITL_REJECTED, f"Proposal status '{status}' cannot execute write.")

    tid = str(payload.get("tenant_id") or "default").strip() or "default"
    ref_id = f"p47_{uuid4().hex[:10]}"
    title = str(payload.get("meeting_title") or "פגישה פעילה")[:120]
    draft = str(payload.get("draft_message_he") or "")[:300]
    receipt = _PHASE47_LEDGER_SIGNER.append_receipt(
        tid, ref_id, {"action_id": ref_id, "action_type": OREF_NOTIFY_MEETING_PAUSE_ACTION, "meeting_title": title, "tenant_id": tid},
    )
    entry: dict[str, Any] = {
        "ok": True,
        "action_type": OREF_NOTIFY_MEETING_PAUSE_ACTION,
        "execution_ref": ref_id,
        "tenant_id": tid,
        "meeting_title": title,
        "draft_message_he": draft,
        "executed_write": True,
        "risk_level": "MEDIUM",
        "allow_auto_approve": False,
        "audit_receipt_id": receipt.receipt_id,
        "untrusted_data": wrap_untrusted_oref(draft or title),
        "safety_disclaimer": SAFETY_DISCLAIMER,
        "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE47_OREF_ACTIONS.append(entry)
    return entry


PHASE47_OREF_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    OREF_NOTIFY_MEETING_PAUSE_ACTION: execute_oref_notify_meeting_pause,
}

__all__ = [
    "EXECUTED_PHASE47_OREF_ACTIONS",
    "PHASE47_OREF_HANDLERS",
    "build_phase47_oref_dry_run_preview",
    "execute_oref_notify_meeting_pause",
]
