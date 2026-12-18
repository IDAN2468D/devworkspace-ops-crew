"""Voice agent tool functions and guarded LiveKit function_tool wrappers."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import ValidationError

from services.voice_agent.mcp_bridge import MCPTaskBridge
from services.voice_agent.schemas import TaskPriority, VoiceTaskDraft

logger = logging.getLogger(__name__)

TaskCreatedCallback = Callable[[dict[str, Any]], Awaitable[None]]


async def create_workspace_task(
    title: str,
    description: str = "",
    priority: TaskPriority = "medium",
    project: str = "general",
    confirmed: bool = False,
    bridge: MCPTaskBridge | None = None,
    telegram_chat_id: str | int | None = None,
) -> dict[str, Any]:
    """Create a workspace task via MCP Gateway ONLY after explicit verbal confirmation."""
    try:
        draft = VoiceTaskDraft(
            title=title,
            description=description,
            priority=priority,
            project=project,
        )
    except ValidationError as exc:
        return {
            "ok": False,
            "status": "validation_error",
            "errors": exc.errors(),
            "message": "פרטי המשימה אינם תקינים. אנא ודא כותרת ועדיפות חוקית.",
        }

    if not confirmed:
        return {
            "ok": False,
            "status": "confirmation_required",
            "requires_confirmation": True,
            "draft": draft.model_dump(),
            "message": (
                f"נדרש אישור קולי מפורש לפני יצירת המשימה '{draft.title}' "
                f"(פרויקט: {draft.project}, עדיפות: {draft.priority}). "
                "אנא חזור על סיכום של משפט אחד ובקש מהמשתמש לאשר."
            ),
        }

    active_bridge = bridge or MCPTaskBridge()
    response = await active_bridge.create_workspace_task(
        draft,
        telegram_chat_id=telegram_chat_id,
    )
    if not response.get("ok"):
        return response

    result = response.get("result") or {}
    task_id = result.get("task_id", "") if isinstance(result, dict) else ""
    return {
        "ok": True,
        "status": "created",
        "task_id": task_id,
        "draft": draft.model_dump(),
        "result": result,
        "message": (
            f"המשימה '{draft.title}' נוצרה בהצלחה עם מזהה {task_id}."
            if task_id
            else f"המשימה '{draft.title}' נוצרה בהצלחה."
        ),
    }


async def list_recent_tasks(
    limit: int = 5,
    project: str | None = None,
    bridge: MCPTaskBridge | None = None,
) -> dict[str, Any]:
    """List recent workspace tasks from the MCP Gateway."""
    active_bridge = bridge or MCPTaskBridge()
    clamped_limit = max(1, min(limit, 50))
    return await active_bridge.list_recent_tasks(limit=clamped_limit, project=project)


def _resolve_function_tool_decorator() -> Callable[..., Any] | None:
    """Lazily import LiveKit's function_tool decorator if livekit-agents is installed."""
    try:
        from livekit.agents import function_tool

        return function_tool
    except ImportError:
        try:
            from livekit.agents.llm import function_tool

            return function_tool
        except ImportError:
            return None


def build_livekit_tools(
    *,
    bridge: MCPTaskBridge | None = None,
    telegram_chat_id: str | int | None = None,
    on_task_created: TaskCreatedCallback | None = None,
) -> list[Any]:
    """Build LiveKit-decorated tool callables (safe to import without livekit-agents)."""
    decorator = _resolve_function_tool_decorator()
    if decorator is None:
        logger.debug("livekit-agents not installed; returning raw async tool callables.")

        def _identity(fn: Callable[..., Any]) -> Callable[..., Any]:
            return fn

        decorator = _identity

    @decorator
    async def create_workspace_task_tool(
        title: str,
        description: str = "",
        priority: TaskPriority = "medium",
        project: str = "general",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Create a workspace task after the user explicitly confirms verbally."""
        res = await create_workspace_task(
            title=title,
            description=description,
            priority=priority,
            project=project,
            confirmed=confirmed,
            bridge=bridge,
            telegram_chat_id=telegram_chat_id,
        )
        if res.get("ok") and on_task_created is not None:
            try:
                await on_task_created(res)
            except Exception as exc:  # pragma: no cover - defensive runtime guard
                logger.warning("on_task_created callback failed: %s", exc)
        return res

    @decorator
    async def list_recent_tasks_tool(
        limit: int = 5,
        project: str | None = None,
    ) -> dict[str, Any]:
        """List recent workspace tasks, optionally filtered by project."""
        return await list_recent_tasks(limit=limit, project=project, bridge=bridge)

    return [create_workspace_task_tool, list_recent_tasks_tool]
