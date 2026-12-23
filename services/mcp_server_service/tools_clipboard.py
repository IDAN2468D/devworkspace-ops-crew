"""MCP Gateway tool #53: Zero-Trust Smart Clipboard Relay (admin only)."""

from __future__ import annotations

from typing import Any

from services.local_pc_bridge.clipboard_executors import (
    get_clipboard_text,
    set_clipboard_text,
)


def clipboard_relay(
    action: str = "get",
    text: str = "",
    target_device: str = "pc",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Read, write, or relay clipboard text across PC/Android/Telegram with secret blocking."""
    clean_action = (action or "get").strip().lower()
    target = (target_device or "pc").strip().lower()
    if target not in ("pc", "phone", "telegram"):
        return {"ok": False, "error": "invalid_target_device", "target_device": target}
    if clean_action == "get":
        return get_clipboard_text(source_device="pc", target_device=target).model_dump(mode="json")
    if clean_action in ("set", "send"):
        return set_clipboard_text(
            text,
            dry_run=dry_run,
            source_device="telegram",
            target_device=target,
        ).model_dump(mode="json")
    return {"ok": False, "error": "invalid_action", "action": clean_action}
