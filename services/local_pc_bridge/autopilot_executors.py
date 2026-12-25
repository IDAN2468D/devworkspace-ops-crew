"""Phase 36 staged desktop autopilot executor (dry_run=True & Hard Deny per step)."""

from __future__ import annotations

import base64
import ctypes
import os
import sys
import time
from collections.abc import Callable, Sequence
from typing import Any

from services.local_pc_bridge import gui_executors as _gui
from services.local_pc_bridge.config import PCBridgeSettings, get_pc_bridge_settings
from services.local_pc_bridge.gui_guard import (
    bound_resolution,
    check_hard_deny_window,
    redact_screen_pii,
    validate_gui_window,
)
from services.local_pc_bridge.security_guard import KillSwitchState
from shared.schemas_phase36_autopilot import (
    AUTOPILOT_ALLOWED_ACTIONS,
    AUTOPILOT_DENIED_HOTKEYS,
    AUTOPILOT_MAX_STEPS,
    AUTOPILOT_MIN_STEPS,
    AutopilotRunRequest,
    AutopilotRunResult,
    AutopilotStep,
    validate_hotkey,
)

try:
    import pyautogui as _pyautogui  # type: ignore[import-untyped]
except Exception:
    _pyautogui = None
try:
    import win32gui as _win32gui  # type: ignore[import-untyped]
except Exception:
    _win32gui = None


class AutopilotAbortedError(PermissionError):
    """Raised when execution halts mid-plan due to a window policy violation."""

    def __init__(self, message: str, *, result: AutopilotRunResult | None = None) -> None:
        super().__init__(message)
        self.status = "aborted"
        self.result = result


def is_live_autopilot_enabled() -> bool:
    """Return True only when PC_AUTOPILOT_LIVE_ENABLED is explicitly enabled."""
    return os.getenv("PC_AUTOPILOT_LIVE_ENABLED", "false").strip().lower() in ("1", "true", "yes")


def get_foreground_window_title() -> str:
    """Return active foreground window title via win32gui/GetForegroundWindow."""
    if sys.platform != "win32":
        return ""
    if _win32gui is not None:
        try:
            hwnd = _win32gui.GetForegroundWindow()
            return str(_win32gui.GetWindowText(hwnd) or "").strip() if hwnd else ""
        except Exception:
            return ""
    return _gui._get_active_window_title()


_ORIG_GET_FOREGROUND = get_foreground_window_title


def validate_autopilot_hotkey(keys: Sequence[str] | str) -> str:
    """Validate hotkey list/string against deny-list and safe allowlist."""
    parts = [p.strip() for p in (keys.split("+") if isinstance(keys, str) else (str(k) for k in keys)) if p.strip()]
    if not parts:
        raise ValueError("Hotkey cannot be empty.")
    combo_low = "+".join(p.lower() for p in parts)
    if combo_low in AUTOPILOT_DENIED_HOTKEYS:
        raise ValueError(f"Unsafe hotkey denied: {combo_low}")
    return validate_hotkey(parts)


def clamp_coordinates(x: int | None, y: int | None, max_w: int = 1280, max_h: int = 720) -> tuple[int, int]:
    """Clamp desktop pointer coordinates strictly within screen bounds."""
    return max(0, min(int(x or 0), max(1, max_w) - 1)), max(0, min(int(y or 0), max(1, max_h) - 1))


def _check_window(title: str, allowed: Sequence[str], label: str) -> tuple[bool, str]:
    denied = check_hard_deny_window(title)
    if denied is not None:
        return False, f"{label}:hard_deny:{denied}"
    ok, reason = validate_gui_window(title, allowed)
    return (True, "ok") if ok else (False, f"{label}:{reason}")


def _capture_step_screenshot(max_w: int, max_h: int, *, live_mode: bool, verify: bool, screenshot_fn: Callable[[int, int], Any] | None = None) -> tuple[str | None, bool]:
    if not verify:
        return None, False
    b64 = ((r[0] if isinstance(r, tuple) else r) if isinstance((r := screenshot_fn(max_w, max_h)), (tuple, str)) else None) if screenshot_fn is not None else (_gui._grab_live_screen_jpeg(max_w, max_h, max_bytes=_gui.MAX_SCREENSHOT_BYTES)[0] if live_mode else None)
    if not b64:
        return None, False
    try:
        return (None, True) if len(base64.b64decode(b64, validate=False)) > _gui.MAX_SCREENSHOT_BYTES else (b64, False)
    except Exception:
        return None, True


