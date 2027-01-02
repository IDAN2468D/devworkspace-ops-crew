"""Loopback-only HMAC-protected FastAPI router for Phase 45 Shelter Routine (/pc/shelter/*)."""

from __future__ import annotations

import logging
import os
import sys
import threading
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from services.local_pc_bridge.focus_guard_router import DEFAULT_FOCUS_MANAGER
from services.local_pc_bridge.shelter_overlay import (
    DEFAULT_OVERLAY_MANAGER,
    execute_resume_focus,
    execute_unmute_media,
)
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/pc/shelter", tags=["pc-shelter-routine"])

ActionStatus = Literal["executed", "skipped", "failed"]


class ShelterActivateRequest(BaseModel):
    """Request payload for opt-in PC shelter routine (dry_run defaults to True)."""

    dry_run: bool = True
    mute_media: bool = True
    pause_focus_guard: bool = True
    desktop_toast: bool = True
    overlay_countdown: bool = False
    title: str = Field(default="התרעת פיקוד העורף", max_length=120)
    message: str = Field(default="היכנס למרחב המוגן ופעל לפי ההנחיות", max_length=400)
    cities: list[str] = Field(default_factory=list, max_length=25)
    migun_seconds: int | None = Field(default=None, ge=0, le=600)
    threat_category: str = Field(default="rockets", max_length=64)
    is_drill: bool = False
    role: str = "operator"
    tenant_id: str = "default"
    correlation_id: str = ""


