"""Phase 27 MCP tool specs (Israel LifeOps Smart Bills & Gov Radar; tool #65, 64 -> 65)."""

from typing import Any

from services.mcp_server_service.tools_israel_bills_radar import israel_lifeops_radar

_OP_ADMIN_ROLES: tuple[str, ...] = ("operator", "developer", "admin")

PHASE27_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "israel_lifeops_radar": {
        "fn": israel_lifeops_radar,
        "description": (
            "Israeli bills anomaly (>25%) & gov renewal radar: "
            "radar, idempotent ingest, or HITL-gated Hebrew dispute draft."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["radar", "ingest", "draft_dispute"],
                    "default": "radar",
                },
                "tenant_id": {"type": "string", "default": "default"},
                "role": {"type": "string", "default": "operator"},
                "trigger_source": {"type": "string", "default": "user"},
                "bill_sha256": {"type": "string", "default": ""},
                "category": {
                    "type": "string",
                    "enum": [
                        "",
                        "arnona",
                        "electricity",
                        "water",
                        "car_insurance",
                        "car_test",
                        "passport",
                        "drivers_license",
                    ],
                    "default": "",
                },
                "provider": {"type": "string", "default": ""},
                "amount_ils": {"type": "number", "minimum": 0, "default": 0},
                "due_date": {"type": "string"},
                "billing_period": {"type": "string", "default": ""},
                "notes": {"type": "string", "default": ""},
                "bill_id": {"type": "string", "default": ""},
                "reason": {"type": "string", "default": ""},
            },
        },
        "required_roles": _OP_ADMIN_ROLES,
    },
}
