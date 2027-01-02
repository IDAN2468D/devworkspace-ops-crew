"""Phase 45 RBAC tool sets and HITL action registries for Pikud HaOref Alerts v2."""

from __future__ import annotations

PHASE45_OREF_MCP_TOOLS: frozenset[str] = frozenset({"oref_alerts_ops"})
PHASE45_OREF_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
PHASE45_OREF_HITL_ACTIONS: frozenset[str] = frozenset({
    "oref_subscribe_city",
    "oref_unsubscribe_city",
})
PHASE45_OREF_ADMIN_ONLY_TOOLS: frozenset[str] = frozenset()
PHASE45_OREF_VIEWER_ALLOWED_TOOLS: frozenset[str] = frozenset({"oref_alerts_ops"})
PHASE45_OREF_WEBHOOK_RESTRICTED_TOOLS: frozenset[str] = (
    PHASE45_OREF_MCP_TOOLS | PHASE45_OREF_HITL_ACTIONS
)

__all__ = [
    "PHASE45_OREF_ADMIN_ONLY_TOOLS",
    "PHASE45_OREF_HITL_ACTIONS",
    "PHASE45_OREF_MCP_TOOLS",
    "PHASE45_OREF_VIEWER_ALLOWED_TOOLS",
    "PHASE45_OREF_WEBHOOK_RESTRICTED_TOOLS",
    "PHASE45_OREF_WRITE_ROLES",
]
