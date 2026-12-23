"""Phase 26 MCP tool specs (Ops Intelligence Suite; tools #60-#64, 59 -> 64)."""

from typing import Any

from services.mcp_server_service.tools_dev_doctor import dev_env_doctor
from services.mcp_server_service.tools_memory_conflicts import memory_conflict_review
from services.mcp_server_service.tools_pc_focus import pc_focus_session
from services.mcp_server_service.tools_receipt_budget import receipt_budget_sync
from services.mcp_server_service.tools_voice_handsfree import voice_dispatch_macro

_RO_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")
_OP_ADMIN_ROLES: tuple[str, ...] = ("operator", "developer", "admin")

PHASE26_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "voice_dispatch_macro": {
        "fn": voice_dispatch_macro,
        "description": "Preview (operator) or execute (admin + confirmed=True) hands-free voice macros.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["preview", "execute"], "default": "preview"},
                "macro_name": {"type": "string", "default": "morning_work"},
                "confirmed": {"type": "boolean", "default": False},
                "role": {"type": "string", "default": "operator"},
                "confirmation_code": {"type": "string", "default": ""},
                "tenant_id": {"type": "string", "default": "default"},
            },
        },
        "required_roles": _OP_ADMIN_ROLES,
    },
    "pc_focus_session": {
        "fn": pc_focus_session,
        "description": "Start/stop (admin) or check status of a bounded Deep Work focus session.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "status", "stop"], "default": "status"},
                "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 180, "default": 25},
                "apps_to_close": {"type": "array", "items": {"type": "string"}},
                "dry_run": {"type": "boolean", "default": True},
                "role": {"type": "string", "default": "viewer"},
                "tenant_id": {"type": "string", "default": "default"},
            },
        },
        "required_roles": _RO_ROLES,
    },
    "receipt_budget_sync": {
        "fn": receipt_budget_sync,
        "description": "Return monthly ILS budget summary or idempotently sync a parsed OCR receipt.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["summary", "sync"], "default": "summary"},
                "month": {"type": "string"},
                "doc_sha256": {"type": "string", "default": ""},
                "merchant": {"type": "string", "default": ""},
                "total_ils": {"type": "number", "minimum": 0, "default": 0},
                "raw_ocr_text": {"type": "string", "default": ""},
                "tenant_id": {"type": "string", "default": "default"},
                "role": {"type": "string", "default": "operator"},
            },
        },
        "required_roles": _RO_ROLES,
    },
    "dev_env_doctor": {
        "fn": dev_env_doctor,
        "description": "Read-only diagnostic of DevWorkspace ports, bridge health, and .env key parity (zero secret values).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["all", "ports", "env", "bridge"], "default": "all"},
                "repo_root": {"type": "string"},
            },
        },
        "required_roles": _RO_ROLES,
    },
    "memory_conflict_review": {
        "fn": memory_conflict_review,
        "description": "List tenant-isolated memory conflicts or resolve them (admin required for forget).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "resolve"], "default": "list"},
                "tenant_id": {"type": "string", "default": "default"},
                "conflict_id": {"type": "string", "default": ""},
                "decision": {"type": "string", "enum": ["keep_new", "keep_old", "forget"], "default": "keep_new"},
                "role": {"type": "string", "default": "operator"},
                "include_resolved": {"type": "boolean", "default": False},
            },
        },
        "required_roles": _RO_ROLES,
    },
}
