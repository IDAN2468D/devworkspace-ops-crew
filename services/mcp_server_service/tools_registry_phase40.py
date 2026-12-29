"""Phase 40 MCP tool spec: #86 crm_core_ops (85 -> 86) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_crm import (
    CRM_ALLOWED_ACTIONS,
    CRM_CRITICAL_ROLES,
    CRM_WRITE_ROLES,
    crm_core_ops,
)
from shared import schemas_phase40_crm as s

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE40_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({
    "crm_core_ops",
})

PHASE40_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "crm_core_ops": {
        "fn": crm_core_ops,
        "description": (
            "AI-Native CRM Core MCP (#86, Agent #47, Zero-Trust): read-only tenant-isolated "
            "pipeline/leads/deal/timeline/search with <untrusted_data source=\"crm_notes\"> wrapping; "
            "plus HITL-gated write proposals `propose_create_lead` (MEDIUM, operator+) and "
            "`propose_stage_transition` (HIGH mid-stages, admin-only CRITICAL allow_auto_approve=false "
            "ttl=600s AuditLedgerSigner for won/lost or value >= 50000)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": sorted(CRM_ALLOWED_ACTIONS), "default": "pipeline"},
                "deal_id": {"type": "string", "default": "", "maxLength": 128},
                "entity_id": {"type": "string", "default": "", "maxLength": 128},
                "stage": {"type": "string", "default": "", "maxLength": 32},
                "name": {"type": "string", "default": "", "maxLength": 200},
                "company_name": {"type": "string", "default": "", "maxLength": 200},
                "email": {"type": "string", "default": "", "maxLength": 200},
                "query": {"type": "string", "default": "", "maxLength": 200},
                "note": {"type": "string", "default": "", "maxLength": 500},
                "value": {"type": ["number", "null"], "default": None, "minimum": 0},
                "limit": {"type": "integer", "default": 30, "minimum": 1, "maximum": 100},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase40_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 40 MCP tool crm_core_ops."""
    if tool_name != "crm_core_ops":
        return True
    normalized = (role or "viewer").strip().lower()
    args = arguments or {}
    act = str(args.get("action") or "pipeline").strip().lower()
    if act == "propose_create_lead":
        return normalized in CRM_WRITE_ROLES
    if act == "propose_stage_transition":
        if normalized not in CRM_WRITE_ROLES:
            return False
        stage = str(args.get("stage") or "").strip().lower()
        val = args.get("value")
        is_crit = stage in s.CRM_CRITICAL_STAGES or (val is not None and float(val) >= s.CRM_CRITICAL_DEAL_THRESHOLD)
        return (normalized in CRM_CRITICAL_ROLES) if is_crit else True
    return True


__all__ = ["PHASE40_STRICT_TENANT_TOOLS", "PHASE40_TOOL_SPECS", "check_phase40_tool_role"]
