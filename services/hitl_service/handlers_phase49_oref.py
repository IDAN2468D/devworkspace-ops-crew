"""Phase 49 HITL v2 handler for Pikud HaOref Live Drill (HIGH, no auto-approve)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from shared import schemas_phase48a_oref as s
from shared.schemas_phase45_oref import OREF_HITL_REJECTED

OREF_LIVE_DRILL_ACTION = "oref_live_drill"
OREF_LIVE_DRILL_RISK_LEVEL = "HIGH"
OREF_LIVE_DRILL_TTL_SECONDS = 600
OREF_DRILL_BANNER = "DRILL / SIMULATION — תרגיל בלבד"
OREF_V5_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})

EXECUTED_PHASE49_OREF_ACTIONS: list[dict[str, Any]] = []
MAX_EXECUTED_PHASE49_OREF_ACTIONS = 1000
_PHASE49_LEDGER_SIGNER = AuditLedgerSigner()
_BLOCKED_STATUSES = frozenset({"pending", "rejected", "expired", "denied", "cancelled", "canceled", "failed"})
_SAFE_KEYS = ("scenario", "sla_ms", "channels", "reason", "notes", "district")


def get_phase49_oref_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used for Phase 49 HITL receipts."""
    return _PHASE49_LEDGER_SIGNER


def reset_phase49_oref_state() -> None:
    """Clear in-memory execution history (tests only)."""
    EXECUTED_PHASE49_OREF_ACTIONS.clear()


def _err(http_code: int, err_code: str, message: str) -> HTTPException:
    detail = {
        "ok": False, "error_code": err_code, "message": message,
        "executed_write": False, "executed_live_alert": False,
        "safety_disclaimer": s.OREF_V4_DISCLAIMER,
    }
    return HTTPException(status_code=http_code, detail=detail)


def _norm_role(payload: dict[str, Any]) -> str:
    raw = (
        payload.get("_auth_role") or payload.get("caller_role")
        or payload.get("role") or payload.get("user_role")
        or payload.get("requested_by_role") or "viewer"
    )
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
        raise _err(403, OREF_HITL_REJECTED, f"Proposal status '{status}' cannot execute live drill.")
    if (exp := _parse_iso_utc(payload.get("expires_at"))) is not None and exp <= datetime.now(UTC):
        raise _err(403, OREF_HITL_REJECTED, "Proposal has expired and cannot execute live drill.")
    if "approved_by" in payload and not str(payload.get("approved_by") or "").strip():
        raise _err(403, OREF_HITL_REJECTED, "Proposal missing valid approver identity.")


def _safe_fields(payload: dict[str, Any]) -> dict[str, Any]:
    masked = s.mask_pii_dict(payload)
    out = {k: (s.mask_pii_text(v)[:240] if isinstance(v, str) else v) for k in _SAFE_KEYS if (v := masked.get(k)) is not None}
    for key, fn in (("chat_id", s.mask_chat_id), ("user_id", s.mask_user_id)):
        if payload.get(key):
            out[f"{key}_masked"] = fn(payload.get(key))
    return out


def _draft_he(fields: dict[str, Any]) -> str:
    scenario = fields.get("scenario") or "standard_y_r_g"
    return f"{OREF_DRILL_BANNER}: טיוטת הרצת תרגיל חי עבור תרחיש '{scenario}' (ללא שידור אוטומטי; נדרש אישור אנושי HIGH)."


