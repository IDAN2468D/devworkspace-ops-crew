"""Phase 36/37 staged desktop autopilot executor (dry_run, Vision V2, Hard Deny per step)."""

from __future__ import annotations

import base64
import os
import sys
import time
from collections.abc import Callable, Sequence
from typing import Any

from services.local_pc_bridge import autopilot_actions_v2 as _v2
from services.local_pc_bridge import gui_executors as _gui
from services.local_pc_bridge import gui_guard as _gg
from services.local_pc_bridge import vision_locator as _vis
from services.local_pc_bridge.config import PCBridgeSettings, get_pc_bridge_settings
from services.local_pc_bridge.security_guard import KillSwitchState
from shared import schemas_phase36_autopilot as _sc

try:
    import pyautogui as _pyautogui  # type: ignore[import-untyped]
except Exception:
    _pyautogui = None
try:
    import win32gui as _win32gui  # type: ignore[import-untyped]
except Exception:
    _win32gui = None

_FnWin = Callable[[], str] | None

class AutopilotAbortedError(PermissionError):
    """Raised when execution halts mid-plan due to a window policy violation."""
    def __init__(self, message: str, *, result: _sc.AutopilotRunResult | None = None) -> None:
        super().__init__(message)
        self.status, self.result = "aborted", result
def is_live_autopilot_enabled() -> bool:
    return os.getenv("PC_AUTOPILOT_LIVE_ENABLED", "false").strip().lower() in ("1", "true", "yes")
def get_foreground_window_title() -> str:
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
    parts = [p.strip() for p in (keys.split("+") if isinstance(keys, str) else (str(k) for k in keys)) if p.strip()]
    if not parts:
        raise ValueError("Hotkey cannot be empty.")
    if (combo_low := "+".join(p.lower() for p in parts)) in _sc.AUTOPILOT_DENIED_HOTKEYS:
        raise ValueError(f"Unsafe hotkey denied: {combo_low}")
    return _sc.validate_hotkey(parts)
def clamp_coordinates(x: int | None, y: int | None, max_w: int = 1280, max_h: int = 720) -> tuple[int, int]:
    return max(0, min(int(x or 0), max(1, max_w) - 1)), max(0, min(int(y or 0), max(1, max_h) - 1))

def _check_window(title: str, allowed: Sequence[str], label: str) -> tuple[bool, str]:
    if (denied := _gg.check_hard_deny_window(title)) is not None:
        return False, f"{label}:hard_deny:{denied}"
    ok, reason = _gg.validate_gui_window(title, allowed)
    return (True, "ok") if ok else (False, f"{label}:{reason}")
def _get_active(live: bool, fn: _FnWin) -> str:
    return (fn() or "").strip() if fn is not None else ((get_foreground_window_title() or "").strip() if (live or get_foreground_window_title is not _ORIG_GET_FOREGROUND) else "")
def _capture_step_screenshot(max_w: int, max_h: int, *, live_mode: bool, verify: bool, screenshot_fn: Callable[[int, int], Any] | None = None) -> tuple[str | None, bool]:
    if not verify:
        return None, False
    try:
        if screenshot_fn is not None:
            r = screenshot_fn(max_w, max_h)
            b64 = (r[0] if isinstance(r, tuple) else r) if isinstance(r, (tuple, str)) else None
        else:
            b64 = _gui._grab_live_screen_jpeg(max_w, max_h, max_bytes=_gui.MAX_SCREENSHOT_BYTES)[0] if live_mode else None
    except Exception:
        return None, True  # capture unavailable (e.g. headless); live vision guard is in _locate_vision
    if not b64:
        return None, False
    try:
        return (None, True) if len(base64.b64decode(b64, validate=False)) > _gui.MAX_SCREENSHOT_BYTES else (b64, False)
    except Exception:
        return None, True
def _locate_vision(step: _sc.AutopilotStep, shot_b64: str, max_w: int, max_h: int, bounds: tuple[int, int, int, int] | None, live: bool, locator_fn: Callable[..., tuple[int, int, float]] | None) -> tuple[int, int, float]:
    desc = step.target_description or ""
    if live and locator_fn is None and not shot_b64:
        raise _vis.VisionConfidenceError("VISION_LOW_CONFIDENCE: screenshot unavailable", confidence=0.0, target_description=desc)
    rx, ry, conf = locator_fn(shot_b64, desc) if locator_fn is not None else _vis.locate_ui_target(shot_b64, desc, offline_mock=None if live else True, width=max_w, height=max_h)
    if (conf_f := float(conf)) < _vis.VISION_CONFIDENCE_THRESHOLD:
        raise _vis.VisionConfidenceError(f"VISION_LOW_CONFIDENCE: {conf_f:.2f}", confidence=conf_f, target_description=desc)
    cx, cy = _v2.clamp_to_bounds(int(rx), int(ry), bounds, max_w=max_w, max_h=max_h)
    return cx, cy, round(conf_f, 4)

