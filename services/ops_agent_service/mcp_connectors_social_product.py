"""Phase 11B Social, Community & Product Design Read-Only MCP connectors (6 servers)."""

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

# Strict Read-Only allowlists (agents CANNOT bypass HITL via MCP write tools)
FIGMA_HTTP_READ_TOOLS = ["get_design_context", "get_variable_defs", "get_comments", "get_screenshot", "get_metadata"]
FIGMA_STDIO_READ_TOOLS = ["get_figma_data", "download_figma_images"]
FIGMA_READ_TOOLS = [*FIGMA_HTTP_READ_TOOLS, *FIGMA_STDIO_READ_TOOLS]
LINEAR_READ_TOOLS = ["list_issues", "get_issue", "list_projects"]
TELEGRAM_READ_TOOLS = ["list_chats", "search_messages", "get_messages"]
THREADS_READ_TOOLS = ["threads_get_posts", "threads_get_replies", "threads_get_insights"]
DISCORD_READ_TOOLS = ["list_channels", "read_messages"]
REDDIT_READ_TOOLS = ["search_subreddits", "read_messages", "list_channels"]

SOCIAL_PRODUCT_ALLOWLISTS: dict[str, list[str]] = {
    "figma": FIGMA_READ_TOOLS,
    "linear": LINEAR_READ_TOOLS,
    "telegram": TELEGRAM_READ_TOOLS,
    "threads": THREADS_READ_TOOLS,
    "discord": DISCORD_READ_TOOLS,
    "reddit": REDDIT_READ_TOOLS,
}


def is_social_product_tool_allowed(server: str, tool_name: str) -> bool:
    return tool_name in SOCIAL_PRODUCT_ALLOWLISTS.get(server.strip().lower(), [])


def enforce_social_product_tool_allowlist(server: str, tool_name: str) -> None:
    if not is_social_product_tool_allowed(server, tool_name):
        raise PermissionError(f"Tool '{tool_name}' is not in the Read-Only allowlist for '{server}'")


@dataclass
class SocialProductMCPBundle:
    """Holds the 6 Phase 11B Social, Community & Product Read-Only MCP clients."""

    figma: Any = None
    linear: Any = None
    telegram: Any = None
    threads: Any = None
    discord: Any = None
    reddit: Any = None

    async def connect(self, stack: AsyncExitStack, settings: OpsAgentSettings) -> None:
        if not getattr(settings, "use_real_mcp", False):
            return
        from agno.tools.mcp import MCPTools

        http_specs = (
            ("figma", getattr(settings, "mcp_figma_url", "") or os.getenv("MCP_FIGMA_URL", ""), FIGMA_HTTP_READ_TOOLS),
            ("linear", getattr(settings, "mcp_linear_url", "") or os.getenv("MCP_LINEAR_URL", ""), LINEAR_READ_TOOLS),
        )
        for attr, url, allowlist in http_specs:
            if not url:
                continue
            try:
                client = await stack.enter_async_context(
                    MCPTools(url=url, transport="streamable-http", include_tools=allowlist)
                )
                setattr(self, attr, client)
            except Exception as exc:
                logger.warning("%s MCP unavailable (%s); using offline fallback", attr, exc)

        env = dict(os.environ)
        figma_api_key = getattr(settings, "figma_api_key", "") or os.getenv("FIGMA_API_KEY", "")
        if figma_api_key:
            env["FIGMA_API_KEY"] = str(figma_api_key)
            env.setdefault("DO_NOT_TRACK", "1")
            env.setdefault("IMAGE_DIR", "/tmp/figma")
        telegram_api_id = getattr(settings, "telegram_api_id", "") or os.getenv("TELEGRAM_API_ID", "")
        telegram_api_hash = getattr(settings, "telegram_api_hash", "") or os.getenv("TELEGRAM_API_HASH", "")
        if telegram_api_id:
            env["TELEGRAM_API_ID"] = str(telegram_api_id)
        if telegram_api_hash:
            env["TELEGRAM_API_HASH"] = str(telegram_api_hash)

        stdio_specs = (
            ("figma", getattr(settings, "mcp_figma_cmd", "") or os.getenv("MCP_FIGMA_CMD", ""), FIGMA_STDIO_READ_TOOLS),
            ("telegram", getattr(settings, "mcp_telegram_cmd", "") or os.getenv("MCP_TELEGRAM_CMD", ""), TELEGRAM_READ_TOOLS),
            ("threads", getattr(settings, "mcp_meta_cmd", "") or os.getenv("MCP_META_CMD", ""), THREADS_READ_TOOLS),
            ("discord", getattr(settings, "mcp_discord_cmd", "") or os.getenv("MCP_DISCORD_CMD", ""), DISCORD_READ_TOOLS),
            ("reddit", getattr(settings, "mcp_reddit_cmd", "") or os.getenv("MCP_REDDIT_CMD", ""), REDDIT_READ_TOOLS),
        )
        for attr, cmd, allowlist in stdio_specs:
            if not cmd or getattr(self, attr) is not None:
                continue
            try:
                client = await stack.enter_async_context(
                    MCPTools(command=cmd, env=env, include_tools=allowlist, timeout_seconds=30)
                )
                setattr(self, attr, client)
            except Exception as exc:
                logger.warning("%s MCP unavailable (%s); using offline fallback", attr, exc)

    def active_servers(self) -> list[str]:
        return [name for name in SOCIAL_PRODUCT_ALLOWLISTS if getattr(self, name) is not None]

    def active_tools(self) -> list[Any]:
        return [getattr(self, name) for name in SOCIAL_PRODUCT_ALLOWLISTS if getattr(self, name) is not None]