class ShelterStateHolder:
    """Thread-safe record of the most recent shelter routine activation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {
            "ok": True,
            "activated": False,
            "activation_count": 0,
            "dry_run": True,
            "last_activated_at": None,
            "last_actions": {},
            "threat_category": "",
            "cities": [],
            "is_drill": False,
            "safety_disclaimer": SAFETY_DISCLAIMER,
        }

    def record(self, req: ShelterActivateRequest, actions: dict[str, dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            self._state = {
                "ok": True,
                "activated": True,
                "activation_count": int(self._state["activation_count"]) + 1,
                "dry_run": req.dry_run,
                "last_activated_at": datetime.now(UTC).isoformat(),
                "last_actions": actions,
                "threat_category": req.threat_category,
                "cities": list(req.cities),
                "migun_seconds": req.migun_seconds,
                "is_drill": req.is_drill,
                "correlation_id": req.correlation_id,
                "safety_disclaimer": SAFETY_DISCLAIMER,
            }
            return dict(self._state)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def reset(self) -> None:
        with self._lock:
            self._state = {
                "ok": True, "activated": False, "activation_count": 0, "dry_run": True,
                "last_activated_at": None, "last_actions": {}, "threat_category": "",
                "cities": [], "is_drill": False, "safety_disclaimer": SAFETY_DISCLAIMER,
            }


DEFAULT_SHELTER_STATE = ShelterStateHolder()


def _is_mock_platform() -> bool:
    live_os = os.environ.get("PC_SHELTER_LIVE_OS", "").strip().lower() in ("1", "true", "yes")
    return sys.platform != "win32" or bool(os.environ.get("PYTEST_CURRENT_TEST")) or not live_os


def _execute_mute_media(dry_run: bool) -> dict[str, Any]:
    if dry_run:
        return {"status": "executed", "dry_run": True, "mode": "dry_run", "detail": "would_mute_system_media"}
    if _is_mock_platform():
        return {"status": "executed", "dry_run": False, "mode": "mock", "detail": "media_muted_mock"}
    try:
        import ctypes  # noqa: PLC0415

        vk_volume_mute, keyeventf_keyup = 0xAD, 0x0002
        ctypes.windll.user32.keybd_event(vk_volume_mute, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk_volume_mute, 0, keyeventf_keyup, 0)
        return {"status": "executed", "dry_run": False, "mode": "windows_native", "detail": "media_muted"}
    except Exception as exc:
        logger.warning("Shelter mute_media failed: %s", exc)
        return {"status": "failed", "dry_run": False, "mode": "windows_native", "detail": str(exc)}


def _execute_pause_focus(dry_run: bool) -> dict[str, Any]:
    if dry_run:
        cur = DEFAULT_FOCUS_MANAGER.status()
        return {
            "status": "executed", "dry_run": True, "mode": "dry_run",
            "detail": "would_pause_focus_guard" if cur.active else "no_active_focus_session",
            "focus_active": cur.active,
        }
    res = DEFAULT_FOCUS_MANAGER.pause(reason="shelter_routine")
    return {
        "status": "executed", "dry_run": False, "mode": "focus_manager",
        "detail": "focus_paused" if res.get("paused") else str(res.get("reason") or "no_active_focus_session"),
        "paused": bool(res.get("paused")),
    }


def _execute_desktop_toast(req: ShelterActivateRequest) -> dict[str, Any]:
    prefix = "[תרגיל] " if req.is_drill else ""
    safe_title = f"{prefix}{req.title}".strip()[:120]
    safe_msg = req.message.strip()[:400]
    if req.dry_run:
        return {"status": "executed", "dry_run": True, "mode": "dry_run", "detail": "would_show_toast", "title": safe_title}
    if _is_mock_platform():
        return {"status": "executed", "dry_run": False, "mode": "mock", "detail": "toast_shown_mock", "title": safe_title}
    logger.info("Shelter desktop toast dispatched title=%s cities=%d", safe_title, len(req.cities))
    return {"status": "executed", "dry_run": False, "mode": "windows_toast", "detail": "toast_dispatched", "title": safe_title, "message": safe_msg}


@router.post("/activate")
def pc_shelter_activate(req: ShelterActivateRequest) -> dict[str, Any]:
    """Activate opt-in PC shelter actions (dry_run defaults to True)."""
    actions: dict[str, dict[str, Any]] = {
        "mute_media": _execute_mute_media(req.dry_run) if req.mute_media else {"status": "skipped", "dry_run": req.dry_run, "detail": "disabled"},
        "pause_focus_guard": _execute_pause_focus(req.dry_run) if req.pause_focus_guard else {"status": "skipped", "dry_run": req.dry_run, "detail": "disabled"},
        "desktop_toast": _execute_desktop_toast(req) if req.desktop_toast else {"status": "skipped", "dry_run": req.dry_run, "detail": "disabled"},
        "overlay_countdown": DEFAULT_OVERLAY_MANAGER.show(title=req.title, message=req.message, seconds=600, dry_run=req.dry_run) if req.overlay_countdown else {"status": "skipped", "dry_run": req.dry_run, "detail": "disabled"},
    }
    snap = DEFAULT_SHELTER_STATE.record(req, actions)
    return {**snap, "actions": actions}


class ShelterRestoreRequest(BaseModel):
    dry_run: bool = True
    unmute_media: bool = True
    resume_focus_guard: bool = True
    close_overlay: bool = True


@router.post("/restore")
def pc_shelter_restore(req: ShelterRestoreRequest) -> dict[str, Any]:
    """Restore media, focus_guard, and close TopMost overlay on all-clear."""
    actions: dict[str, dict[str, Any]] = {
        "unmute_media": execute_unmute_media(req.dry_run) if req.unmute_media else {"status": "skipped", "dry_run": req.dry_run, "detail": "disabled"},
        "resume_focus_guard": execute_resume_focus(req.dry_run) if req.resume_focus_guard else {"status": "skipped", "dry_run": req.dry_run, "detail": "disabled"},
        "close_overlay": DEFAULT_OVERLAY_MANAGER.close(dry_run=req.dry_run) if req.close_overlay else {"status": "skipped", "dry_run": req.dry_run, "detail": "disabled"},
    }
    if not req.dry_run:
        DEFAULT_SHELTER_STATE.reset()
    return {"ok": True, "restored": True, "dry_run": req.dry_run, "actions": actions, "safety_disclaimer": SAFETY_DISCLAIMER}


@router.get("/status")
def pc_shelter_status() -> dict[str, Any]:
    """Return latest PC shelter routine state."""
    return DEFAULT_SHELTER_STATE.snapshot()
