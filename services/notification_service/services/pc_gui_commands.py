"""Phase 22: Telegram `/pc windows` and `/pc screen` handlers (Zero-Trust offline-safe)."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx

from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.gui_executors import capture_screen, list_windows
from services.local_pc_bridge.gui_guard import validate_gui_window
from services.local_pc_bridge.security_guard import compute_bridge_hmac
from services.notification_service.services.dispatcher import settings
from services.notification_service.services.pc_actions import resolve_pc_admin_role
from shared.rbac import Role
from shared.schemas_phase22 import PCScreenCaptureRequest


def _gui_cfg() -> PCBridgeSettings:
    raw = os.getenv("PC_ALLOWED_GUI_WINDOWS")
    kwargs: dict[str, Any] = {"pc_gui_offline_mock": True}
    if raw is not None:
        kwargs["pc_allowed_gui_windows"] = raw
    return PCBridgeSettings(**kwargs)


async def _live_gui_request(method: str, path: str, payload: dict[str, Any] | None = None) -> Any | None:
    if not (settings.pc_bridge_enabled and settings.pc_bridge_secret):
        return None
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    ts = str(int(time.time()))
    headers = {"X-PC-Bridge-Timestamp": ts, "X-PC-Bridge-Signature": compute_bridge_hmac(settings.pc_bridge_secret, ts, body)}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.request(method, f"{settings.pc_bridge_url.rstrip('/')}{path}", content=body or None, headers=headers)
        resp.raise_for_status()
        return resp.json()


async def handle_pc_windows(chat_id: str, *, send_fn: Any) -> dict[str, Any]:
    """Read-Only: list open desktop windows with allowlist/hard-deny status."""
    cfg = _gui_cfg()
    try:
        live = await _live_gui_request("GET", "/pc/gui/windows")
        windows = live if live is not None else [w.model_dump(mode="json") for w in list_windows(cfg.parsed_allowed_gui_windows(), offline_mock=True)]
    except Exception as exc:
        await send_fn(chat_id, f"⚠️ Local PC Bridge אינו זמין (`{exc}`).")
        return {"ok": False, "source": "telegram", "type": "pc_windows", "error": str(exc)}
    lines = [f"🪟 **חלונות פתוחים ({len(windows)})**:"]
    for w in windows[:10]:
        badge = "✅" if w.get("allowed") else "⛔"
        lines.append(f"{badge} `{w.get('title', '?')}` ({w.get('process_name', '?')})")
    await send_fn(chat_id, "\n".join(lines))
    return {"ok": True, "source": "telegram", "type": "pc_windows", "count": len(windows), "windows": windows}


async def handle_pc_screen(
    chat_id: str, raw_window: str, *, user_role: str | Role, user_id: int | str | None, send_fn: Any
) -> dict[str, Any]:
    """Dev/Admin only: capture PII-redacted screenshot preview (blocked on Hard Deny-List windows)."""
    resolved = resolve_pc_admin_role(user_role, chat_id=chat_id, user_id=user_id)
    if resolved not in (Role.DEVELOPER, Role.ADMIN):
        await send_fn(chat_id, f"⛔ גישה נדחתה (403): `/pc screen` מותר ל-`developer`/`admin` בלבד (נוכחי: `{resolved.value}`).")
        return {"ok": False, "status_code": 403, "source": "telegram", "type": "pc_screen", "error": "forbidden"}
    cfg = _gui_cfg()
    window_title = raw_window.strip() or None
    if window_title:
        allowed, reason = validate_gui_window(window_title, cfg.parsed_allowed_gui_windows())
        if not allowed:
            await send_fn(chat_id, f"⛔ חלון חסום מטעמי אבטחה: `{reason}`")
            return {"ok": False, "status_code": 403, "source": "telegram", "type": "pc_screen", "error": reason}
    req = PCScreenCaptureRequest(window_title=window_title, max_width=cfg.pc_gui_max_width, max_height=cfg.pc_gui_max_height, redact_pii=True, dry_run=True)
    try:
        live = await _live_gui_request("POST", "/pc/gui/screen", req.model_dump(mode="json"))
        res = live if live is not None else capture_screen(req, cfg).model_dump(mode="json")
    except Exception as exc:
        await send_fn(chat_id, f"⚠️ לכידת מסך נכשלה (`{exc}`).")
        return {"ok": False, "source": "telegram", "type": "pc_screen", "error": str(exc)}
    msg = (
        f"📸 **תצוגת מסך ממוסכת (`{res.get('status', 'dry_run')}`)**\n"
        f"• חלון: `{res.get('window_title') or 'desktop'}` | רזולוציה: `{res.get('width')}x{res.get('height')}`\n"
        f"• מיסוך PII: `{res.get('pii_redacted', True)}` ({len(res.get('masked_entities') or [])} ישויות מוסתרות)"
    )
    await send_fn(chat_id, msg)
    return {"ok": True, "source": "telegram", "type": "pc_screen", "result": res}
