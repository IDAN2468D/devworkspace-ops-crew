"""MCP Gateway tool #66: notebooklm_research_query (Read-Only, Phase 28)."""

from __future__ import annotations

from collections import deque
from typing import Any

from services.ops_agent_service.mcp_connectors_phase28 import query_notebooklm
from shared.rbac import check_tool_rbac

_ALLOWED_ROLES = frozenset({"viewer", "operator", "developer", "admin"})
NOTEBOOKLM_EVENTS: deque[dict[str, Any]] = deque(maxlen=200)


def notebooklm_research_query(
    query: str,
    notebook_id: str = "",
    tenant_id: str = "default",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
    *,
    event_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Query NotebookLM MCP in Read-Only mode with grounded citations and <untrusted_data>."""
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, reason = check_tool_rbac(
        rbac_role, "notebooklm_research_query", trigger_source=trigger_source
    )
    if not allowed or norm_role not in _ALLOWED_ROLES:
        return {
            "ok": False,
            "status_code": 403,
            "error_code": "FORBIDDEN",
            "detail": reason if not allowed else f"role_forbidden:{norm_role}:notebooklm_research_query",
        }

    result = query_notebooklm(query, notebook_id=notebook_id, tenant_id=tenant_id)
    event = result.pop("_event", None)
    if event is not None:
        NOTEBOOKLM_EVENTS.append(event)
        if event_sink is not None:
            event_sink.append(event)
        result["event_topic"] = event["topic"]
    return result
