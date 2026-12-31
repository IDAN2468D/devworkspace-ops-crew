"""Phase 35A-35E, 36, 38, 39, 40 & 41 RBAC tool sets and HITL action registries (MCP #78-#87)."""

from __future__ import annotations

PHASE35_MCP_TOOLS: frozenset[str] = frozenset({
    "subscription_vampire_audit",
    "tlv_travel_deal_radar",
    "saas_billing_entitlements",
    "vehicle_ev_ops",
    "meeting_action_autopilot",
    "pc_computer_use_autopilot",
    "autonomous_browser_use",
    "k8s_cluster_ops",
    "crm_core_ops",
    "mcp_meta_broker",
    "il_gov_bills_ops",
    "second_brain_graph_ops",
})
PHASE35_READ_ONLY_MCP_TOOLS: frozenset[str] = frozenset({
    "tlv_travel_deal_radar",
})
PHASE35_HITL_ACTIONS: frozenset[str] = frozenset({
    "subscription_cancel_draft",
    "saas_plan_override",
    "car_insurance_quote_draft",
    "meeting_followup_bundle",
    "pc_autopilot_execute_plan",
    "browser_use_submit_action",
    "k8s_rollout_restart",
    "k8s_scale_deployment",
    "crm_create_lead",
    "crm_stage_transition",
    "mcp_broker_register_server",
    "mcp_broker_remove_server",
    "mcp_broker_invoke_write",
    "il_bills_save_record",
    "il_bills_send_appeal",
    "brain_ingest_source",
    "brain_merge_nodes",
    "brain_prune_subgraph",
})
PHASE35_ADMIN_ONLY_TOOLS: frozenset[str] = frozenset({
    "saas_plan_override",
    "pc_autopilot_execute_plan",
    "browser_use_submit_action",
    "k8s_scale_deployment",
    "mcp_broker_register_server",
    "mcp_broker_remove_server",
    "il_bills_send_appeal",
    "brain_prune_subgraph",
})
PHASE35_VIEWER_ALLOWED_TOOLS: frozenset[str] = PHASE35_READ_ONLY_MCP_TOOLS | frozenset({
    "pc_computer_use_autopilot",
    "autonomous_browser_use",
    "k8s_cluster_ops",
    "crm_core_ops",
    "mcp_meta_broker",
    "il_gov_bills_ops",
    "second_brain_graph_ops",
})
PHASE35_WEBHOOK_RESTRICTED_TOOLS: frozenset[str] = (
    PHASE35_MCP_TOOLS | PHASE35_HITL_ACTIONS
) - PHASE35_READ_ONLY_MCP_TOOLS

__all__ = [
    "PHASE35_ADMIN_ONLY_TOOLS",
    "PHASE35_HITL_ACTIONS",
    "PHASE35_MCP_TOOLS",
    "PHASE35_READ_ONLY_MCP_TOOLS",
    "PHASE35_VIEWER_ALLOWED_TOOLS",
    "PHASE35_WEBHOOK_RESTRICTED_TOOLS",
]
