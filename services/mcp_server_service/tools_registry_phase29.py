"""Phase 29 MCP tool specs (NotebookLM v2 Workspace Actions: #69, 68 -> 69)."""

from typing import Any

from services.mcp_server_service.tools_notebooklm_v2 import notebooklm_workspace_actions

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE29_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "notebooklm_workspace_actions": {
        "fn": notebooklm_workspace_actions,
        "description": (
            "NotebookLM v2 workspace actions: Read-Only notebook listing (`list`) "
            "and strictly HITL-gated `add_source` (https:// only), `audio`, and `note` drafts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "add_source", "audio", "note"],
                    "default": "list",
                },
                "notebook_id": {"type": "string", "default": "", "maxLength": 120},
                "source_url": {"type": "string", "default": "", "maxLength": 500},
                "note_text": {"type": "string", "default": "", "maxLength": 1000},
                "title": {"type": "string", "default": "", "maxLength": 200},
                "tenant_id": {"type": "string", "default": "default"},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}
