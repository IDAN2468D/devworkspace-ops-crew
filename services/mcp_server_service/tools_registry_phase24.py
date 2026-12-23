"""Phase 24-25 MCP tool specs (49 -> 54 -> 59)."""

from typing import Any

from services.mcp_server_service.tools_briefing_v2 import generate_proactive_briefing
from services.mcp_server_service.tools_clipboard import clipboard_relay
from services.mcp_server_service.tools_macros import preview_context_macro
from services.mcp_server_service.tools_openspec_drift import check_openspec_drift
from services.mcp_server_service.tools_pr_reviewer import review_pr_spec_drift
from services.mcp_server_service.tools_registry_phase25 import PHASE25_TOOL_SPECS

_RO_ROLES: tuple[str, ...] = ("viewer", "developer", "admin")

PHASE24_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "check_openspec_drift": {
        "fn": check_openspec_drift,
        "description": "Evaluate changed file paths against active OpenSpec changes and frozen legacy paths (Read-Only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "changed_files": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 200},
                "change_name": {"type": "string"},
                "repo_root": {"type": "string", "default": "."},
            },
            "required": ["changed_files"],
        },
        "required_roles": _RO_ROLES,
    },
    "preview_context_macro": {
        "fn": preview_context_macro,
        "description": "List available Context Macros or return a dry-run preview with risk & allowlist checks (Read-Only).",
        "inputSchema": {
            "type": "object",
            "properties": {"macro_name": {"type": "string", "default": ""}, "tenant_id": {"type": "string", "default": "default"}},
        },
        "required_roles": _RO_ROLES,
    },
    "generate_proactive_briefing": {
        "fn": generate_proactive_briefing,
        "description": "Aggregate a Read-Only Proactive Morning or Drive Briefing 2.0 report with Hebrew voice script.",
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
    "clipboard_relay": {
        "fn": clipboard_relay,
        "description": "Read, write, or relay clipboard text across PC/Android/Telegram with secret blocking (admin only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["get", "set", "send"], "default": "get"},
                "text": {"type": "string", "default": ""},
                "target_device": {"type": "string", "enum": ["pc", "phone", "telegram"], "default": "pc"},
                "dry_run": {"type": "boolean", "default": False},
            },
        },
        "required_roles": ("admin",),
    },
    "review_pr_spec_drift": {
        "fn": review_pr_spec_drift,
        "description": "Evaluate PR changed files against frozen app/, 200-LOC cap, and OpenSpec drift (Read-Only, auto_merge=False).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "changed_files": {"type": "array", "items": {"type": "string"}, "maxItems": 200},
                "pr_ref": {"type": "string", "default": ""},
                "file_line_counts": {"type": "object"},
                "change_name": {"type": "string"},
                "repo_root": {"type": "string", "default": "."},
            },
            "required": ["changed_files"],
        },
        "required_roles": _RO_ROLES,
    },
    **PHASE25_TOOL_SPECS,
}
