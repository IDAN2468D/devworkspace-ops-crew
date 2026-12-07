from typing import Any

from services.mcp_server_service.tools_dev import (
    db_readonly_query,
    index_spec_document,
    jira_query_or_create,
    run_evals_suite,
    run_targeted_tests,
)
from services.mcp_server_service.tools_finance import (
    analyze_cashflow_variance,
    get_fx_rate_ils,
    get_market_snapshot,
)
from services.mcp_server_service.tools_lifeops import (
    commute_weather_check,
    lead_followup_scan,
    morning_brief_digest,
    receipt_audit_summary,
)
from services.mcp_server_service.tools_ops import (
    enqueue_hitl_action,
    hitl_manage_action,
    invoke_ops_crew,
    manage_scheduled_job,
    search_dlq_events,
    search_workspace_hybrid,
)
from services.mcp_server_service.tools_security import (
    check_ingress_reachability,
    scan_dependencies_osv,
    verify_spec_drift,
)
from services.mcp_server_service.tools_sre import (
    check_service_graph,
    query_prometheus_instant,
    query_tempo_traces,
)

READ_ONLY_ROLES: tuple[str, ...] = ("viewer", "developer", "admin")
DEV_ADMIN_ROLES: tuple[str, ...] = ("developer", "admin")


def _tool_spec(
    fn: Any,
    description: str,
    props: dict[str, Any],
    required: list[str] | None = None,
    required_roles: tuple[str, ...] = DEV_ADMIN_ROLES,
) -> dict[str, Any]:
    return {
        "fn": fn,
        "description": description,
        "inputSchema": {"type": "object", "properties": props, "required": required or []},
        "required_roles": required_roles,
    }


