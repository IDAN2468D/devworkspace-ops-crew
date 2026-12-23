"""Phase 24 MCP tool specifications (OpenSpec drift + Macro preview + Briefing 2.0; 49 -> 52)."""

from typing import Any

from services.mcp_server_service.tools_briefing_v2 import generate_proactive_briefing
from services.mcp_server_service.tools_macros import preview_context_macro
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
    "preview_context_macro": {
        "fn": preview_context_macro,
        "description": (
            "List available Smart Routines & Context Macros or return a zero-side-effect "
            "dry-run preview with risk levels and allowlist checks (Read-Only)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "macro_name": {"type": "string", "default": ""},
                "tenant_id": {"type": "string", "default": "default"},
            },
        },
        "required_roles": _RO_ROLES,
    },
    "generate_proactive_briefing": {
        "fn": generate_proactive_briefing,
        "description": (
            "Aggregate a Read-Only Proactive Morning or Drive Briefing 2.0 report with "
            "graceful degradation, sanitized external data, and Hebrew voice script."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["morning", "drive"], "default": "morning"},
                "city": {"type": "string", "default": "Rishon LeZion"},
                "tenant_id": {"type": "string", "default": "default"},
            },
        },
        "required_roles": _RO_ROLES,
    },
}
