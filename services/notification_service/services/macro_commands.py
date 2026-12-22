"""Telegram /macro commands (/macro list | preview <name> | run <name>)."""

from __future__ import annotations

from typing import Any

from services.mcp_server_service.tools_pc_bridge import PCBridgeClientProtocol
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.macro_catalog import load_macro_catalog
from services.notification_service.services.macro_runner import (
    ContextStepFn,
    preview_macro,
    run_macro,
)
from services.notification_service.services.pc_actions import HitlEnqueuer, resolve_pc_admin_role
from services.notification_service.services.phone_bridge import PhoneBridgeClientProtocol
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.rbac import Role
from shared.schemas_macro import MacroDefinition, MacroRunReport

MACRO_COMMANDS = frozenset({"/macro"})
MACRO_HELP_LINE = "- `/macro [list | preview <name> | run <name>]` — שגרות חכמות רב-מכשיריות (PC + Android + הקשר)"

_STATUS_ICONS = {
    "dry_run": "🧪",
    "ok": "✅",
    "pending_hitl": "⏳",
    "blocked": "⛔",
    "failed": "❌",
}


def _format_report_he(report: MacroRunReport) -> str:
    header = (
        f"🧪 **תצוגה מקדימה ל-Macro `{report.macro_name}` (Dry-Run)**"
        if report.mode == "dry_run"
        else f"⚡ **דוח הרצת Macro `{report.macro_name}`**"
    )
    lines = [header, f"• תיאור: {report.description}"]
    for s in report.steps:
        icon = _STATUS_ICONS.get(s.status, "•")
        hitl_tag = " [HITL]" if s.requires_hitl else ""
        target_txt = f"(`{s.target}`)" if s.target else ""
        lines.append(f"{s.index}. {icon} `{s.kind}`{target_txt}{hitl_tag} — {s.detail}")
    if report.mode == "live":
        lines.append(
            f"📊 סיכום: בוצעו `{report.succeeded}` | ממתין ל-HITL `{report.pending_hitl}` | "
            f"נחסמו `{report.blocked}` | נכשלו `{report.failed}`"
        )
    return "\n".join(lines)


async def handle_macro_command(
    chat_id: str,
    raw_args: str = "",
    *,
    user_role: str | Role = Role.VIEWER,
    user_id: int | str | None = None,
    requested_by: str = "telegram_user",
    tenant_id: str = "default",
    catalog: dict[str, MacroDefinition] | None = None,
    pc_client: PCBridgeClientProtocol | None = None,
    phone_client: PhoneBridgeClientProtocol | None = None,
    hitl_enqueuer: HitlEnqueuer | None = None,
    event_bus: Any | None = None,
    send_fn: Any | None = None,
    weather_fn: ContextStepFn | None = None,
    il_fn: ContextStepFn | None = None,
) -> dict[str, Any]:
    """Handle `/macro list | preview <name> | run <name>` with admin RBAC for execution."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    if not settings.macro_enabled:
        await sender(chat_id, "⚠️ מנוע השגרות (`/macro`) מושבת כרגע (`MACRO_ENABLED=false`).")
        return {"ok": False, "status_code": 503, "source": "telegram", "type": "macro_disabled", "error": "macro_disabled"}

    macros = catalog if catalog is not None else load_macro_catalog(settings.macro_catalog_json)
    subcmd, _, tail = (raw_args or "").strip().partition(" ")
    sub = subcmd.strip().lower()
    macro_name = tail.strip().lower()

    if sub == "list":
        lines = [f"⚡ **שגרות חכמות זמינות ({len(macros)})**:"]
        for name in sorted(macros):
            m = macros[name]
            lines.append(f"• `{name}` ({len(m.steps)} שלבים) — {m.description}")
        lines.append("• תצוגה מקדימה: `/macro preview work` | הרצה (`admin`): `/macro run work`")
        await sender(chat_id, "\n".join(lines))
        return {
            "ok": True,
            "source": "telegram",
            "type": "macro_list",
            "macros": sorted(macros.keys()),
            "count": len(macros),
        }

    if sub in ("preview", "dry", "dry-run"):
        report = preview_macro(macro_name, catalog=macros, requested_by=requested_by, tenant_id=tenant_id)
        if report is None:
            avail = ", ".join(f"`{k}`" for k in sorted(macros))
            await sender(chat_id, f"⚠️ שגרה לא נמצאה: `{macro_name or '(ריק)'}`.\n• זמינות: {avail}")
            return {
                "ok": False,
                "status_code": 404,
                "source": "telegram",
                "type": "macro_preview",
                "error": "macro_not_found",
                "available_macros": sorted(macros.keys()),
            }
        await sender(chat_id, _format_report_he(report))
        return {"ok": True, "source": "telegram", "type": "macro_preview", "mode": "dry_run", "report": report.model_dump(mode="json")}

    if sub == "run":
        resolved_role = resolve_pc_admin_role(user_role, chat_id=chat_id, user_id=user_id)
        if resolved_role is not Role.ADMIN:
            await sender(
                chat_id,
                f"⛔ גישה נדחתה (403): הפעלת `/macro run` מותרת לתפקיד `admin` בלבד (נוכחי: `{resolved_role.value}`).",
            )
            return {
                "ok": False,
                "status_code": 403,
                "source": "telegram",
                "type": "macro_forbidden",
                "error": "forbidden_admin_only",
                "role": resolved_role.value,
            }
        report = await run_macro(
            macro_name,
            chat_id=chat_id,
            requested_by=requested_by,
            tenant_id=tenant_id,
            catalog=macros,
            pc_client=pc_client,
            phone_client=phone_client,
            hitl_enqueuer=hitl_enqueuer,
            event_bus=event_bus,
            send_fn=sender,
            weather_fn=weather_fn,
            il_fn=il_fn,
        )
        if report is None:
            avail = ", ".join(f"`{k}`" for k in sorted(macros))
            await sender(chat_id, f"⚠️ שגרה לא נמצאה: `{macro_name or '(ריק)'}`.\n• זמינות: {avail}")
            return {
                "ok": False,
                "status_code": 404,
                "source": "telegram",
                "type": "macro_run",
                "error": "macro_not_found",
                "available_macros": sorted(macros.keys()),
            }
        await sender(chat_id, _format_report_he(report))
        return {"ok": report.ok, "source": "telegram", "type": "macro_run", "mode": "live", "report": report.model_dump(mode="json")}

    await sender(
        chat_id,
        "⚡ שימוש בפקודת `/macro`:\n"
        "• `/macro list` — הצגת כל השגרות החכמות (Read-Only)\n"
        "• `/macro preview <name>` — תצוגה מקדימה בטוחה בלי ביצוע (Read-Only)\n"
        "• `/macro run <name>` — הרצת שגרה רב-מכשירית (`admin` בלבד)",
    )
    return {"ok": False, "status_code": 400, "source": "telegram", "type": "macro_help", "error": "unknown_subcommand"}
