"""Phase 24 MCP tool specification (1 Read-Only OpenSpec drift gate tool; 49 -> 50)."""

from typing import Any

from services.mcp_server_service.tools_openspec_drift import check_openspec_drift

_RO_ROLES: tuple[str, ...] = ("viewer", "developer", "admin")

PHASE24_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "check_openspec_drift": {
        "fn": check_openspec_drift,
        "description": (
            "Evaluate changed file paths against active OpenSpec changes and frozen legacy "
            "paths without shell execution (Read-Only)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "changed_files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 200,
                },
                "change_name": {"type": "string"},
                "repo_root": {"type": "string", "default": "."},
            },
            "required": ["changed_files"],
        },
        "required_roles": _RO_ROLES,
    },
}
