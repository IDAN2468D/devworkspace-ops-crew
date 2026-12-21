"""Phase 22 MCP tool specification split to keep tools_registry_ext.py <= 200 LOC."""

from typing import Any

from services.mcp_server_service.tools_pc_bridge_gui import (
    pc_capture_screen,
    pc_gui_action,
    pc_list_windows,
)
from services.mcp_server_service.tools_registry_phase23 import PHASE23_TOOL_SPECS

_RO_ROLES: tuple[str, ...] = ("viewer", "developer", "admin")
_DEV_ADMIN_ROLES: tuple[str, ...] = ("developer", "admin")
_ADMIN_ONLY_ROLES: tuple[str, ...] = ("admin",)


def _spec(
    fn: Any, description: str, props: dict[str, Any], required: list[str], roles: tuple[str, ...]
) -> dict[str, Any]:
    return {
        "fn": fn,
        "description": description,
        "inputSchema": {"type": "object", "properties": props, "required": required},
        "required_roles": roles,
    }


PHASE22_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "pc_list_windows": _spec(
        pc_list_windows,
        "List open desktop windows with allowlist and hard deny-list annotations (Read-Only)",
        {}, [], _RO_ROLES,
    ),
    "pc_capture_screen": _spec(
        pc_capture_screen,
        "Capture bounded-resolution screenshot metadata/OCR with PII redaction (dev/admin only, dry-run default)",
        {
            "window_title": {"type": "string"},
            "max_width": {"type": "integer", "default": 1280, "minimum": 64, "maximum": 1920},
            "max_height": {"type": "integer", "default": 720, "minimum": 64, "maximum": 1080},
            "redact_pii": {"type": "boolean", "default": True},
            "dry_run": {"type": "boolean", "default": True},
        }, [], _DEV_ADMIN_ROLES,
    ),
    "pc_gui_action": _spec(
        pc_gui_action,
        "Execute governed focus/click/type GUI action on allowlisted window (admin RBAC, HITL CRITICAL, ledger-signed)",
        {
            "action_type": {"type": "string", "enum": ["focus_window", "gui_click", "gui_type_text"]},
            "window_title": {"type": "string"},
            "x": {"type": "integer"},
            "y": {"type": "integer"},
            "text": {"type": "string"},
            "button": {"type": "string", "default": "left"},
            "dry_run": {"type": "boolean", "default": True},
            "hitl_approval_id": {"type": "string"},
            "ledger_signature": {"type": "string"},
        }, ["action_type", "window_title"], _ADMIN_ONLY_ROLES,
    ),
    **PHASE23_TOOL_SPECS,
}
