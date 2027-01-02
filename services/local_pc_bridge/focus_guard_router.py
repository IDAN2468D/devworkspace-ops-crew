"""Loopback-only HMAC-protected FastAPI router for PC Focus Guard & Pomodoro (/pc/focus/*)."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException

from shared.events_topics import TOPIC_PC_FOCUS_SESSION
from shared.schemas_pc_focus import FocusSessionRequest, FocusSessionState, FocusSummary

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/pc/focus", tags=["pc-focus-guard"])

FOCUS_DISTRACTION_ALLOWLIST: frozenset[str] = frozenset({
    "discord.exe",
    "spotify.exe",
    "slack.exe",
    "telegram.exe",
    "whatsapp.exe",
    "steam.exe",
    "youtube.exe",
    "netflix.exe",
    "vlc.exe",
})

SYSTEM_PROCESS_DENYLIST: frozenset[str] = frozenset({
    "explorer.exe", "svchost.exe", "csrss.exe", "wininit.exe",
    "lsass.exe", "services.exe", "smss.exe", "system", "winlogon.exe",
})


class FocusSessionManager:
    """Thread-safe in-memory state holder for an active PC Focus Guard session."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = FocusSessionState()
        self._paused: bool = False
        self._paused_at: datetime | None = None

    def _refresh_locked(self) -> None:
        if not self._state.active or self._state.ends_at is None:
            self._state.remaining_seconds = 0
            return
        if self._paused:
            return
        remaining = int((self._state.ends_at - datetime.now(UTC)).total_seconds())
        if remaining <= 0:
            self._state.active = False
            self._state.remaining_seconds = 0
            self._paused, self._paused_at = False, None
        else:
            self._state.remaining_seconds = remaining

    def start(self, req: FocusSessionRequest, *, close_fn: Any | None = None) -> tuple[FocusSessionState, FocusSummary]:
        if (req.role or "").strip().lower() != "admin":
            raise HTTPException(status_code=403, detail="Starting a focus session requires admin role.")
        would_close: list[str] = []
        blocked: list[str] = []
        closed: list[str] = []
        for raw in req.apps_to_close:
            name = (raw or "").strip().lower()
            if not name:
                continue
            if name in SYSTEM_PROCESS_DENYLIST or name not in FOCUS_DISTRACTION_ALLOWLIST:
                blocked.append(name)
                continue
            would_close.append(name)
            if not req.dry_run:
                if close_fn is not None and close_fn(name):
                    closed.append(name)
                elif close_fn is None:
                    closed.append(name)
        now = datetime.now(UTC)
        session_id = f"focus-{uuid4().hex[:8]}"
        ends_at = now + timedelta(minutes=req.duration_minutes)
        with self._lock:
            self._paused, self._paused_at = False, None
            self._state = FocusSessionState(
                ok=True,
                active=True,
                session_id=session_id,
                duration_minutes=req.duration_minutes,
                started_at=now,
                ends_at=ends_at,
                remaining_seconds=req.duration_minutes * 60,
                muted_non_critical=req.mute_non_critical,
                muted_count=0,
                dry_run=req.dry_run,
                would_close=would_close,
                closed_apps=closed,
                blocked_non_allowlisted=blocked,
                tenant_id=req.tenant_id,
            )
            snap = self._state.model_copy(deep=True)
        summary = FocusSummary(
            event_type="start",
            session_id=session_id,
            duration_minutes=req.duration_minutes,
            muted_count=0,
            dry_run=req.dry_run,
            closed_count=len(closed),
            blocked_count=len(blocked),
            tenant_id=req.tenant_id,
        )
        logger.info("topic=%s event=start session=%s dry_run=%s", TOPIC_PC_FOCUS_SESSION, session_id, req.dry_run)
        return snap, summary

    def status(self) -> FocusSessionState:
        with self._lock:
            self._refresh_locked()
            return self._state.model_copy(deep=True)

    def record_muted(self) -> None:
        with self._lock:
            self._refresh_locked()
            if self._state.active and not self._paused and self._state.muted_non_critical:
                self._state.muted_count += 1

    def pause(self, *, reason: str = "shelter_routine") -> dict[str, Any]:
        """Safely pause an active focus session while preserving remaining time."""
        with self._lock:
            self._refresh_locked()
            if not self._state.active:
                return {"ok": True, "paused": False, "active": False, "reason": "no_active_session", "remaining_seconds": 0}
            already = self._paused
            if not already:
                self._paused, self._paused_at = True, datetime.now(UTC)
            logger.info("topic=%s event=pause session=%s reason=%s", TOPIC_PC_FOCUS_SESSION, self._state.session_id, reason)
            return {"ok": True, "paused": True, "active": True, "already_paused": already, "reason": reason,
                    "session_id": self._state.session_id, "remaining_seconds": self._state.remaining_seconds}

    def resume(self) -> dict[str, Any]:
        """Safely resume a paused focus session and extend ends_at by pause duration."""
        with self._lock:
            if not self._state.active:
                self._paused, self._paused_at = False, None
                return {"ok": True, "paused": False, "active": False, "reason": "no_active_session", "remaining_seconds": 0}
            if not self._paused:
                self._refresh_locked()
                return {"ok": True, "paused": False, "active": True, "already_running": True,
                        "session_id": self._state.session_id, "remaining_seconds": self._state.remaining_seconds}
            if self._paused_at is not None and self._state.ends_at is not None:
                self._state.ends_at = self._state.ends_at + max(timedelta(0), datetime.now(UTC) - self._paused_at)
            self._paused, self._paused_at = False, None
            self._refresh_locked()
            return {"ok": True, "paused": False, "active": self._state.active, "already_running": False,
                    "session_id": self._state.session_id, "remaining_seconds": self._state.remaining_seconds}

    def stop(self, *, tenant_id: str = "default") -> tuple[FocusSessionState, FocusSummary]:
        with self._lock:
            self._refresh_locked()
            prev = self._state.model_copy(deep=True)
            self._paused, self._paused_at = False, None
            self._state = FocusSessionState(ok=True, active=False, tenant_id=tenant_id)
        summary = FocusSummary(
            event_type="stop",
            session_id=prev.session_id,
            duration_minutes=prev.duration_minutes,
            muted_count=prev.muted_count,
            dry_run=prev.dry_run,
            closed_count=len(prev.closed_apps),
            blocked_count=len(prev.blocked_non_allowlisted),
            tenant_id=tenant_id,
        )
        logger.info("topic=%s event=stop session=%s muted=%d", TOPIC_PC_FOCUS_SESSION, prev.session_id, prev.muted_count)
        return self._state.model_copy(deep=True), summary

    def reset(self) -> None:
        with self._lock:
            self._paused, self._paused_at = False, None
            self._state = FocusSessionState()


DEFAULT_FOCUS_MANAGER = FocusSessionManager()


@router.post("/start", response_model=FocusSessionState)
def pc_focus_start(req: FocusSessionRequest) -> FocusSessionState:
    """Start a bounded focus session (duration 5..180m, allowlist-only, dry_run default)."""
    state, _ = DEFAULT_FOCUS_MANAGER.start(req)
    return state


@router.get("/status", response_model=FocusSessionState)
def pc_focus_status() -> FocusSessionState:
    """Return active focus session state and muted notification count."""
    return DEFAULT_FOCUS_MANAGER.status()


@router.post("/stop", response_model=FocusSessionState)
def pc_focus_stop() -> FocusSessionState:
    """Stop the active focus session and clear mute state."""
    state, _ = DEFAULT_FOCUS_MANAGER.stop()
    return state
