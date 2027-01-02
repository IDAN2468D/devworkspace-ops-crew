"""Phase 48B RBAC tool sets and write-action mappings for Family, Continuity & Federation."""

from __future__ import annotations

PHASE48B_OREF_TOOLS: frozenset[str] = frozenset({
    "oref_family_comm_ops",
    "oref_continuity_ops",
})
PHASE48B_OREF_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
PHASE48B_OREF_HITL_ACTIONS: frozenset[str] = frozenset({
    "oref_family_broadcast",
    "oref_family_escalate",
    "oref_continuity_tag_slo",
    "oref_continuity_autoresponder",
    "oref_continuity_freeze_k8s",
})
PHASE48B_OREF_ADMIN_ONLY_TOOLS: frozenset[str] = frozenset()
PHASE48B_OREF_VIEWER_ALLOWED_TOOLS: frozenset[str] = PHASE48B_OREF_TOOLS
PHASE48B_OREF_WEBHOOK_RESTRICTED_TOOLS: frozenset[str] = (
    PHASE48B_OREF_TOOLS | PHASE48B_OREF_HITL_ACTIONS
)
PHASE48B_OREF_WRITE_ACTIONS: dict[str, frozenset[str]] = {
    "oref_family_comm_ops": frozenset({"propose_calm_broadcast", "propose_escalation"}),
    "oref_continuity_ops": frozenset({"propose_k8s_freeze", "propose_slo_tag", "propose_autoresponder"}),
}

__all__ = [
    "PHASE48B_OREF_ADMIN_ONLY_TOOLS",
    "PHASE48B_OREF_HITL_ACTIONS",
    "PHASE48B_OREF_TOOLS",
    "PHASE48B_OREF_VIEWER_ALLOWED_TOOLS",
    "PHASE48B_OREF_WEBHOOK_RESTRICTED_TOOLS",
    "PHASE48B_OREF_WRITE_ACTIONS",
    "PHASE48B_OREF_WRITE_ROLES",
]
