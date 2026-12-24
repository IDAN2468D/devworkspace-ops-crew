"""Phase 25-26 MCP tool specs (Ops Automation & Intelligence Suite; tools #55-#64, 54 -> 64)."""

from typing import Any

from services.mcp_server_service.tools_command_center import command_center_snapshot
from services.mcp_server_service.tools_file_relay import file_drop_relay
from services.mcp_server_service.tools_pc_watchdog import pc_health_watchdog
from services.mcp_server_service.tools_pr_autofix import pr_drift_autofix_suggest
from services.mcp_server_service.tools_registry_phase26 import PHASE26_TOOL_SPECS
from services.mcp_server_service.tools_vision_debug import pc_vision_debug

_RO_ROLES: tuple[str, ...] = ("viewer", "developer", "admin")
_DEV_ADMIN_ROLES: tuple[str, ...] = ("developer", "admin")
_ADMIN_ONLY: tuple[str, ...] = ("admin",)

PHASE25_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "pr_drift_autofix_suggest": {
        "fn": pr_drift_autofix_suggest,
        "description": "Evaluate PR drift and return idempotent comment + OpenSpec delta proposal (admin + HITL for post).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pr_number": {"type": "integer", "minimum": 1},
                "changed_files": {"type": "array", "items": {"type": "string"}, "maxItems": 200},
                "repo": {"type": "string", "default": ""},
                "head_sha": {"type": "string", "default": ""},
                "dry_run": {"type": "boolean", "default": True},
                "post_comment": {"type": "boolean", "default": False},
                "hitl_approved": {"type": "boolean", "default": False},
                "change_name": {"type": "string"},
                "repo_root": {"type": "string", "default": "."},
            },
            "required": ["pr_number"],
        },
        "required_roles": _DEV_ADMIN_ROLES,
    },
    "command_center_snapshot": {
        "fn": command_center_snapshot,
        "description": "Return safe read-only summary of cluster, PC Bridge, and pending HITL counts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pending_hitl_count": {"type": "integer", "default": 0},
                "pc_bridge_online": {"type": "boolean"},
                "active_alerts_count": {"type": "integer", "default": 0},
            },
        },
        "required_roles": _RO_ROLES,
    },
    "file_drop_relay": {
        "fn": file_drop_relay,
        "description": "List, push, or pull validated files via the allowlisted Windows drop directory (admin only, HITL for pull).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "push", "pull"], "default": "list"},
                "filename": {"type": "string", "default": ""},
                "content_base64": {"type": "string", "default": ""},
                "index_in_rag": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": True},
                "hitl_approved": {"type": "boolean", "default": False},
            },
        },
        "required_roles": _ADMIN_ONLY,
    },
    "pc_vision_debug": {
        "fn": pc_vision_debug,
        "description": "Diagnose active PC screen with sensitive-window privacy block and mandatory HITL gate (admin only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "default": "Explain the error on screen"},
                "window_title": {"type": "string", "default": ""},
                "copy_fix_to_clipboard": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": True},
                "hitl_approved": {"type": "boolean", "default": False},
            },
        },
        "required_roles": _ADMIN_ONLY,
    },
    "pc_health_watchdog": {
        "fn": pc_health_watchdog,
        "description": "Inspect bounded PC CPU/RAM/Disk metrics & watchdog alerts, or update thresholds (admin).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "set_thresholds"], "default": "status"},
                "cpu_threshold": {"type": "number", "minimum": 1, "maximum": 100},
                "ram_threshold": {"type": "number", "minimum": 1, "maximum": 100},
                "disk_threshold": {"type": "number", "minimum": 1, "maximum": 100},
            },
        },
        "required_roles": _RO_ROLES,
    },
    **PHASE26_TOOL_SPECS,
}
