from typing import Any

from services.mcp_server_service import tools_registry_phase35 as _p35
from services.mcp_server_service import tools_registry_phase36 as _p36
from services.mcp_server_service import tools_registry_phase38 as _p38
from services.mcp_server_service import tools_registry_phase39 as _p39
from services.mcp_server_service import tools_registry_phase40 as _p40
from services.mcp_server_service import tools_registry_phase41 as _p41
from services.mcp_server_service import tools_registry_phase42 as _p42
from services.mcp_server_service import tools_registry_phase43 as _p43
from services.mcp_server_service import tools_registry_phase44 as _p44
from services.mcp_server_service import tools_registry_phase46 as _p46
from services.mcp_server_service import tools_registry_phase48a as _p48a
from services.mcp_server_service import tools_registry_phase48b as _p48b
from services.mcp_server_service import tools_registry_phase49 as _p49
from services.mcp_server_service.tools_catalog import CATALOG_TOOL_SPECS
from services.mcp_server_service.tools_dev import (
    db_readonly_query,
    index_spec_document,
    jira_query_or_create,
    run_evals_suite,
    run_targeted_tests,
)
from services.mcp_server_service.tools_ops import (
    enqueue_hitl_action,
    hitl_manage_action,
    invoke_ops_crew,
    manage_scheduled_job,
    search_dlq_events,
    search_workspace_hybrid,
)
from services.mcp_server_service.tools_registry_deals import DEALS_TOOL_SPECS
from services.mcp_server_service.tools_registry_deals_v2 import DEALS_V2_TOOL_SPECS
from services.mcp_server_service.tools_registry_ext import (
    DEV_ADMIN_ROLES,
    EXTENDED_TOOL_SPECS,
    READ_ONLY_ROLES,
    _tool_spec,
)
from services.mcp_server_service.tools_registry_phase27 import PHASE27_TOOL_SPECS
from services.mcp_server_service.tools_registry_phase28 import PHASE28_TOOL_SPECS
from services.mcp_server_service.tools_registry_phase29 import PHASE29_TOOL_SPECS
from services.mcp_server_service.tools_registry_phase30 import PHASE30_TOOL_SPECS
from services.mcp_server_service.tools_registry_phase31 import PHASE31_TOOL_SPECS
from services.mcp_server_service.tools_registry_phase34 import PHASE34_TOOL_SPECS
from services.mcp_server_service.tools_voice_tasks import create_workspace_task, list_recent_tasks

PHASE35_STRICT_TENANT_TOOLS, PHASE36_STRICT_TENANT_TOOLS, PHASE38_STRICT_TENANT_TOOLS = _p35.PHASE35_STRICT_TENANT_TOOLS, _p36.PHASE36_STRICT_TENANT_TOOLS, _p38.PHASE38_STRICT_TENANT_TOOLS
PHASE39_STRICT_TENANT_TOOLS, PHASE40_STRICT_TENANT_TOOLS, PHASE41_STRICT_TENANT_TOOLS = _p39.PHASE39_STRICT_TENANT_TOOLS, _p40.PHASE40_STRICT_TENANT_TOOLS, _p41.PHASE41_STRICT_TENANT_TOOLS
PHASE42_STRICT_TENANT_TOOLS, PHASE43_STRICT_TENANT_TOOLS, PHASE44_STRICT_TENANT_TOOLS, PHASE46_STRICT_TENANT_TOOLS, PHASE48A_STRICT_TENANT_TOOLS, PHASE48B_STRICT_TENANT_TOOLS, PHASE49_STRICT_TENANT_TOOLS = _p42.PHASE42_STRICT_TENANT_TOOLS, _p43.PHASE43_STRICT_TENANT_TOOLS, _p44.PHASE44_STRICT_TENANT_TOOLS, _p46.PHASE46_STRICT_TENANT_TOOLS, _p48a.PHASE48A_STRICT_TENANT_TOOLS, _p48b.PHASE48B_STRICT_TENANT_TOOLS, _p49.PHASE49_STRICT_TENANT_TOOLS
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
    "create_workspace_task": _tool_spec(
        create_workspace_task, "Create and persist a workspace task from voice WebRTC or ops tools",
        {
            "title": {"type": "string"},
            "description": {"type": "string"},
            "priority": {"type": "string", "enum": ["low", "medium", "high", "critical"], "default": "medium"},
            "project": {"type": "string", "default": "general"},
            "source": {"type": "string", "default": "voice_webrtc"},
            "telegram_chat_id": {"type": "string"},
        },
        ["title"], DEV_ADMIN_ROLES,
    ),
    "list_recent_tasks": _tool_spec(
        list_recent_tasks, "List recent persisted workspace tasks ordered by created_at DESC",
        {"limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 50}, "project": {"type": "string"}},
        [], READ_ONLY_ROLES,
    ),
    **EXTENDED_TOOL_SPECS,
    **CATALOG_TOOL_SPECS,
    **PHASE27_TOOL_SPECS,
    **PHASE28_TOOL_SPECS,
    **PHASE29_TOOL_SPECS,
    **PHASE30_TOOL_SPECS,
    **PHASE31_TOOL_SPECS,
    **DEALS_TOOL_SPECS,
    **DEALS_V2_TOOL_SPECS,
    **PHASE34_TOOL_SPECS,
    **_p35.PHASE35_TOOL_SPECS, **_p36.PHASE36_TOOL_SPECS, **_p38.PHASE38_TOOL_SPECS, **_p39.PHASE39_TOOL_SPECS,
    **_p40.PHASE40_TOOL_SPECS, **_p41.PHASE41_TOOL_SPECS, **_p42.PHASE42_TOOL_SPECS, **_p43.PHASE43_TOOL_SPECS, **_p44.PHASE44_TOOL_SPECS, **_p46.PHASE46_TOOL_SPECS, **_p48a.PHASE48A_TOOL_SPECS, **_p48b.PHASE48B_TOOL_SPECS, **_p49.PHASE49_TOOL_SPECS,
}


