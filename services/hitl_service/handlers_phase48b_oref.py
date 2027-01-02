"""Phase 48B HITL v2 handlers for Pikud HaOref Family Comm, Continuity & K8s Freeze."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from shared import schemas_phase48b_oref as s
from shared.rbac_phase48b_oref import PHASE48B_OREF_WRITE_ROLES
from shared.schemas_phase39_k8s import DENIED_RESOURCES
from shared.schemas_phase45_oref import OREF_HITL_REJECTED

EXECUTED_PHASE48B_OREF_ACTIONS: list[dict[str, Any]] = []
MAX_EXECUTED_PHASE48B_OREF_ACTIONS = 1000
_PHASE48B_LEDGER_SIGNER = AuditLedgerSigner()
_BLOCKED_STATUSES = frozenset({"pending", "rejected", "expired", "denied", "cancelled", "canceled", "failed"})
_POLICY_META: dict[str, tuple[str, int]] = {
    s.OREF_FAMILY_BROADCAST_ACTION: ("MEDIUM", 600), s.OREF_FAMILY_ESCALATE_ACTION: ("MEDIUM", 600),
    s.OREF_CONTINUITY_TAG_SLO_ACTION: ("MEDIUM", 900), s.OREF_CONTINUITY_AUTORESPONDER_ACTION: ("MEDIUM", 900),
    s.OREF_CONTINUITY_FREEZE_K8S_ACTION: ("HIGH", 600),
}
_SAFE_KEYS = ("session_id", "channel", "namespace", "deployment", "resource", "service", "incident_id", "reason", "message_text", "recipient_masked")


def get_phase48b_oref_ledger_signer() -> AuditLedgerSigner: return _PHASE48B_LEDGER_SIGNER  # noqa: E704
def reset_phase48b_oref_state() -> None: EXECUTED_PHASE48B_OREF_ACTIONS.clear()  # noqa: E704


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
    if (exp := _parse_iso_utc(payload.get("expires_at"))) is not None and exp <= datetime.now(UTC):
        raise _err(403, OREF_HITL_REJECTED, "Proposal has expired and cannot execute write.")
    if "approved_by" in payload and not str(payload.get("approved_by") or "").strip():
        raise _err(403, OREF_HITL_REJECTED, "Proposal missing valid approver identity.")


def _check_k8s_denied(payload: dict[str, Any]) -> str | None:
    ns = str(payload.get("namespace") or "devworkspace-ops-crew").strip().lower()
    res = str(payload.get("resource") or "deployments").strip().lower()
    if ns in DENIED_RESOURCES or any(p in DENIED_RESOURCES for p in res.split("/") if p):
        return f"{s.K8S_RESOURCE_DENIED}: namespace/resource '{ns}/{res}' is denied."
    return None


def _draft_he(action_type: str, masked: dict[str, Any]) -> str:
    if action_type == s.OREF_FAMILY_BROADCAST_ACTION:
        return f"טיוטה: שליחת הודעת הרגעה למשתתפי סשן {masked.get('session_id') or 'פעיל'} (ללא שליחה אוטומטית)."
    if action_type == s.OREF_FAMILY_ESCALATE_ACTION:
        return f"טיוטה: הפעלת הסלמת צ'ק-אין בסשן {masked.get('session_id') or 'פעיל'} בערוץ {masked.get('channel') or 'telegram_dm'}."
    if action_type == s.OREF_CONTINUITY_TAG_SLO_ACTION:
        return f"טיוטה: תיוג חירום ל-SLO בשירות {masked.get('service') or 'all'} (אירוע: {masked.get('incident_id') or 'לא צוין'})."
    if action_type == s.OREF_CONTINUITY_AUTORESPONDER_ACTION:
        return "טיוטה: הפעלת מענה אוטומטי זמני עקב התרעת פיקוד העורף (דרוש אישור מפעיל)."
    return f"טיוטה: הקפאת פריסות ב-K8s עבור {masked.get('namespace') or 'devworkspace-ops-crew'}/{masked.get('deployment') or 'all'}."


def _safe_fields(payload: dict[str, Any]) -> dict[str, Any]:
    masked = s.mask_pii_dict(payload)
    out = {k: (s.mask_pii_text(v)[:240] if isinstance(v, str) else v) for k in _SAFE_KEYS if (v := masked.get(k)) is not None}
    for key, fn in (("chat_id", s.mask_chat_id), ("user_id", s.mask_user_id), ("member_id", s.mask_identifier_tail)):
        if payload.get(key):
            out[f"{key}_masked"] = fn(payload.get(key))
    return out


def build_phase48b_oref_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate sanitized Hebrew dry-run preview for Phase 48B HITL v2 proposals."""
    risk, ttl = _POLICY_META.get(action_type, ("MEDIUM", 600))
    tid, fields = _tenant_id(payload), _safe_fields(payload)
    denied = _check_k8s_denied(payload) if action_type == s.OREF_CONTINUITY_FREEZE_K8S_ACTION else None
    draft = s.mask_pii_text(str(payload.get("draft_message_he") or "")).strip()[:300] or _draft_he(action_type, fields)
    return {
        "kind": f"phase48b_{action_type}", "action_type": action_type, "tenant_id": tid,
        **fields, "draft_message_he": draft, "summary_line": draft,
        "untrusted_data": s.wrap_untrusted_oref_v4a(draft), "guard_allowed": denied is None,
        "guard_reason": denied or "ok", "risk_level": risk, "allow_auto_approve": False,
        "ttl_seconds": ttl, "executed_write": False, "ledger_sign_required": True, "safety_disclaimer": s.OREF_V4_DISCLAIMER,
    }


