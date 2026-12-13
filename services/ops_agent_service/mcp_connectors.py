import logging
import os
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_client import UnifiedMCPClient
from services.ops_agent_service.mcp_connectors_devops import DevOpsMCPBundle
from services.ops_agent_service.mcp_connectors_finance import FinanceMCPBundle
from services.ops_agent_service.mcp_connectors_lifeops import LifeOpsMCPBundle
from services.ops_agent_service.mcp_connectors_lifestyle import LifestyleMCPBundle
from services.ops_agent_service.mcp_connectors_social_product import SocialProductMCPBundle
from services.ops_agent_service.mcp_connectors_travel_health import TravelHealthMCPBundle

__all__ = [
    "DevOpsMCPBundle",
    "FinanceMCPBundle",
    "LifeOpsMCPBundle",
    "LifestyleMCPBundle",
    "MCPToolBundle",
    "SocialProductMCPBundle",
    "TravelHealthMCPBundle",
    "UnifiedMCPClient",
    "build_mcp_bundle",
]

logger = logging.getLogger(__name__)
settings = get_ops_settings()

# Strict Read-Only allowlists so agents CANNOT bypass HITL via MCP write tools
GMAIL_READ_TOOLS = ["search_emails", "read_email", "list_email_labels"]
DRIVE_READ_TOOLS = ["search", "get_file", "list_files"]
CALENDAR_READ_TOOLS = ["list-events", "search-events", "get-freebusy", "list-calendars"]
GITHUB_READ_TOOLS = ["list_issues", "list_pull_requests", "get_pull_request", "list_commits"]
JIRA_READ_TOOLS = ["search_issues", "get_issue", "list_projects"]
POSTGRES_READ_TOOLS = ["query", "list_tables", "describe_table"]


@dataclass
class MCPToolBundle:
    gmail: Any = None
    drive: Any = None
    calendar: Any = None
    github: Any = None
    jira: Any = None
    postgres: Any = None
    lifeops: LifeOpsMCPBundle = field(default_factory=LifeOpsMCPBundle)
    lifestyle: LifestyleMCPBundle = field(default_factory=LifestyleMCPBundle)
    finance: FinanceMCPBundle = field(default_factory=FinanceMCPBundle)
    devops: DevOpsMCPBundle = field(default_factory=DevOpsMCPBundle)
    social_product: SocialProductMCPBundle = field(default_factory=SocialProductMCPBundle)
    travel_health: TravelHealthMCPBundle = field(default_factory=TravelHealthMCPBundle)
    custom_mcp_url: str = ""
    unified_client: UnifiedMCPClient | None = None
    _stack: AsyncExitStack = field(default_factory=AsyncExitStack, repr=False)

    async def connect(self) -> None:
        self.custom_mcp_url = settings.custom_mcp_url or settings.mcp_server_service_url
        if settings.use_unified_mcp_gateway:
            self.unified_client = UnifiedMCPClient(base_url=self.custom_mcp_url)
        if not settings.use_real_mcp:
            return
        from agno.tools.mcp import MCPTools

        google_token_exists = Path(settings.google_user_token_path).exists()
        resolved_google_creds = (
            settings.google_user_token_path
            if google_token_exists
            else settings.google_oauth_credentials_path
        )
        google_env = {
            **os.environ,
            "GDRIVE_CREDENTIALS_PATH": resolved_google_creds,
            "GMAIL_CREDENTIALS_PATH": resolved_google_creds,
            "GOOGLE_CALENDAR_MCP_TOKEN_PATH": resolved_google_creds,
            "GOOGLE_OAUTH_CREDENTIALS": settings.google_oauth_credentials_path,
        }

        if settings.mcp_gmail_cmd:
            try:
                self.gmail = await self._stack.enter_async_context(
                    MCPTools(command=settings.mcp_gmail_cmd, env=google_env, include_tools=GMAIL_READ_TOOLS)
                )
            except Exception as exc:
                logger.warning("Gmail MCP server unavailable (%s); falling back to direct live Google API", exc)
        if settings.mcp_drive_cmd:
            try:
                self.drive = await self._stack.enter_async_context(
                    MCPTools(command=settings.mcp_drive_cmd, env=google_env, include_tools=DRIVE_READ_TOOLS)
                )
            except Exception as exc:
                logger.warning("Drive MCP server unavailable (%s); falling back to direct live Google API", exc)
        if settings.mcp_calendar_cmd:
            try:
                self.calendar = await self._stack.enter_async_context(
                    MCPTools(
                        command=settings.mcp_calendar_cmd,
                        env=google_env,
                        include_tools=CALENDAR_READ_TOOLS,
                    )
                )
            except Exception as exc:
                logger.warning("Calendar MCP server unavailable (%s); falling back to direct live Google API", exc)
        if settings.mcp_github_cmd and settings.github_personal_access_token and not settings.github_personal_access_token.endswith("xxx"):
            github_env = {
                **os.environ,
                "GITHUB_PERSONAL_ACCESS_TOKEN": settings.github_personal_access_token,
            }
            try:
                self.github = await self._stack.enter_async_context(
                    MCPTools(command=settings.mcp_github_cmd, env=github_env, include_tools=GITHUB_READ_TOOLS)
                )
            except Exception as exc:
                logger.warning("GitHub MCP server unavailable (%s); falling back to direct GitHub REST API", exc)
        jira_cmd = settings.mcp_jira_cmd or (
            f"{sys.executable} -m services.ops_agent_service.jira_mcp_server"
            if (os.getenv("JIRA_URL") and os.getenv("JIRA_EMAIL") and os.getenv("JIRA_API_TOKEN"))
            else ""
        )
        if jira_cmd:
            try:
                self.jira = await self._stack.enter_async_context(
                    MCPTools(command=jira_cmd, env=dict(os.environ), include_tools=JIRA_READ_TOOLS, timeout_seconds=30)
                )
            except Exception as exc:
                logger.warning("Jira MCP server unavailable (%s); using mcp-server-service fallback", exc)
        if settings.mcp_postgres_cmd:
            try:
                pg_tools = ["query"] if "server-postgres" in settings.mcp_postgres_cmd else POSTGRES_READ_TOOLS
                self.postgres = await self._stack.enter_async_context(
                    MCPTools(command=settings.mcp_postgres_cmd, env=dict(os.environ), include_tools=pg_tools, timeout_seconds=30)
                )
            except Exception as exc:
                logger.warning("PostgreSQL MCP server unavailable (%s); using mcp-server-service fallback", exc)
        await self.lifeops.connect(self._stack, settings)
        await self.lifestyle.connect(self._stack, settings)
        await self.finance.connect(self._stack, settings)
        await self.devops.connect(self._stack, settings)
        await self.social_product.connect(self._stack, settings)
        await self.travel_health.connect(self._stack, settings)

    async def close(self) -> None:
        await self._stack.aclose()


def build_mcp_bundle() -> MCPToolBundle:
    return MCPToolBundle()
