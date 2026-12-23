"""Read-Only MCP Gateway tool #56: command_center_snapshot."""

from __future__ import annotations

import os
from typing import Any

from services.local_pc_bridge.clipboard_executors import build_clipboard_snapshot


def command_center_snapshot(
    *,
    pending_hitl_count: int = 0,
    pc_bridge_online: bool | None = None,
    active_alerts_count: int = 0,
) -> dict[str, Any]:
    """Return a safe read-only summary of cluster, PC Bridge, and pending HITL counts."""
    bridge_enabled = os.getenv("PC_BRIDGE_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    online = bridge_enabled if pc_bridge_online is None else bool(pc_bridge_online)
    clip = build_clipboard_snapshot()
    return {
        "ok": True,
        "read_only": True,
        "pending_hitl_count": max(0, int(pending_hitl_count)),
        "pc_bridge_online": online,
        "active_alerts_count": max(0, int(active_alerts_count)),
        "clipboard_has_content": bool(clip.get("has_content")),
    }
