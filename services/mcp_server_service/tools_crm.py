"""Phase 40 MCP Tool #86: crm_core_ops (multi-tenant CRM read + HITL-gated mutations)."""

from __future__ import annotations

import logging
import os
from typing import Any
from uuid import uuid4

import httpx

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.crm_service.store import CRMStore
from shared import schemas_phase40_crm as s

logger = logging.getLogger(__name__)
CRM_READ_ACTIONS: frozenset[str] = frozenset({"pipeline", "leads", "deal", "timeline", "search"})
CRM_WRITE_ACTIONS: frozenset[str] = frozenset({"propose_create_lead", "propose_stage_transition"})
CRM_ALLOWED_ACTIONS: frozenset[str] = CRM_READ_ACTIONS | CRM_WRITE_ACTIONS
CRM_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
CRM_CRITICAL_ROLES: frozenset[str] = frozenset({"admin"})
CRM_HITL_PROPOSALS: list[dict[str, Any]] = []
_CRM_LEDGER_SIGNER = AuditLedgerSigner()
_OFFLINE_STORE = CRMStore(seed_demo=True)


def get_crm_ledger_signer() -> AuditLedgerSigner: return _CRM_LEDGER_SIGNER
def get_crm_offline_store() -> CRMStore: return _OFFLINE_STORE


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    return {"ok": False, "status_code": status_code, "error_code": error_code, "hitl_enqueued": False, "executed_write": False, "supported_actions": sorted(CRM_ALLOWED_ACTIONS), **({"error": message} if message else {})}


def _isolate_text_fields(obj: Any, collected: list[str], entities: list[str]) -> Any:
    if isinstance(obj, list):
        return [_isolate_text_fields(item, collected, entities) for item in obj]
    if not isinstance(obj, dict):
        return obj
    out = dict(obj)
    for key in ("notes", "summary", "note"):
        if isinstance(out.get(key), str) and out[key]:
            clean, ents = s.redact_crm_pii(out[key])
            entities.extend(ents); wrapped = s.wrap_crm_notes(clean)  # noqa: E702
            out[key] = wrapped; collected.append(wrapped)  # noqa: E702
    for key in ("deals", "leads", "activities", "deal"):
        if key in out:
            out[key] = _isolate_text_fields(out[key], collected, entities)
    return out


def _crm_http_get(path: str, tenant_id: str, params: dict[str, Any] | None = None, *, use_mock: bool | None = None) -> tuple[int, dict[str, Any]] | None:
    base = os.getenv("CRM_SERVICE_URL", "").strip().rstrip("/")
    if not base or use_mock is True:
        return None
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(f"{base}{path}", params=params, headers={"X-Tenant-ID": tenant_id})
        data = resp.json() if resp.content else {}
        if 200 <= resp.status_code < 500:
            return resp.status_code, (data if isinstance(data, dict) else {"items": data})
        logger.warning("crm-service HTTP %s for %s; falling back offline", resp.status_code, path)
        return None
    except httpx.HTTPError as exc:
        logger.warning("crm-service unreachable (%s); falling back offline", type(exc).__name__)
        return None


def _enqueue_hitl_live(hitl_url: str, action_type: str, ref_id: str, tid: str, summary: str, ttl: int, payload: dict[str, Any]) -> tuple[str | None, int, str | None]:
    body = {"agent_name": "CRMCorePipelineAgent", "action_type": action_type, "summary": summary, "tenant_id": tid, "ttl_seconds": ttl, "idempotency_key": ref_id, "auto_approve": False, "payload": payload}
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(f"{hitl_url.rstrip('/')}/api/v1/hitl/enqueue", json=body, headers={"X-Tenant-ID": tid, "Idempotency-Key": ref_id})
            resp.raise_for_status()
            aid = str((resp.json() if resp.content else {}).get("action_id") or "").strip()
        return (aid, resp.status_code, None) if aid else (None, 502, "missing action_id")
    except httpx.HTTPStatusError as exc:
        return None, exc.response.status_code, f"HTTP {exc.response.status_code}"
    except Exception as exc:
        return None, 502, type(exc).__name__


