"""Phase 48A RBAC tool sets and write-action mappings for Pikud HaOref Policy/Readiness/Intel."""

from __future__ import annotations

PHASE48A_OREF_TOOLS: frozenset[str] = frozenset({
    "oref_defense_policy_ops",
    "oref_shelter_readiness_ops",
    "oref_incident_intelligence_ops",
})
PHASE48A_OREF_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
PHASE48A_OREF_HITL_ACTIONS: frozenset[str] = frozenset({
    "oref_policy_meeting_shift",
    "oref_kit_mutate",
    "oref_shelter_report",
})
PHASE48A_OREF_ADMIN_ONLY_TOOLS: frozenset[str] = frozenset()
PHASE48A_OREF_VIEWER_ALLOWED_TOOLS: frozenset[str] = PHASE48A_OREF_TOOLS
PHASE48A_OREF_WEBHOOK_RESTRICTED_TOOLS: frozenset[str] = (
    PHASE48A_OREF_TOOLS | PHASE48A_OREF_HITL_ACTIONS
)
PHASE48A_OREF_WRITE_ACTIONS: dict[str, frozenset[str]] = {
    "oref_defense_policy_ops": frozenset({"propose_meeting_shift"}),
    "oref_shelter_readiness_ops": frozenset({"propose_kit_update", "propose_shelter_report"}),
    "oref_incident_intelligence_ops": frozenset(),
}

__all__ = [
    "PHASE48A_OREF_ADMIN_ONLY_TOOLS",
    "PHASE48A_OREF_HITL_ACTIONS",
    "PHASE48A_OREF_TOOLS",
    "PHASE48A_OREF_VIEWER_ALLOWED_TOOLS",
    "PHASE48A_OREF_WEBHOOK_RESTRICTED_TOOLS",
    "PHASE48A_OREF_WRITE_ACTIONS",
    "PHASE48A_OREF_WRITE_ROLES",
]
