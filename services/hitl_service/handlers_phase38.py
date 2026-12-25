"""Phase 38 HITL v2 CRITICAL handler, preview, and ledger signing for browser_use_submit_action."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.local_pc_bridge.autopilot_actions_v2 import UnsafeUrlError, validate_safe_https_url
from services.local_pc_bridge.gui_guard import check_hard_deny_window, redact_screen_pii
from shared.rbac import Role, parse_role
from shared.schemas_phase38_browser import BROWSER_APPROVAL_ACTION

EXECUTED_PHASE38_ACTIONS: list[dict[str, Any]] = []
_PHASE38_LEDGER_SIGNER = AuditLedgerSigner()


def get_phase38_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign browser_use_submit_action receipts."""
    return _PHASE38_LEDGER_SIGNER


def _validate_target_url(target_url: str) -> str:
    cleaned = (target_url or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="browser_use_submit_action requires target_url.")
    try:
        safe = validate_safe_https_url(cleaned, resolve_dns=False)
    except UnsafeUrlError as exc:
        raise HTTPException(status_code=403, detail=f"BROWSER_URL_DENIED: {exc}") from exc
    if (denied := check_hard_deny_window(safe)) is not None:
        raise HTTPException(status_code=403, detail=f"BROWSER_URL_DENIED: hard_deny:{denied}")
    return safe


def build_phase38_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory PII-redacted dry-run preview for browser_use_submit_action."""
    run_id = str(payload.get("run_id") or "br_unknown").strip()
    raw_url = str(payload.get("target_url") or "").strip()
    safe_summary, masked = redact_screen_pii(str(payload.get("form_summary") or ""))
    try:
        safe_url = _validate_target_url(raw_url)
        allowed, reason = True, "ok"
    except HTTPException as exc:
        safe_url, allowed, reason = raw_url, False, str(exc.detail)
    summary_line = (
        f"[Browser Submit CRITICAL] run={run_id} url='{safe_url}' "
        "(ttl=600s, allow_auto_approve=False, executed_write=False)"
    )
    return {
        "kind": "phase38_browser_submit", "action_type": action_type, "run_id": run_id,
        "target_url": safe_url, "form_summary": safe_summary, "masked_entities": masked,
        "guard_allowed": allowed, "guard_reason": reason, "risk_level": "CRITICAL",
        "allow_auto_approve": False, "ttl_seconds": 600, "executed_write": False,
        "ledger_sign_required": True, "summary_line": summary_line,
    }


def execute_browser_use_submit_action(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute CRITICAL admin-only browser form submission approval with signed receipt."""
    raw_role = payload.get("role") or payload.get("user_role") or payload.get("requested_by_role")
    if parse_role(raw_role, default=Role.VIEWER) is not Role.ADMIN:
        raise HTTPException(status_code=403, detail="browser_use_submit_action requires 'admin' role.")
    preview = str(payload.get("dry_run_preview") or "").strip()
    if not preview:
        raise HTTPException(status_code=400, detail="browser_use_submit_action requires dry_run_preview.")
    safe_url = _validate_target_url(str(payload.get("target_url") or ""))
    safe_summary, masked = redact_screen_pii(str(payload.get("form_summary") or ""))
    tenant_id = str(payload.get("tenant_id") or "default").strip() or "default"
    run_id = str(payload.get("run_id") or f"br_{uuid4().hex[:10]}").strip()
    ref_id = f"p38_{uuid4().hex[:10]}"
    receipt = _PHASE38_LEDGER_SIGNER.append_receipt(
        tenant_id,
        ref_id,
        {
            "action_id": ref_id,
            "action_type": BROWSER_APPROVAL_ACTION,
            "risk_level": "CRITICAL",
            "run_id": run_id,
            "target_url": safe_url,
            "form_summary": safe_summary,
            "dry_run_preview": preview,
            "executed_write": False,
            "masked_entities": masked,
        },
    )
    entry: dict[str, Any] = {
        "mode": "dry_run",
        "action_type": BROWSER_APPROVAL_ACTION,
        "execution_ref": ref_id,
        "run_id": run_id,
        "tenant_id": tenant_id,
        "target_url": safe_url,
        "form_summary": safe_summary,
        "risk_level": "CRITICAL",
        "allow_auto_approve": False,
        "ttl_seconds": 600,
        "executed_write": False,
        "masked_entities": masked,
        "ledger_sign_required": True,
        "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"),
        "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE38_ACTIONS.append(entry)
    return entry


PHASE38_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    BROWSER_APPROVAL_ACTION: execute_browser_use_submit_action,
}

__all__ = [
    "EXECUTED_PHASE38_ACTIONS",
    "PHASE38_HANDLERS",
    "build_phase38_dry_run_preview",
    "execute_browser_use_submit_action",
    "get_phase38_ledger_signer",
]
