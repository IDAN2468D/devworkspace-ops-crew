"""Phase 18 Track 3: Telegram /pc commands (/pc status|apps|files|open|run|stop)."""

from __future__ import annotations

import logging
from typing import Any

from services.local_pc_bridge.config import DEFAULT_ALLOWED_APPS, DEFAULT_ALLOWED_PS_ALIASES
from services.mcp_server_service.tools_pc_bridge import (
    InMemoryPCBridgeClient,
    PCBridgeClient,
    PCBridgeClientProtocol,
)
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.pc_actions import (
    HitlEnqueuer,
    handle_pc_files,
    handle_pc_open,
    handle_pc_run,
    resolve_pc_admin_role,
)
from services.notification_service.services.pc_gui_commands import (
    handle_pc_screen,
    handle_pc_windows,
)
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.events_topics import TOPIC_PC_BRIDGE_KILLED
from shared.rbac import Role

logger = logging.getLogger(__name__)

PC_COMMANDS = frozenset({"/pc"})
PC_HELP_LINE = "- `/pc [status | apps | windows | screen | files | open <app> | run <alias> | stop]` — שליטה מאובטחת ב-Local PC Bridge"


def _resolve_pc_client(client: PCBridgeClientProtocol | None) -> PCBridgeClientProtocol:
    if client is not None:
        return client
    if settings.pc_bridge_enabled and settings.pc_bridge_secret:
        return PCBridgeClient(settings.pc_bridge_url, settings.pc_bridge_secret)
    return InMemoryPCBridgeClient()


async def _send(chat_id: str, text: str, send_fn: Any | None = None, reply_markup: dict[str, Any] | None = None) -> None:
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    if reply_markup is None:
        await sender(chat_id, text)
    else:
        await sender(chat_id, text, reply_markup=reply_markup)


async def _publish_kill_event(
    event_bus: Any | None,
    *,
    requested_by: str,
    tenant_id: str,
    reason: str,
    bridge_response: dict[str, Any],
) -> bool:
    payload = {
        "triggered_by": requested_by,
        "tenant_id": tenant_id,
        "reason": reason,
        "killed": True,
        "bridge_response": bridge_response,
    }
    bus = event_bus
    if bus is None:
        try:
            from services.notification_service import main as notif_main

            bus = getattr(notif_main, "event_bus", None)
        except Exception:
            bus = None
    if bus is None or not hasattr(bus, "publish"):
        return False
    try:
        await bus.publish(topic=TOPIC_PC_BRIDGE_KILLED, event_type=TOPIC_PC_BRIDGE_KILLED, key=tenant_id, payload=payload)
        return True
    except Exception as exc:
        logger.warning("Failed publishing %s event: %s", TOPIC_PC_BRIDGE_KILLED, exc)
        return False


