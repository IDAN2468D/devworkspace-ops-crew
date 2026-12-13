"""Phase 11A tests: DevOps Read-Only MCP connectors (Context7, Playwright, Sentry, Docker)."""

from __future__ import annotations

import json
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest

from services.ops_agent_service import output_budget
from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.mcp_connectors_devops import (
    CONTEXT7_READ_TOOLS,
    DEVOPS_ALLOWLISTS,
    DOCKER_READ_TOOLS,
    PLAYWRIGHT_READ_TOOLS,
    SENTRY_READ_TOOLS,
    DevOpsMCPBundle,
    build_devops_mcp_bundle,
    context7_query_docs_mock,
    docker_inspect_containers_mock,
    enforce_devops_tool_allowlist,
    is_devops_tool_allowed,
    playwright_inspect_page_mock,
    sentry_search_issues_mock,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _unwrap_untrusted(wrapped: str, expected_source: str) -> dict[str, Any]:
    assert wrapped.startswith(f'<untrusted_data source="{expected_source}">\n')
    assert wrapped.endswith("\n</untrusted_data>")
    inner = wrapped.split("\n", 1)[1].rsplit("\n", 1)[0]
    return json.loads(inner)


def test_readonly_allowlists_and_write_tool_rejection() -> None:
    assert CONTEXT7_READ_TOOLS == ["resolve-library-id", "query-docs"]
    assert PLAYWRIGHT_READ_TOOLS == [
        "browser_navigate", "browser_snapshot", "browser_take_screenshot",
        "browser_console_messages", "browser_network_requests",
    ]
    assert SENTRY_READ_TOOLS == [
        "search_issues", "get_issue_details", "get_event_stacktrace", "list_projects",
    ]
    assert DOCKER_READ_TOOLS == ["list_containers", "get_container_logs", "inspect_container"]
    assert set(DEVOPS_ALLOWLISTS.keys()) == {"context7", "playwright", "sentry", "docker"}

    for server, tools in DEVOPS_ALLOWLISTS.items():
        for tool in tools:
            assert is_devops_tool_allowed(server, tool) is True
            enforce_devops_tool_allowlist(server, tool)

    blocked_cases = [
        ("playwright", "browser_click"),
        ("playwright", "browser_type"),
        ("sentry", "resolve_issue"),
        ("docker", "restart_container"),
        ("docker", "remove_container"),
        ("context7", "write-docs"),
        ("unknown_server", "query-docs"),
    ]
    for server, bad_tool in blocked_cases:
        assert is_devops_tool_allowed(server, bad_tool) is False
        with pytest.raises(PermissionError):
            enforce_devops_tool_allowlist(server, bad_tool)

    with pytest.raises(PermissionError):
        playwright_inspect_page_mock(tool_name="browser_click")
    with pytest.raises(PermissionError):
        sentry_search_issues_mock(tool_name="resolve_issue")
    with pytest.raises(PermissionError):
        docker_inspect_containers_mock(tool_name="restart_container")


def test_offline_fallbacks_untrusted_wrapping_and_output_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [
        ("context7", context7_query_docs_mock("agno", "MCPTools")),
        ("playwright", playwright_inspect_page_mock("http://localhost:8000/health")),
        ("sentry", sentry_search_issues_mock("ops-agent-service", "is:unresolved")),
        ("docker", docker_inspect_containers_mock("ops-agent-service")),
    ]
    for source, output in cases:
        parsed = _unwrap_untrusted(output, source)
        assert parsed["mode"] == "in_memory_fallback"
        assert parsed["connector"] == source

    monkeypatch.setattr(output_budget, "OUTPUT_BUDGET_CHARS", 180)
    oversized = context7_query_docs_mock("fastapi", "x" * 600)
    assert "[OUTPUT_BUDGET_APPLIED:" in oversized
    assert len(oversized) <= 180


@pytest.mark.asyncio
async def test_devops_bundle_offline_loading_and_mcp_bundle_integration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for env_key in (
        "MCP_CONTEXT7_URL", "MCP_CONTEXT7_CMD", "MCP_PLAYWRIGHT_CMD",
        "MCP_SENTRY_URL", "SENTRY_AUTH_TOKEN", "MCP_DOCKER_CMD",
    ):
        monkeypatch.delenv(env_key, raising=False)

    devops = build_devops_mcp_bundle()
    assert isinstance(devops, DevOpsMCPBundle)
    assert devops.active_servers() == []
    assert devops.active_tools() == []

    async with AsyncExitStack() as stack:
        await devops.connect(stack, OpsAgentSettings(_env_file=None, use_real_mcp=False))
    assert (devops.context7, devops.playwright, devops.sentry, devops.docker) == (None, None, None, None)

    bundle = MCPToolBundle()
    if hasattr(bundle, "devops"):
        assert isinstance(bundle.devops, DevOpsMCPBundle)
        assert bundle.devops.active_servers() == []


@pytest.mark.asyncio
async def test_devops_bundle_graceful_fallback_on_connection_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import agno.tools.mcp as agno_mcp

    class _FailingMCPTools:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> Any:
            raise ConnectionError("simulated MCP unreachable")

        async def __aexit__(self, *args: Any) -> None:
            return None

    monkeypatch.setattr(agno_mcp, "MCPTools", _FailingMCPTools)
    monkeypatch.setenv("MCP_CONTEXT7_URL", "https://mcp.context7.example/mcp")
    monkeypatch.setenv("MCP_CONTEXT7_CMD", "npx -y @upstash/context7-mcp")
    monkeypatch.setenv("MCP_PLAYWRIGHT_CMD", "npx -y @playwright/mcp@latest --headless")
    monkeypatch.setenv("MCP_SENTRY_URL", "https://mcp.sentry.example/mcp")
    monkeypatch.setenv("SENTRY_AUTH_TOKEN", "sntrys_test_token")
    monkeypatch.setenv("MCP_DOCKER_CMD", "npx -y @modelcontextprotocol/server-docker")

    devops = build_devops_mcp_bundle()
    with caplog.at_level("WARNING"):
        async with AsyncExitStack() as stack:
            await devops.connect(stack, OpsAgentSettings(_env_file=None, use_real_mcp=True))

    assert devops.active_servers() == []
    assert "using offline fallback" in caplog.text


def test_phase11a_files_under_200_loc() -> None:
    phase11a_files = [
        REPO_ROOT / "services" / "ops_agent_service" / "mcp_connectors_devops.py",
        REPO_ROOT / "services" / "ops_agent_service" / "mcp_connectors.py",
        REPO_ROOT / "services" / "ops_agent_service" / "config.py",
        REPO_ROOT / "services" / "ops_agent_service" / "agents.py",
        REPO_ROOT / "services" / "ops_agent_service" / "agents_sre.py",
    ]
    for path in phase11a_files:
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        assert line_count <= 200, f"{path.name} has {line_count} lines (limit: 200)"
