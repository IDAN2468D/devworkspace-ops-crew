"""Phase 48A HITL v2 handlers for Pikud HaOref Policy, Readiness & Shelter Ops."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from shared import schemas_phase48a_oref as s
from shared.rbac_phase48a_oref import PHASE48A_OREF_WRITE_ROLES
from shared.schemas_phase45_oref import OREF_HITL_REJECTED

EXECUTED_PHASE48A_OREF_ACTIONS: list[dict[str, Any]] = []
MAX_EXECUTED_PHASE48A_OREF_ACTIONS = 1000
_PHASE48A_LEDGER_SIGNER = AuditLedgerSigner()
_BLOCKED_STATUSES = frozenset({"pending", "rejected", "expired", "denied", "cancelled", "canceled", "failed"})
_RISK_LEVEL, _TTL_SECONDS = "MEDIUM", 900
_SAFE_KEYS = ("district", "meeting_id", "item_name", "name", "quantity", "expires_on", "shelter_id", "shelter_status", "reason", "note")


def get_phase48a_oref_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used for Phase 48A HITL receipts."""
    return _PHASE48A_LEDGER_SIGNER


def reset_phase48a_oref_state() -> None:
    """Clear in-memory execution history (tests only)."""
    EXECUTED_PHASE48A_OREF_ACTIONS.clear()


def _err(http_code: int, err_code: str, message: str) -> HTTPException:
    detail = {"ok": False, "error_code": err_code, "message": message, "executed_write": False, "safety_disclaimer": s.OREF_V4_DISCLAIMER}
    return HTTPException(status_code=http_code, detail=detail)


def _norm_role(payload: dict[str, Any]) -> str:
    raw = payload.get("_auth_role") or payload.get("caller_role") or payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer"
    return str(raw).strip().lower()


def _tenant_id(payload: dict[str, Any], *, strict: bool = False) -> str:
    if strict and "tenant_id" in payload and not str(payload.get("tenant_id") or "").strip():
        raise _err(400, s.OREF_V4_TENANT_REQUIRED, "tenant_id must not be empty.")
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
    if payload.get("approved") is False or payload.get("expired") is True:
        raise _err(403, OREF_HITL_REJECTED, "Proposal is not approved or has expired.")
    status = str(payload.get("status") or payload.get("proposal_status") or payload.get("approval_status") or "").strip().lower()
    if status in _BLOCKED_STATUSES or (status and status not in {"approved", "executed"}):
        raise _err(403, OREF_HITL_REJECTED, f"Proposal status '{status}' cannot execute write.")
    expires_at = _parse_iso_utc(payload.get("expires_at"))
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise _err(403, OREF_HITL_REJECTED, "Proposal has expired and cannot execute write.")
    if "approved_by" in payload and not str(payload.get("approved_by") or "").strip():
        raise _err(403, OREF_HITL_REJECTED, "Proposal missing valid approver identity.")


def _draft_he(action_type: str, masked: dict[str, Any]) -> str:
    if action_type == s.OREF_POLICY_MEETING_SHIFT_ACTION:
        return f"טיוטה: העברת פגישה {masked.get('meeting_id') or 'ללא מזהה'} באזור {masked.get('district') or 'האזור'} למתכונת מקוונת בהתאם להנחיות פיקוד העורף."
    if action_type == s.OREF_KIT_MUTATE_ACTION:
        return f"טיוטה: עדכון פריט '{masked.get('item_name') or masked.get('name') or 'פריט חירום'}' (כמות: {masked.get('quantity', 1)}) במלאי תיק החירום/ממ\"ד."
    return f"טיוטה: רישום דיווח מצב למקלט {masked.get('shelter_id') or 'מקלט'} (מצב: {masked.get('shelter_status') or masked.get('status_note') or 'נבדק'}) לאישור מפעיל."


def _safe_fields(payload: dict[str, Any]) -> dict[str, Any]:
    masked = s.mask_pii_dict(payload)
    out = {k: (s.mask_pii_text(v)[:240] if isinstance(v, str) else v) for k in _SAFE_KEYS if (v := masked.get(k)) is not None}
    for id_key, fn in (("chat_id", s.mask_chat_id), ("user_id", s.mask_user_id)):
        if payload.get(id_key):
            out[f"{id_key}_masked"] = fn(payload.get(id_key))
    return out


