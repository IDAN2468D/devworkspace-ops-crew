"""Phase 37 autopilot V2 actions: HTTPS URL guard, bounds, Unicode paste, mouse, vision."""

from __future__ import annotations

import ctypes
import ipaddress
import shutil
import socket
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from services.local_pc_bridge import vision_locator as _vision
from services.local_pc_bridge.gui_guard import check_hard_deny_window

try:
    import pyautogui as _pyautogui  # type: ignore[import-untyped]
except Exception:
    _pyautogui = None

_WIN_BROWSERS = (r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


class UnsafeUrlError(PermissionError):
    """Raised when an open_url target violates HTTPS, SSRF, or Hard Deny policy."""

    def __init__(self, message: str, *, code: str = "UNSAFE_URL", status_code: int = 400) -> None:
        super().__init__(message)
        self.code, self.status_code = code, status_code


def _is_disallowed_ip(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    ip = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified or not ip.is_global

def validate_safe_https_url(url: str, *, resolve_dns: bool = True, resolver: Callable[..., Any] | None = None) -> str:
    """Validate URL is credential-free public HTTPS, non-private IP, and not Hard-Denied."""
    cleaned = (url or "").strip()
    if not cleaned or len(cleaned) > 2048 or any(ord(c) < 32 or ord(c) == 127 for c in cleaned):
        raise UnsafeUrlError("UNSAFE_URL: invalid or oversized URL")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() != "https" or parsed.username is not None or parsed.password is not None:
        raise UnsafeUrlError("UNSAFE_URL: only credential-free https:// URLs allowed")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith((".localhost", ".local")):
        raise UnsafeUrlError("UNSAFE_URL: missing or local hostname denied")
    if denied := (check_hard_deny_window(host) or check_hard_deny_window(f"{host}{unquote(parsed.path)}")):
        raise UnsafeUrlError(f"HARD_DENY: URL blocked by token '{denied}'", code="HARD_DENY", status_code=403)
    try:
        if _is_disallowed_ip(str(ipaddress.ip_address(host))):
            raise UnsafeUrlError("UNSAFE_URL: non-global IP literal denied")
        return cleaned
    except ValueError:
        pass
    if resolve_dns:
        try:
            infos = (resolver or socket.getaddrinfo)(host, 443, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise UnsafeUrlError(f"UNSAFE_URL: unable to resolve hostname '{host}'") from exc
        if not infos or any(_is_disallowed_ip(str(info[4][0])) for info in infos):
            raise UnsafeUrlError("UNSAFE_URL: hostname resolves to non-global IP")
    return cleaned


def get_foreground_window_bounds() -> tuple[int, int, int, int] | None:
    """Return active window bounds (left, top, right, bottom) on Windows, else None."""
    if sys.platform != "win32":
        return None
    u32, rect = ctypes.windll.user32, (ctypes.c_long * 4)()  # type: ignore[attr-defined]
    return (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])) if (hwnd := u32.GetForegroundWindow()) and u32.GetWindowRect(hwnd, rect) else None

def clamp_to_bounds(x: int, y: int, bounds: tuple[int, int, int, int] | None = None, *, margin_x: int = 8, margin_top: int = 8, max_w: int = 1280, max_h: int = 720) -> tuple[int, int]:
    """Clamp (x, y) strictly within window bounds when valid, else screen dimensions."""
    if bounds and len(bounds) == 4 and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
        left, top, right, bottom = (int(v) for v in bounds)
        mx, mt, mid_x, mid_y = max(0, margin_x), max(0, margin_top), (left + right) // 2, (top + bottom) // 2
        return max(min(left + mx, mid_x), min(int(x), max(right - mx, mid_x))), max(min(top + mt, mid_y), min(int(y), max(bottom - mx, mid_y)))
    return max(0, min(int(x), max(1, int(max_w)) - 1)), max(0, min(int(y), max(1, int(max_h)) - 1))

def _win32_clipboard(text: str | None = None) -> str:
    if sys.platform != "win32":
        raise RuntimeError("Win32 clipboard is only available on Windows.")
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    for fn, args, res in ((k32.GlobalAlloc, (ctypes.c_uint, ctypes.c_size_t), ctypes.c_void_p), (k32.GlobalLock, (ctypes.c_void_p,), ctypes.c_void_p), (k32.GlobalUnlock, (ctypes.c_void_p,), ctypes.c_bool), (k32.GlobalFree, (ctypes.c_void_p,), ctypes.c_void_p), (u32.GetClipboardData, (ctypes.c_uint,), ctypes.c_void_p), (u32.SetClipboardData, (ctypes.c_uint, ctypes.c_void_p), ctypes.c_void_p)):
        fn.argtypes, fn.restype = args, res
    if not u32.OpenClipboard(None):
        raise RuntimeError("Unable to open clipboard.")
    try:
        if text is None:
            handle = u32.GetClipboardData(13)
            ptr = k32.GlobalLock(handle) if handle else None
            try:
                return ctypes.wstring_at(ptr) if ptr else ""
            finally:
                if ptr:
                    k32.GlobalUnlock(handle)
        raw, _ = text.encode("utf-16-le") + b"\x00\x00", u32.EmptyClipboard()
        if not (handle := k32.GlobalAlloc(0x0002, len(raw))):
            raise RuntimeError("GlobalAlloc failed.")
        if not (ptr := k32.GlobalLock(handle)):
            k32.GlobalFree(handle)
            raise RuntimeError("GlobalLock failed.")
        try:
            ctypes.memmove(ptr, raw, len(raw))
        finally:
            k32.GlobalUnlock(handle)
        if not u32.SetClipboardData(13, handle):
            k32.GlobalFree(handle)
            raise RuntimeError("SetClipboardData failed.")
        return text
    finally:
        u32.CloseClipboard()

def _pg(pyautogui_mod: Any = None) -> Any:
    if (pg := pyautogui_mod if pyautogui_mod is not None else _pyautogui) is None:
        raise RuntimeError("pyautogui is not installed.")
    return pg
def emit_unicode_text(text: str, *, get_clipboard: Callable[[], str] | None = None, set_clipboard: Callable[[str], None] | None = None, hotkey_fn: Callable[..., None] | None = None) -> None:
    """Paste Unicode/Hebrew text via Ctrl+V while ALWAYS restoring original clipboard."""
    get_cb, set_cb, hk = get_clipboard or _win32_clipboard, set_clipboard or _win32_clipboard, hotkey_fn or (lambda *k: _pg().hotkey(*k))
    original = get_cb()
    try:
        set_cb(text)
        hk("ctrl", "v")
    finally:
        set_cb(original)
def emit_right_click(x: int, y: int, *, bounds: tuple[int, int, int, int] | None = None, pyautogui_mod: Any = None) -> tuple[int, int]:
    """Perform a bounded right-click."""
    cx, cy = clamp_to_bounds(x, y, bounds)
    _pg(pyautogui_mod).rightClick(x=cx, y=cy)
    return cx, cy
def emit_drag(x: int, y: int, end_x: int, end_y: int, *, bounds: tuple[int, int, int, int] | None = None, pyautogui_mod: Any = None, duration: float = 0.25) -> tuple[tuple[int, int], tuple[int, int]]:
    """Perform a bounded left-button drag from (x, y) to (end_x, end_y)."""
    pg, (sx, sy), (ex, ey) = _pg(pyautogui_mod), clamp_to_bounds(x, y, bounds), clamp_to_bounds(end_x, end_y, bounds)
    pg.moveTo(sx, sy)
    pg.dragTo(ex, ey, duration=max(0.05, min(float(duration), 2.0)), button="left")
    return (sx, sy), (ex, ey)

def emit_open_url(url: str, *, popen_fn: Callable[..., Any] | None = None, resolve_dns: bool = True, resolver: Callable[..., Any] | None = None) -> str:
    """Validate safe HTTPS URL then open with shell=False (never shell=True)."""
    safe_url = validate_safe_https_url(url, resolve_dns=resolve_dns, resolver=resolver)
    browser = next((p for p in _WIN_BROWSERS if Path(p).exists()), None) or shutil.which("chrome") or shutil.which("msedge")
    popen_fn([browser or "chrome.exe", safe_url], shell=False) if popen_fn else (subprocess.Popen([browser, safe_url], shell=False) if browser else webbrowser.open(safe_url))
    return safe_url

def emit_vision_click(screenshot_b64: str, target_description: str, *, locator_fn: Callable[..., tuple[int, int, float]] | None = None, click_fn: Callable[[int, int], Any] | None = None, bounds: tuple[int, int, int, int] | None = None, offline_mock: bool | None = None, width: int = 1280, height: int = 720) -> tuple[int, int, float]:
    """Locate UI target via vision, enforce confidence >= 0.75, clamp, and click."""
    rx, ry, conf = locator_fn(screenshot_b64, target_description) if locator_fn else _vision.locate_ui_target(screenshot_b64, target_description, offline_mock=offline_mock, width=width, height=height)
    if (conf_f := float(conf)) < _vision.VISION_CONFIDENCE_THRESHOLD:
        raise _vision.VisionConfidenceError(f"VISION_LOW_CONFIDENCE: {conf_f:.2f}", confidence=conf_f, target_description=target_description)
    cx, cy = clamp_to_bounds(rx, ry, bounds, max_w=width, max_h=height)
    click_fn(cx, cy) if click_fn is not None else _pg().click(x=cx, y=cy)
    return cx, cy, conf_f
