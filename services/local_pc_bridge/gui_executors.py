"""Phase 22/22.5 governed GUI & live screen executors (dry_run=True default, offline CI mock)."""

from __future__ import annotations

import base64
import ctypes
import io
import sys
from collections.abc import Sequence

from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.gui_guard import (
    bound_resolution,
    build_gui_dry_run_preview,
    check_hard_deny_window,
    redact_screen_pii,
    validate_gui_window,
    window_title_variants,
)
from shared.schemas_phase22 import (
    PCGuiActionRequest,
    PCGuiActionResult,
    PCScreenCaptureRequest,
    PCScreenCaptureResult,
    PCWindowInfo,
)

MAX_SCREENSHOT_BYTES = 512 * 1024
_MOCK_WINDOWS: tuple[dict[str, object], ...] = (
    {"window_id": "win_vscode_1", "title": "devworkspace-ops-crew - Visual Studio Code", "process_name": "Code.exe", "pid": 4100, "x": 0, "y": 0, "width": 1440, "height": 900},
    {"window_id": "win_note_1", "title": "notes.txt - Notepad", "process_name": "notepad.exe", "pid": 4220, "x": 80, "y": 60, "width": 900, "height": 640},
    {"window_id": "win_term_1", "title": "Windows Terminal - PowerShell", "process_name": "WindowsTerminal.exe", "pid": 4380, "x": 120, "y": 100, "width": 1100, "height": 700},
)


def _get_active_window_title() -> str:
    """Return active foreground window title on Windows (empty string off-Windows)."""
    if sys.platform != "win32":
        return ""
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd) if hwnd else 0
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


def focus_window_win32(target: str) -> bool:
    """Restore and focus the first visible non-denied Windows window matching target."""
    if sys.platform != "win32" or not target.strip():
        return False
    u32, variants, found = ctypes.windll.user32, window_title_variants(target), []  # type: ignore[attr-defined]
    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(hwnd: int, _lp: int) -> bool:
        if u32.IsWindowVisible(hwnd) and (n := u32.GetWindowTextLengthW(hwnd)) > 0:
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            if any(v in buf.value.lower() for v in variants) and check_hard_deny_window(buf.value) is None:
                found.append(hwnd)
                return False
        return True
    u32.EnumWindows(_cb, 0)
    if not found:
        return False
    u32.keybd_event(0x12, 0, 0, 0)
    u32.ShowWindow(found[0], 9)
    u32.SetForegroundWindow(found[0])
    u32.keybd_event(0x12, 0, 2, 0)
    return True


def _grab_live_screen_jpeg(max_w: int, max_h: int, *, max_bytes: int = MAX_SCREENSHOT_BYTES) -> tuple[str, int, int, int]:
    """Capture primary screen in memory via PIL.ImageGrab, downscale, and JPEG-compress <= max_bytes."""
    from PIL import Image, ImageGrab

    img = ImageGrab.grab()
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    target_w, target_h = bound_resolution(img.width, img.height, max_width=max_w, max_height=max_h)
    if (target_w, target_h) != img.size:
        img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    data = b""
    for _attempt in range(3):
        for quality in (80, 65, 50, 35, 25):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            data = buf.getvalue()
            if len(data) <= max_bytes:
                return base64.b64encode(data).decode("ascii"), img.width, img.height, len(data)
        new_w, new_h = max(64, int(round(img.width * 0.75))), max(64, int(round(img.height * 0.75)))
        if (new_w, new_h) == img.size:
            break
        img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    if len(data) > max_bytes:
        raise ValueError(f"Captured screenshot ({len(data)} bytes) exceeds {max_bytes}-byte limit.")
    return base64.b64encode(data).decode("ascii"), img.width, img.height, len(data)


def list_windows(
    allowed_windows: Sequence[str], *, windows: Sequence[dict[str, object]] | None = None, offline_mock: bool = True,
) -> list[PCWindowInfo]:
    """List desktop windows with Hard Deny-List status and PII-redacted titles."""
    _ = offline_mock
    results: list[PCWindowInfo] = []
    for raw in windows if windows is not None else _MOCK_WINDOWS:
        title_raw, proc = str(raw.get("title") or ""), str(raw.get("process_name") or "unknown.exe")
        ok, reason = validate_gui_window(title_raw, allowed_windows, process_name=proc)
        safe_title, _ = redact_screen_pii(title_raw)
        results.append(PCWindowInfo(
            window_id=str(raw.get("window_id") or "win_0"), title=safe_title[:256], process_name=proc[:128],
            pid=max(0, int(raw.get("pid") or 0)), x=int(raw.get("x") or 0), y=int(raw.get("y") or 0),
            width=max(0, int(raw.get("width") or 0)), height=max(0, int(raw.get("height") or 0)),
            allowed=ok, blocked_reason=None if ok else reason,
        ))
    return results


