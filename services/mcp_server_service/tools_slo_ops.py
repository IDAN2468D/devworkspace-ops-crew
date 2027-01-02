"""Phase 46 MCP Tool #91: slo_postmortem_ops (local SQLite, burn-rate, HITL v2)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service.slo_engine import (
    build_postmortem_draft,
    compute_burn_snapshot,
    validate_window_hours,
)
from services.mcp_server_service.slo_evidence_guard import (
    check_forbidden_slo_action,
    guard_slo_evidence,
    redact_slo_text,
)
from services.mcp_server_service.slo_store import SLOPostmortemStore
from shared.rbac_phase46_slo import PHASE46_SLO_ADMIN_ROLES, PHASE46_SLO_WRITE_ROLES
from shared.schemas_phase46_slo import (
    FORBIDDEN,
    MAX_EVENTS,
    POSTMORTEM_DISCLAIMER,
    SLO_ACTION_ITEM,
    SLO_ALLOWED_ACTIONS,
    SLO_FREEZE_DEPLOYS,
    SLO_INVALID_INPUT,
    SLO_READ_ACTIONS,
    SLO_RESOLVE_INCIDENT,
    SLOPostmortemError,
    SLOPostmortemResult,
)

SLO_ALLOWED_ACTIONS_EXPORT: frozenset[str] = SLO_ALLOWED_ACTIONS
SLO_WRITE_ROLES: frozenset[str] = PHASE46_SLO_WRITE_ROLES
SLO_ADMIN_ROLES: frozenset[str] = PHASE46_SLO_ADMIN_ROLES
PHASE46_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({"slo_postmortem_ops"})
MAX_SLO_HITL_PROPOSALS = 1000
SLO_HITL_PROPOSALS: list[dict[str, Any]] = []

_DEFAULT_STORE = SLOPostmortemStore()
_SLO_LEDGER_SIGNER = AuditLedgerSigner()


def _norm_tenant(tenant_id: str | None) -> str:
    return (tenant_id or "default").strip() or "default"


def get_slo_store() -> SLOPostmortemStore:
    """Return the default Phase 46 SQLite store."""
    return _DEFAULT_STORE


def get_slo_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used for Phase 46 HITL proposal receipts."""
    return _SLO_LEDGER_SIGNER


def reset_slo_store(*, seed: bool = True) -> None:
    """Reset the default store and in-memory proposals list (tests only)."""
    _DEFAULT_STORE.reset(seed=seed)
    SLO_HITL_PROPOSALS.clear()


def _err(status_code: int, code: str, message: str, *, action: str, tenant_id: str) -> dict[str, Any]:
    return SLOPostmortemResult(
        ok=False, action=action, tenant_id=tenant_id, status_code=status_code,
        error_code=code, message=message, executed_write=False, disclaimer=POSTMORTEM_DISCLAIMER,
    ).model_dump(mode="json")


def _handle_read(
    act: str, tid: str, service: str, incident_id: str, window_hours: Any,
    limit_events: int, evidence_text: str, store: SLOPostmortemStore,
) -> dict[str, Any]:
    hours = validate_window_hours(window_hours)
    if act in ("status", "burn"):
        slo_rows = store.list_slos(tid, service=service)
        snapshots = [compute_burn_snapshot(row, window_hours=hours) for row in slo_rows]
        incidents = store.list_incidents(tid, service=service) if act == "status" else []
        primary = snapshots[0] if snapshots else None
        return SLOPostmortemResult(
            ok=True, action=act, tenant_id=tid, executed_write=False,
            burn_snapshot=primary, burn_snapshots=snapshots, incidents=incidents,
            disclaimer=POSTMORTEM_DISCLAIMER,
            data={"services_count": len(snapshots), "incidents_count": len(incidents), "window_hours": hours},
        ).model_dump(mode="json")

    if not incident_id:
        raise SLOPostmortemError(f"{SLO_INVALID_INPUT}: incident_id is required for '{act}'.", code=SLO_INVALID_INPUT, status_code=400)
    incident = store.get_incident(tid, incident_id)
    capped = max(1, min(int(limit_events), MAX_EVENTS))
    events = store.list_timeline_events(tid, incident_id, limit=capped)
    if act == "timeline":
        return SLOPostmortemResult(
            ok=True, action=act, tenant_id=tid, executed_write=False,
            incident=incident, timeline_events=events, disclaimer=POSTMORTEM_DISCLAIMER,
            data={"events_count": len(events), "max_events": MAX_EVENTS, "window_hours": hours},
        ).model_dump(mode="json")

    guarded = guard_slo_evidence(evidence_text) if evidence_text else {"sanitized_text": "", "untrusted_data": None, "masked_entities": []}
    slo_rows = store.list_slos(tid, service=incident["service"])
    burn = compute_burn_snapshot(slo_rows[0], window_hours=hours) if slo_rows else None
    action_items = store.list_action_items(tid, incident_id)
    draft = build_postmortem_draft(
        incident=incident, timeline_events=events, action_items=action_items, burn_snapshot=burn,
        evidence_sanitized=guarded["sanitized_text"], evidence_masked=guarded["masked_entities"],
    )
    return SLOPostmortemResult(
        ok=True, action=act, tenant_id=tid, executed_write=False,
        incident=incident, burn_snapshot=burn, timeline_events=events, action_items=action_items,
        postmortem=draft, untrusted_data=draft.untrusted_data, masked_entities=draft.masked_entities,
        disclaimer=POSTMORTEM_DISCLAIMER,
    ).model_dump(mode="json")


