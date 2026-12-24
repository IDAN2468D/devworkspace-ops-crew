"""Phase 28 MCP tool specs (External MCP Trio: #66-#68, 65 -> 68)."""

from typing import Any

from services.mcp_server_service.tools_calcom import calcom_scheduling_bridge
from services.mcp_server_service.tools_exa_scout import exa_deep_tech_scout
from services.mcp_server_service.tools_notebooklm import notebooklm_research_query

_RO_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")
_OP_ADMIN_ROLES: tuple[str, ...] = ("operator", "developer", "admin")

PHASE28_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "notebooklm_research_query": {
        "fn": notebooklm_research_query,
        "description": "Read-Only NotebookLM query with grounded source citations and <untrusted_data> wrapping.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 500},
                "notebook_id": {"type": "string", "default": ""},
                "tenant_id": {"type": "string", "default": "default"},
            },
            "required": ["query"],
        },
        "required_roles": _RO_ROLES,
    },
    "exa_deep_tech_scout": {
        "fn": exa_deep_tech_scout,
        "description": "Read-Only Exa semantic technical search with bounded https:// citations (1..10).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 400},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                "include_domains": {"type": "array", "items": {"type": "string"}},
                "tenant_id": {"type": "string", "default": "default"},
            },
            "required": ["query"],
        },
        "required_roles": _RO_ROLES,
    },
    "calcom_scheduling_bridge": {
        "fn": calcom_scheduling_bridge,
        "description": "Cal.com MCP bridge: Read-Only slots lookup or strictly HITL-gated book/reschedule drafts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["slots", "book", "reschedule"], "default": "slots"},
                "date_from": {"type": "string", "default": ""},
                "date_to": {"type": "string", "default": ""},
                "slot_start": {"type": "string", "default": ""},
                "event_type_slug": {"type": "string", "default": "intro-30min"},
                "attendee_name": {"type": "string", "default": ""},
                "attendee_email": {"type": "string", "default": ""},
                "attendee_phone": {"type": "string", "default": ""},
                "booking_uid": {"type": "string", "default": ""},
                "notes": {"type": "string", "default": ""},
                "tenant_id": {"type": "string", "default": "default"},
            },
            "required": ["action"],
        },
        "required_roles": _OP_ADMIN_ROLES,
    },
}
