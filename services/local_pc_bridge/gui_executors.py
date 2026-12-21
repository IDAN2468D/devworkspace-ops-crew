"""Phase 22 governed GUI & screen executors (dry_run=True default, offline CI mock)."""

from __future__ import annotations

import base64
from collections.abc import Sequence

from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.gui_guard import (
    bound_resolution,
    build_gui_dry_run_preview,
    redact_screen_pii,
    validate_gui_window,
)
from shared.schemas_phase22 import (
    PCGuiActionRequest,
    PCGuiActionResult,
    PCScreenCaptureRequest,
    PCScreenCaptureResult,
    PCWindowInfo,
)

_MOCK_WINDOWS: tuple[dict[str, object], ...] = (
    {"window_id": "win_vscode_1", "title": "devworkspace-ops-crew - Visual Studio Code", "process_name": "Code.exe", "pid": 4100, "x": 0, "y": 0, "width": 1440, "height": 900},
    {"window_id": "win_note_1", "title": "notes.txt - Notepad", "process_name": "notepad.exe", "pid": 4220, "x": 80, "y": 60, "width": 900, "height": 640},
    {"window_id": "win_term_1", "title": "Windows Terminal - PowerShell", "process_name": "WindowsTerminal.exe", "pid": 4380, "x": 120, "y": 100, "width": 1100, "height": 700},
)
_MOCK_PIXEL_PNG_B64 = base64.b64encode(b"\x89PNG\r\n\x1a\nMOCK_REDACTED_FRAME").decode("ascii")


def list_windows(
    allowed_windows: Sequence[str],
    *,
    windows: Sequence[dict[str, object]] | None = None,
    offline_mock: bool = True,
) -> list[PCWindowInfo]:
    """List desktop windows with Hard Deny-List status and PII-redacted titles."""
    _ = offline_mock
    source = windows if windows is not None else _MOCK_WINDOWS
    results: list[PCWindowInfo] = []
    for raw in source:
        title_raw = str(raw.get("title") or "")
        proc = str(raw.get("process_name") or "unknown.exe")
        ok, reason = validate_gui_window(title_raw, allowed_windows, process_name=proc)
        safe_title, _ = redact_screen_pii(title_raw)
        results.append(
            PCWindowInfo(
                window_id=str(raw.get("window_id") or "win_0"),
                title=safe_title[:256],
                process_name=proc[:128],
                pid=max(0, int(raw.get("pid") or 0)),
                x=int(raw.get("x") or 0),
                y=int(raw.get("y") or 0),
                width=max(0, int(raw.get("width") or 0)),
                height=max(0, int(raw.get("height") or 0)),
                allowed=ok,
                blocked_reason=None if ok else reason,
            )
        )
    return results


def capture_screen(
    req: PCScreenCaptureRequest,
    cfg: PCBridgeSettings,
    *,
    mock_text: str | None = None,
) -> PCScreenCaptureResult:
    """Capture bounded screenshot metadata with mandatory window guard & PII redaction."""
    safe_title, entities = "", []
    if req.window_title is not None:
        ok, reason = validate_gui_window(req.window_title, cfg.parsed_allowed_gui_windows())
        if not ok:
            raise PermissionError(f"Screen capture blocked ({reason}) for window '{req.window_title}'.")
        safe_title, t_entities = redact_screen_pii(req.window_title)
        entities.extend(t_entities)

    width, height = bound_resolution(
        req.max_width,
        req.max_height,
        max_width=cfg.pc_gui_max_width,
        max_height=cfg.pc_gui_max_height,
    )
    raw_text = mock_text if mock_text is not None else f"[MOCK_SCREEN] window='{safe_title or 'desktop'}' {width}x{height}"
    safe_text, text_entities = redact_screen_pii(raw_text)
    entities = sorted(set(entities + text_entities))
    return PCScreenCaptureResult(
        status="dry_run" if req.dry_run else "ok",
        window_title=safe_title,
        width=width,
        height=height,
        image_base64="" if req.dry_run else _MOCK_PIXEL_PNG_B64,
        extracted_text=safe_text,
        pii_redacted=True,
        masked_entities=entities,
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
    entities = sorted(set(title_entities + text_entities))
    safe_req = req.model_copy(update={"window_title": safe_title, "text": safe_text if req.text else None})
    preview = build_gui_dry_run_preview(safe_req, masked_text=safe_text)
    return PCGuiActionResult(
        action_type=req.action_type,
        window_title=safe_title,
        status="dry_run" if req.dry_run else "ok",
        dry_run_preview=preview,
        masked_entities=entities,
    )


def focus_window(window_title: str, cfg: PCBridgeSettings, *, dry_run: bool = True) -> PCGuiActionResult:
    """Convenience wrapper to focus an allowlisted window."""
    return execute_gui_action(PCGuiActionRequest(action_type="focus_window", window_title=window_title, dry_run=dry_run), cfg)


def gui_click(
    window_title: str, x: int, y: int, cfg: PCBridgeSettings, *, button: str = "left", dry_run: bool = True,
) -> PCGuiActionResult:
    """Convenience wrapper to click coordinates inside an allowlisted window."""
    btn = button if button in ("left", "right", "double") else "left"
    return execute_gui_action(PCGuiActionRequest(action_type="gui_click", window_title=window_title, x=x, y=y, button=btn, dry_run=dry_run), cfg)


def gui_type_text(window_title: str, text: str, cfg: PCBridgeSettings, *, dry_run: bool = True) -> PCGuiActionResult:
    """Convenience wrapper to type redacted text into an allowlisted window."""
    return execute_gui_action(PCGuiActionRequest(action_type="gui_type_text", window_title=window_title, text=text, dry_run=dry_run), cfg)
