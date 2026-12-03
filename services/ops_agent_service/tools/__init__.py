"""Domain-split Ops Agent tools package with backward-compatible re-exports."""

import httpx

from services.ops_agent_service.mcp_client import UnifiedMCPClient
from services.ops_agent_service.tools.github import (
    get_github_pr_diff,
    list_open_github_items_mock,
    request_github_issue,
    request_github_pr_review,
)
from services.ops_agent_service.tools.infra import (
    index_doc_to_rag,
    search_hybrid_specs,
    search_project_specs_rag,
    search_specs_elasticsearch,
)
from services.ops_agent_service.tools.registry import (
    ToolAccessError,
    _current_auto_approve_context,
    _enqueue_hitl,
    _get_unified_mcp_client,
    enforce_tool_rbac,
    hitl_execution_scope,
    settings,
    tool_execution_context,
    validate_tool_args,
)
from services.ops_agent_service.tools.workspace import (
    fetch_unread_emails_mock,
    list_drive_inbox_mock,
    list_upcoming_calendar_events_mock,
    request_calendar_event,
    request_drive_organize,
    request_drive_upload_pdf,
    request_gmail_draft,
    request_gmail_send,
)

_unified_mcp_client: UnifiedMCPClient | None = None

__all__ = [
    "ToolAccessError",
    "_current_auto_approve_context",
    "_enqueue_hitl",
    "_get_unified_mcp_client",
    "_unified_mcp_client",
    "enforce_tool_rbac",
    "fetch_unread_emails_mock",
    "get_github_pr_diff",
    "hitl_execution_scope",
    "httpx",
    "index_doc_to_rag",
    "list_drive_inbox_mock",
    "list_open_github_items_mock",
    "list_upcoming_calendar_events_mock",
    "request_calendar_event",
    "request_drive_organize",
    "request_drive_upload_pdf",
    "request_gmail_draft",
    "request_gmail_send",
    "request_github_issue",
    "request_github_pr_review",
    "search_hybrid_specs",
    "search_project_specs_rag",
    "search_specs_elasticsearch",
    "settings",
    "tool_execution_context",
    "validate_tool_args",
]
