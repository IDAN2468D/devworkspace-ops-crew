"""Phase 46 MCP tool spec: #91 slo_postmortem_ops (90 -> 91) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_slo_ops import (
    PHASE46_STRICT_TENANT_TOOLS,
    SLO_ADMIN_ROLES,
    SLO_ALLOWED_ACTIONS,
    SLO_WRITE_ROLES,
    slo_postmortem_ops,
)
from shared.schemas_phase46_slo import (
    FORBIDDEN_SLO_ACTIONS,
    MAX_EVENTS,
    MAX_EVIDENCE_BYTES,
    MAX_WINDOW_HOURS,
)

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE46_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "slo_postmortem_ops": {
        "fn": slo_postmortem_ops,
        "description": (
            "Incident SLO, Error-Budget & Postmortem Ops (#91, Agent #51): 100% free local SQLite "
            "with strict tenant_id isolation (404 SLO_NOT_FOUND), multi-window burn-rate alerts "
            "(fast 1h/5m >= 14.4x, slow 6h/30m >= 6.0x), MAX_WINDOW_HOURS=168 (400 SLO_WINDOW_EXCEEDED), "
            "MAX_EVENTS=50, MAX_EVIDENCE_BYTES=32768 (413 SLO_DOC_TOO_LARGE), PII/IL-ID/secret redaction, "
            "<untrusted_data source=\"incident_evidence\"> wrapping, forbidden policy block "
            "(403 SLO_BUDGET_POLICY_DENIED), and HITL v2 proposals (action_item MEDIUM/900s operator+, "
            "freeze HIGH/900s operator+, resolve CRITICAL/600s admin-only, allow_auto_approve=False)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": sorted(SLO_ALLOWED_ACTIONS), "default": "status"},
                "service": {"type": "string", "default": "", "maxLength": 128},
                "incident_id": {"type": "string", "default": "", "maxLength": 128},
                "window_hours": {"type": "integer", "default": 1, "minimum": 1, "maximum": MAX_WINDOW_HOURS},
                "limit_events": {"type": "integer", "default": MAX_EVENTS, "minimum": 1, "maximum": MAX_EVENTS},
                "evidence_text": {"type": "string", "default": "", "maxLength": MAX_EVIDENCE_BYTES},
                "title": {"type": "string", "default": "", "maxLength": 256},
                "owner": {"type": "string", "default": "sre-oncall", "maxLength": 128},
                "priority": {"type": "string", "enum": ["low", "medium", "high", "critical"], "default": "medium"},
                "reason": {"type": "string", "default": "", "maxLength": 512},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase46_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 46 MCP tool slo_postmortem_ops."""
    if tool_name != "slo_postmortem_ops":
        return True
    normalized = (role or "viewer").strip().lower()
    act = str((arguments or {}).get("action") or "status").strip().lower()
    if act in FORBIDDEN_SLO_ACTIONS:
        return True  # Let tool return structured 403 SLO_BUDGET_POLICY_DENIED.
    if act == "propose_resolve_incident":
        return normalized in SLO_ADMIN_ROLES
    if act in ("propose_action_item", "propose_freeze_deploys"):
        return normalized in SLO_WRITE_ROLES
    return True


__all__ = ["PHASE46_STRICT_TENANT_TOOLS", "PHASE46_TOOL_SPECS", "check_phase46_tool_role"]
