"""Phase 40 HITL v2 handlers for crm_create_lead (MEDIUM) and crm_stage_transition (HIGH/CRITICAL)."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from shared import schemas_phase40_crm as s

logger = logging.getLogger(__name__)
EXECUTED_PHASE40_ACTIONS: list[dict[str, Any]] = []
_PHASE40_LEDGER_SIGNER = AuditLedgerSigner()
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})


def get_phase40_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign Phase 40 CRM HITL receipts."""
    return _PHASE40_LEDGER_SIGNER


def _norm_role(payload: dict[str, Any]) -> str:
    return str(payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer").strip().lower()


def _is_critical_transition(stage: str, value: float) -> bool:
    return stage in s.CRM_CRITICAL_STAGES or float(value or 0.0) >= s.CRM_CRITICAL_DEAL_THRESHOLD


def _call_crm_api(action_type: str, tid: str, body: dict[str, Any], deal_id: str, dry_run: bool) -> tuple[bool, str, dict[str, Any] | None]:
    base = os.getenv("CRM_SERVICE_URL", "").strip().rstrip("/")
    if dry_run or not base:
        return False, "dry_run", None
    url = f"{base}/api/v1/crm/leads" if action_type == s.CRM_CREATE_LEAD_APPROVAL_ACTION else f"{base}/api/v1/crm/deals/{deal_id}"
    method = "POST" if action_type == s.CRM_CREATE_LEAD_APPROVAL_ACTION else "PATCH"
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.request(method, url, json=body, headers={"X-Tenant-ID": tid})
            resp.raise_for_status()
            return True, "live_http", (resp.json() if resp.content else {})
    except httpx.HTTPStatusError as exc:
        logger.warning("CRM API %s %s failed HTTP %s", method, url, exc.response.status_code)
        raise HTTPException(status_code=exc.response.status_code, detail=f"CRM API failed: HTTP {exc.response.status_code}") from exc


def build_phase40_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory PII-redacted dry-run preview for Phase 40 CRM HITL actions."""
    tid = str(payload.get("tenant_id") or "default").strip() or "default"
    if action_type == s.CRM_CREATE_LEAD_APPROVAL_ACTION:
        name = str(payload.get("name") or "").strip()
        safe_notes, masked = s.redact_crm_pii(str(payload.get("notes") or ""))
        allowed, reason = (bool(name), "ok" if name else "missing_lead_name")
        summary = f"[CRM Lead MEDIUM] tenant='{tid}' name='{name}' (ttl=900s, allow_auto_approve=False)"
        return {"kind": "phase40_crm_create_lead", "action_type": action_type, "tenant_id": tid, "name": name, "notes": safe_notes, "masked_entities": masked, "guard_allowed": allowed, "guard_reason": reason, "risk_level": "MEDIUM", "allow_auto_approve": False, "ttl_seconds": 900, "executed_write": False, "ledger_sign_required": True, "summary_line": summary}
    deal_id = str(payload.get("deal_id") or "").strip()
    raw_stage = str(payload.get("stage") or "").strip()
    val = float(payload.get("value") or 0.0)
    safe_note, masked = s.redact_crm_pii(str(payload.get("note") or ""))
    try:
        st = s.validate_deal_stage(raw_stage).value
        allowed, reason = (bool(deal_id), "ok" if deal_id else "missing_deal_id")
    except s.CRMOpsError as exc:
        st, allowed, reason = raw_stage, False, str(exc)
    is_crit = _is_critical_transition(st, val)
    risk, ttl = ("CRITICAL", 600) if is_crit else ("HIGH", 900)
    summary = f"[CRM Stage {risk}] tenant='{tid}' deal='{deal_id}' -> '{st}' value={val:g} (ttl={ttl}s, allow_auto_approve=False)"
    return {"kind": "phase40_crm_stage_transition", "action_type": action_type, "tenant_id": tid, "deal_id": deal_id, "stage": st, "value": val, "note": safe_note, "masked_entities": masked, "guard_allowed": allowed, "guard_reason": reason, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "executed_write": False, "ledger_sign_required": True, "summary_line": summary}


def execute_crm_create_lead(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute MEDIUM-risk HITL lead creation with AuditLedgerSigner receipt."""
    if _norm_role(payload) not in _WRITE_ROLES:
        raise HTTPException(status_code=403, detail="crm_create_lead requires 'operator' or 'admin' role.")
    if not (preview := str(payload.get("dry_run_preview") or "").strip()):
        raise HTTPException(status_code=400, detail="crm_create_lead requires dry_run_preview.")
    if not (name := str(payload.get("name") or "").strip()):
        raise HTTPException(status_code=400, detail="name is required for crm_create_lead.")
    tid, ref_id = (str(payload.get("tenant_id") or "default").strip() or "default"), f"p40_{uuid4().hex[:10]}"
    safe_notes, masked = s.redact_crm_pii(str(payload.get("notes") or ""))
    req_body = {"name": name, "company_name": str(payload.get("company_name") or "").strip(), "email": str(payload.get("email") or "").strip(), "estimated_value": float(payload.get("estimated_value") or 0.0), "notes": safe_notes}
    receipt = _PHASE40_LEDGER_SIGNER.append_receipt(tid, ref_id, {"action_id": ref_id, "action_type": s.CRM_CREATE_LEAD_APPROVAL_ACTION, "risk_level": "MEDIUM", "tenant_id": tid, "name": name, "dry_run_preview": preview, "masked_entities": masked})
    executed, mode, api_res = _call_crm_api(s.CRM_CREATE_LEAD_APPROVAL_ACTION, tid, req_body, "", bool(payload.get("dry_run", True)))
    entry: dict[str, Any] = {"mode": mode, "action_type": s.CRM_CREATE_LEAD_APPROVAL_ACTION, "execution_ref": ref_id, "tenant_id": tid, "name": name, "risk_level": "MEDIUM", "allow_auto_approve": False, "ttl_seconds": 900, "executed_write": executed, "masked_entities": masked, "ledger_sign_required": True, "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json"), **({"crm_result": api_res} if api_res is not None else {}), "executed_at": datetime.now(UTC).isoformat()}
    EXECUTED_PHASE40_ACTIONS.append(entry)
    return entry


