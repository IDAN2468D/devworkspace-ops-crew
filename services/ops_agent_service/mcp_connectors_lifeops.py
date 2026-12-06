"""Phase 8 Core Life-Ops Read-Only MCP connectors (9 servers) with offline fallback."""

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
from shared.google_auth import load_google_access_token

logger = logging.getLogger(__name__)

# Strict Read-Only allowlists (agents CANNOT bypass HITL via MCP write tools)
NOTION_READ_TOOLS = ["search", "fetch_page", "query_database"]
MONDAY_READ_TOOLS = ["get_boards", "get_board_items", "get_item_updates"]
TODOIST_READ_TOOLS = ["find_tasks_by_date", "get_projects", "get_task"]
SLACK_READ_TOOLS = ["search_messages", "list_channels", "read_thread", "read_canvas"]
WHATSAPP_READ_TOOLS = ["search_messages", "list_chats", "get_messages", "search_contacts"]
STRIPE_READ_TOOLS = ["stripe_api_read"]
FIRECRAWL_READ_TOOLS = ["firecrawl_search", "firecrawl_scrape", "firecrawl_map"]
YOUTUBE_READ_TOOLS = ["get_transcript"]
HOMEASSISTANT_READ_TOOLS = ["get_state", "list_entities", "search_entities", "get_automation_traces"]
GOOGLE_HOME_READ_TOOLS = ["list_homes", "list_home_resources", "list_home_states", "list_home_history", "list_automations"]

LIFEOPS_ALLOWLISTS: dict[str, list[str]] = {
    "notion": NOTION_READ_TOOLS,
    "monday": MONDAY_READ_TOOLS,
    "todoist": TODOIST_READ_TOOLS,
    "slack": SLACK_READ_TOOLS,
    "whatsapp": WHATSAPP_READ_TOOLS,
    "stripe": STRIPE_READ_TOOLS,
    "firecrawl": FIRECRAWL_READ_TOOLS,
    "youtube": YOUTUBE_READ_TOOLS,
    "homeassistant": HOMEASSISTANT_READ_TOOLS,
}


@dataclass
class LifeOpsMCPBundle:
    """Holds the 9 Core Life-Ops Read-Only MCP clients (None -> in-memory offline fallback)."""

    notion: Any = None
    monday: Any = None
    todoist: Any = None
    slack: Any = None
    whatsapp: Any = None
    stripe: Any = None
    firecrawl: Any = None
    youtube: Any = None
    homeassistant: Any = None

    async def connect(self, stack: AsyncExitStack, settings: OpsAgentSettings) -> None:
        if not settings.use_real_mcp:
            return
        from agno.tools.mcp import MCPTools

        smart_home_url = settings.mcp_google_home_url or settings.mcp_homeassistant_url
        smart_home_tools = GOOGLE_HOME_READ_TOOLS if settings.mcp_google_home_url else HOMEASSISTANT_READ_TOOLS
        gh_token = settings.google_home_token or (
            load_google_access_token(settings.google_home_token_path) if settings.mcp_google_home_url else None
        )
        smart_home_headers = {"Authorization": f"Bearer {gh_token}"} if gh_token else None
        http_specs = (
            ("notion", settings.mcp_notion_url, NOTION_READ_TOOLS, None),
            ("monday", settings.mcp_monday_url, MONDAY_READ_TOOLS, None),
            ("todoist", settings.mcp_todoist_url, TODOIST_READ_TOOLS, None),
            ("slack", settings.mcp_slack_url, SLACK_READ_TOOLS, None),
            ("stripe", settings.mcp_stripe_url, STRIPE_READ_TOOLS, None),
            ("homeassistant", smart_home_url, smart_home_tools, smart_home_headers),
        )
        for attr, url, allowlist, headers in http_specs:
            if not url:
                continue
            transport = "sse" if url.rstrip("/").endswith("/sse") else "streamable-http"
            try:
                client = await stack.enter_async_context(
                    MCPTools(url=url, transport=transport, headers=headers, include_tools=allowlist)
                )
                setattr(self, attr, client)
            except Exception as exc:
                logger.warning("%s MCP unavailable (%s); using offline fallback", attr, exc)

        env = dict(os.environ)
        if settings.notion_token:
            env["NOTION_TOKEN"] = settings.notion_token
        if settings.slack_bot_token:
            env["SLACK_BOT_TOKEN"] = settings.slack_bot_token
        if settings.slack_team_id:
            env["SLACK_TEAM_ID"] = settings.slack_team_id
        if settings.todoist_api_token:
            env["TODOIST_API_TOKEN"] = settings.todoist_api_token
        notion_cmd = settings.mcp_notion_cmd or (
            "npx -y @notionhq/notion-mcp-server" if settings.notion_token else ""
        )
        slack_cmd = settings.mcp_slack_cmd or (
            "npx -y @modelcontextprotocol/server-slack" if settings.slack_bot_token else ""
        )
        todoist_cmd = settings.mcp_todoist_cmd or (
            "npx -y @abhiz123/todoist-mcp-server" if settings.todoist_api_token else ""
        )
        stdio_specs = (
            ("notion", notion_cmd if self.notion is None else "", NOTION_READ_TOOLS),
            ("slack", slack_cmd if self.slack is None else "", SLACK_READ_TOOLS),
            ("todoist", todoist_cmd if self.todoist is None else "", ["todoist_get_tasks"]),
            ("whatsapp", settings.mcp_whatsapp_cmd, WHATSAPP_READ_TOOLS),
            ("firecrawl", settings.mcp_firecrawl_cmd, FIRECRAWL_READ_TOOLS),
            ("youtube", settings.mcp_youtube_cmd, YOUTUBE_READ_TOOLS),
        )
        for attr, cmd, allowlist in stdio_specs:
            if not cmd:
                continue
            try:
                client = await stack.enter_async_context(
                    MCPTools(command=cmd, env=env, include_tools=allowlist)
                )
                setattr(self, attr, client)
            except Exception as exc:
                logger.warning("%s MCP unavailable (%s); using offline fallback", attr, exc)

    def active_servers(self) -> list[str]:
        return [name for name in LIFEOPS_ALLOWLISTS if getattr(self, name) is not None]


