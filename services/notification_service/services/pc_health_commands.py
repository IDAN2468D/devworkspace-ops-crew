"""Telegram `/pchealth` command handler (Read-Only bounded PC health status)."""

from __future__ import annotations

from typing import Any

from services.local_pc_bridge.health_watchdog_router import collect_sanitized_health_metrics
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from services.scheduler_service.pc_health_watchdog import evaluate_pc_health

PCHEALTH_HELP_LINE = "- `/pchealth` — מדדי CPU/RAM/Disk והתראות Watchdog מוגבלות (Read-Only)"


async def handle_pchealth_command(
    chat_id: str,
    raw_args: str = "",
    *,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Send bounded, secret-free PC health watchdog status to Telegram."""
    _ = raw_args
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    snap = collect_sanitized_health_metrics(scan_deadline_seconds=0.5)
    result = evaluate_pc_health(snap, bridge_online=snap.bridge_online)
    active = [a for a in result.alerts if not a.suppressed_by_cooldown]
    alert_line = (
        ", ".join(f"`{a.alert_type}`" for a in active) if active else "אין התראות פעילות ✅"
    )
    msg = (
        "💓 **בריאות מחשב מקומי (`PC Watchdog`)**\n"
        f"• CPU: `{result.cpu_percent:.1f}%` | RAM: `{result.ram_percent:.1f}%` | Disk: `{result.disk_percent:.1f}%`\n"
        f"• התראות: {alert_line}"
    )
    await sender(chat_id, msg)
    return {"ok": True, "source": "telegram", "type": "pchealth", "result": result.model_dump(mode="json")}