def _safe_click_xy(x: int, y: int) -> tuple[int, int]:
    if sys.platform == "win32" and (hwnd := ctypes.windll.user32.GetForegroundWindow()):  # type: ignore[attr-defined]
        r = (ctypes.c_long * 4)()
        if ctypes.windll.user32.GetWindowRect(hwnd, r) and not (r[0] + 20 <= x <= r[2] - 20 and r[1] + 60 <= y <= r[3] - 20):  # type: ignore[attr-defined]
            return (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
    return x, y


def _emit_live_input(action: str, detail: dict[str, Any]) -> None:
    if action == "focus_window":
        win = str(detail.get("target_window") or detail.get("window") or "")
        if not _gui.focus_window_win32(win):
            raise PermissionError(f"Target window '{win}' not found or could not be focused.")
        time.sleep(0.15)
        return
    if _pyautogui is None:
        raise RuntimeError("pyautogui is not installed; live autopilot execution unavailable.")
    if action in ("click", "double_click"):
        cx, cy = _safe_click_xy(int(detail["x"]), int(detail["y"]))
        (_pyautogui.doubleClick if action == "double_click" else _pyautogui.click)(x=cx, y=cy)
    elif action == "type_text":
        _pyautogui.write(str(detail.get("text") or ""), interval=0.01)
    elif action == "hotkey":
        _pyautogui.hotkey(*str(detail["hotkey"]).split("+"))
    elif action == "scroll":
        _pyautogui.scroll(int(detail.get("scroll_amount") or 0))
    elif action == "wait":
        time.sleep(min(int(detail.get("wait_ms") or 0), 10000) / 1000.0)


def _validate_step(step: AutopilotStep) -> str | None:
    if step.action not in AUTOPILOT_ALLOWED_ACTIONS:
        raise ValueError(f"Unsupported autopilot action: {step.action}")
    return validate_autopilot_hotkey(step.keys or "") if step.action == "hotkey" else None


def _abort(req: AutopilotRunRequest, results: list[dict[str, Any]], step_no: int, reason: str, live: bool, win: str) -> AutopilotAbortedError:
    res = AutopilotRunResult(plan_id=req.plan_id, tenant_id=req.tenant_id, status="aborted", mode="live" if live else "dry_run", executed=live and bool(results), steps_total=len(req.steps), steps_completed=len(results), step_results=results, aborted_step=step_no, blocked_reason=reason, ledger_signature=req.ledger_signature)
    return AutopilotAbortedError(f"Autopilot aborted at step {step_no} ({reason}) for window '{win}'.", result=res)


def run_autopilot_plan(
    req: AutopilotRunRequest, cfg: PCBridgeSettings | None = None, *,
    kill_switch: KillSwitchState | None = None, active_window_fn: Callable[[], str] | None = None,
    screenshot_fn: Callable[[int, int], Any] | None = None, input_fn: Callable[[str, dict[str, Any]], None] | None = None,
) -> AutopilotRunResult:
    """Execute a bounded autopilot plan with per-step Kill Switch and Hard Deny guards."""
    settings = cfg or get_pc_bridge_settings()
    if not (AUTOPILOT_MIN_STEPS <= len(req.steps) <= AUTOPILOT_MAX_STEPS):
        raise ValueError(f"Plan must contain {AUTOPILOT_MIN_STEPS}..{AUTOPILOT_MAX_STEPS} steps.")
    hotkeys = [_validate_step(s) for s in req.steps]
    allowed = settings.parsed_allowed_gui_windows()
    max_w, max_h = bound_resolution(req.max_width, req.max_height, max_width=settings.pc_gui_max_width, max_height=settings.pc_gui_max_height)
    live = (not req.dry_run) and is_live_autopilot_enabled() and (not settings.pc_gui_offline_mock)
    emitter = input_fn or _emit_live_input
    results: list[dict[str, Any]] = []
    last_shot: str | None = None
    for idx, (step, hotkey) in enumerate(zip(req.steps, hotkeys, strict=True), start=1):
        if kill_switch is not None and kill_switch.killed:
            raise RuntimeError("Local PC Bridge locked by Kill Switch.")
        raw_active = active_window_fn() if active_window_fn is not None else (get_foreground_window_title() if live or get_foreground_window_title is not _ORIG_GET_FOREGROUND else "")
        active_title, target_win = (raw_active or "").strip(), (step.target_window or req.target_window or "").strip()
        if step.action == "focus_window" and target_win:
            if active_title and (denied := check_hard_deny_window(active_title)) is not None:
                raise _abort(req, results, idx, f"active_window:hard_deny:{denied}", live, redact_screen_pii(active_title)[0])
            ok, reason = _check_window(target_win, allowed, "target_window")
            if not ok:
                raise _abort(req, results, idx, reason, live, redact_screen_pii(target_win)[0])
        else:
            for label, title in (("active_window", active_title), ("target_window", target_win)):
                if title:
                    ok, reason = _check_window(title, allowed, label)
                    if not ok:
                        raise _abort(req, results, idx, reason, live, redact_screen_pii(title)[0])
        if live and not active_title and not target_win:
            raise _abort(req, results, idx, "active_window:empty_window_title", live, "")
        cx, cy = clamp_coordinates(step.x, step.y, max_w, max_h)
        safe_text, entities = redact_screen_pii(step.text or "")
        safe_target, win_entities = redact_screen_pii(target_win if step.action == "focus_window" and target_win else (active_title or target_win))
        detail: dict[str, Any] = {"step_index": idx, "action": step.action, "window": safe_target, "x": cx, "y": cy, "hotkey": hotkey, "scroll_amount": step.scroll_amount, "wait_ms": step.wait_ms, "text_preview": safe_text, "pii_masked": sorted(set(entities + win_entities)), "status": "executed" if live else "dry_run"}
        if live:
            emitter(step.action, {**detail, "text": step.text or "", "target_window": target_win})
        shot_b64, capped = _capture_step_screenshot(max_w, max_h, live_mode=live, verify=req.verify_screenshot, screenshot_fn=screenshot_fn)
        last_shot = shot_b64 or last_shot
        if capped:
            detail["screenshot_capped"] = True
        results.append(detail)

    return AutopilotRunResult(plan_id=req.plan_id, tenant_id=req.tenant_id, status="executed" if live else "dry_run", mode="live" if live else "dry_run", executed=live, steps_total=len(req.steps), steps_completed=len(results), step_results=results, verification_screenshot_b64=last_shot, ledger_signature=req.ledger_signature)