def capture_screen(req: PCScreenCaptureRequest, cfg: PCBridgeSettings, *, mock_text: str | None = None) -> PCScreenCaptureResult:
    """Capture bounded screenshot with mandatory Hard Deny-List guard & PII redaction."""
    safe_title, entities = "", []
    if req.window_title is not None:
        ok, reason = validate_gui_window(req.window_title, cfg.parsed_allowed_gui_windows())
        if not ok:
            raise PermissionError(f"Screen capture blocked ({reason}) for window '{req.window_title}'.")
        safe_title, t_entities = redact_screen_pii(req.window_title)
        entities.extend(t_entities)

    width, height = bound_resolution(req.max_width, req.max_height, max_width=cfg.pc_gui_max_width, max_height=cfg.pc_gui_max_height)
    is_live = (not cfg.pc_gui_offline_mock) and (not req.dry_run)
    if not is_live:
        raw_text = mock_text if mock_text is not None else f"[MOCK_SCREEN] window='{safe_title or 'desktop'}' {width}x{height}"
        safe_text, text_entities = redact_screen_pii(raw_text)
        return PCScreenCaptureResult(
            status="dry_run" if req.dry_run else "ok", mode="dry_run", window_title=safe_title,
            width=width, height=height, image_base64=None, extracted_text=safe_text,
            pii_redacted=True, masked_entities=sorted(set(entities + text_entities)),
        )

    active_title = _get_active_window_title()
    if active_title:
        denied = check_hard_deny_window(active_title)
        if denied is not None:
            raise PermissionError(f"Screen capture blocked (hard_deny:{denied}) for active window.")
        if not safe_title:
            safe_title, a_entities = redact_screen_pii(active_title[:256])
            entities.extend(a_entities)

    image_b64, out_w, out_h, byte_len = _grab_live_screen_jpeg(width, height)
    raw_text = mock_text if mock_text is not None else f"[LIVE_SCREEN] window='{safe_title or 'desktop'}' {out_w}x{out_h} ({byte_len} bytes)"
    safe_text, text_entities = redact_screen_pii(raw_text)
    return PCScreenCaptureResult(
        status="ok", mode="live", window_title=safe_title, width=out_w, height=out_h,
        image_base64=image_b64, extracted_text=safe_text, pii_redacted=True,
        masked_entities=sorted(set(entities + text_entities)),
    )


def execute_gui_action(req: PCGuiActionRequest, cfg: PCBridgeSettings) -> PCGuiActionResult:
    """Execute governed focus/click/type action (dry_run=True default, offline mock CI-safe)."""
    ok, reason = validate_gui_window(req.window_title, cfg.parsed_allowed_gui_windows())
    safe_title, title_entities = redact_screen_pii(req.window_title)
    if not ok:
        raise PermissionError(f"GUI action '{req.action_type}' blocked ({reason}) for window '{safe_title}'.")
    if req.action_type == "gui_click" and (req.x is None or req.y is None):
        raise ValueError("gui_click requires both x and y coordinates.")
    if req.action_type == "gui_type_text" and not (req.text or ""):
        raise ValueError("gui_type_text requires non-empty text.")
    safe_text, text_entities = redact_screen_pii(req.text or "")
    safe_req = req.model_copy(update={"window_title": safe_title, "text": safe_text if req.text else None})
    preview = build_gui_dry_run_preview(safe_req, masked_text=safe_text)
    return PCGuiActionResult(
        action_type=req.action_type, window_title=safe_title,
        status="dry_run" if req.dry_run else "ok", dry_run_preview=preview,
        masked_entities=sorted(set(title_entities + text_entities)),
    )


def focus_window(window_title: str, cfg: PCBridgeSettings, *, dry_run: bool = True) -> PCGuiActionResult:
    """Convenience wrapper to focus an allowlisted window."""
    return execute_gui_action(PCGuiActionRequest(action_type="focus_window", window_title=window_title, dry_run=dry_run), cfg)


def gui_click(window_title: str, x: int, y: int, cfg: PCBridgeSettings, *, button: str = "left", dry_run: bool = True) -> PCGuiActionResult:
    """Convenience wrapper to click coordinates inside an allowlisted window."""
    btn = button if button in ("left", "right", "double") else "left"
    return execute_gui_action(PCGuiActionRequest(action_type="gui_click", window_title=window_title, x=x, y=y, button=btn, dry_run=dry_run), cfg)


def gui_type_text(window_title: str, text: str, cfg: PCBridgeSettings, *, dry_run: bool = True) -> PCGuiActionResult:
    """Convenience wrapper to type redacted text into an allowlisted window."""
    return execute_gui_action(PCGuiActionRequest(action_type="gui_type_text", window_title=window_title, text=text, dry_run=dry_run), cfg)
