"""RBAC permission matrices, tool allowlists, and role/trigger enums."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

from shared.auth_utils import DEFAULT_TENANT_ID
from shared.rbac_phase35 import (  # noqa: F401
    PHASE35_ADMIN_ONLY_TOOLS,
    PHASE35_HITL_ACTIONS,
    PHASE35_MCP_TOOLS,
    PHASE35_READ_ONLY_MCP_TOOLS,
    PHASE35_VIEWER_ALLOWED_TOOLS,
    PHASE35_WEBHOOK_RESTRICTED_TOOLS,
)
from shared.rbac_phase45_oref import (  # noqa: F401
    PHASE45_OREF_ADMIN_ONLY_TOOLS,
    PHASE45_OREF_VIEWER_ALLOWED_TOOLS,
    PHASE45_OREF_WEBHOOK_RESTRICTED_TOOLS,
)
from shared.rbac_phase46_slo import (  # noqa: F401
    PHASE46_SLO_ADMIN_ONLY_TOOLS,
    PHASE46_SLO_VIEWER_ALLOWED_TOOLS,
    PHASE46_SLO_WEBHOOK_RESTRICTED_TOOLS,
)
from shared.rbac_phase48a_oref import (  # noqa: F401
    PHASE48A_OREF_ADMIN_ONLY_TOOLS,
    PHASE48A_OREF_VIEWER_ALLOWED_TOOLS,
    PHASE48A_OREF_WEBHOOK_RESTRICTED_TOOLS,
)
from shared.rbac_phase48b_oref import (  # noqa: F401
    PHASE48B_OREF_ADMIN_ONLY_TOOLS,
    PHASE48B_OREF_VIEWER_ALLOWED_TOOLS,
    PHASE48B_OREF_WEBHOOK_RESTRICTED_TOOLS,
)


class Role(StrEnum):
    ADMIN = "admin"
    DEVELOPER = "developer"
    OPERATOR = "operator"
    VIEWER = "viewer"


class TriggerSource(StrEnum):
    USER = "user"
    API = "api"
    WEBHOOK = "webhook"
    SCHEDULER = "scheduler"
    MCP = "mcp"


class TenantContext(BaseModel):
    tenant_id: str = DEFAULT_TENANT_ID
    role: Role = Role.DEVELOPER
    user_id: str | None = None
    email: str | None = None


_READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_VIEWER_ALLOWED_POST_PREFIXES = (
    "/api/v1/rag/query",
    "/api/v1/search",
    "/api/v1/auth/logout",
)
_PHASE7_READ_ONLY_MCP_TOOLS = frozenset({
    "query_prometheus_instant", "query_tempo_traces", "check_service_graph",
    "scan_dependencies_osv", "check_ingress_reachability", "verify_spec_drift",
})
_PHASE9_READ_ONLY_MCP_TOOLS = frozenset({
    "get_market_snapshot", "get_fx_rate_ils", "analyze_cashflow_variance",
})
_PHASE18_READ_ONLY_MCP_TOOLS = frozenset({"pc_system_stats", "pc_list_files"})
_PHASE19_READ_ONLY_MCP_TOOLS = frozenset({"webhook_dlq_list"})
_PHASE20_READ_ONLY_MCP_TOOLS = frozenset({"doc_query_structured", "doc_get_receipt_summary"})
_PHASE21_READ_ONLY_MCP_TOOLS = frozenset({"memory_search_consolidated", "memory_list_facts"})
_PHASE22_READ_ONLY_MCP_TOOLS = frozenset({"pc_list_windows"})
_PHASE23_READ_ONLY_MCP_TOOLS = frozenset({
    "il_transit_next_departures", "il_track_package",
    "il_find_restaurant_tables", "il_compare_grocery_prices",
})
_PHASE24_READ_ONLY_MCP_TOOLS = frozenset({
    "check_openspec_drift", "preview_context_macro", "generate_proactive_briefing", "review_pr_spec_drift",
})
_PHASE25_READ_ONLY_MCP_TOOLS = frozenset({
    "command_center_snapshot", "pc_health_watchdog",
})
_PHASE26_READ_ONLY_MCP_TOOLS = frozenset({
    "pc_focus_session", "receipt_budget_sync", "dev_env_doctor", "memory_conflict_review",
})
_PHASE27_RADAR_TOOLS = frozenset({
    "israel_lifeops_radar",
})
_PHASE28_READ_ONLY_MCP_TOOLS = frozenset({
    "notebooklm_research_query",
    "exa_deep_tech_scout",
})
_PHASE29_NOTEBOOKLM_V2_TOOLS = frozenset({"notebooklm_workspace_actions"})
_PHASE30_TOOLS = frozenset({"agui_a2a_handoff_bridge", "agent_loop_dow_guard"})
_PHASE31_SAAS_TOOLS = frozenset({"saas_tenant_provision", "saas_vault_manage"})
_PHASE32_DEALS_TOOLS = frozenset({"il_deals_hunter"})
_PHASE33_DEALS_V2_TOOLS = frozenset({"il_deals_intelligence"})
_PHASE34_TOOLS = frozenset({"contract_redline_audit", "career_interview_coach"})
_PHASE49_OREF_TOOLS = frozenset({"oref_drill_chaos_ops", "oref_route_shield_ops"})
_ADMIN_ONLY_TOOLS = frozenset({
    "ops_service_restart", "webhook_dlq_replay", "pc_gui_action", "clipboard_relay", "file_drop_relay", "pc_vision_debug",
}) | PHASE35_ADMIN_ONLY_TOOLS | PHASE45_OREF_ADMIN_ONLY_TOOLS | PHASE46_SLO_ADMIN_ONLY_TOOLS | PHASE48A_OREF_ADMIN_ONLY_TOOLS | PHASE48B_OREF_ADMIN_ONLY_TOOLS
_VIEWER_ALLOWED_MCP_TOOLS = (
    frozenset({"search_workspace_hybrid", "db_readonly_query"})
    | _PHASE7_READ_ONLY_MCP_TOOLS | _PHASE9_READ_ONLY_MCP_TOOLS | _PHASE18_READ_ONLY_MCP_TOOLS
    | _PHASE19_READ_ONLY_MCP_TOOLS | _PHASE20_READ_ONLY_MCP_TOOLS | _PHASE21_READ_ONLY_MCP_TOOLS
    | _PHASE22_READ_ONLY_MCP_TOOLS | _PHASE23_READ_ONLY_MCP_TOOLS | _PHASE24_READ_ONLY_MCP_TOOLS
    | _PHASE25_READ_ONLY_MCP_TOOLS | _PHASE26_READ_ONLY_MCP_TOOLS | _PHASE28_READ_ONLY_MCP_TOOLS
    | _PHASE29_NOTEBOOKLM_V2_TOOLS | _PHASE30_TOOLS | _PHASE31_SAAS_TOOLS
    | _PHASE32_DEALS_TOOLS | _PHASE33_DEALS_V2_TOOLS | _PHASE34_TOOLS | PHASE35_VIEWER_ALLOWED_TOOLS
    | PHASE45_OREF_VIEWER_ALLOWED_TOOLS | PHASE46_SLO_VIEWER_ALLOWED_TOOLS
    | PHASE48A_OREF_VIEWER_ALLOWED_TOOLS | PHASE48B_OREF_VIEWER_ALLOWED_TOOLS | _PHASE49_OREF_TOOLS
)
PHASE9_AGENT_PERMISSIONS: dict[str, frozenset[str]] = {
    "MarketAndPortfolioWatcherAgent": frozenset({
        "get_market_snapshot",
        "get_fx_rate_ils",
        "get_stock_price",
        "get_fx_rate",
        "get_crypto_price",
        "get_financial_news",
        "market_alert_rule_update",
    }),
    "ExpenseAndCashflowAnalystAgent": frozenset({
        "analyze_cashflow_variance",
        "list_datasets",
        "query_financial_report",
        "get_expense_summary",
        "finance_budget_adjustment",
    }),
}
_VIEWER_ALLOWED_OPS_TOOLS = frozenset({
    "fetch_unread_emails_mock",
    "list_drive_inbox_mock",
    "list_upcoming_calendar_events_mock",
    "list_open_github_items_mock",
    "get_github_pr_diff",
    "search_hybrid_specs",
    "search_project_specs_rag",
    "search_specs_elasticsearch",
})
_WEBHOOK_RESTRICTED_TOOLS = frozenset({
    "gmail_send", "request_gmail_send", "send_email", "delete", "delete_email", "delete_repo",
    "drive_move",
    "request_drive_organize",
    "github_pr_review",
    "request_github_pr_review",
    "shell_exec",
    "sql_drop",
    "raw_sql_write",
    "save_learning",
    "sre_deployment_rollback",
    "security_cve_patch_pr",
    "finops_router_policy_update",
    "docs_drift_pr",
    "release_publish_tag",
    "market_alert_rule_update",
    "finance_budget_adjustment",
    "ops_service_restart",
    "pc_file_organize",
    "pc_app_launch",
    "pc_powershell_run",
    "pc_move_or_organize_files",
    "pc_launch_app",
    "pc_run_powershell_alias",
    "webhook_dlq_replay",
    "doc_ingest_file",
    "memory_forget_fact",
    "pc_capture_screen",
    "pc_gui_action",
    "clipboard_relay",
    "pr_drift_autofix_suggest",
    "file_drop_relay",
    "pc_vision_debug",
    "voice_dispatch_macro",
    "pc_focus_session",
    "israel_lifeops_radar",
    "calcom_scheduling_bridge",
    "notebooklm_workspace_actions",
    "agui_a2a_handoff_bridge", "agent_loop_dow_guard",
    "saas_tenant_provision", "saas_vault_manage",
    "il_deals_hunter",
    "il_deals_intelligence",
    "contract_redline_audit",
    "career_interview_coach",
}) | PHASE35_WEBHOOK_RESTRICTED_TOOLS | PHASE45_OREF_WEBHOOK_RESTRICTED_TOOLS | PHASE46_SLO_WEBHOOK_RESTRICTED_TOOLS | PHASE48A_OREF_WEBHOOK_RESTRICTED_TOOLS | PHASE48B_OREF_WEBHOOK_RESTRICTED_TOOLS | _PHASE49_OREF_TOOLS | frozenset({"oref_live_drill"})
_VIEWER_ALLOWED_MCP_RESOURCE_PREFIXES = (
    "workspace://specs/",
    "workspace://hitl/",
    "workspace://metrics/",
)
_ADMIN_ONLY_PREFIXES = ("/api/v1/admin", "/admin", "/api/v1/ops/restart")