def _handle_write_proposal(
    act: str, tid: str, role: str, service: str, incident_id: str,
    evidence_text: str, title: str, owner: str, priority: str, reason: str,
    store: SLOPostmortemStore,
) -> dict[str, Any]:
    if act == "propose_resolve_incident":
        if role not in SLO_ADMIN_ROLES:
            return _err(403, FORBIDDEN, "propose_resolve_incident requires admin role.", action=act, tenant_id=tid)
        hitl_action, risk, ttl, ref_id = SLO_RESOLVE_INCIDENT, "CRITICAL", 600, f"slores_{uuid4().hex[:10]}"
    elif act == "propose_freeze_deploys":
        if role not in SLO_WRITE_ROLES:
            return _err(403, FORBIDDEN, "propose_freeze_deploys requires operator, developer, or admin role.", action=act, tenant_id=tid)
        hitl_action, risk, ttl, ref_id = SLO_FREEZE_DEPLOYS, "HIGH", 900, f"slofreeze_{uuid4().hex[:10]}"
    else:
        if role not in SLO_WRITE_ROLES:
            return _err(403, FORBIDDEN, "propose_action_item requires operator, developer, or admin role.", action=act, tenant_id=tid)
        hitl_action, risk, ttl, ref_id = SLO_ACTION_ITEM, "MEDIUM", 900, f"sloact_{uuid4().hex[:10]}"

    guarded = guard_slo_evidence(evidence_text)
    masked: list[str] = list(guarded["masked_entities"])

    def _clean(value: str) -> str:
        s_txt, tags = redact_slo_text(value)
        for tag in tags:
            if tag not in masked:
                masked.append(tag)
        return s_txt

    if incident_id:
        store.get_incident(tid, incident_id)

    safe_title, safe_owner, safe_reason = _clean(title), _clean(owner or "sre-oncall"), _clean(reason)
    safe_service = _clean(service)
    preview = {
        "summary": f"[{risk}] {hitl_action} tenant='{tid}' service='{safe_service}' incident='{incident_id}' (ttl={ttl}s, allow_auto_approve=False)",
        "tenant_id": tid, "service": safe_service, "incident_id": incident_id,
        "title": safe_title, "owner": safe_owner, "priority": priority, "reason": safe_reason,
        "byte_length": guarded["byte_length"], "masked_entities": masked,
    }
    receipt = _SLO_LEDGER_SIGNER.append_receipt(
        tid, ref_id,
        {"action_id": ref_id, "action_type": hitl_action, "risk_level": risk, "ttl_seconds": ttl,
         "allow_auto_approve": False, "tenant_id": tid, "role": role, "dry_run_preview": preview},
    )
    result = SLOPostmortemResult(
        ok=True, action=act, tenant_id=tid, status_code=200, executed_write=False,
        risk_level=risk, allow_auto_approve=False, ttl_seconds=ttl, hitl_action_type=hitl_action,
        untrusted_data=guarded["untrusted_data"], masked_entities=masked, dry_run_preview=preview,
        ledger_receipt=receipt.model_dump(mode="json"), message="pending_hitl",
        disclaimer=POSTMORTEM_DISCLAIMER,
    ).model_dump(mode="json")
    SLO_HITL_PROPOSALS.append(result)
    if len(SLO_HITL_PROPOSALS) > MAX_SLO_HITL_PROPOSALS:
        del SLO_HITL_PROPOSALS[:-MAX_SLO_HITL_PROPOSALS]
    return result


def slo_postmortem_ops(
    action: str = "status", service: str = "", incident_id: str = "",
    window_hours: int = 1, limit_events: int = MAX_EVENTS, evidence_text: str = "",
    title: str = "", owner: str = "sre-oncall", priority: str = "medium", reason: str = "",
    tenant_id: str = "default", caller_role: str = "viewer", *, store: SLOPostmortemStore | None = None,
) -> dict[str, Any]:
    """MCP Tool #91: Local SQLite SLO burn-rate, incident timeline & blameless postmortem ops."""
    act, tid, role = (action or "").strip().lower(), _norm_tenant(tenant_id), (caller_role or "viewer").strip().lower()
    active_store = store or _DEFAULT_STORE
    try:
        check_forbidden_slo_action(act)
        if act not in SLO_ALLOWED_ACTIONS:
            return _err(400, SLO_INVALID_INPUT, f"Unsupported action '{act}'.", action=act, tenant_id=tid)
        if act in SLO_READ_ACTIONS:
            return _handle_read(act, tid, service.strip(), incident_id.strip(), window_hours, limit_events, evidence_text, active_store)
        return _handle_write_proposal(act, tid, role, service.strip(), incident_id.strip(), evidence_text, title, owner, priority, reason, active_store)
    except SLOPostmortemError as exc:
        return _err(exc.status_code, exc.code, str(exc), action=act, tenant_id=tid)


__all__ = [
    "MAX_SLO_HITL_PROPOSALS", "PHASE46_STRICT_TENANT_TOOLS", "SLO_ADMIN_ROLES",
    "SLO_ALLOWED_ACTIONS", "SLO_ALLOWED_ACTIONS_EXPORT", "SLO_HITL_PROPOSALS",
    "SLO_WRITE_ROLES", "get_slo_ledger_signer", "get_slo_store", "reset_slo_store",
    "slo_postmortem_ops",
]
