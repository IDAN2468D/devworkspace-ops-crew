"""MCP Gateway tool #71: agent_loop_dow_guard (Phase 30B, Zero-Trust)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from services.ops_agent_service.loop_guard import AgentLoopGuard, get_default_loop_guard
from shared.events_topics import TOPIC_AGENT_LOOP_QUARANTINED
from shared.rbac import check_tool_rbac

_READ_ROLES = frozenset({"viewer", "operator", "developer", "admin"})
_WRITE_ROLES = frozenset({"developer", "admin"})


def agent_loop_dow_guard(
    action: str = "weekly_burn_report",
    run_id: str = "",
    reason: str = "",
    tenant_id: str = "default",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
    *,
    guard: AgentLoopGuard | None = None,
    event_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Inspect quarantined runs & weekly burn (Read-Only) or propose HITL quarantine release."""
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, deny_reason = check_tool_rbac(rbac_role, "agent_loop_dow_guard", trigger_source=trigger_source)
    if not allowed or norm_role not in _READ_ROLES:
        return {
            "ok": False,
            "status_code": 403,
            "error_code": "FORBIDDEN",
            "detail": deny_reason if not allowed else f"role_forbidden:{norm_role}:agent_loop_dow_guard",
        }

    engine = guard or get_default_loop_guard()
    act = (action or "weekly_burn_report").strip().lower()
    tid = tenant_id or "default"

    if act == "inspect_session":
        if not run_id.strip():
            return {"ok": False, "status_code": 422, "error_code": "MISSING_RUN_ID", "detail": "run_id is required."}
        return engine.inspect_session(run_id.strip(), tenant_id=tid)

    if act == "weekly_burn_report":
        return engine.weekly_burn_report(tenant_id=tid).model_dump(mode="json")

    if act == "propose_quarantine_release":
        if norm_role not in _WRITE_ROLES:
            return {
                "ok": False,
                "status_code": 403,
                "error_code": "FORBIDDEN",
                "detail": f"role_forbidden:{norm_role}:propose_quarantine_release",
            }
        if not run_id.strip():
            return {"ok": False, "status_code": 422, "error_code": "MISSING_RUN_ID", "detail": "run_id is required."}
        approval_id = f"hitl_quarantine_{uuid4().hex[:10]}"
        draft = {
            "ok": True,
            "hitl_required": True,
            "executed": False,
            "allow_auto_approve": False,
            "approval_action": "agent_quarantine_release",
            "approval_id": approval_id,
            "run_id": run_id.strip(),
            "tenant_id": tid,
            "reason": (reason or "Manual review requested").strip()[:300],
            "event_topic": TOPIC_AGENT_LOOP_QUARANTINED,
        }
        if event_sink is not None:
            event_sink.append({"topic": TOPIC_AGENT_LOOP_QUARANTINED, "payload": draft})
        return draft

    return {
        "ok": False,
        "status_code": 400,
        "error_code": "INVALID_ACTION",
        "detail": f"Unsupported action '{act}'. Allowed: inspect_session, weekly_burn_report, propose_quarantine_release.",
    }