def _handle_read(act: str, tid: str, deal_id: str, entity_id: str, stage: str, query: str, limit: int, use_mock: bool | None) -> dict[str, Any]:
    if act == "deal":
        if not deal_id:
            return _err(400, "MISSING_DEAL_ID", "deal_id is required for action='deal'.")
        remote = _crm_http_get(f"/api/v1/crm/deals/{deal_id}", tid, use_mock=use_mock)
        data = remote[1] if remote else _OFFLINE_STORE.get_deal(tid, deal_id).model_dump(mode="json")
        if remote and remote[0] >= 400:
            return _err(remote[0], str(data.get("error_code") or s.ERROR_ENTITY_NOT_FOUND), str(data.get("detail") or "not found"))
        raw: dict[str, Any] = {"deal": data}
    elif act == "pipeline":
        remote = _crm_http_get("/api/v1/crm/pipeline", tid, use_mock=use_mock)
        raw = remote[1] if (remote and remote[0] < 400) else _OFFLINE_STORE.get_pipeline(tid).model_dump(mode="json")
    elif act == "leads":
        remote = _crm_http_get("/api/v1/crm/leads", tid, {"limit": limit}, use_mock=use_mock)
        raw = remote[1] if (remote and remote[0] < 400) else {"leads": [x.model_dump(mode="json") for x in _OFFLINE_STORE.list_leads(tid, limit=limit)]}
    elif act == "timeline":
        params = {"limit": limit, **({"entity_id": entity_id} if entity_id else {})}
        remote = _crm_http_get("/api/v1/crm/timeline", tid, params, use_mock=use_mock)
        raw = remote[1] if (remote and remote[0] < 400) else {"activities": [x.model_dump(mode="json") for x in _OFFLINE_STORE.list_timeline(tid, entity_id=entity_id or None, limit=limit)]}
    else:
        remote = _crm_http_get("/api/v1/crm/search", tid, {"q": query, "limit": limit}, use_mock=use_mock)
        raw = remote[1] if (remote and remote[0] < 400) else _OFFLINE_STORE.search(tid, query, limit=limit)
    wrapped_notes: list[str] = []
    redacted: list[str] = []
    safe_data = _isolate_text_fields(raw, wrapped_notes, redacted)
    mode = "live" if (remote is not None and remote[0] < 400) else "mock"
    return {"ok": True, "status_code": 200, "action": act, "tenant_id": tid, "mode": mode, **safe_data, "wrapped_notes": wrapped_notes, "redacted_entities": sorted(set(redacted)), "executed_write": False}


