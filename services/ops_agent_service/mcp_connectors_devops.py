"""Phase 11A DevOps, Coding & Debugging Read-Only MCP connectors (4 servers) with offline fallback."""

from __future__ import annotations

import json
import logging
import os
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.guardrails import wrap_untrusted_data
from services.ops_agent_service.output_budget import budget_tool_output

logger = logging.getLogger(__name__)

# Strict Read-Only allowlists (agents CANNOT mutate browsers, Sentry issues, or Docker containers via MCP)
CONTEXT7_READ_TOOLS = ["resolve-library-id", "query-docs"]
PLAYWRIGHT_READ_TOOLS = [
    "browser_navigate", "browser_snapshot", "browser_take_screenshot",
    "browser_console_messages", "browser_network_requests",
]
SENTRY_READ_TOOLS = ["search_issues", "get_issue_details", "get_event_stacktrace", "list_projects"]
DOCKER_READ_TOOLS = ["list_containers", "get_container_logs", "inspect_container"]

DEVOPS_ALLOWLISTS: dict[str, list[str]] = {
    "context7": CONTEXT7_READ_TOOLS,
    "playwright": PLAYWRIGHT_READ_TOOLS,
    "sentry": SENTRY_READ_TOOLS,
    "docker": DOCKER_READ_TOOLS,
}

__all__ = [
    "CONTEXT7_READ_TOOLS", "DEVOPS_ALLOWLISTS", "DOCKER_READ_TOOLS",
    "PLAYWRIGHT_READ_TOOLS", "SENTRY_READ_TOOLS", "DevOpsMCPBundle",
    "build_devops_mcp_bundle", "context7_query_docs_mock",
    "docker_inspect_containers_mock", "enforce_devops_tool_allowlist",
    "is_devops_tool_allowed", "playwright_inspect_page_mock", "sentry_search_issues_mock",
]


def is_devops_tool_allowed(server: str, tool_name: str) -> bool:
    """Return True iff tool_name is in the Read-Only allowlist for the given DevOps MCP server."""
    return tool_name in DEVOPS_ALLOWLISTS.get(server.strip().lower(), [])


def enforce_devops_tool_allowlist(server: str, tool_name: str) -> None:
    """Raise PermissionError if tool_name is not in the Read-Only allowlist for server."""
    if not is_devops_tool_allowed(server, tool_name):
        raise PermissionError(
            f"Tool '{tool_name}' is not in the Read-Only allowlist for DevOps MCP server '{server}'"
        )


def _setting_or_env(settings: OpsAgentSettings, attr: str, env_key: str) -> str:
    return str(getattr(settings, attr, "") or os.getenv(env_key, "") or "").strip()


@dataclass
class DevOpsMCPBundle:
    """Holds the 4 Phase 11A DevOps Read-Only MCP clients (None -> in-memory offline fallback)."""

    context7: Any = None
    playwright: Any = None
    sentry: Any = None
    docker: Any = None

    async def connect(self, stack: AsyncExitStack, settings: OpsAgentSettings) -> None:
        if not getattr(settings, "use_real_mcp", False):
            return
        from agno.tools.mcp import MCPTools

        context7_url = _setting_or_env(settings, "mcp_context7_url", "MCP_CONTEXT7_URL")
        context7_cmd = _setting_or_env(settings, "mcp_context7_cmd", "MCP_CONTEXT7_CMD")
        playwright_cmd = _setting_or_env(settings, "mcp_playwright_cmd", "MCP_PLAYWRIGHT_CMD")
        sentry_url = _setting_or_env(settings, "mcp_sentry_url", "MCP_SENTRY_URL")
        sentry_token = _setting_or_env(settings, "sentry_auth_token", "SENTRY_AUTH_TOKEN")
        docker_cmd = _setting_or_env(settings, "mcp_docker_cmd", "MCP_DOCKER_CMD")

        env = dict(os.environ)
        if sentry_token:
            env["SENTRY_AUTH_TOKEN"] = sentry_token

        for attr, url, allowlist in (
            ("context7", context7_url, CONTEXT7_READ_TOOLS),
            ("sentry", sentry_url, SENTRY_READ_TOOLS),
        ):
            if not url:
                continue
            try:
                client = await stack.enter_async_context(
                    MCPTools(url=url, transport="streamable-http", include_tools=allowlist)
                )
                setattr(self, attr, client)
            except Exception as exc:
                logger.warning("%s MCP unavailable (%s); using offline fallback", attr, exc)

        for attr, cmd, allowlist in (
            ("context7", context7_cmd if self.context7 is None else "", CONTEXT7_READ_TOOLS),
            ("playwright", playwright_cmd, PLAYWRIGHT_READ_TOOLS),
            ("docker", docker_cmd, DOCKER_READ_TOOLS),
        ):
            if not cmd:
                continue
            try:
                client = await stack.enter_async_context(
                    MCPTools(command=cmd, env=env, include_tools=allowlist, timeout_seconds=30)
                )
                setattr(self, attr, client)
            except Exception as exc:
                logger.warning("%s MCP unavailable (%s); using offline fallback", attr, exc)

    def active_servers(self) -> list[str]:
        return [name for name in DEVOPS_ALLOWLISTS if getattr(self, name) is not None]

    def active_tools(self) -> list[Any]:
        return [getattr(self, name) for name in DEVOPS_ALLOWLISTS if getattr(self, name) is not None]


def build_devops_mcp_bundle() -> DevOpsMCPBundle:
    return DevOpsMCPBundle()


# --- Deterministic In-Memory / Offline Read-Only Fallbacks ---


@budget_tool_output()
def context7_query_docs_mock(
    library_name: str = "fastapi", query: str = "dependency injection", *, tool_name: str = "query-docs"
) -> str:
    enforce_devops_tool_allowlist("context7", tool_name)
    raw = json.dumps(
        {
            "mode": "in_memory_fallback", "connector": "context7",
            "library": library_name, "query": query,
            "docs": [{
                "library_id": f"/{library_name.strip().lower()}/docs",
                "title": f"{library_name} Reference Guide",
                "snippet": f"Verified API guidance for {library_name}: {query}",
            }],
        },
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="context7")


@budget_tool_output()
def playwright_inspect_page_mock(
    url: str = "http://localhost:8000/health", *, tool_name: str = "browser_snapshot"
) -> str:
    enforce_devops_tool_allowlist("playwright", tool_name)
    raw = json.dumps(
        {
            "mode": "in_memory_fallback", "connector": "playwright", "url": url,
            "status": 200, "console_errors": [], "network_failures": [],
            "snapshot_summary": f"Read-only DOM snapshot captured for {url}",
        },
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="playwright")


@budget_tool_output()
def sentry_search_issues_mock(
    project: str = "ops-agent-service", query: str = "is:unresolved", *, tool_name: str = "search_issues"
) -> str:
    enforce_devops_tool_allowlist("sentry", tool_name)
    raw = json.dumps(
        {
            "mode": "in_memory_fallback", "connector": "sentry", "project": project, "query": query,
            "issues": [{
                "id": "SENTRY-1042", "level": "error", "count": 4,
                "title": "TimeoutError: Upstream MCP streamable-http read timeout",
            }],
        },
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="sentry")


@budget_tool_output()
def docker_inspect_containers_mock(
    container: str = "ops-agent-service", *, tool_name: str = "list_containers"
) -> str:
    enforce_devops_tool_allowlist("docker", tool_name)
    raw = json.dumps(
        {
            "mode": "in_memory_fallback", "connector": "docker", "target": container,
            "containers": [{"name": container, "status": "running", "health": "healthy", "restarts": 0}],
        },
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="docker")