def _emit_live_input(action: str, detail: dict[str, Any], *, unicode_type_fn: Callable[[str], None] | None = None, url_opener_fn: Callable[[str], Any] | None = None) -> None:
    if action == "focus_window":
        win = str(detail.get("target_window") or detail.get("window") or "")
        if not _gg.ensure_window_focused(win, _gui.focus_window_win32, detail.get("allowed_apps")):
            raise PermissionError(f"Target window '{win}' not found or could not be focused.")
        return time.sleep(0.15)
    if action == "open_url":
        url_opener_fn(str(detail["url"])) if url_opener_fn is not None else _v2.emit_open_url(str(detail["url"]), resolve_dns=True)
        return
    text = str(detail.get("text") or "")
    if action == "type_text" and any(ord(ch) > 127 for ch in text):
        return (unicode_type_fn or _v2.emit_unicode_text)(text)
    if _pyautogui is None:
        raise RuntimeError("pyautogui is not installed; live autopilot execution unavailable.")
    bounds = detail.get("bounds")
    if action == "right_click":
        _v2.emit_right_click(int(detail["x"]), int(detail["y"]), bounds=bounds, pyautogui_mod=_pyautogui)
    elif action == "drag":
        _v2.emit_drag(int(detail["x"]), int(detail["y"]), int(detail["end_x"]), int(detail["end_y"]), bounds=bounds, pyautogui_mod=_pyautogui)
    elif action in ("click", "double_click", "vision_click"):
        cx, cy = _v2.clamp_to_bounds(int(detail["x"]), int(detail["y"]), bounds)
        (_pyautogui.doubleClick if action == "double_click" else _pyautogui.click)(x=cx, y=cy)
    elif action == "type_text":
        _pyautogui.write(text, interval=0.01)
    elif action == "hotkey":
        _pyautogui.hotkey(*str(detail["hotkey"]).split("+"))
    elif action == "scroll":
        _pyautogui.scroll(int(detail.get("scroll_amount") or 0))
    elif action == "wait":
        time.sleep(min(int(detail.get("wait_ms") or 0), 10000) / 1000.0)

def _abort(req: _sc.AutopilotRunRequest, results: list[dict[str, Any]], step_no: int, reason: str, live: bool, win: str) -> AutopilotAbortedError:
    res = _sc.AutopilotRunResult(plan_id=req.plan_id, tenant_id=req.tenant_id, status="aborted", mode="live" if live else "dry_run", executed=live and bool(results), steps_total=len(req.steps), steps_completed=len(results), step_results=results, aborted_step=step_no, blocked_reason=reason, ledger_signature=req.ledger_signature)
    return AutopilotAbortedError(f"Autopilot aborted at step {step_no} ({reason}) for window '{win}'.", result=res)
def _check_kill(ks: KillSwitchState | None) -> None:
    if ks is not None and ks.killed:
        raise RuntimeError("Local PC Bridge locked by Kill Switch.")
def _assert_pre_window(req: _sc.AutopilotRunRequest, results: list[dict[str, Any]], idx: int, step: _sc.AutopilotStep, active: str, target: str, allowed: Sequence[str], live: bool) -> None:
    if step.action == "focus_window" and target:
        if active and (denied := _gg.check_hard_deny_window(active)) is not None:
            raise _abort(req, results, idx, f"active_window:hard_deny:{denied}", live, _gg.redact_screen_pii(active)[0])
        if not (chk := _check_window(target, allowed, "target_window"))[0]:
            raise _abort(req, results, idx, chk[1], live, _gg.redact_screen_pii(target)[0])
    else:
        for label, title in (("active_window", active), ("target_window", target)):
            if title and not (chk := _check_window(title, allowed, label))[0]:
                raise _abort(req, results, idx, chk[1], live, _gg.redact_screen_pii(title)[0])
    if live and not active and not target:
        raise _abort(req, results, idx, "active_window:empty_window_title", live, "")

