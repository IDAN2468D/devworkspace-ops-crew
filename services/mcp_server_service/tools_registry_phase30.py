"""Phase 30 MCP tool specs (AG-UI <-> A2A Bridge #70 & Agent Loop/DoW Guard #71, 69 -> 71)."""

from typing import Any

from services.mcp_server_service.tools_agui_a2a_bridge import agui_a2a_handoff_bridge
from services.mcp_server_service.tools_loop_guard import agent_loop_dow_guard

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE30_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "agui_a2a_handoff_bridge": {
        "fn": agui_a2a_handoff_bridge,
        "description": (
            "AG-UI <-> A2A live handoff bridge: Read-Only handoff/provenance inspection (`inspect_handoffs`), "
            "provenance recording (`emit_provenance`), and HITL-gated `propose_resume_draft`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["inspect_handoffs", "emit_provenance", "propose_resume_draft"],
                    "default": "inspect_handoffs",
                },
                "task_id": {"type": "string", "default": "", "maxLength": 120},
                "source_agent": {"type": "string", "default": "OpsSupervisor", "maxLength": 80},
                "target_agent": {"type": "string", "default": "IncidentSREAgent", "maxLength": 80},
                "mcp_tool_used": {"type": "string", "default": "", "maxLength": 120},
                "edited_params": {"type": "object"},
                "tenant_id": {"type": "string", "default": "default"},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
    "agent_loop_dow_guard": {
        "fn": agent_loop_dow_guard,
        "description": (
            "Agent Loop & Denial-of-Wallet (DoW) guard: Read-Only session inspection (`inspect_session`), "
            "weekly burn report (`weekly_burn_report`), and HITL-gated `propose_quarantine_release`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["inspect_session", "weekly_burn_report", "propose_quarantine_release"],
                    "default": "weekly_burn_report",
                },
                "run_id": {"type": "string", "default": "", "maxLength": 80},
                "reason": {"type": "string", "default": "", "maxLength": 300},
                "tenant_id": {"type": "string", "default": "default"},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}
