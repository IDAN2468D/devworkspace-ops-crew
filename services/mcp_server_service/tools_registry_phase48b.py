"""Phase 48B MCP tool specs: #95-#96 (94 -> 96) + strict tenant tool set."""

from __future__ import annotations

from typing import Any

from services.mcp_server_service.tools_oref_continuity import (
    OREF_CONTINUITY_ALLOWED_ACTIONS,
    oref_continuity_ops,
)
from services.mcp_server_service.tools_oref_family import (
    OREF_FAMILY_ALLOWED_ACTIONS,
    oref_family_comm_ops,
)
from shared.rbac_phase48b_oref import (
    PHASE48B_OREF_TOOLS,
    PHASE48B_OREF_WRITE_ACTIONS,
    PHASE48B_OREF_WRITE_ROLES,
)
from shared.schemas_phase48b_oref import OREF_V4B_DEFAULT_ESCALATION_MINUTES

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")
PHASE48B_STRICT_TENANT_TOOLS: frozenset[str] = PHASE48B_OREF_TOOLS

PHASE48B_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "oref_family_comm_ops": {
        "fn": oref_family_comm_ops,
        "description": "Pikud HaOref Family Comm Ops (#95): escalation status (PII-masked ****1234), fallback plan, and HITL v2 broadcast/escalation proposals (operator+, MEDIUM, 600s).",
        "inputSchema": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": sorted(OREF_FAMILY_ALLOWED_ACTIONS), "default": "escalation_status"},
            "session_id": {"type": "string", "default": "", "maxLength": 64},
            "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
            "escalation_minutes": {"type": "integer", "default": OREF_V4B_DEFAULT_ESCALATION_MINUTES, "minimum": 1, "maximum": 240},
            "message_text": {"type": "string", "default": "", "maxLength": 512},
        }},
        "required_roles": _ALL_ROLES,
    },
    "oref_continuity_ops": {
        "fn": oref_continuity_ops,
        "description": "Pikud HaOref Continuity Ops (#96): continuity/UPS offline check and HITL v2 K8s freeze (HIGH, k8s guard), SLO tag, and autoresponder proposals (operator+).",
        "inputSchema": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": sorted(OREF_CONTINUITY_ALLOWED_ACTIONS), "default": "continuity_status"},
            "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
            "namespace": {"type": "string", "default": "default", "maxLength": 128},
            "deployment": {"type": "string", "default": "", "maxLength": 128},
            "service": {"type": "string", "default": "", "maxLength": 128},
            "incident_id": {"type": "string", "default": "", "maxLength": 128},
            "reason": {"type": "string", "default": "", "maxLength": 512},
        }},
        "required_roles": _ALL_ROLES,
    },
}


def check_phase48b_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 48B MCP tools #95-#96."""
    write_actions = PHASE48B_OREF_WRITE_ACTIONS.get(tool_name)
    if not write_actions:
        return True
    normalized = (role or "viewer").strip().lower()
    act = str((arguments or {}).get("action") or "").strip().lower()
    return (normalized in PHASE48B_OREF_WRITE_ROLES) if act in write_actions else True


__all__ = ["PHASE48B_STRICT_TENANT_TOOLS", "PHASE48B_TOOL_SPECS", "check_phase48b_tool_role"]
