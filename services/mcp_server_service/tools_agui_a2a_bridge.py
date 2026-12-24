"""MCP Gateway tool #70: agui_a2a_handoff_bridge (Phase 30A, Zero-Trust)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from services.api_gateway.ag_ui_a2a_bridge import list_handoff_events, record_handoff_event
from services.api_gateway.ag_ui_router import _scan_for_html
from shared.events_topics import TOPIC_AGUI_A2A_HANDOFF, TOPIC_AGUI_A2A_RESUMED
from shared.rbac import check_tool_rbac
from shared.schemas_phase30_handoff import A2AHandoffEvent, MCPProvenanceRecord

_READ_ROLES = frozenset({"viewer", "operator", "developer", "admin"})
_WRITE_ROLES = frozenset({"developer", "admin"})


def agui_a2a_handoff_bridge(
    action: str = "inspect_handoffs",
    task_id: str = "",
    source_agent: str = "OpsSupervisor",
    target_agent: str = "IncidentSREAgent",
    mcp_tool_used: str = "",
    edited_params: dict[str, Any] | None = None,
    tenant_id: str = "default",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
    *,
    event_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Inspect A2A handoffs/provenance (Read-Only) or propose HITL-gated interrupt resume."""
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, reason = check_tool_rbac(rbac_role, "agui_a2a_handoff_bridge", trigger_source=trigger_source)
    if not allowed or norm_role not in _READ_ROLES:
        return {
            "ok": False,
            "status_code": 403,
            "error_code": "FORBIDDEN",
            "detail": reason if not allowed else f"role_forbidden:{norm_role}:agui_a2a_handoff_bridge",
        }

    act = (action or "inspect_handoffs").strip().lower()
    tid = tenant_id or "default"

    if act == "inspect_handoffs":
        handoffs = list_handoff_events(task_id=task_id or None, tenant_id=tid)
        return {
            "ok": True,
            "read_only": True,
            "tenant_id": tid,
            "count": len(handoffs),
            "handoffs": handoffs,
        }

    if act == "emit_provenance":
        if norm_role not in _WRITE_ROLES:
            return {"ok": False, "status_code": 403, "error_code": "FORBIDDEN", "detail": f"role_forbidden:{norm_role}:emit_provenance"}
        if not task_id.strip():
            return {"ok": False, "status_code": 422, "error_code": "MISSING_TASK_ID", "detail": "task_id is required."}
        prov = [MCPProvenanceRecord(tool_name=mcp_tool_used.strip() or "search_workspace_hybrid")]
        ev = A2AHandoffEvent(
            handoff_id=f"hf-{uuid4().hex[:10]}",
            task_id=task_id.strip(),
            run_id=f"run-{uuid4().hex[:8]}",
            thread_id=f"thr-{uuid4().hex[:8]}",
            tenant_id=tid,
            source_agent=source_agent,
            target_agent=target_agent,
            mcp_provenance=prov,
        )
        record_handoff_event(ev)
        if event_sink is not None:
            event_sink.append({"topic": TOPIC_AGUI_A2A_HANDOFF, "payload": ev.model_dump(mode="json")})
        return {"ok": True, "read_only": False, "event_topic": TOPIC_AGUI_A2A_HANDOFF, "handoff": ev.model_dump(mode="json")}

    if act == "propose_resume_draft":
        if norm_role not in _WRITE_ROLES:
            return {"ok": False, "status_code": 403, "error_code": "FORBIDDEN", "detail": f"role_forbidden:{norm_role}:propose_resume_draft"}
        if not task_id.strip():
            return {"ok": False, "status_code": 422, "error_code": "MISSING_TASK_ID", "detail": "task_id is required."}
        params = dict(edited_params or {})
        try:
            _scan_for_html(params)
        except ValueError as exc:
            return {"ok": False, "status_code": 422, "error_code": "INVALID_SURFACE_PAYLOAD", "detail": str(exc)}
        approval_id = f"hitl_a2a_{uuid4().hex[:10]}"
        draft = {
            "ok": True,
            "hitl_required": True,
            "executed": False,
            "allow_auto_approve": False,
            "approval_action": "a2a_interrupt_resume",
            "approval_id": approval_id,
            "task_id": task_id.strip(),
            "tenant_id": tid,
            "edited_params": params,
            "event_topic": TOPIC_AGUI_A2A_RESUMED,
        }
        if event_sink is not None:
            event_sink.append({"topic": TOPIC_AGUI_A2A_RESUMED, "payload": draft})
        return draft

    return {
        "ok": False,
        "status_code": 400,
        "error_code": "INVALID_ACTION",
        "detail": f"Unsupported action '{act}'. Allowed: inspect_handoffs, emit_provenance, propose_resume_draft.",
    }
