"""Voice agent tool functions and guarded LiveKit function_tool wrappers."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from pydantic import Field, ValidationError

from services.voice_agent.mcp_bridge import MCPTaskBridge
from services.voice_agent.schemas import TaskPriority, VoiceTaskDraft
from services.voice_agent.tools_google import build_google_read_tools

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


async def run_personal_or_ops_request(
    prompt: str,
    is_mutating: bool = False,
    confirmed: bool = False,
    bridge: MCPTaskBridge | None = None,
    telegram_chat_id: str | int | None = None,
) -> dict[str, Any]:
    """Delegate Gmail, Calendar, Weather, Personal, or Ops queries to invoke_ops_crew."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        return {"ok": False, "status": "validation_error", "message": "נא לציין מה תרצה שאבדוק או אבצע."}
    if is_mutating and not confirmed:
        return {
            "ok": False,
            "status": "confirmation_required",
            "requires_confirmation": True,
            "message": "נדרש אישור קולי מפורש לפני שליחת מייל או שינוי ביומן/מערכת. אנא בקש אישור מהמשתמש.",
        }
    active_bridge = bridge or MCPTaskBridge()
    session_id = f"voice-{telegram_chat_id}" if telegram_chat_id is not None else "voice-session"
    return await active_bridge.invoke_ops_crew(clean_prompt, mode="fast", session_id=session_id)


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
        description: Annotated[str, Field(default="")] = "",
        priority: Annotated[TaskPriority, Field(default="medium")] = "medium",
        project: Annotated[str, Field(default="general")] = "general",
        confirmed: Annotated[bool, Field(default=False)] = False,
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
        limit: Annotated[int, Field(default=5)] = 5,
        project: Annotated[str, Field(default="")] = "",
    ) -> dict[str, Any]:
        """List recent workspace tasks, optionally filtered by project."""
        return await list_recent_tasks(limit=limit, project=project or None, bridge=bridge)

    @decorator
    async def run_personal_or_ops_request_tool(
        prompt: str,
        is_mutating: Annotated[bool, Field(default=False)] = False,
        confirmed: Annotated[bool, Field(default=False)] = False,
    ) -> dict[str, Any]:
        """Run Gmail (read/search/send), Google Calendar, Weather, Personal, or DevOps requests."""
        return await run_personal_or_ops_request(
            prompt=prompt,
            is_mutating=is_mutating,
            confirmed=confirmed,
            bridge=bridge,
            telegram_chat_id=telegram_chat_id,
        )

    return [
        create_workspace_task_tool,
        list_recent_tasks_tool,
        *build_google_read_tools(decorator),
        run_personal_or_ops_request_tool,
    ]
