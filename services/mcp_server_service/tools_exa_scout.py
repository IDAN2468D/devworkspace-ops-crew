"""MCP Gateway tool #67: exa_deep_tech_scout (Read-Only, Phase 28)."""

from __future__ import annotations

from collections import deque
from typing import Any

from services.ops_agent_service.mcp_connectors_phase28 import scout_exa
from shared.rbac import check_tool_rbac

_ALLOWED_ROLES = frozenset({"viewer", "operator", "developer", "admin"})
EXA_SCOUT_EVENTS: deque[dict[str, Any]] = deque(maxlen=200)


def exa_deep_tech_scout(
    query: str,
    max_results: int = 5,
    include_domains: list[str] | None = None,
    tenant_id: str = "default",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
    *,
    event_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run bounded Read-Only semantic technical search via Exa MCP (#67)."""
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, reason = check_tool_rbac(
        rbac_role, "exa_deep_tech_scout", trigger_source=trigger_source
    )
    if not allowed or norm_role not in _ALLOWED_ROLES:
        return {
            "ok": False,
            "status_code": 403,
            "error_code": "FORBIDDEN",
            "detail": reason if not allowed else f"role_forbidden:{norm_role}:exa_deep_tech_scout",
        }

    result = scout_exa(
        query,
        max_results=max_results,
        include_domains=include_domains,
        tenant_id=tenant_id,
    )
    event = result.pop("_event", None)
    if event is not None:
        EXA_SCOUT_EVENTS.append(event)
        if event_sink is not None:
            event_sink.append(event)
        result["event_topic"] = event["topic"]
    return result
