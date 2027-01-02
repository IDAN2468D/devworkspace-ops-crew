"""Phase 44 MCP tool spec: #90 oref_alerts_ops (89 -> 90) + RBAC gate."""

from typing import Any

from services.mcp_server_service.tools_oref_alerts import (
    OREF_ALLOWED_ACTIONS,
    OREF_WRITE_ROLES,
    PHASE44_STRICT_TENANT_TOOLS,
    oref_alerts_ops,
)
from shared.schemas_phase44_oref import OREF_WRITE_ACTIONS

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE44_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "oref_alerts_ops": {
        "fn": oref_alerts_ops,
        "description": (
            "Pikud HaOref Alerts Ops (#90): read active/history alerts, poller status, "
            "city subscriptions, analytics stats, and masked subscription profiles from "
            "oref-alerts-service (:8017) with SSRF allowlist, UTF-8 BOM-safe parsing, "
            "offline fallback, <untrusted_data source=\"oref_alerts\"> wrapping, and "
            "mandatory safety_disclaimer. propose_subscribe and propose_unsubscribe "
            "require operator/developer/admin and return HITL v2 MEDIUM dry-run proposals "
            "without mutating subscriptions directly."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": sorted(OREF_ALLOWED_ACTIONS),
                    "default": "active",
                },
                "city": {
                    "type": "string",
                    "maxLength": 128,
                    "description": "Optional city filter for read actions; required for propose_* actions.",
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 100,
                },
                "days": {
                    "type": "integer",
                    "default": 7,
                    "minimum": 1,
                    "maximum": 90,
                    "description": "Optional rolling window for action='stats'.",
                },
                "include_drills": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include is_drill events in action='stats'.",
                },
                "tenant_id": {
                    "type": "string",
                    "maxLength": 128,
                    "description": "Optional tenant filter for action='profiles'.",
                },
                "chat_id": {
                    "type": "string",
                    "maxLength": 64,
                    "description": "Optional chat_id filter for action='profiles'.",
                },
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase44_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 44 MCP tool oref_alerts_ops."""
    if tool_name != "oref_alerts_ops":
        return True
    normalized = (role or "viewer").strip().lower()
    act = str((arguments or {}).get("action") or "active").strip().lower()
    if act in OREF_WRITE_ACTIONS:
        return normalized in OREF_WRITE_ROLES
    return True


__all__ = ["PHASE44_STRICT_TENANT_TOOLS", "PHASE44_TOOL_SPECS", "check_phase44_tool_role"]
