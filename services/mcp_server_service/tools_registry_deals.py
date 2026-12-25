"""Phase 32 MCP tool spec (il_deals_hunter #74, 73 -> 74)."""

from typing import Any

from services.mcp_server_service.tools_deals_il import il_deals_hunter

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

DEALS_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "il_deals_hunter": {
        "fn": il_deals_hunter,
        "description": (
            "Israel & global retail deals hunter (Read-Only, zero auto-purchase): "
            "compare ILS prices across allowlisted stores (`search_deals`), list watches (`list_watches`), "
            "and manage tenant-isolated price-drop watches (`add_watch`, `remove_watch` for developer/admin)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["search_deals", "add_watch", "list_watches", "remove_watch"],
                    "default": "search_deals",
                },
                "query": {"type": "string", "default": "", "maxLength": 160},
                "target_ils": {"type": "number", "default": 0.0, "minimum": 0.0},
                "watch_id": {"type": "string", "default": "", "maxLength": 120},
                "include_global": {"type": "boolean", "default": True},
                "max_results": {"type": "integer", "default": 10, "minimum": 1, "maximum": 50},
                "chat_id": {"type": "string", "default": "", "maxLength": 120},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}
