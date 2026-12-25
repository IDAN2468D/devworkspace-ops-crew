"""Phase 36 MCP tool spec: #83 pc_computer_use_autopilot (82 -> 83) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_pc_autopilot import pc_computer_use_autopilot

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE36_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({
    "pc_computer_use_autopilot",
})

PHASE36_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "pc_computer_use_autopilot": {
        "fn": pc_computer_use_autopilot,
        "description": (
            "Desktop Computer-Use Autopilot (#44, Zero-Trust): plan bounded 1..8 step dry-run "
            "desktop workflows (`plan`), inspect plan state (`status`), propose admin-only "
            "CRITICAL HITL execution (`propose_execute`, allow_auto_approve=false, ttl=600s), "
            "or trigger PC Bridge Kill Switch (`abort`)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["plan", "status", "propose_execute", "abort"],
                    "default": "plan",
                },
                "goal": {"type": "string", "default": "", "maxLength": 1000},
                "plan_id": {"type": "string", "default": "", "maxLength": 128},
                "window_title": {"type": "string", "default": "", "maxLength": 200},
                "screen_context": {"type": "string", "default": "", "maxLength": 20000},
                "reason": {"type": "string", "default": "", "maxLength": 500},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase36_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 36 MCP tools."""
    if tool_name != "pc_computer_use_autopilot":
        return True
    act = str((arguments or {}).get("action") or "").strip().lower()
    if act in ("propose_execute", "abort"):
        return role == "admin"
    return True


__all__ = ["PHASE36_STRICT_TENANT_TOOLS", "PHASE36_TOOL_SPECS", "check_phase36_tool_role"]
