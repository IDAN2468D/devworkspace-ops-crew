"""Phase 41 MCP tool spec: #87 mcp_meta_broker (86 -> 87) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_mcp_broker import (
    MCP_BROKER_ADMIN_ROLES,
    MCP_BROKER_ALLOWED_ACTIONS,
    MCP_BROKER_WRITE_ROLES,
    mcp_meta_broker,
)

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE41_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({
    "mcp_meta_broker",
})

PHASE41_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "mcp_meta_broker": {
        "fn": mcp_meta_broker,
        "description": (
            "Zero-Trust MCP Meta-Broker & Federation Proxy (#87, Agent #48): tenant-isolated "
            "external Streamable HTTP (https:// public-only) MCP registry with SHA-256 schema "
            "pinning (409 MCP_SCHEMA_DRIFT auto-quarantine), anti-shadowing (403 MCP_TOOL_SHADOWING), "
            "<untrusted_data source=\"upstream_mcp:<server_id>\"> wrapping, fail-closed invoke_read "
            "(403 MCP_WRITE_REQUIRES_HITL), and HITL v2 gated proposals (propose_invoke_write HIGH/CRITICAL "
            "operator+, propose_register_server CRITICAL admin-only, propose_remove_server HIGH admin-only)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": sorted(MCP_BROKER_ALLOWED_ACTIONS), "default": "list_servers"},
                "server_id": {"type": "string", "default": "", "maxLength": 64},
                "tool_name": {"type": "string", "default": "", "maxLength": 128},
                "arguments": {"type": "object", "default": {}},
                "endpoint_url": {"type": "string", "default": "", "maxLength": 1024},
                "transport": {"type": "string", "enum": ["streamable_http"], "default": "streamable_http"},
                "vault_secret_ref": {"type": "string", "default": "", "maxLength": 256},
                "description": {"type": "string", "default": "", "maxLength": 500},
                "read_only_allowlist": {"type": "array", "items": {"type": "string"}, "default": []},
                "risk_level": {"type": "string", "enum": ["HIGH", "CRITICAL"], "default": "HIGH"},
                "reason": {"type": "string", "default": "", "maxLength": 500},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase41_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 41 MCP tool mcp_meta_broker."""
    if tool_name != "mcp_meta_broker":
        return True
    normalized = (role or "viewer").strip().lower()
    args = arguments or {}
    act = str(args.get("action") or "list_servers").strip().lower()
    if act in ("propose_register_server", "propose_remove_server"):
        return normalized in MCP_BROKER_ADMIN_ROLES
    if act == "propose_invoke_write":
        if normalized not in MCP_BROKER_WRITE_ROLES:
            return False
        risk = str(args.get("risk_level") or "HIGH").strip().upper()
        return (normalized in MCP_BROKER_ADMIN_ROLES) if risk == "CRITICAL" else True
    return True


__all__ = ["PHASE41_STRICT_TENANT_TOOLS", "PHASE41_TOOL_SPECS", "check_phase41_tool_role"]
