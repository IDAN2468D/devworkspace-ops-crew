"""Opt-in Windows TopMost shelter countdown overlay and all-clear restore (Phase 47)."""

from __future__ import annotations

import logging
import os
import sys
import threading
from typing import Any

from services.local_pc_bridge.focus_guard_router import DEFAULT_FOCUS_MANAGER

logger = logging.getLogger(__name__)


def _is_mock_platform() -> bool:
    live_os = os.environ.get("PC_SHELTER_LIVE_OS", "").strip().lower() in ("1", "true", "yes")
    return sys.platform != "win32" or bool(os.environ.get("PYTEST_CURRENT_TEST")) or not live_os


class ShelterOverlayManager:
    """Manages an optional Windows tkinter TopMost countdown window (safe no-op in CI/mock)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def show(self, *, title: str, message: str, seconds: int = 600, dry_run: bool = True) -> dict[str, Any]:
        if dry_run:
            return {"status": "executed", "dry_run": True, "mode": "dry_run", "detail": "would_open_topmost_overlay", "seconds": seconds}
        if _is_mock_platform():
            with self._lock:
                self._active = True
            return {"status": "executed", "dry_run": False, "mode": "mock", "detail": "overlay_opened_mock", "seconds": seconds}
        self.close(dry_run=False)
        self._stop_event = threading.Event()
        stop_ev = self._stop_event

        def _run_tk() -> None:
            try:
                import tkinter as tk  # noqa: PLC0415

                root = tk.Tk()
                root.title(title[:80])
                root.attributes("-topmost", True)
                root.configure(bg="#7f1d1d")
                lbl_msg = tk.Label(root, text=message[:160], fg="white", bg="#7f1d1d", font=("Arial", 14, "bold"), padx=20, pady=10)
                lbl_msg.pack()
                lbl_cd = tk.Label(root, text="", fg="#fef08a", bg="#7f1d1d", font=("Consolas", 28, "bold"), pady=10)
                lbl_cd.pack()
                rem = [max(1, int(seconds))]

                def _tick() -> None:
                    if stop_ev.is_set() or rem[0] <= 0:
                        root.destroy()
                        return
                    m, s = divmod(rem[0], 60)
                    lbl_cd.config(text=f"{m:02d}:{s:02d}")
                    rem[0] -= 1
                    root.after(1000, _tick)

                _tick()
                root.mainloop()
            except Exception as exc:
                logger.warning("Shelter TopMost overlay failed: %s", type(exc).__name__)
            finally:
                with self._lock:
                    self._active = False

        with self._lock:
            self._active = True
            self._thread = threading.Thread(target=_run_tk, daemon=True)
            self._thread.start()
        return {"status": "executed", "dry_run": False, "mode": "windows_tkinter", "detail": "overlay_started", "seconds": seconds}

    def close(self, *, dry_run: bool = False) -> dict[str, Any]:
        if dry_run:
            return {"status": "executed", "dry_run": True, "mode": "dry_run", "detail": "would_close_overlay"}
        with self._lock:
            was_active = self._active
            self._stop_event.set()
            self._active = False
        if _is_mock_platform():
            return {"status": "executed", "dry_run": False, "mode": "mock", "detail": "overlay_closed_mock", "was_active": was_active}
        return {"status": "executed", "dry_run": False, "mode": "windows_tkinter", "detail": "overlay_closed", "was_active": was_active}

    def is_active(self) -> bool:
        with self._lock:
            return self._active


DEFAULT_OVERLAY_MANAGER = ShelterOverlayManager()


def execute_unmute_media(dry_run: bool) -> dict[str, Any]:
    """Restore system media volume on all-clear (mocked safely in CI/non-Windows)."""
    if dry_run:
        return {"status": "executed", "dry_run": True, "mode": "dry_run", "detail": "would_unmute_system_media"}
    if _is_mock_platform():
        return {"status": "executed", "dry_run": False, "mode": "mock", "detail": "media_unmuted_mock"}
    try:
        import ctypes  # noqa: PLC0415

        vk_volume_mute, keyeventf_keyup = 0xAD, 0x0002
        ctypes.windll.user32.keybd_event(vk_volume_mute, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk_volume_mute, 0, keyeventf_keyup, 0)
        return {"status": "executed", "dry_run": False, "mode": "windows_native", "detail": "media_unmuted"}
    except Exception as exc:
        logger.warning("Shelter unmute_media failed: %s", exc)
        return {"status": "failed", "dry_run": False, "mode": "windows_native", "detail": str(exc)}


def execute_resume_focus(dry_run: bool) -> dict[str, Any]:
    """Resume a paused focus_guard session on all-clear."""
    if dry_run:
        cur = DEFAULT_FOCUS_MANAGER.status()
        return {"status": "executed", "dry_run": True, "mode": "dry_run", "detail": "would_resume_focus_guard", "focus_active": cur.active}
    resume_fn = getattr(DEFAULT_FOCUS_MANAGER, "resume", None)
    if callable(resume_fn):
        res = resume_fn()
        return {"status": "executed", "dry_run": False, "mode": "focus_manager", "detail": "focus_resumed" if isinstance(res, dict) and res.get("resumed") else "no_paused_focus"}
    return {"status": "skipped", "dry_run": False, "mode": "focus_manager", "detail": "resume_not_supported"}


__all__ = ["DEFAULT_OVERLAY_MANAGER", "ShelterOverlayManager", "execute_resume_focus", "execute_unmute_media"]
