"""Phase 49 MCP tool specs: #97-#98 (96 -> 98) + strict tenant tool set."""

from __future__ import annotations

from typing import Any

from services.mcp_server_service.tools_oref_v5 import (
    OREF_DRILL_ALLOWED_ACTIONS,
    OREF_DRILL_WRITE_ACTIONS,
    OREF_ROUTE_ALLOWED_ACTIONS,
    OREF_V5_WRITE_ROLES,
    oref_drill_chaos_ops,
    oref_route_shield_ops,
)
from shared.oref_drill_chaos import SCENARIOS
from shared.oref_route_shield import MAX_VOICE_WORDS

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")
PHASE49_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({
    "oref_drill_chaos_ops",
    "oref_route_shield_ops",
})
_PHASE49_WRITE_ACTIONS: dict[str, frozenset[str]] = {
    "oref_drill_chaos_ops": OREF_DRILL_WRITE_ACTIONS,
}

PHASE49_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "oref_drill_chaos_ops": {
        "fn": oref_drill_chaos_ops,
        "description": (
            "Pikud HaOref Drill & Chaos Ops (#97): list/run dry-run Y/R/G chaos scenarios "
            "with channel SLA metrics (is_drill=True, executed_live_alert=False) and HITL v2 "
            "live-drill proposals (operator+, HIGH, allow_auto_approve=False)."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": sorted(OREF_DRILL_ALLOWED_ACTIONS), "default": "list_scenarios"},
                "scenario": {"type": "string", "enum": sorted(SCENARIOS.keys()), "default": "standard_y_r_g"},
                "sla_ms": {"type": "number", "default": 1500, "minimum": 1, "maximum": 60000},
                "report_id": {"type": "string", "maxLength": 64},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
                "reason": {"type": "string", "default": "", "maxLength": 512},
            },
        },
        "required_roles": _ALL_ROLES,
    },
    "oref_route_shield_ops": {
        "fn": oref_route_shield_ops,
        "description": (
            f"Pikud HaOref Route Shield Ops (#98): heading-filtered forward-on-route shelters, "
            f"highway dead-zone detection (offline_cached fallback), and concise Hebrew voice cues (<={MAX_VOICE_WORDS} words)."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": sorted(OREF_ROUTE_ALLOWED_ACTIONS), "default": "evaluate_route_shields"},
                "heading_deg": {"type": "number", "default": 0.0, "minimum": 0.0, "maximum": 360.0},
                "waypoints": {"type": "array", "items": {"type": ["object", "array"]}},
                "shelters": {"type": "array", "items": {"type": "object"}},
                "origin": {"type": ["object", "array"]},
                "max_gap_m": {"type": "number", "default": 1200.0, "minimum": 50.0, "maximum": 50000.0},
                "max_distance_m": {"type": "number", "minimum": 1.0, "maximum": 50000.0},
                "shield_result": {"type": "object"},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
            },
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase49_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 49 MCP tools #97-#98."""
    write_actions = _PHASE49_WRITE_ACTIONS.get(tool_name)
    if not write_actions:
        return True
    normalized = (role or "viewer").strip().lower()
    act = str((arguments or {}).get("action") or "").strip().lower()
    return (normalized in OREF_V5_WRITE_ROLES) if act in write_actions else True


__all__ = ["PHASE49_STRICT_TENANT_TOOLS", "PHASE49_TOOL_SPECS", "check_phase49_tool_role"]