async def handle_pc_command(
    chat_id: str,
    raw_args: str = "",
    *,
    user_role: str | Role = Role.VIEWER,
    user_id: int | str | None = None,
    requested_by: str = "telegram_user",
    tenant_id: str = "default",
    bridge_client: PCBridgeClientProtocol | None = None,
    event_bus: Any | None = None,
    send_fn: Any | None = None,
    hitl_enqueuer: HitlEnqueuer | None = None,
) -> dict[str, Any]:
    """Handle `/pc status|apps|files|open|run|stop` with Zero-Trust HITL & admin Kill Switch."""
    subcmd, _, tail = (raw_args or "").strip().partition(" ")
    sub = subcmd.strip().lower()
    client = _resolve_pc_client(bridge_client)
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)

    if sub == "status":
        try:
            stats = await client.get_stats()
        except Exception as exc:
            await _send(chat_id, f"⚠️ Local PC Bridge אינו זמין או נעול (`{exc}`).", sender)
            return {"ok": False, "source": "telegram", "type": "pc_status", "error": str(exc)}
        procs = stats.get("top_processes") or []
        top_txt = ", ".join(f"{p.get('name', '?')} ({p.get('memory_percent', p.get('cpu_percent', 0))}%)" for p in procs[:3]) or "אין"
        msg = (
            "🖥️ **סטטוס מחשב מקומי (`Local PC Bridge`)**\n"
            f"• CPU: `{stats.get('cpu_percent', 0)}%` | RAM: `{stats.get('ram_percent', 0)}%` | דיסק פנוי: `{stats.get('disk_free_gb', 0)} GB`\n"
            f"• תהליכים מובילים: `{top_txt}`"
        )
        await _send(chat_id, msg, sender)
        return {"ok": True, "source": "telegram", "type": "pc_status", "stats": stats}

    if sub == "apps":
        if tail.strip():
            return await handle_pc_open(
                chat_id, tail, requested_by=requested_by, tenant_id=tenant_id,
                send_fn=sender, hitl_enqueuer=hitl_enqueuer,
            )
        apps = sorted(DEFAULT_ALLOWED_APPS.keys())
        aliases = sorted(DEFAULT_ALLOWED_PS_ALIASES)
        msg = (
            f"📱 **אפליקציות מאושרות ({len(apps)})**: " + ", ".join(f"`{a}`" for a in apps) + "\n"
            f"⚡ **PowerShell Aliases מאושרים ({len(aliases)})**: " + ", ".join(f"`{a}`" for a in aliases) + "\n"
            "• להפעלת אפליקציה: `/pc open notepad` | להרצת Alias: `/pc run disk_usage`"
        )
        await _send(chat_id, msg, sender)
        return {"ok": True, "source": "telegram", "type": "pc_apps", "apps": apps, "aliases": aliases}

    if sub in ("files", "ls"):
        return await handle_pc_files(chat_id, tail, client=client, send_fn=sender)
    if sub == "windows":
        return await handle_pc_windows(chat_id, send_fn=sender)
    if sub == "screen":
        return await handle_pc_screen(chat_id, tail, user_role=user_role, user_id=user_id, send_fn=sender)
    if sub in ("open", "app"):
        return await handle_pc_open(chat_id, tail, requested_by=requested_by, tenant_id=tenant_id, send_fn=sender, hitl_enqueuer=hitl_enqueuer)
    if sub in ("run", "ps"):
        return await handle_pc_run(chat_id, tail, requested_by=requested_by, tenant_id=tenant_id, send_fn=sender, hitl_enqueuer=hitl_enqueuer)

    if sub == "stop":
        resolved_role = resolve_pc_admin_role(user_role, chat_id=chat_id, user_id=user_id)
        if resolved_role is not Role.ADMIN:
            await _send(
                chat_id,
                f"⛔ גישה נדחתה (403): הפקודה `/pc stop` (Kill Switch) מותרת לתפקיד `admin` בלבד (נוכחי: `{resolved_role.value}`).",
                sender,
            )
            return {"ok": False, "status_code": 403, "source": "telegram", "type": "pc_stop", "error": "forbidden_admin_only", "role": resolved_role.value}
        reason = tail.strip() or "Emergency /pc stop via Telegram"
        kill_res = await client.kill(reason=reason, triggered_by=requested_by)
        published = await _publish_kill_event(event_bus, requested_by=requested_by, tenant_id=tenant_id, reason=reason, bridge_response=kill_res)
        msg = (
            "🛑 **Kill Switch הופעל — `Local PC Bridge` ננעל!**\n"
            f"• מופעל ע\"י: `{requested_by}` | סיבה: `{reason}`\n"
            f"• אירוע `{TOPIC_PC_BRIDGE_KILLED}`: `{'פורסם' if published else 'ממתין/אופליין'}`\n"
            "• לאיפוס נדרש אתחול מקומי על המחשב (`start_pc_bridge.ps1 -Stop` ואז הפעלה מחדש)."
        )
        await _send(chat_id, msg, sender)
        return {"ok": True, "source": "telegram", "type": "pc_stop", "killed": True, "topic": TOPIC_PC_BRIDGE_KILLED, "event_published": published, "bridge_response": kill_res}

    await _send(
        chat_id,
        "🖥️ שימוש בפקודת `/pc`:\n"
        "• `/pc status` — CPU/RAM/Disk ותהליכים מובילים\n"
        "• `/pc apps` — אפליקציות ו-PowerShell Aliases מאושרים\n"
        "• `/pc files [downloads|desktop|workspace]` — רשימת קבצים\n"
        "• `/pc windows` — חלונות פתוחים (Read-Only)\n"
        "• `/pc screen [window]` — צילום מסך ממוסך PII (`developer`/`admin`)\n"
        "• `/pc open <app>` — פתיחת אפליקציה (אישור `HITL MEDIUM`)\n"
        "• `/pc run <alias>` — הרצת PowerShell Alias (אישור `HITL CRITICAL`)\n"
        "• `/pc stop [סיבה]` — Kill Switch מיידי (`admin` / בעלים)",
        sender,
    )
    return {"ok": False, "status_code": 400, "source": "telegram", "type": "pc_help", "error": "unknown_subcommand"}
