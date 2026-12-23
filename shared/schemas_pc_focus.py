"""Phase 26 shared schemas for PC Focus Guard & Pomodoro sessions."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

FocusAction = Literal["start", "status", "stop"]


class FocusSessionRequest(BaseModel):
    """Request payload to start a bounded PC focus session."""

    duration_minutes: int = Field(default=25, ge=5, le=180)
    apps_to_close: list[str] = Field(default_factory=list, max_length=25)
    dry_run: bool = True
    mute_non_critical: bool = True
    role: str = "admin"
    tenant_id: str = "default"
    requested_by: str = "telegram_admin"


class FocusSessionState(BaseModel):
    """Current snapshot of an active or idle PC focus session."""

    ok: bool = True
    active: bool = False
    session_id: str = ""
    duration_minutes: int = 0
    started_at: datetime | None = None
    ends_at: datetime | None = None
    remaining_seconds: int = 0
    muted_non_critical: bool = False
    muted_count: int = 0
    dry_run: bool = True
    would_close: list[str] = Field(default_factory=list)
    closed_apps: list[str] = Field(default_factory=list)
    blocked_non_allowlisted: list[str] = Field(default_factory=list)
    tenant_id: str = "default"


class FocusSummary(BaseModel):
    """Sanitized audit summary published on pc.focus.session."""

    event_type: Literal["start", "stop"]
    session_id: str = ""
    duration_minutes: int = 0
    muted_count: int = 0
    dry_run: bool = True
    closed_count: int = 0
    blocked_count: int = 0
    tenant_id: str = "default"
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
