"""Direct sub-second (zero-LLM) Gmail & Google Calendar by-day read endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.tools.google_read_helpers import (
    fetch_live_calendar_by_day,
    fetch_live_gmail_by_day,
)

router = APIRouter(prefix="/api/v1/ops", tags=["Google Direct Read"])


@router.get("/gmail/by-day")
def get_gmail_by_day(
    limit: int = Query(default=20, ge=1, le=50),
    query: str = Query(default="", max_length=300),
    days: int | None = Query(default=None, ge=1, le=365),
    include_read: bool = Query(default=True),
) -> dict[str, Any]:
    """Read Gmail messages directly via Google API (zero LLM hop) grouped by day."""
    settings = get_ops_settings()
    live = fetch_live_gmail_by_day(
        settings.google_user_token_path,
        limit=limit,
        query=query,
        days=days,
        include_read=include_read,
    )
    if live is None:
        raise HTTPException(status_code=502, detail="Unable to fetch live Gmail messages (check OAuth token).")
    return live


@router.get("/calendar/by-day")
def get_calendar_by_day(
    limit: int = Query(default=50, ge=1, le=50),
    days_ahead: int = Query(default=14, ge=0, le=365),
    days_back: int = Query(default=0, ge=0, le=365),
    start_date: str = Query(default="", max_length=64),
    end_date: str = Query(default="", max_length=64),
) -> dict[str, Any]:
    """Read Google Calendar events directly via Google API (zero LLM hop) grouped by day."""
    settings = get_ops_settings()
    live = fetch_live_calendar_by_day(
        settings.google_user_token_path,
        limit=limit,
        days_ahead=days_ahead,
        days_back=days_back,
        start_date=start_date,
        end_date=end_date,
    )
    if live is None:
        raise HTTPException(status_code=502, detail="Unable to fetch live Google Calendar events (check OAuth token).")
    return live