def build_social_product_mcp_bundle() -> SocialProductMCPBundle:
    return SocialProductMCPBundle()


# --- Deterministic In-Memory / Offline Read-Only Fallbacks ---


@budget_tool_output()
def read_figma_design_mock(file_key: str = "fig_01", tool_name: str = "get_design_context") -> str:
    enforce_social_product_tool_allowlist("figma", tool_name)
    raw = json.dumps(
        {"mode": "in_memory_fallback", "file_key": file_key, "design": {"name": "OpsCrew Mobile Redesign", "tokens": {"primary": "#2563EB", "radius": "8px"}}},
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="figma")


@budget_tool_output()
def read_linear_issues_mock(project: str = "OpsCrew", tool_name: str = "list_issues") -> str:
    enforce_social_product_tool_allowlist("linear", tool_name)
    raw = json.dumps(
        {"mode": "in_memory_fallback", "project": project, "issues": [{"id": "LIN-104", "title": "Add Phase 11B read-only connectors", "state": "In Progress"}]},
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="linear")


@budget_tool_output()
def read_telegram_messages_mock(query: str = "", limit: int = 5, tool_name: str = "get_messages") -> str:
    enforce_social_product_tool_allowlist("telegram", tool_name)
    raw = json.dumps(
        {"mode": "in_memory_fallback", "query": query, "limit": limit, "messages": [{"chat": "Ops Alerts", "sender": "release-bot", "text": "v1.11 rollout healthy"}]},
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="telegram")


@budget_tool_output()
def read_threads_posts_mock(handle: str = "@opscrew", tool_name: str = "threads_get_posts") -> str:
    enforce_social_product_tool_allowlist("threads", tool_name)
    raw = json.dumps(
        {"mode": "in_memory_fallback", "handle": handle, "posts": [{"id": "th_201", "text": "Shipping Phase 11 MCP expansion", "likes": 42, "replies": 7}]},
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="threads")


@budget_tool_output()
def read_discord_messages_mock(channel: str = "general", limit: int = 5, tool_name: str = "read_messages") -> str:
    enforce_social_product_tool_allowlist("discord", tool_name)
    raw = json.dumps(
        {"mode": "in_memory_fallback", "channel": channel, "limit": limit, "messages": [{"author": "community-mod", "text": "Weekly community AMA starts at 18:00 UTC"}]},
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="discord")


@budget_tool_output()
def read_reddit_posts_mock(subreddit: str = "devops", query: str = "", tool_name: str = "search_subreddits") -> str:
    enforce_social_product_tool_allowlist("reddit", tool_name)
    raw = json.dumps(
        {"mode": "in_memory_fallback", "subreddit": subreddit, "query": query, "posts": [{"id": "rd_301", "title": "Read-only MCP guardrails in production", "score": 128}]},
        ensure_ascii=False,
    )
    return wrap_untrusted_data(raw, source="reddit")
