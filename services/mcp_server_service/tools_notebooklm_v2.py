"""MCP Gateway tool #69: notebooklm_workspace_actions (Phase 29, Zero-Trust)."""

from __future__ import annotations

from collections import deque
from typing import Any

from services.ops_agent_service.notebooklm_v2_connector import (
    draft_notebook_action,
    list_notebooks,
)
from shared.rbac import check_tool_rbac

_READ_ROLES = frozenset({"viewer", "operator", "developer", "admin"})
_WRITE_ROLES = frozenset({"operator", "developer", "admin"})
_WRITE_ACTIONS = frozenset({"add_source", "audio", "note"})
NOTEBOOKLM_V2_EVENTS: deque[dict[str, Any]] = deque(maxlen=200)


def notebooklm_workspace_actions(
    action: str = "list",
    notebook_id: str = "",
    source_url: str = "",
    note_text: str = "",
    title: str = "",
    tenant_id: str = "default",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
    *,
    event_sink: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """List NotebookLM notebooks (Read-Only) or draft HITL-gated add_source/audio/note actions."""
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, reason = check_tool_rbac(
        rbac_role, "notebooklm_workspace_actions", trigger_source=trigger_source
    )
    if not allowed or norm_role not in _READ_ROLES:
        return {
            "ok": False,
            "status_code": 403,
            "error_code": "FORBIDDEN",
            "detail": reason if not allowed else f"role_forbidden:{norm_role}:notebooklm_workspace_actions",
        }

    act = (action or "list").strip().lower()
    if act == "list":
        return list_notebooks(tenant_id=tenant_id)

    if act in _WRITE_ACTIONS:
        if norm_role not in _WRITE_ROLES:
            return {
                "ok": False,
                "status_code": 403,
                "error_code": "FORBIDDEN",
                "detail": f"role_forbidden:{norm_role}:notebooklm_workspace_actions:{act}",
            }
        result = draft_notebook_action(
            act,
            notebook_id=notebook_id,
            source_url=source_url,
            note_text=note_text,
            title=title,
            tenant_id=tenant_id,
        )
        event = result.pop("_event", None)
        if event is not None:
            NOTEBOOKLM_V2_EVENTS.append(event)
            if event_sink is not None:
                event_sink.append(event)
            result["event_topic"] = event["topic"]
        return result

    return {
        "ok": False,
        "status_code": 400,
        "error_code": "INVALID_ACTION",
        "detail": f"Unsupported action '{act}'. Allowed: list, add_source, audio, note.",
    }