TOOL_REGISTRY: dict[str, dict[str, Any]] = {
    "search_workspace_hybrid": _tool_spec(
        search_workspace_hybrid, "Hybrid RRF search over Elasticsearch + ChromaDB SPEC docs",
        {"query": {"type": "string"}, "top_k": {"type": "integer", "default": 5}}, ["query"], READ_ONLY_ROLES,
    ),
    "enqueue_hitl_action": _tool_spec(
        enqueue_hitl_action, "Enqueue a write action in hitl-service for human approval",
        {"action_type": {"type": "string"}, "payload": {"type": "object"}, "reason": {"type": "string"}},
        ["action_type", "payload", "reason"], DEV_ADMIN_ROLES,
    ),
    "manage_scheduled_job": _tool_spec(
        manage_scheduled_job, "List, create, trigger, or delete scheduled jobs in scheduler-service",
        {"operation": {"type": "string"}, "cron": {"type": "string"}, "task_prompt": {"type": "string"}, "job_id": {"type": "string"}},
        ["operation"], DEV_ADMIN_ROLES,
    ),
    "jira_query_or_create": _tool_spec(
        jira_query_or_create, "Query Jira issues (read-only) or enqueue Jira creation through HITL",
        {"action": {"type": "string"}, "jql": {"type": "string"}, "issue_payload": {"type": "object"}},
        ["action"], DEV_ADMIN_ROLES,
    ),
    "db_readonly_query": _tool_spec(
        db_readonly_query, "Execute a validated SELECT-only SQL query with enforced LIMIT and 3s timeout",
        {"sql": {"type": "string"}, "max_limit": {"type": "integer", "default": 50}}, ["sql"], READ_ONLY_ROLES,
    ),
    "run_targeted_tests": _tool_spec(
        run_targeted_tests, "Run pytest restricted to tests/ and return concise pass/fail summary",
        {"test_path": {"type": "string", "default": "tests/test_hitl.py"}}, [], DEV_ADMIN_ROLES,
    ),
    "invoke_ops_crew": _tool_spec(
        invoke_ops_crew, "Invoke ops-agent-service with prompt, session_id, and X-MCP-Origin recursion guard",
        {"prompt": {"type": "string"}, "session_id": {"type": "string", "default": "mcp-session"}, "fast_mode": {"type": "boolean", "default": False}},
        ["prompt"], DEV_ADMIN_ROLES,
    ),
    "hitl_manage_action": _tool_spec(
        hitl_manage_action, "Approve, reject, edit, or undo a HITL v2 action (undo requires admin role)",
        {
            "action_id": {"type": "string"},
            "operation": {"type": "string", "enum": ["approve", "reject", "edit", "undo"]},
            "note": {"type": "string"},
            "updated_payload": {"type": "object"},
        },
        ["action_id", "operation"], DEV_ADMIN_ROLES,
    ),
    "search_dlq_events": _tool_spec(
        search_dlq_events, "Search failed Dead-Letter Queue (ops.dlq) events in search-service",
        {"query": {"type": "string", "default": "*"}, "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 50}},
        [], DEV_ADMIN_ROLES,
    ),
    "index_spec_document": _tool_spec(
        index_spec_document, "Index or update a SPEC document in rag-service",
        {"doc_id": {"type": "string"}, "title": {"type": "string"}, "content": {"type": "string"}, "project": {"type": "string", "default": "general"}},
        ["doc_id", "title", "content"], DEV_ADMIN_ROLES,
    ),
    "run_evals_suite": _tool_spec(
        run_evals_suite, "Run deterministic agent evaluation suite and return metrics and gate status",
        {"mode": {"type": "string", "enum": ["deterministic"], "default": "deterministic"}}, [], DEV_ADMIN_ROLES,
    ),
    "query_prometheus_instant": _tool_spec(
        query_prometheus_instant, "Run an instant PromQL query against Prometheus with offline mock fallback",
        {"promql": {"type": "string"}, "time": {"type": "string"}, "use_mock": {"type": "boolean", "default": False}},
        ["promql"], READ_ONLY_ROLES,
    ),
    "query_tempo_traces": _tool_spec(
        query_tempo_traces, "Query Grafana Tempo traces for a service with offline mock fallback",
        {"service_name": {"type": "string"}, "limit": {"type": "integer", "default": 10}, "min_duration_ms": {"type": "integer", "default": 0}},
        ["service_name"], READ_ONLY_ROLES,
    ),
    "check_service_graph": _tool_spec(
        check_service_graph, "Inspect service-to-service dependency health from Prometheus/Tempo service graph",
        {"service_name": {"type": "string"}, "use_mock": {"type": "boolean", "default": False}}, [], READ_ONLY_ROLES,
    ),
    "scan_dependencies_osv": _tool_spec(
        scan_dependencies_osv, "Scan Python dependencies against OSV advisories with Never-fake-green reporting",
        {"requirements_path": {"type": "string", "default": "requirements.txt"}, "live": {"type": "boolean", "default": False}},
        [], READ_ONLY_ROLES,
    ),
    "check_ingress_reachability": _tool_spec(
        check_ingress_reachability, "Classify K8s Ingress and Dockerfile reachability tier for a service",
        {"service_name": {"type": "string"}, "ingress_path": {"type": "string", "default": "infra/k8s/base/ingress.yaml"}},
        ["service_name"], READ_ONLY_ROLES,
    ),
    "verify_spec_drift": _tool_spec(
        verify_spec_drift, "Verify governed Python modules against 200-line ceiling and SPEC coverage",
        {"repo_root": {"type": "string", "default": "."}, "spec_path": {"type": "string", "default": "SPEC.md"}, "max_lines": {"type": "integer", "default": 200}},
        [], READ_ONLY_ROLES,
    ),
    "morning_brief_digest": _tool_spec(
        morning_brief_digest, "Generate unified Phase 8 morning brief digest with weather, commute, and voice summary",
        {"include_weather": {"type": "boolean", "default": True}, "include_commute": {"type": "boolean", "default": True}, "voice_reply": {"type": "boolean", "default": True}, "use_mock": {"type": "boolean", "default": True}},
        [], READ_ONLY_ROLES,
    ),
    "receipt_audit_summary": _tool_spec(
        receipt_audit_summary, "Audit recent receipts against Stripe charges and flag suspected duplicates for HITL",
        {"days": {"type": "integer", "default": 7}, "only_flagged": {"type": "boolean", "default": False}, "use_mock": {"type": "boolean", "default": True}},
        [], DEV_ADMIN_ROLES,
    ),
    "lead_followup_scan": _tool_spec(
        lead_followup_scan, "Scan monday.com, HubSpot, and Airtable leads silent longer than threshold hours",
        {"min_silent_hours": {"type": "integer", "default": 72}, "source_system": {"type": "string"}, "use_mock": {"type": "boolean", "default": True}},
        [], DEV_ADMIN_ROLES,
    ),
    "commute_weather_check": _tool_spec(
        commute_weather_check, "Check physical meeting commute ETA and weather outlook with In-Memory fallback",
        {"destination": {"type": "string", "default": "Azrieli Tower, Tel Aviv"}, "lead_minutes": {"type": "integer", "default": 60}, "use_mock": {"type": "boolean", "default": True}},
        [], READ_ONLY_ROLES,
    ),
    "get_market_snapshot": _tool_spec(
        get_market_snapshot, "Fetch Read-Only Tiingo market snapshot for watchlist symbols with threshold alerts",
        {"symbols": {"type": "array", "items": {"type": "string"}}, "include_news": {"type": "boolean", "default": False}, "threshold_pct": {"type": "number", "default": 3.0}, "use_mock": {"type": "boolean", "default": True}},
        [], READ_ONLY_ROLES,
    ),
    "get_fx_rate_ils": _tool_spec(
        get_fx_rate_ils, "Fetch Read-Only FX rate to ILS (USD/ILS, EUR/ILS) with converted amount",
        {"base_currency": {"type": "string", "default": "USD"}, "amount": {"type": "number", "default": 1.0}, "use_mock": {"type": "boolean", "default": True}},
        [], READ_ONLY_ROLES,
    ),
    "analyze_cashflow_variance": _tool_spec(
        analyze_cashflow_variance, "Analyze monthly cashflow variance and flagged subscriptions via Read-Only Coupler.io",
        {"period": {"type": "string", "default": "2026-12"}, "category": {"type": "string", "default": "all"}, "variance_threshold_pct": {"type": "number", "default": 15.0}, "use_mock": {"type": "boolean", "default": True}},
        [], READ_ONLY_ROLES,
    ),
}


def list_tool_definitions() -> list[dict[str, Any]]:
    """Return MCP-compliant tool metadata list for tools/list and REST endpoints."""
    return [{"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]} for name, spec in TOOL_REGISTRY.items()]


def get_tool_entry(name: str) -> dict[str, Any] | None:
    """Return a tool registry entry by name, or None if unknown."""
    return TOOL_REGISTRY.get(name)


def check_tool_role_permission(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Validate role permissions for a tool, including operation-level RBAC (undo=admin only)."""
    entry = TOOL_REGISTRY.get(tool_name)
    if entry is None:
        return False
    normalized_role = (role or "viewer").strip().lower()
    if normalized_role not in entry["required_roles"]:
        return False
    if tool_name == "hitl_manage_action":
        op = str((arguments or {}).get("operation") or "").strip().lower()
        if op == "undo" and normalized_role != "admin":
            return False
    return True