def list_tool_definitions() -> list[dict[str, Any]]:
    """Return MCP-compliant tool metadata list for tools/list and REST endpoints."""
    return [
        {"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]}
        for name, spec in TOOL_REGISTRY.items()
    ]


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
    if tool_name == "notebooklm_workspace_actions":
        act = str((arguments or {}).get("action") or "list").strip().lower()
        if act in ("add_source", "audio", "note") and normalized_role not in ("operator", "developer", "admin"):
            return False
    if tool_name == "agui_a2a_handoff_bridge":
        act = str((arguments or {}).get("action") or "inspect_handoffs").strip().lower()
        if act in ("emit_provenance", "propose_resume_draft") and normalized_role not in ("developer", "admin"):
            return False
    if tool_name == "agent_loop_dow_guard" and str((arguments or {}).get("action") or "weekly_burn_report").strip().lower() == "propose_quarantine_release" and normalized_role not in ("developer", "admin"):
        return False
    if tool_name == "saas_tenant_provision":
        act = str((arguments or {}).get("action") or "get_workspace").strip().lower()
        if act in ("provision_workspace", "propose_invite") and normalized_role not in ("developer", "admin"):
            return False
    if tool_name == "saas_vault_manage":
        act = str((arguments or {}).get("action") or "list_secrets_metadata").strip().lower()
        if act in ("propose_secret_rotate", "propose_secret_delete") and normalized_role not in ("developer", "admin"):
            return False
    if tool_name == "il_deals_hunter":
        act = str((arguments or {}).get("action") or "search_deals").strip().lower()
        if act in ("add_watch", "remove_watch") and normalized_role not in ("developer", "admin"):
            return False
    if tool_name == "contract_redline_audit" and str((arguments or {}).get("action") or "audit_text").strip().lower() == "propose_counter_draft" and normalized_role not in ("developer", "admin"):
        return False
    if tool_name == "career_interview_coach":
        act = str((arguments or {}).get("action") or "match_job").strip().lower()
        if act in ("track_application", "propose_outreach_draft") and normalized_role not in ("developer", "admin"):
            return False
    return _p35.check_phase35_tool_role(normalized_role, tool_name, arguments) and _p36.check_phase36_tool_role(normalized_role, tool_name, arguments) and _p38.check_phase38_tool_role(normalized_role, tool_name, arguments) and _p39.check_phase39_tool_role(normalized_role, tool_name, arguments) and _p40.check_phase40_tool_role(normalized_role, tool_name, arguments) and _p41.check_phase41_tool_role(normalized_role, tool_name, arguments) and _p42.check_phase42_tool_role(normalized_role, tool_name, arguments) and _p43.check_phase43_tool_role(normalized_role, tool_name, arguments) and _p44.check_phase44_tool_role(normalized_role, tool_name, arguments) and _p46.check_phase46_tool_role(normalized_role, tool_name, arguments) and _p48a.check_phase48a_tool_role(normalized_role, tool_name, arguments) and _p48b.check_phase48b_tool_role(normalized_role, tool_name, arguments) and _p49.check_phase49_tool_role(normalized_role, tool_name, arguments)