# --- Deterministic In-Memory / Offline Read-Only Fallbacks ---


def read_todoist_tasks_mock(date_filter: str = "today") -> str:
    tasks = [
        {"id": "td_101", "content": "Review Phase 8 architecture spec", "priority": 4},
        {"id": "td_102", "content": "Confirm dentist appointment", "priority": 2},
    ]
    return json.dumps({"mode": "in_memory_fallback", "date": date_filter, "tasks": tasks}, ensure_ascii=False)


def read_notion_pages_mock(query: str = "") -> str:
    return json.dumps({"mode": "in_memory_fallback", "query": query, "pages": [{"id": "nt_01", "title": "Personal Knowledge Base"}]}, ensure_ascii=False)


def read_monday_boards_mock(board_name: str = "CRM Pipeline") -> str:
    items = [
        {"id": "mon_1", "name": "Acme Corp", "status": "Waiting Reply", "days_silent": 5, "channel": "whatsapp"},
        {"id": "mon_2", "name": "Globex Ltd", "status": "Proposal Sent", "days_silent": 4, "channel": "gmail"},
    ]
    return json.dumps({"mode": "in_memory_fallback", "board": board_name, "items": items}, ensure_ascii=False)


def read_slack_messages_mock(query: str = "", channel: str = "general") -> str:
    raw = json.dumps({"mode": "in_memory_fallback", "channel": channel, "query": query, "messages": [{"user": "ops-lead", "text": "Reminder: Q4 budget review at 14:00"}]}, ensure_ascii=False)
    return wrap_untrusted_data(raw, source="slack")


def read_whatsapp_messages_mock(query: str = "", limit: int = 5) -> str:
    raw = json.dumps({"mode": "in_memory_fallback", "query": query, "limit": limit, "messages": [{"from": "Client-A", "text": "Can we finalize the quote today?"}]}, ensure_ascii=False)
    return wrap_untrusted_data(raw, source="whatsapp")


def read_stripe_charges_mock(limit: int = 10) -> str:
    charges = [
        {"id": "ch_dup_001", "vendor": "CloudHost Pro", "amount": 199.0, "currency": "ILS", "date": "2026-12-01"},
        {"id": "ch_dup_002", "vendor": "CloudHost Pro", "amount": 199.0, "currency": "ILS", "date": "2026-12-01"},
    ]
    return json.dumps({"mode": "in_memory_fallback", "limit": limit, "charges": charges}, ensure_ascii=False)


@budget_tool_output()
def firecrawl_scrape_mock(url_or_query: str) -> str:
    raw = json.dumps({"mode": "in_memory_fallback", "target": url_or_query, "summary": f"Market research snapshot for {url_or_query}", "sources": [{"title": "Market Brief", "url": "https://example.org/brief"}]}, ensure_ascii=False)
    return wrap_untrusted_data(raw, source="firecrawl")


@budget_tool_output()
def youtube_transcript_mock(video_url: str, raw_transcript: str | None = None) -> str:
    return raw_transcript or f"[00:00] Summary transcript for {video_url}.\n[01:15] Key action: document takeaways in Notion."


def homeassistant_states_mock(domain: str = "all") -> str:
    entities = [
        {"entity_id": "light.office", "state": "on"},
        {"entity_id": "climate.office_ac", "state": "cool", "temperature": 23},
        {"entity_id": "lock.front_door", "state": "locked"},
    ]
    return json.dumps({"mode": "in_memory_fallback", "domain": domain, "entities": entities}, ensure_ascii=False)
