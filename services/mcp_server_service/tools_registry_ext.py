"""Extended MCP tool definitions (Phase 7 SRE/Security, Phase 8 LifeOps, Phase 9 Finance)."""

from typing import Any

from services.mcp_server_service.tools_documents import (
    doc_get_receipt_summary,
    doc_ingest_file,
    doc_query_structured,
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
from services.mcp_server_service.tools_memory import (
    memory_forget_fact,
    memory_list_facts,
    memory_search_consolidated,
)
from services.mcp_server_service.tools_pc_bridge import (
    pc_launch_app,
    pc_list_files,
    pc_move_or_organize_files,
    pc_run_powershell_alias,
    pc_system_stats,
)
from services.mcp_server_service.tools_registry_phase22 import PHASE22_TOOL_SPECS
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
from services.mcp_server_service.tools_webhooks import (
    webhook_dlq_list,
    webhook_dlq_replay,
)

READ_ONLY_ROLES: tuple[str, ...] = ("viewer", "developer", "admin")
DEV_ADMIN_ROLES: tuple[str, ...] = ("developer", "admin")
ADMIN_ONLY_ROLES: tuple[str, ...] = ("admin",)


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


EXTENDED_TOOL_SPECS: dict[str, dict[str, Any]] = {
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
        {"repo_root": {"type": "string", "default": "."}, "spec_path": {"type": "string", "default": "docs/SPEC.md"}, "max_lines": {"type": "integer", "default": 200}},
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
    "pc_system_stats": _tool_spec(
        pc_system_stats, "Read local PC CPU, RAM, free disk space, and top processes via Local PC Ops Bridge",
        {}, [], READ_ONLY_ROLES,
    ),
    "pc_list_files": _tool_spec(
        pc_list_files, "List files inside an allowlisted local PC directory (hard deny-list enforced)",
        {"root_path": {"type": "string"}, "pattern": {"type": "string", "default": "*"}, "max_entries": {"type": "integer", "default": 100, "minimum": 1, "maximum": 500}},
        ["root_path"], READ_ONLY_ROLES,
    ),
    "pc_move_or_organize_files": _tool_spec(
        pc_move_or_organize_files, "Move or organize a file between allowlisted local directories (HITL MEDIUM, dry-run default)",
        {"source_path": {"type": "string"}, "dest_path": {"type": "string"}, "dry_run": {"type": "boolean", "default": True}},
        ["source_path", "dest_path"], DEV_ADMIN_ROLES,
    ),
    "pc_launch_app": _tool_spec(
        pc_launch_app, "Launch an allowlisted Windows desktop app (HITL MEDIUM, dry-run default)",
        {"app_name": {"type": "string"}, "args": {"type": "array", "items": {"type": "string"}}, "dry_run": {"type": "boolean", "default": True}},
        ["app_name"], DEV_ADMIN_ROLES,
    ),
    "pc_run_powershell_alias": _tool_spec(
        pc_run_powershell_alias, "Run a governed PowerShell command alias with shell=False (HITL CRITICAL, no auto-approve)",
        {"command_alias": {"type": "string"}, "args": {"type": "array", "items": {"type": "string"}}, "timeout_seconds": {"type": "integer", "default": 30, "minimum": 1, "maximum": 30}, "dry_run": {"type": "boolean", "default": True}},
        ["command_alias"], DEV_ADMIN_ROLES,
    ),
    "webhook_dlq_list": _tool_spec(
        webhook_dlq_list, "List failed webhook dead-letter (ops.dlq) events from webhook_ingestion_service (Read-Only)",
        {"provider": {"type": "string", "enum": ["github", "gmail", "alertmanager", "whatsapp"]}, "include_replayed": {"type": "boolean", "default": True}, "limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 200}},
        [], READ_ONLY_ROLES,
    ),
    "webhook_dlq_replay": _tool_spec(
        webhook_dlq_replay, "Replay a failed ops.dlq webhook event with audit trail (admin RBAC, HITL HIGH, no auto-approve)",
        {"event_id": {"type": "string"}, "target_topic": {"type": "string"}, "reason": {"type": "string", "default": "manual_replay"}, "requested_by": {"type": "string", "default": "admin"}, "hitl_approval_id": {"type": "string"}, "dry_run": {"type": "boolean", "default": True}},
        ["event_id"], ADMIN_ONLY_ROLES,
    ),
    "doc_ingest_file": _tool_spec(
        doc_ingest_file, "Ingest a PDF/PNG/JPG/WEBP document (<=15MB) via OCR with PII redaction and structured extraction",
        {"filename": {"type": "string"}, "content_base64": {"type": "string"}, "content_type": {"type": "string", "default": "application/pdf"}, "doc_type_hint": {"type": "string", "enum": ["receipt", "invoice", "contract", "generic"]}, "ocr_langs": {"type": "string", "default": "heb+eng"}, "raw_text_override": {"type": "string"}},
        ["filename", "content_base64"], DEV_ADMIN_ROLES,
    ),
    "doc_query_structured": _tool_spec(
        doc_query_structured, "Query tenant-scoped structured documents (receipts, invoices, contracts) (Read-Only)",
        {"doc_type": {"type": "string", "enum": ["receipt", "invoice", "contract", "generic"]}, "vendor": {"type": "string"}, "search_text": {"type": "string"}, "min_total": {"type": "number"}, "max_total": {"type": "number"}, "limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 200}},
        [], READ_ONLY_ROLES,
    ),
    "doc_get_receipt_summary": _tool_spec(
        doc_get_receipt_summary, "Summarize tenant-scoped receipt/invoice spend, VAT totals, and breakdown by vendor (Read-Only)",
        {"vendor": {"type": "string"}, "min_total": {"type": "number"}, "max_total": {"type": "number"}, "limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 200}},
        [], READ_ONLY_ROLES,
    ),
    "memory_search_consolidated": _tool_spec(
        memory_search_consolidated, "Search tenant-scoped consolidated episodic/semantic memory facts (Read-Only)",
        {"query": {"type": "string"}, "category": {"type": "string"}, "include_superseded": {"type": "boolean", "default": False}, "min_decay_score": {"type": "number", "default": 0.0}, "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 200}},
        [], READ_ONLY_ROLES,
    ),
    "memory_list_facts": _tool_spec(
        memory_list_facts, "List tenant-scoped consolidated memory facts (Read-Only)",
        {"category": {"type": "string"}, "include_superseded": {"type": "boolean", "default": False}, "limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 200}},
        [], READ_ONLY_ROLES,
    ),
    "memory_forget_fact": _tool_spec(
        memory_forget_fact, "Forget/purge a tenant-scoped consolidated memory fact (HITL MEDIUM, no auto-approve)",
        {"fact_id": {"type": "string"}, "reason": {"type": "string", "default": "user_requested_forget"}, "requested_by": {"type": "string", "default": "user"}, "hitl_approval_id": {"type": "string"}},
        ["fact_id"], DEV_ADMIN_ROLES,
    ),
    **PHASE22_TOOL_SPECS,
}