def execute_crm_stage_transition(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute HIGH or CRITICAL (admin-only won/lost or >= 50000) deal stage transition."""
    role = _norm_role(payload)
    if role not in _WRITE_ROLES:
        raise HTTPException(status_code=403, detail="crm_stage_transition requires 'operator' or 'admin' role.")
    if not (preview := str(payload.get("dry_run_preview") or "").strip()):
        raise HTTPException(status_code=400, detail="crm_stage_transition requires dry_run_preview.")
    if not (deal_id := str(payload.get("deal_id") or "").strip()):
        raise HTTPException(status_code=400, detail="deal_id is required for crm_stage_transition.")
    try:
        target_stage = s.validate_deal_stage(payload.get("stage")).value
    except s.CRMOpsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    val = float(payload.get("value") or 0.0)
    is_crit = _is_critical_transition(target_stage, val)
    if is_crit and role != "admin":
        raise HTTPException(status_code=403, detail="CRITICAL crm_stage_transition (won/lost or >= 50000) requires 'admin' role.")
    tid, ref_id = (str(payload.get("tenant_id") or "default").strip() or "default"), f"p40_{uuid4().hex[:10]}"
    safe_note, masked = s.redact_crm_pii(str(payload.get("note") or ""))
    risk, ttl = ("CRITICAL", 600) if is_crit else ("HIGH", 900)
    receipt = _PHASE40_LEDGER_SIGNER.append_receipt(tid, ref_id, {"action_id": ref_id, "action_type": s.CRM_STAGE_TRANSITION_APPROVAL_ACTION, "risk_level": risk, "tenant_id": tid, "deal_id": deal_id, "stage": target_stage, "value": val, "dry_run_preview": preview, "masked_entities": masked})
    executed, mode, api_res = _call_crm_api(s.CRM_STAGE_TRANSITION_APPROVAL_ACTION, tid, {"stage": target_stage, "note": safe_note, "actor": role}, deal_id, bool(payload.get("dry_run", True)))
    entry: dict[str, Any] = {"mode": mode, "action_type": s.CRM_STAGE_TRANSITION_APPROVAL_ACTION, "execution_ref": ref_id, "tenant_id": tid, "deal_id": deal_id, "stage": target_stage, "value": val, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "executed_write": executed, "masked_entities": masked, "ledger_sign_required": True, "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json"), **({"crm_result": api_res} if api_res is not None else {}), "executed_at": datetime.now(UTC).isoformat()}
    EXECUTED_PHASE40_ACTIONS.append(entry)
    return entry


PHASE40_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    s.CRM_CREATE_LEAD_APPROVAL_ACTION: execute_crm_create_lead,
    s.CRM_STAGE_TRANSITION_APPROVAL_ACTION: execute_crm_stage_transition,
}
__all__ = ["EXECUTED_PHASE40_ACTIONS", "PHASE40_HANDLERS", "build_phase40_dry_run_preview", "execute_crm_create_lead", "execute_crm_stage_transition", "get_phase40_ledger_signer"]
