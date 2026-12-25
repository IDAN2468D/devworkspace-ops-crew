"""Phase 35A-35E MCP tool specs: #78-#82 (77 -> 82) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_billing import saas_billing_entitlements
from services.mcp_server_service.tools_meeting_autopilot import meeting_action_autopilot
from services.mcp_server_service.tools_subscriptions import subscription_vampire_audit
from services.mcp_server_service.tools_travel_tlv import tlv_travel_deal_radar
from services.mcp_server_service.tools_vehicle_ops import vehicle_ev_ops

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")
_OPS_ROLES: tuple[str, ...] = ("operator", "developer", "admin")
_DEV_ADMIN: tuple[str, ...] = ("developer", "admin")

PHASE35_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({
    "subscription_vampire_audit",
    "tlv_travel_deal_radar",
    "saas_billing_entitlements",
    "vehicle_ev_ops",
    "meeting_action_autopilot",
})


def _schema(actions: list[str], props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": actions, "default": actions[0]}, **props},
        "required": ["action"],
    }


PHASE35_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "subscription_vampire_audit": {
        "fn": subscription_vampire_audit,
        "description": (
            "Subscription Vampire Hunter (#40): detect recurring charges, >10% hikes, duplicates "
            "(`scan`), list tenant ledger (`list`), summarize burn (`burn_summary`), or propose "
            "HITL cancel draft (`propose_cancel_draft`, HIGH, allow_auto_approve=false)."
        ),
        "inputSchema": _schema(["scan", "list", "burn_summary", "propose_cancel_draft"], {
            "statement_text": {"type": "string", "default": "", "maxLength": 50000},
            "rows": {"type": ["array", "null"], "items": {"type": "object"}, "default": None},
            "hike_threshold_pct": {"type": "number", "default": 10.0, "minimum": 0.0, "maximum": 500.0},
            "vendor": {"type": "string", "default": "", "maxLength": 120},
            "reason": {"type": "string", "default": "", "maxLength": 500},
            "monthly_ils": {"type": "number", "default": 0.0, "minimum": 0.0},
            "account_hint": {"type": "string", "default": "", "maxLength": 120},
            "limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 200},
            "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
        }),
        "required_roles": _OPS_ROLES,
    },
    "tlv_travel_deal_radar": {
        "fn": tlv_travel_deal_radar,
        "description": (
            "TLV Flight & Trip Deal Radar (#41, Read-Only, auto_booking=false): door-to-door ILS "
            "flight search (`search`), watchlist (`watch`, `list_watches`), and packing list (`packing_list`)."
        ),
        "inputSchema": _schema(["search", "watch", "list_watches", "packing_list"], {
            "destination": {"type": "string", "default": "", "maxLength": 64},
            "origin": {"type": "string", "default": "TLV", "maxLength": 8},
            "base_usd": {"type": "number", "default": 0.0, "minimum": 0.0},
            "baggage_usd": {"type": "number", "default": 0.0, "minimum": 0.0},
            "fx_rate": {"type": "number", "default": 3.70, "exclusiveMinimum": 0.0},
            "target_ils": {"type": ["number", "null"], "default": None},
            "days": {"type": "integer", "default": 4, "minimum": 1, "maximum": 90},
            "season": {"type": "string", "enum": ["spring", "summer", "autumn", "winter"], "default": "summer"},
            "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
        }),
        "required_roles": _ALL_ROLES,
    },
    "saas_billing_entitlements": {
        "fn": saas_billing_entitlements,
        "description": (
            "SaaS Billing & Entitlements (:8014): inspect plan status (`get_status`), usage "
            "(`get_usage`), enforce quota caps (`check_quota`), or draft admin-only HITL plan "
            "override (`propose_plan_override`, HIGH, allow_auto_approve=false)."
        ),
        "inputSchema": _schema(["get_status", "get_usage", "check_quota", "propose_plan_override"], {
            "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            "period": {"type": "string", "default": "", "maxLength": 16},
            "mcp_calls": {"type": "integer", "default": 1, "minimum": 0, "maximum": 100000},
            "tokens": {"type": "integer", "default": 0, "minimum": 0, "maximum": 100000000},
            "target_plan": {"type": "string", "enum": ["", "free", "pro", "enterprise"], "default": ""},
            "reason": {"type": "string", "default": "", "maxLength": 500},
            "requested_by": {"type": "string", "default": "", "maxLength": 120},
        }),
        "required_roles": _OPS_ROLES,
    },
    "vehicle_ev_ops": {
        "fn": vehicle_ev_ops,
        "description": (
            "Vehicle & EV Maintenance Ops (#42): renewal countdowns & cost/km (`status`), log "
            "energy/fuel (`log_cost`), compare insurance hikes (`compare_insurance`), or draft "
            "HITL counter-quote (`propose_insurance_draft`, MEDIUM, allow_auto_approve=false)."
        ),
        "inputSchema": _schema(["status", "log_cost", "compare_insurance", "propose_insurance_draft"], {
            "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            "vehicle_id": {"type": "string", "default": "default", "maxLength": 64},
            "energy_type": {"type": "string", "enum": ["ev", "hybrid", "petrol", "diesel"], "default": "ev"},
            "distance_km": {"type": "number", "default": 0.0, "minimum": 0.0},
            "energy_cost_ils": {"type": "number", "default": 0.0, "minimum": 0.0},
            "kwh_or_liters": {"type": "number", "default": 0.0, "minimum": 0.0},
            "previous_ils": {"type": "number", "default": 0.0, "minimum": 0.0},
            "renewal_ils": {"type": "number", "default": 0.0, "minimum": 0.0},
            "insurer": {"type": "string", "default": "", "maxLength": 120},
            "quote_text": {"type": "string", "default": "", "maxLength": 20000},
            "target_ils": {"type": "number", "default": 0.0, "minimum": 0.0},
            "license_plate": {"type": "string", "default": "", "maxLength": 32},
            "notes": {"type": "string", "default": "", "maxLength": 500},
            "hike_threshold_pct": {"type": "number", "default": 10.0, "minimum": 0.0, "maximum": 500.0},
        }),
        "required_roles": _OPS_ROLES,
    },
    "meeting_action_autopilot": {
        "fn": meeting_action_autopilot,
        "description": (
            "Meeting-to-Action Autopilot (#43): parse HE/EN notes (`summarize`, `extract_actions`), "
            "list meetings (`list_meetings`), or draft HITL follow-up bundle "
            "(`propose_followup_bundle`, MEDIUM, allow_auto_approve=false)."
        ),
        "inputSchema": _schema(["summarize", "extract_actions", "list_meetings", "propose_followup_bundle"], {
            "transcript": {"type": "string", "default": "", "maxLength": 50000},
            "title": {"type": "string", "default": "Untitled Meeting", "maxLength": 160},
            "meeting_id": {"type": "string", "default": "", "maxLength": 64},
            "participants": {"type": ["array", "null"], "items": {"type": "string"}, "default": None},
            "recipients": {"type": ["array", "null"], "items": {"type": "string"}, "default": None},
            "action_count": {"type": "integer", "default": 0, "minimum": 0},
            "summary_he": {"type": "string", "default": "", "maxLength": 2000},
            "language": {"type": "string", "enum": ["auto", "he", "en"], "default": "auto"},
            "limit": {"type": "integer", "default": 25, "minimum": 1, "maximum": 100},
            "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
        }),
        "required_roles": _OPS_ROLES,
    },
}


def check_phase35_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 35 MCP tools."""
    act = str((arguments or {}).get("action") or "").strip().lower()
    if tool_name == "saas_billing_entitlements" and act == "propose_plan_override":
        return role == "admin"
    if (
        (tool_name == "subscription_vampire_audit" and act == "propose_cancel_draft")
        or (tool_name == "vehicle_ev_ops" and act == "propose_insurance_draft")
        or (tool_name == "meeting_action_autopilot" and act == "propose_followup_bundle")
    ):
        return role in _DEV_ADMIN
    return True


__all__ = ["PHASE35_STRICT_TENANT_TOOLS", "PHASE35_TOOL_SPECS", "check_phase35_tool_role"]