def build_phase49_oref_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate sanitized Hebrew dry-run preview for Phase 49 HITL v2 proposals."""
    tid, fields = _tenant_id(payload), _safe_fields(payload)
    draft = s.mask_pii_text(str(payload.get("draft_message_he") or "")).strip()[:300] or _draft_he(fields)
    return {
        "kind": f"phase49_{action_type}", "action_type": action_type, "tenant_id": tid,
        **fields, "draft_message_he": draft, "summary_line": draft,
        "is_drill": True, "drill_banner": OREF_DRILL_BANNER,
        "untrusted_data": s.wrap_untrusted_oref_v4a(draft), "guard_allowed": True,
        "guard_reason": "ok", "risk_level": OREF_LIVE_DRILL_RISK_LEVEL,
        "allow_auto_approve": False, "ttl_seconds": OREF_LIVE_DRILL_TTL_SECONDS,
        "executed_write": False, "executed_live_alert": False,
        "ledger_sign_required": True, "safety_disclaimer": s.OREF_V4_DISCLAIMER,
    }


def execute_oref_live_drill(payload: dict[str, Any]) -> dict[str, Any]:
    """Record ledger-signed dry-run receipt for an approved oref_live_drill proposal."""
    if _norm_role(payload) not in OREF_V5_WRITE_ROLES:
        raise _err(403, s.FORBIDDEN, f"{OREF_LIVE_DRILL_ACTION} requires operator, developer, or admin role.")
    _assert_approved(payload)
    tid, fields = _tenant_id(payload, strict=True), _safe_fields(payload)
    raw_prev = payload.get("dry_run_preview")
    raw_text = (
        (raw_prev.get("draft_message_he") or raw_prev.get("summary_line") or "")
        if isinstance(raw_prev, dict) else (raw_prev or payload.get("draft_message_he") or "")
    )
    draft = s.mask_pii_text(str(raw_text)).strip()[:300] or _draft_he(fields)
    ref_id = f"p49_{uuid4().hex[:10]}"
    receipt = _PHASE49_LEDGER_SIGNER.append_receipt(
        tid, ref_id, {
            "action_id": ref_id, "action_type": OREF_LIVE_DRILL_ACTION,
            "risk_level": OREF_LIVE_DRILL_RISK_LEVEL, "tenant_id": tid,
            **fields, "draft_message_he": draft, "is_drill": True,
        },
    )
    entry: dict[str, Any] = {
        "ok": True, "mode": "dry_run", "action_type": OREF_LIVE_DRILL_ACTION,
        "execution_ref": ref_id, "tenant_id": tid, **fields,
        "is_drill": True, "drill_banner": OREF_DRILL_BANNER,
        "draft_message_he": draft, "dry_run_preview": draft,
        "executed_write": False, "executed_live_alert": False,
        "risk_level": OREF_LIVE_DRILL_RISK_LEVEL, "allow_auto_approve": False,
        "ttl_seconds": OREF_LIVE_DRILL_TTL_SECONDS, "ledger_sign_required": True,
        "audit_receipt_id": receipt.receipt_id, "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"),
        "untrusted_data": s.wrap_untrusted_oref_v4a(draft),
        "safety_disclaimer": s.OREF_V4_DISCLAIMER, "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE49_OREF_ACTIONS.append(entry)
    if len(EXECUTED_PHASE49_OREF_ACTIONS) > MAX_EXECUTED_PHASE49_OREF_ACTIONS:
        del EXECUTED_PHASE49_OREF_ACTIONS[:-MAX_EXECUTED_PHASE49_OREF_ACTIONS]
    return entry


PHASE49_OREF_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    OREF_LIVE_DRILL_ACTION: execute_oref_live_drill,
}

__all__ = [
    "EXECUTED_PHASE49_OREF_ACTIONS", "MAX_EXECUTED_PHASE49_OREF_ACTIONS",
    "OREF_DRILL_BANNER", "OREF_LIVE_DRILL_ACTION", "OREF_LIVE_DRILL_RISK_LEVEL",
    "OREF_LIVE_DRILL_TTL_SECONDS", "OREF_V5_WRITE_ROLES", "PHASE49_OREF_HANDLERS",
    "build_phase49_oref_dry_run_preview", "execute_oref_live_drill",
    "get_phase49_oref_ledger_signer", "reset_phase49_oref_state",
]
