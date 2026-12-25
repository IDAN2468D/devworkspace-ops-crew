"""Phase 38 MCP tool spec: #84 autonomous_browser_use (83 -> 84) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_browser_use import autonomous_browser_use

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE38_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({
    "autonomous_browser_use",
})

PHASE38_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "autonomous_browser_use": {
        "fn": autonomous_browser_use,
        "description": (
            "Autonomous Browser-Use Agent (#45, Zero-Trust): compare products across <=3 public HTTPS "
            "shopping sites (`compare`), run bounded read-only browse/extract (`browse`), inspect run "
            "state (`status`), or propose admin-only CRITICAL HITL form submit (`propose_submit`, "
            "allow_auto_approve=false, ttl=600s)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["compare", "browse", "status", "propose_submit"],
                    "default": "compare",
                },
                "query": {"type": "string", "default": "", "maxLength": 500},
                "goal": {"type": "string", "default": "", "maxLength": 1000},
                "target_urls": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
                "run_id": {"type": "string", "default": "", "maxLength": 128},
                "target_url": {"type": "string", "default": "", "maxLength": 2048},
                "form_summary": {"type": "string", "default": "", "maxLength": 500},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase38_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 38 MCP tools (propose_submit = admin only)."""
    if tool_name != "autonomous_browser_use":
        return True
    act = str((arguments or {}).get("action") or "").strip().lower()
    return role == "admin" if act == "propose_submit" else True


__all__ = ["PHASE38_STRICT_TENANT_TOOLS", "PHASE38_TOOL_SPECS", "check_phase38_tool_role"]