def _resolve_proposal(act: str, tid: str, role: str, name: str, company_name: str, email: str, deal_id: str, stage: str, value: float | None, note: str, use_mock: bool | None) -> dict[str, Any]:
    if role not in CRM_WRITE_ROLES:
        return _err(403, "FORBIDDEN", f"{act} requires 'operator' or 'admin' role.")
    is_stage = act == "propose_stage_transition"
    clean_note, masked = s.redact_crm_pii((note or "").strip()[:500])
    if not is_stage:
        if not (clean_name := (name or "").strip()):
            return _err(400, "MISSING_LEAD_NAME", "name is required for propose_create_lead.")
        risk, ttl, approval_action, ref_id = "MEDIUM", 900, s.CRM_CREATE_LEAD_APPROVAL_ACTION, f"crmld_{uuid4().hex[:10]}"
        fields: dict[str, Any] = {"name": clean_name, "company_name": company_name.strip(), "email": email.strip(), "estimated_value": float(value or 0.0), "notes": clean_note}
        preview, rollback = f"[CRM Lead MEDIUM] tenant='{tid}' name='{clean_name}' company='{company_name.strip()}' (ttl={ttl}s, allow_auto_approve=False)", f"archive lead '{clean_name}' in tenant '{tid}'"
    else:
        if not deal_id:
            return _err(400, "MISSING_DEAL_ID", "deal_id is required for propose_stage_transition.")
        target_stage, existing_val = s.validate_deal_stage(stage), 0.0
        remote = _crm_http_get(f"/api/v1/crm/deals/{deal_id}", tid, use_mock=use_mock)
        if remote and remote[0] >= 400:
            return _err(remote[0], str(remote[1].get("error_code") or s.ERROR_ENTITY_NOT_FOUND), str(remote[1].get("detail") or "not found"))
        if remote:
            existing_val = float(remote[1].get("value") or 0.0)
        elif deal_obj := _OFFLINE_STORE._deals.get((tid, deal_id)):
            existing_val = float(deal_obj.value)
        eff_val = max(existing_val, float(value or 0.0))
        is_crit = target_stage.value in s.CRM_CRITICAL_STAGES or eff_val >= s.CRM_CRITICAL_DEAL_THRESHOLD
        if is_crit and role not in CRM_CRITICAL_ROLES:
            return _err(403, "FORBIDDEN", "Only 'admin' may close deals (won/lost) or transition deals >= 50000.")
        risk, ttl, approval_action, ref_id = ("CRITICAL", 600, s.CRM_STAGE_TRANSITION_APPROVAL_ACTION, f"crmst_{uuid4().hex[:10]}") if is_crit else ("HIGH", 900, s.CRM_STAGE_TRANSITION_APPROVAL_ACTION, f"crmst_{uuid4().hex[:10]}")
        fields = {"deal_id": deal_id, "stage": target_stage.value, "value": eff_val, "note": clean_note}
        preview, rollback = f"[CRM Stage {risk}] tenant='{tid}' deal='{deal_id}' -> '{target_stage.value}' value={eff_val:g} (ttl={ttl}s, allow_auto_approve=False)", f"revert deal '{deal_id}' stage in tenant '{tid}'"
    signed_payload = {"action_id": ref_id, "action_type": approval_action, "risk_level": risk, "ttl_seconds": ttl, "allow_auto_approve": False, "tenant_id": tid, "role": role, "dry_run_preview": preview, "rollback_plan": rollback, "masked_entities": masked, **fields}
    receipt = _CRM_LEDGER_SIGNER.append_receipt(tid, ref_id, signed_payload)
    hitl_url = os.getenv("HITL_SERVICE_URL", "").strip()
    live_enqueue = bool(hitl_url) and use_mock is not True
    hitl_id: str | None = None
    if live_enqueue:
        hitl_id, sc, err = _enqueue_hitl_live(hitl_url, approval_action, ref_id, tid, preview, ttl, {**signed_payload, "ledger_signature": receipt.jws_signature, "dry_run": False})
        if err is not None:
            return _err(sc, "HITL_ENQUEUE_FAILED", f"Failed to enqueue HITL action: {err}")
    proposal = {"ok": True, "status_code": 200, "status": "pending_hitl", "mode": "live" if live_enqueue else "mock", "proposal_id": ref_id, "hitl_approval_id": hitl_id, "tenant_id": tid, "approval_action": approval_action, "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "hitl_required": True, "hitl_enqueued": True, "executed_write": False, "dry_run_preview": preview, "masked_entities": masked, "ledger_signature": receipt.jws_signature, "ledger_receipt": receipt.model_dump(mode="json"), **fields}
    CRM_HITL_PROPOSALS.append(proposal)
    return proposal


def crm_core_ops(
    action: str = "pipeline", deal_id: str = "", entity_id: str = "", stage: str = "",
    name: str = "", company_name: str = "", email: str = "", query: str = "",
    note: str = "", value: float | None = None, limit: int = 30,
    tenant_id: str = "default", caller_role: str = "viewer", *, use_mock: bool | None = None,
) -> dict[str, Any]:
    """Bounded read-only CRM queries or RBAC/HITL-gated lead creation and stage transitions."""
    act, tid, role = (action or "").strip().lower(), (tenant_id or "default").strip() or "default", (caller_role or "viewer").strip().lower()
    if act not in CRM_ALLOWED_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.")
    try:
        if act in CRM_WRITE_ACTIONS:
            return _resolve_proposal(act, tid, role, name, company_name, email, deal_id, stage, value, note, use_mock)
        return _handle_read(act, tid, deal_id.strip(), entity_id.strip(), stage.strip(), query, max(1, min(int(limit), 100)), use_mock)
    except s.CRMOpsError as exc:
        return _err(exc.status_code, exc.code, str(exc)[:240])
    except Exception as exc:
        logger.warning("crm_core_ops failed: %s", type(exc).__name__)
        return _err(502, "CRM_EXECUTION_ERROR", "CRM operation failed safely.")


__all__ = ["CRM_ALLOWED_ACTIONS", "CRM_CRITICAL_ROLES", "CRM_HITL_PROPOSALS", "CRM_READ_ACTIONS", "CRM_WRITE_ACTIONS", "CRM_WRITE_ROLES", "crm_core_ops", "get_crm_ledger_signer", "get_crm_offline_store"]