def build_phase48a_oref_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate sanitized Hebrew dry-run preview for Phase 48A HITL v2 proposals."""
    tid, fields = _tenant_id(payload), _safe_fields(payload)
    draft = s.mask_pii_text(str(payload.get("draft_message_he") or "")).strip()[:300] or _draft_he(action_type, fields)
    return {
        "kind": f"phase48a_{action_type}", "action_type": action_type, "tenant_id": tid,
        **fields, "draft_message_he": draft, "summary_line": draft,
        "untrusted_data": s.wrap_untrusted_oref_v4a(draft), "guard_allowed": True,
        "risk_level": _RISK_LEVEL, "allow_auto_approve": False, "ttl_seconds": _TTL_SECONDS,
        "executed_write": False, "ledger_sign_required": True, "safety_disclaimer": s.OREF_V4_DISCLAIMER,
    }


def _execute_oref_v4a(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    if _norm_role(payload) not in PHASE48A_OREF_WRITE_ROLES:
        raise _err(403, s.FORBIDDEN, f"{action_type} requires operator, developer, or admin role.")
    _assert_approved(payload)
    tid, fields = _tenant_id(payload, strict=True), _safe_fields(payload)
    raw_prev = payload.get("dry_run_preview")
    raw_text = (raw_prev.get("draft_message_he") or raw_prev.get("summary_line") or "") if isinstance(raw_prev, dict) else (raw_prev or payload.get("draft_message_he") or "")
    draft = s.mask_pii_text(str(raw_text)).strip()[:300] or _draft_he(action_type, fields)
    ref_id = f"p48a_{uuid4().hex[:10]}"
    receipt = _PHASE48A_LEDGER_SIGNER.append_receipt(
        tid, ref_id, {"action_id": ref_id, "action_type": action_type, "risk_level": _RISK_LEVEL, "tenant_id": tid, **fields, "draft_message_he": draft},
    )
    entry: dict[str, Any] = {
        "ok": True, "mode": "dry_run", "action_type": action_type, "execution_ref": ref_id, "tenant_id": tid,
        **fields, "draft_message_he": draft, "dry_run_preview": draft, "executed_write": False,
        "risk_level": _RISK_LEVEL, "allow_auto_approve": False, "ttl_seconds": _TTL_SECONDS, "ledger_sign_required": True,
        "audit_receipt_id": receipt.receipt_id, "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"), "untrusted_data": s.wrap_untrusted_oref_v4a(draft),
        "safety_disclaimer": s.OREF_V4_DISCLAIMER, "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE48A_OREF_ACTIONS.append(entry)
    if len(EXECUTED_PHASE48A_OREF_ACTIONS) > MAX_EXECUTED_PHASE48A_OREF_ACTIONS:
        del EXECUTED_PHASE48A_OREF_ACTIONS[:-MAX_EXECUTED_PHASE48A_OREF_ACTIONS]
    return entry


def execute_oref_policy_meeting_shift(payload: dict[str, Any]) -> dict[str, Any]: return _execute_oref_v4a(s.OREF_POLICY_MEETING_SHIFT_ACTION, payload)  # noqa: E704
def execute_oref_kit_mutate(payload: dict[str, Any]) -> dict[str, Any]: return _execute_oref_v4a(s.OREF_KIT_MUTATE_ACTION, payload)  # noqa: E704
def execute_oref_shelter_report(payload: dict[str, Any]) -> dict[str, Any]: return _execute_oref_v4a(s.OREF_SHELTER_REPORT_ACTION, payload)  # noqa: E704

PHASE48A_OREF_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    s.OREF_POLICY_MEETING_SHIFT_ACTION: execute_oref_policy_meeting_shift,
    s.OREF_KIT_MUTATE_ACTION: execute_oref_kit_mutate,
    s.OREF_SHELTER_REPORT_ACTION: execute_oref_shelter_report,
}

__all__ = [
    "EXECUTED_PHASE48A_OREF_ACTIONS", "MAX_EXECUTED_PHASE48A_OREF_ACTIONS", "PHASE48A_OREF_HANDLERS",
    "build_phase48a_oref_dry_run_preview", "execute_oref_kit_mutate", "execute_oref_policy_meeting_shift",
    "execute_oref_shelter_report", "get_phase48a_oref_ledger_signer", "reset_phase48a_oref_state",
]
