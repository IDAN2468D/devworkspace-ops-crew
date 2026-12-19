"""Direct sub-second Gmail & Google Calendar read tools for the Voice Agent."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Annotated, Any

import httpx
from pydantic import Field

_DEFAULT_OPS_URL = "http://ops-agent-service:8004"


async def read_gmail_by_day_direct(
    *,
    limit: int = 20,
    query: str = "",
    days: int = 0,
    include_read: bool = True,
    ops_base_url: str | None = None,
) -> dict[str, Any]:
    """Call ops-agent-service /api/v1/ops/gmail/by-day directly (no LLM hop, <1s)."""
    base = (ops_base_url or os.getenv("OPS_AGENT_SERVICE_URL") or _DEFAULT_OPS_URL).rstrip("/")
    params: dict[str, Any] = {
        "limit": max(1, min(limit, 50)),
        "include_read": str(include_read).lower(),
    }
    if query.strip():
        params["query"] = query.strip()
    if days > 0:
        params["days"] = days
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{base}/api/v1/ops/gmail/by-day", params=params)
            resp.raise_for_status()
            return {"ok": True, **resp.json()}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "message": "לא הצלחתי לקרוא כרגע את המיילים מ-Gmail."}


async def read_calendar_by_day_direct(
    *,
    limit: int = 50,
    days_ahead: int = 14,
    days_back: int = 0,
    start_date: str = "",
    end_date: str = "",
    ops_base_url: str | None = None,
) -> dict[str, Any]:
    """Call ops-agent-service /api/v1/ops/calendar/by-day directly (no LLM hop, <1s)."""
    base = (ops_base_url or os.getenv("OPS_AGENT_SERVICE_URL") or _DEFAULT_OPS_URL).rstrip("/")
    params: dict[str, Any] = {
        "limit": max(1, min(limit, 50)),
        "days_ahead": max(0, min(days_ahead, 365)),
        "days_back": max(0, min(days_back, 365)),
    }
    if start_date.strip():
        params["start_date"] = start_date.strip()
    if end_date.strip():
        params["end_date"] = end_date.strip()
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{base}/api/v1/ops/calendar/by-day", params=params)
            resp.raise_for_status()
            return {"ok": True, **resp.json()}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "message": "לא הצלחתי לקרוא כרגע את יומן Google Calendar."}


def build_google_read_tools(decorator: Callable[..., Any]) -> list[Any]:
    """Build LiveKit-decorated direct Gmail & Google Calendar read tools."""

    @decorator
    async def read_gmail_emails_tool(
        limit: Annotated[int, Field(default=20)] = 20,
        query: Annotated[str, Field(default="")] = "",
        days: Annotated[int, Field(default=0)] = 0,
        include_read: Annotated[bool, Field(default=True)] = True,
    ) -> dict[str, Any]:
        """Read Gmail emails directly (fast, <1s) with optional days filter, query, and by-day grouping."""
        return await read_gmail_by_day_direct(
            limit=limit, query=query, days=days, include_read=include_read,
        )

    @decorator
    async def read_calendar_events_tool(
        limit: Annotated[int, Field(default=50)] = 50,
        days_ahead: Annotated[int, Field(default=14)] = 14,
        days_back: Annotated[int, Field(default=0)] = 0,
        start_date: Annotated[str, Field(default="")] = "",
        end_date: Annotated[str, Field(default="")] = "",
    ) -> dict[str, Any]:
        """Read Google Calendar events directly (fast, <1s) across day/date ranges grouped by day."""
        return await read_calendar_by_day_direct(
            limit=limit, days_ahead=days_ahead, days_back=days_back,
            start_date=start_date, end_date=end_date,
        )

    return [read_gmail_emails_tool, read_calendar_events_tool]
