"""Phase 11B tests for Social, Community & Product Design Read-Only MCP connectors."""

from __future__ import annotations

import asyncio
import json
import re
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.mcp_connectors_social_product import (
    DISCORD_READ_TOOLS,
    FIGMA_READ_TOOLS,
    LINEAR_READ_TOOLS,
    REDDIT_READ_TOOLS,
    SOCIAL_PRODUCT_ALLOWLISTS,
    TELEGRAM_READ_TOOLS,
    THREADS_READ_TOOLS,
    SocialProductMCPBundle,
    build_social_product_mcp_bundle,
    enforce_social_product_tool_allowlist,
    is_social_product_tool_allowed,
    read_discord_messages_mock,
    read_figma_design_mock,
    read_linear_issues_mock,
    read_reddit_posts_mock,
    read_telegram_messages_mock,
    read_threads_posts_mock,
)

UNTRUSTED_RE = re.compile(r'^<untrusted_data source="([^"]+)">\n(.*)\n</untrusted_data>$', re.S)


def test_all_read_tools_allowed() -> None:
    expected = {
        "figma": FIGMA_READ_TOOLS,
        "linear": LINEAR_READ_TOOLS,
        "telegram": TELEGRAM_READ_TOOLS,
        "threads": THREADS_READ_TOOLS,
        "discord": DISCORD_READ_TOOLS,
        "reddit": REDDIT_READ_TOOLS,
    }
    assert set(SOCIAL_PRODUCT_ALLOWLISTS.keys()) == set(expected.keys())
    for server, tools in expected.items():
        assert len(tools) >= 2
        for tool in tools:
            assert is_social_product_tool_allowed(server, tool) is True
            enforce_social_product_tool_allowlist(server, tool)


@pytest.mark.parametrize(
    ("server", "write_tool"),
    [
        ("figma", "write_canvas"),
        ("figma", "post_comment"),
        ("linear", "create_issue"),
        ("linear", "delete_issue"),
        ("telegram", "send_message"),
        ("telegram", "delete_chat"),
        ("threads", "threads_publish_post"),
        ("threads", "threads_delete_post"),
        ("discord", "send_message"),
        ("discord", "create_channel"),
        ("reddit", "submit_post"),
        ("reddit", "post_comment"),
        ("unknown_server", "read_messages"),
    ],
)
def test_write_and_unknown_tools_raise_permission_error(server: str, write_tool: str) -> None:
    assert is_social_product_tool_allowed(server, write_tool) is False
    with pytest.raises(PermissionError):
        enforce_social_product_tool_allowlist(server, write_tool)


@pytest.mark.parametrize(
    ("fn", "expected_source", "forbidden_tool"),
    [
        (read_figma_design_mock, "figma", "write_canvas"),
        (read_linear_issues_mock, "linear", "create_issue"),
        (read_telegram_messages_mock, "telegram", "send_message"),
        (read_threads_posts_mock, "threads", "threads_publish_post"),
        (read_discord_messages_mock, "discord", "send_message"),
        (read_reddit_posts_mock, "reddit", "submit_post"),
    ],
)
def test_offline_fallbacks_untrusted_wrapping_and_mode(
    fn, expected_source: str, forbidden_tool: str
) -> None:
    output = fn()
    match = UNTRUSTED_RE.match(output)
    assert match is not None, f"Missing <untrusted_data> wrapper for {expected_source}: {output}"
    assert match.group(1) == expected_source
    payload = json.loads(match.group(2))
    assert payload["mode"] == "in_memory_fallback"

    with pytest.raises(PermissionError):
        fn(tool_name=forbidden_tool)


def test_social_product_bundle_offline_loading() -> None:
    bundle = build_social_product_mcp_bundle()
    assert isinstance(bundle, SocialProductMCPBundle)
    settings = OpsAgentSettings(use_real_mcp=False)

    async def _run() -> None:
        async with AsyncExitStack() as stack:
            await bundle.connect(stack, settings)

    asyncio.run(_run())
    for attr in ("figma", "linear", "telegram", "threads", "discord", "reddit"):
        assert getattr(bundle, attr) is None
    assert bundle.active_servers() == []
    assert bundle.active_tools() == []


def test_social_product_bundle_handles_live_connection_failure_gracefully(caplog) -> None:
    bundle = SocialProductMCPBundle()
    fake_settings = SimpleNamespace(
        use_real_mcp=True,
        mcp_figma_url="http://127.0.0.1:9999/figma",
        mcp_linear_url="http://127.0.0.1:9999/linear",
        mcp_telegram_cmd="fake-telegram-mcp",
        telegram_api_id="12345",
        telegram_api_hash="hash_secret",
        mcp_meta_cmd="fake-meta-mcp",
        mcp_discord_cmd="fake-discord-mcp",
        mcp_reddit_cmd="fake-reddit-mcp",
    )

    failing_mcp = MagicMock(side_effect=RuntimeError("connection refused"))

    async def _run() -> None:
        async with AsyncExitStack() as stack:
            with patch("agno.tools.mcp.MCPTools", failing_mcp):
                await bundle.connect(stack, fake_settings)  # type: ignore[arg-type]

    with caplog.at_level("WARNING"):
        asyncio.run(_run())

    assert bundle.active_servers() == []
    assert failing_mcp.call_count == 6
    assert "using offline fallback" in caplog.text


def test_phase11b_module_under_200_loc() -> None:
    module_path = Path("services/ops_agent_service/mcp_connectors_social_product.py")
    lines = module_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 200, f"{module_path} has {len(lines)} lines (limit: 200)"