def _execute_oref_v4b(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    if _norm_role(payload) not in PHASE48B_OREF_WRITE_ROLES:
        raise _err(403, s.FORBIDDEN, f"{action_type} requires operator, developer, or admin role.")
    _assert_approved(payload)
    if action_type == s.OREF_CONTINUITY_FREEZE_K8S_ACTION and (denied := _check_k8s_denied(payload)):
        raise _err(403, s.K8S_RESOURCE_DENIED, denied)
    risk, ttl = _POLICY_META[action_type]; tid, fields = _tenant_id(payload, strict=True), _safe_fields(payload)  # noqa: E702
    raw_prev = payload.get("dry_run_preview")
    raw_text = (raw_prev.get("draft_message_he") or raw_prev.get("summary_line") or "") if isinstance(raw_prev, dict) else (raw_prev or payload.get("draft_message_he") or "")
    draft = s.mask_pii_text(str(raw_text)).strip()[:300] or _draft_he(action_type, fields)
    ref_id = f"p48b_{uuid4().hex[:10]}"
    receipt = _PHASE48B_LEDGER_SIGNER.append_receipt(
        tid, ref_id, {"action_id": ref_id, "action_type": action_type, "risk_level": risk, "tenant_id": tid, **fields, "draft_message_he": draft},
    )
    entry: dict[str, Any] = {
        "ok": True, "mode": "dry_run", "action_type": action_type, "execution_ref": ref_id, "tenant_id": tid,
        **fields, "draft_message_he": draft, "dry_run_preview": draft, "executed_write": False,
        "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "ledger_sign_required": True,
        "audit_receipt_id": receipt.receipt_id, "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"), "untrusted_data": s.wrap_untrusted_oref_v4a(draft),
        "safety_disclaimer": s.OREF_V4_DISCLAIMER, "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE48B_OREF_ACTIONS.append(entry)
    if len(EXECUTED_PHASE48B_OREF_ACTIONS) > MAX_EXECUTED_PHASE48B_OREF_ACTIONS:
        del EXECUTED_PHASE48B_OREF_ACTIONS[:-MAX_EXECUTED_PHASE48B_OREF_ACTIONS]
    return entry


def execute_oref_family_broadcast(payload: dict[str, Any]) -> dict[str, Any]: return _execute_oref_v4b(s.OREF_FAMILY_BROADCAST_ACTION, payload)  # noqa: E704
def execute_oref_family_escalate(payload: dict[str, Any]) -> dict[str, Any]: return _execute_oref_v4b(s.OREF_FAMILY_ESCALATE_ACTION, payload)  # noqa: E704
def execute_oref_continuity_tag_slo(payload: dict[str, Any]) -> dict[str, Any]: return _execute_oref_v4b(s.OREF_CONTINUITY_TAG_SLO_ACTION, payload)  # noqa: E704
def execute_oref_continuity_autoresponder(payload: dict[str, Any]) -> dict[str, Any]: return _execute_oref_v4b(s.OREF_CONTINUITY_AUTORESPONDER_ACTION, payload)  # noqa: E704
def execute_oref_continuity_freeze_k8s(payload: dict[str, Any]) -> dict[str, Any]: return _execute_oref_v4b(s.OREF_CONTINUITY_FREEZE_K8S_ACTION, payload)  # noqa: E704

PHASE48B_OREF_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    s.OREF_FAMILY_BROADCAST_ACTION: execute_oref_family_broadcast,
    s.OREF_FAMILY_ESCALATE_ACTION: execute_oref_family_escalate,
    s.OREF_CONTINUITY_TAG_SLO_ACTION: execute_oref_continuity_tag_slo,
    s.OREF_CONTINUITY_AUTORESPONDER_ACTION: execute_oref_continuity_autoresponder,
    s.OREF_CONTINUITY_FREEZE_K8S_ACTION: execute_oref_continuity_freeze_k8s,
}
__all__ = [
    "EXECUTED_PHASE48B_OREF_ACTIONS", "MAX_EXECUTED_PHASE48B_OREF_ACTIONS", "PHASE48B_OREF_HANDLERS",
    "build_phase48b_oref_dry_run_preview", "execute_oref_continuity_autoresponder", "execute_oref_continuity_freeze_k8s",
    "execute_oref_continuity_tag_slo", "execute_oref_family_broadcast", "execute_oref_family_escalate",
    "get_phase48b_oref_ledger_signer", "reset_phase48b_oref_state",
]
