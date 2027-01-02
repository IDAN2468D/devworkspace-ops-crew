"""Phase 46 HITL v2 handlers for Incident SLO, Error-Budget & Postmortem Ops."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service.slo_evidence_guard import (
    check_evidence_size,
    check_forbidden_slo_action,
    redact_slo_text,
)
from shared import schemas_phase46_slo as s
from shared.rbac_phase46_slo import PHASE46_SLO_ADMIN_ROLES, PHASE46_SLO_WRITE_ROLES

EXECUTED_PHASE46_ACTIONS: list[dict[str, Any]] = []
MAX_EXECUTED_PHASE46_ACTIONS = 1000
_PHASE46_LEDGER_SIGNER = AuditLedgerSigner()


def get_phase46_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign Phase 46 SLO HITL receipts."""
    return _PHASE46_LEDGER_SIGNER


def reset_phase46_state() -> None:
    """Clear in-memory execution history (tests only)."""
    EXECUTED_PHASE46_ACTIONS.clear()


def _norm_role(payload: dict[str, Any]) -> str:
    raw = payload.get("_auth_role") or payload.get("caller_role") or payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer"
    return str(raw).strip().lower()


def _tenant_id(payload: dict[str, Any]) -> str:
    return str(payload.get("tenant_id") or "default").strip() or "default"


def _redact(value: Any, masked: list[str]) -> str:
    clean, found = redact_slo_text(str(value or "").strip())
    for tag in found:
        if tag not in masked:
            masked.append(tag)
    return clean


def _guard_payload_text(payload: dict[str, Any], action_type: str, masked: list[str]) -> tuple[str, str]:
    try:
        check_forbidden_slo_action(str(payload.get("action") or ""))
        check_forbidden_slo_action(action_type)
        raw_ev = str(payload.get("evidence_text") or "")
        check_evidence_size(raw_ev)
    except s.SLOPostmortemError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    clean_ev = _redact(raw_ev, masked)
    return clean_ev, s.wrap_untrusted_evidence(clean_ev)


def _require_preview(payload: dict[str, Any], action_type: str, masked: list[str]) -> str:
    preview = payload.get("dry_run_preview")
    if not preview or (isinstance(preview, str) and not preview.strip()):
        raise HTTPException(status_code=400, detail=f"{s.SLO_INVALID_INPUT}: {action_type} requires dry_run_preview.")
    raw = preview.strip() if isinstance(preview, str) else str(preview.get("summary_line") or preview.get("summary") or preview)
    return _redact(raw, masked)


def _sign_and_record(
    action_type: str, tid: str, risk: str, ttl: int,
    receipt_fields: dict[str, Any], extra: dict[str, Any],
) -> dict[str, Any]:
    ref_id = f"p46_{uuid4().hex[:10]}"
    receipt = _PHASE46_LEDGER_SIGNER.append_receipt(
        tid, ref_id,
        {"action_id": ref_id, "action_type": action_type, "risk_level": risk, "tenant_id": tid, **receipt_fields},
    )
    entry: dict[str, Any] = {
        "mode": "dry_run", "action_type": action_type, "execution_ref": ref_id, "tenant_id": tid,
        **extra, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl,
        "executed_write": False, "ledger_sign_required": True,
        "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json"),
        "disclaimer": s.POSTMORTEM_DISCLAIMER, "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE46_ACTIONS.append(entry)
    if len(EXECUTED_PHASE46_ACTIONS) > MAX_EXECUTED_PHASE46_ACTIONS:
        del EXECUTED_PHASE46_ACTIONS[:-MAX_EXECUTED_PHASE46_ACTIONS]
    return entry


def build_phase46_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory sanitized dry-run preview for Phase 46 SLO HITL actions."""
    tid, masked = _tenant_id(payload), []
    incident_id = _redact(payload.get("incident_id"), masked)
    service = _redact(payload.get("service"), masked)
    title = _redact(payload.get("title"), masked)
    allowed, reason, wrapped = True, "ok", ""
    try:
        _, wrapped = _guard_payload_text(payload, action_type, masked)
    except HTTPException as exc:
        allowed, reason = False, str(exc.detail)
    risk, ttl = (
        ("CRITICAL", 600) if action_type == s.SLO_RESOLVE_INCIDENT
        else ("HIGH", 900) if action_type == s.SLO_FREEZE_DEPLOYS
        else ("MEDIUM", 900)
    )
    return {
        "kind": f"phase46_{action_type}", "action_type": action_type, "tenant_id": tid,
        "service": service, "incident_id": incident_id, "title": title,
        "untrusted_data": wrapped, "masked_entities": masked,
        "guard_allowed": allowed, "guard_reason": reason,
        "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl,
        "executed_write": False, "ledger_sign_required": True,
        "summary_line": f"[SLO {risk}] {action_type} tenant='{tid}' service='{service}' incident='{incident_id}' (ttl={ttl}s, allow_auto_approve=False)",
    }


def _execute_slo_hitl(
    action_type: str, payload: dict[str, Any], *, risk: str, ttl: int, required_roles: frozenset[str],
) -> dict[str, Any]:
    if _norm_role(payload) not in required_roles:
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {action_type} denied for role '{_norm_role(payload)}'.")
    masked: list[str] = []
    preview = _require_preview(payload, action_type, masked)
    _, wrapped = _guard_payload_text(payload, action_type, masked)
    fields = {
        "service": _redact(payload.get("service"), masked),
        "incident_id": _redact(payload.get("incident_id"), masked),
        "title": _redact(payload.get("title"), masked),
        "owner": _redact(payload.get("owner") or "sre-oncall", masked),
        "reason": _redact(payload.get("reason"), masked),
        "untrusted_data": wrapped,
        "masked_entities": masked,
    }
    return _sign_and_record(action_type, _tenant_id(payload), risk, ttl, {**fields, "dry_run_preview": preview}, fields)


def execute_slo_create_action_item(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute MEDIUM-risk HITL action item proposal (operator+, 900s, signed)."""
    return _execute_slo_hitl(s.SLO_ACTION_ITEM, payload, risk="MEDIUM", ttl=900, required_roles=PHASE46_SLO_WRITE_ROLES)
def execute_slo_freeze_deployments(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute HIGH-risk HITL deployment freeze proposal (operator+, 900s, signed)."""
    return _execute_slo_hitl(s.SLO_FREEZE_DEPLOYS, payload, risk="HIGH", ttl=900, required_roles=PHASE46_SLO_WRITE_ROLES)
def execute_slo_resolve_incident(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute CRITICAL admin-only HITL incident resolution proposal (600s, signed)."""
    return _execute_slo_hitl(s.SLO_RESOLVE_INCIDENT, payload, risk="CRITICAL", ttl=600, required_roles=PHASE46_SLO_ADMIN_ROLES)
PHASE46_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {s.SLO_ACTION_ITEM: execute_slo_create_action_item, s.SLO_FREEZE_DEPLOYS: execute_slo_freeze_deployments, s.SLO_RESOLVE_INCIDENT: execute_slo_resolve_incident}
__all__ = [
    "EXECUTED_PHASE46_ACTIONS", "MAX_EXECUTED_PHASE46_ACTIONS", "PHASE46_HANDLERS", "build_phase46_dry_run_preview",
    "execute_slo_create_action_item", "execute_slo_freeze_deployments", "execute_slo_resolve_incident",
    "get_phase46_ledger_signer", "reset_phase46_state",
]
