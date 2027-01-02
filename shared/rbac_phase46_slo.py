"""Phase 46 RBAC tool sets and HITL action registries for Incident SLO & Postmortem Ops."""

from __future__ import annotations

PHASE46_SLO_MCP_TOOLS: frozenset[str] = frozenset({"slo_postmortem_ops"})
PHASE46_SLO_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
PHASE46_SLO_ADMIN_ROLES: frozenset[str] = frozenset({"admin"})
PHASE46_SLO_HITL_ACTIONS: frozenset[str] = frozenset({
    "slo_create_action_item",
    "slo_freeze_deployments",
    "slo_resolve_incident",
})
PHASE46_SLO_ADMIN_ONLY_TOOLS: frozenset[str] = frozenset({"slo_resolve_incident"})
PHASE46_SLO_VIEWER_ALLOWED_TOOLS: frozenset[str] = frozenset({"slo_postmortem_ops"})
PHASE46_SLO_WEBHOOK_RESTRICTED_TOOLS: frozenset[str] = (
    PHASE46_SLO_MCP_TOOLS | PHASE46_SLO_HITL_ACTIONS
)

__all__ = [
    "PHASE46_SLO_ADMIN_ONLY_TOOLS",
    "PHASE46_SLO_ADMIN_ROLES",
    "PHASE46_SLO_HITL_ACTIONS",
    "PHASE46_SLO_MCP_TOOLS",
    "PHASE46_SLO_VIEWER_ALLOWED_TOOLS",
    "PHASE46_SLO_WEBHOOK_RESTRICTED_TOOLS",
    "PHASE46_SLO_WRITE_ROLES",
]
