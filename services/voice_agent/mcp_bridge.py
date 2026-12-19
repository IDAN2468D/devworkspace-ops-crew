"""Async HTTP bridge from the Voice Agent to the MCP Gateway."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from services.voice_agent.config import get_voice_agent_settings
from services.voice_agent.schemas import VoiceTaskDraft

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT_SECONDS = 10.0
_UNREACHABLE_HE_MSG = (
    "שירות המשימות (MCP Gateway) אינו זמין כרגע. נסה שוב בעוד כמה שניות."
)
_TIMEOUT_HE_MSG = (
    "פג הזמן הקצוב לפנייה לשירות המשימות (MCP Gateway). אנא נסה שוב."
)


class MCPTaskBridge:
    """Async client calling MCP Gateway REST tool endpoints with strict timeouts."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = _DEFAULT_TIMEOUT_SECONDS,
        caller: str = "voice-agent",
        user_role: str = "developer",
        tenant_id: str = "default",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        settings = get_voice_agent_settings()
        self.base_url = (base_url or settings.mcp_gateway_url).rstrip("/")
        self.timeout = timeout
        self._headers = {
            "X-MCP-Caller": caller,
            "X-User-Role": user_role,
            "X-Tenant-ID": tenant_id,
            "Content-Type": "application/json",
        }
        self._external_client = client
        self._owned_client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> MCPTaskBridge:
        if self._external_client is None and self._owned_client is None:
            self._owned_client = httpx.AsyncClient(timeout=self.timeout)
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self, *_args: object) -> None:
        """Close the internally managed AsyncClient if one was created."""
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None

    async def _post_tool(
        self,
        tool_name: str,
        payload: dict[str, Any],
        *,
        timeout_override: float | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/api/v1/mcp-server/tools/{tool_name}"
        effective_timeout = timeout_override or self.timeout
        client = self._external_client or self._owned_client
        should_close = client is None
        if client is None:
            client = httpx.AsyncClient(timeout=effective_timeout)

        try:
            response = await client.post(
                url,
                json=payload,
                headers=self._headers,
                timeout=effective_timeout,
            )
        except httpx.TimeoutException:
            logger.warning("MCP tool '%s' timed out after %.1fs", tool_name, effective_timeout)
            return {"ok": False, "error": "timeout", "message": _TIMEOUT_HE_MSG}
        except httpx.HTTPError as exc:
            logger.warning("MCP tool '%s' unreachable: %s", tool_name, exc)
            return {
                "ok": False,
                "error": "unreachable",
                "detail": str(exc),
                "message": _UNREACHABLE_HE_MSG,
            }
        finally:
            if should_close:
                await client.aclose()

        if response.status_code != 200:
            logger.warning(
                "MCP tool '%s' returned HTTP %s: %s",
                tool_name,
                response.status_code,
                response.text[:300],
            )
            return {
                "ok": False,
                "error": "http_error",
                "status_code": response.status_code,
                "detail": response.text[:300],
                "message": (
                    f"שגיאה בשירות המשימות (קוד {response.status_code}). "
                    "לא ניתן היה להשלים את הפעולה כרגע."
                ),
            }

        try:
            body = response.json()
        except ValueError:
            logger.warning("MCP tool '%s' returned non-JSON response", tool_name)
            return {
                "ok": False,
                "error": "invalid_json",
                "message": "התקבלה תשובה לא תקינה משירות המשימות.",
            }

        result = body.get("result", body) if isinstance(body, dict) else body
        return {"ok": True, "tool": tool_name, "result": result}

    async def create_workspace_task(
        self,
        draft: VoiceTaskDraft,
        *,
        source: str = "voice_webrtc",
        telegram_chat_id: str | int | None = None,
    ) -> dict[str, Any]:
        """Persist a confirmed workspace task via the MCP Gateway."""
        payload: dict[str, Any] = {
            "title": draft.title,
            "description": draft.description,
            "priority": draft.priority,
            "project": draft.project,
            "source": source,
        }
        if telegram_chat_id is not None:
            payload["telegram_chat_id"] = str(telegram_chat_id)
        return await self._post_tool("create_workspace_task", payload)

    async def list_recent_tasks(
        self,
        *,
        limit: int = 5,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Fetch recent workspace tasks via the MCP Gateway."""
        payload: dict[str, Any] = {"limit": max(1, min(limit, 50))}
        if project:
            payload["project"] = project
        return await self._post_tool("list_recent_tasks", payload)

    async def invoke_ops_crew(
        self,
        prompt: str,
        *,
        mode: str = "fast",
        session_id: str = "voice-session",
    ) -> dict[str, Any]:
        """Invoke OpsSupervisor / FastOpsAgent via MCP Gateway (Gmail, Calendar, Weather, Ops)."""
        payload: dict[str, Any] = {
            "prompt": prompt,
            "session_id": session_id,
            "fast_mode": mode == "fast",
        }
        return await self._post_tool(
            "invoke_ops_crew",
            payload,
            timeout_override=max(self.timeout, 60.0),
        )