def run_autopilot_plan(
    req: _sc.AutopilotRunRequest, cfg: PCBridgeSettings | None = None, *, kill_switch: KillSwitchState | None = None,
    active_window_fn: _FnWin = None, screenshot_fn: Callable[[int, int], Any] | None = None,
    input_fn: Callable[[str, dict[str, Any]], None] | None = None, locator_fn: Callable[..., tuple[int, int, float]] | None = None,
    url_opener_fn: Callable[[str], Any] | None = None, unicode_type_fn: Callable[[str], None] | None = None,
) -> _sc.AutopilotRunResult:
    """Execute a bounded Observe-Act-Verify autopilot plan with per-step security guards."""
    settings = cfg or get_pc_bridge_settings()
    if not (_sc.AUTOPILOT_MIN_STEPS <= len(req.steps) <= _sc.AUTOPILOT_MAX_STEPS):
        raise ValueError(f"Plan must contain {_sc.AUTOPILOT_MIN_STEPS}..{_sc.AUTOPILOT_MAX_STEPS} steps.")
    hotkeys = [validate_autopilot_hotkey(s.keys or "") if s.action == "hotkey" else (None if s.action in _sc.AUTOPILOT_ALLOWED_ACTIONS else (_ for _ in ()).throw(ValueError(f"Unsupported autopilot action: {s.action}"))) for s in req.steps]
    allowed = settings.parsed_allowed_gui_windows()
    max_w, max_h = _gg.bound_resolution(req.max_width, req.max_height, max_width=settings.pc_gui_max_width, max_height=settings.pc_gui_max_height)
    live = (not req.dry_run) and is_live_autopilot_enabled() and (not settings.pc_gui_offline_mock)
    max_retries, deadline = min(1, max(0, int(getattr(req, "max_retries_per_step", 1)))), time.monotonic() + min(30.0, float(getattr(req, "timeout_seconds", 30.0)))
    emitter = input_fn or (lambda act, det: _emit_live_input(act, det, unicode_type_fn=unicode_type_fn, url_opener_fn=url_opener_fn))
    results, last_shot = [], None
    for idx, (step, hotkey) in enumerate(zip(req.steps, hotkeys, strict=True), start=1):
        _check_kill(kill_switch)
        if time.monotonic() > deadline:
            raise _abort(req, results, idx, "timeout_exceeded", live, "")
        active, target = _get_active(live, active_window_fn), (step.target_window or req.target_window or "").strip()
        _assert_pre_window(req, results, idx, step, active, target, allowed, live)
        safe_url = _v2.validate_safe_https_url(step.url or "", resolve_dns=live) if step.action == "open_url" else None
        bounds = _v2.get_foreground_window_bounds() if live else None
        cx, cy = _v2.clamp_to_bounds(int(step.x or 0), int(step.y or 0), bounds, max_w=max_w, max_h=max_h)
        safe_text, entities = _gg.redact_screen_pii(step.text or "")
        safe_target, win_entities = _gg.redact_screen_pii(target if step.action == "focus_window" and target else (active or target))
        detail: dict[str, Any] = {"step_index": idx, "action": step.action, "window": safe_target, "x": cx, "y": cy, "hotkey": hotkey, "scroll_amount": step.scroll_amount, "wait_ms": step.wait_ms, "text_preview": safe_text, "pii_masked": sorted(set(entities + win_entities)), "status": "executed" if live else "dry_run"}
        if step.action == "drag":
            detail["end_x"], detail["end_y"] = _v2.clamp_to_bounds(int(step.end_x or 0), int(step.end_y or 0), bounds, max_w=max_w, max_h=max_h)
        detail.update({"url": safe_url} if safe_url is not None else {})
        pre_shot, pre_capped = _capture_step_screenshot(max_w, max_h, live_mode=live, verify=True, screenshot_fn=screenshot_fn) if step.action == "vision_click" else (None, False)
        if step.action == "vision_click":
            detail["x"], detail["y"], detail["vision_confidence"] = _locate_vision(step, pre_shot or "", max_w, max_h, bounds, live, locator_fn)
        if live:
            for attempt in range(max_retries + 1):
                _check_kill(kill_switch)
                if attempt > 0:
                    detail["retried"] = True
                try:
                    emitter(step.action, {**detail, "text": step.text or "", "target_window": target, "allowed_apps": settings.parsed_allowed_apps(), "bounds": bounds})
                    break
                except (AutopilotAbortedError, PermissionError, _v2.UnsafeUrlError, _vis.VisionConfidenceError, ValueError):
                    raise
                except Exception as exc:
                    if ("kill switch" in str(exc).lower()) or attempt >= max_retries or time.monotonic() > deadline:
                        raise
        shot_b64, capped = (pre_shot, pre_capped) if step.action == "vision_click" else _capture_step_screenshot(max_w, max_h, live_mode=live, verify=req.verify_screenshot, screenshot_fn=screenshot_fn)
        last_shot = shot_b64 or last_shot
        if capped:
            detail["screenshot_capped"] = True
        results.append(detail)
        _check_kill(kill_switch)
        if (post := _get_active(live, active_window_fn)) and not (pchk := _check_window(post, allowed, "active_window"))[0]:
            raise _abort(req, results, idx + 1 if idx < len(req.steps) else idx, pchk[1], live, _gg.redact_screen_pii(post)[0])
    return _sc.AutopilotRunResult(plan_id=req.plan_id, tenant_id=req.tenant_id, status="executed" if live else "dry_run", mode="live" if live else "dry_run", executed=live, steps_total=len(req.steps), steps_completed=len(results), step_results=results, verification_screenshot_b64=last_shot, ledger_signature=req.ledger_signature)
