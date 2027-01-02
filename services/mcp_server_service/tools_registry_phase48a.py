"""Phase 48A MCP tool specs: #92-#94 (91 -> 94) + strict tenant tool set."""

from __future__ import annotations

from typing import Any

from services.mcp_server_service.tools_oref_intel import oref_incident_intelligence_ops
from services.mcp_server_service.tools_oref_policy import (
    OREF_POLICY_ALLOWED_ACTIONS,
    oref_defense_policy_ops,
)
from services.mcp_server_service.tools_oref_readiness import (
    OREF_READINESS_ALLOWED_ACTIONS,
    oref_shelter_readiness_ops,
)
from shared.oref_policy_data import DEFAULT_DISTRICT
from shared.rbac_phase48a_oref import (
    PHASE48A_OREF_TOOLS,
    PHASE48A_OREF_WRITE_ACTIONS,
    PHASE48A_OREF_WRITE_ROLES,
)
from shared.schemas_phase48a_oref import (
    DEFAULT_CLUSTER_WINDOW_SECONDS,
    MAX_INTEL_DAYS,
    MAX_INTEL_LIMIT,
    OREF_INTEL_READ_ACTIONS,
)

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")
PHASE48A_STRICT_TENANT_TOOLS: frozenset[str] = PHASE48A_OREF_TOOLS

PHASE48A_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "oref_defense_policy_ops": {
        "fn": oref_defense_policy_ops,
        "description": "Pikud HaOref Defense Policy Ops (#92): guidelines, diff, calendar conflicts, and HITL v2 online meeting shift (operator+, MEDIUM).",
        "inputSchema": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": sorted(OREF_POLICY_ALLOWED_ACTIONS), "default": "get_policy"},
            "district": {"type": "string", "default": DEFAULT_DISTRICT, "maxLength": 128},
            "meeting_id": {"type": "string", "default": "", "maxLength": 64},
            "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
            "reason": {"type": "string", "default": "", "maxLength": 512},
        }},
        "required_roles": _ALL_ROLES,
    },
    "oref_shelter_readiness_ops": {
        "fn": oref_shelter_readiness_ops,
        "description": "Pikud HaOref Shelter Readiness Ops (#93): tenant-isolated SQLite kit inventory, 30/14/3d expiry, accessible shelters, and HITL v2 proposals (operator+, MEDIUM).",
        "inputSchema": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": sorted(OREF_READINESS_ALLOWED_ACTIONS), "default": "kit_summary"},
            "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
            "city": {"type": "string", "default": DEFAULT_DISTRICT, "maxLength": 128},
            "accessible_only": {"type": "boolean", "default": False},
            "min_capacity": {"type": "integer", "default": 0, "minimum": 0, "maximum": 10000},
            "shelter_id": {"type": "string", "default": "", "maxLength": 128},
            "item_name": {"type": "string", "default": "", "maxLength": 128},
            "quantity": {"type": "integer", "default": 1, "minimum": 0, "maximum": 10000},
            "expires_on": {"type": "string"}, "status": {"type": "string", "default": "operational", "maxLength": 64},
            "note": {"type": "string", "default": "", "maxLength": 256},
        }},
        "required_roles": _ALL_ROLES,
    },
    "oref_incident_intelligence_ops": {
        "fn": oref_incident_intelligence_ops,
        "description": "Pikud HaOref Incident Intelligence Ops (#94): strictly read-only barrage clusters, recovery stats, safe windows, and weekly digest (SELECT, LIMIT<=500, timeout=5s).",
        "inputSchema": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": sorted(OREF_INTEL_READ_ACTIONS), "default": "barrage_clusters"},
            "days": {"type": "integer", "default": 7, "minimum": 1, "maximum": MAX_INTEL_DAYS},
            "limit": {"type": "integer", "default": 200, "minimum": 1, "maximum": MAX_INTEL_LIMIT},
            "cluster_window_seconds": {"type": "integer", "default": DEFAULT_CLUSTER_WINDOW_SECONDS, "minimum": 10, "maximum": 3600},
            "include_drills": {"type": "boolean", "default": False},
            "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
        }},
        "required_roles": _ALL_ROLES,
    },
}


def check_phase48a_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 48A MCP tools #92-#94."""
    write_actions = PHASE48A_OREF_WRITE_ACTIONS.get(tool_name)
    if not write_actions:
        return True
    normalized = (role or "viewer").strip().lower()
    act = str((arguments or {}).get("action") or "").strip().lower()
    return (normalized in PHASE48A_OREF_WRITE_ROLES) if act in write_actions else True


__all__ = ["PHASE48A_STRICT_TENANT_TOOLS", "PHASE48A_TOOL_SPECS", "check_phase48a_tool_role"]
