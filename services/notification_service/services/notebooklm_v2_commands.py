"""Telegram commands for Phase 29 NotebookLM v2: `/nb list|add|audio|note`."""

from __future__ import annotations

import re
from typing import Any

from services.mcp_server_service.tools_notebooklm_v2 import notebooklm_workspace_actions
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.pc_actions import resolve_pc_admin_role
from services.notification_service.services.telegram_client import _telegram_send_safe

_UNTRUSTED_TAG_RE = re.compile(r"</?untrusted_data[^>]*>\s*")

NOTEBOOKLM_V2_HELP_LINE = (
    "- `/nb list` — רשימת מחברות Read-Only מול NotebookLM v2 (#69)\n"
    "- `/nb add <https_url> [notebook_id]` — בקשת הוספת מקור בשער HITL (#69)\n"
    "- `/nb audio <notebook_id>` — בקשת הפקת Audio Overview בשער HITL (#69)\n"
    "- `/nb note <טקסט>` — בקשת שמירת הערה בשער HITL (#69)"
)

_ACTION_LABELS = {
    "add_source": "הוספת מקור",
    "audio": "הפקת Audio Overview",
    "note": "שמירת הערה",
}


async def handle_nb_v2_command(
    chat_id: str,
    sub: str,
    rest: str = "",
    *,
    tenant_id: str = "default",
    user_role: str = "viewer",
    user_id: int | str | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle `/nb list`, `/nb add`, `/nb audio`, and `/nb note` via MCP #69."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    sub_cmd = (sub or "").strip().lower()
    arg_text = (rest or "").strip()
    raw_role = (user_role or "viewer").strip().lower()
    effective_role = (
        raw_role
        if raw_role in ("operator", "developer", "admin")
        else resolve_pc_admin_role(raw_role, chat_id=chat_id, user_id=user_id).value
    )

    if sub_cmd == "list":
        res = notebooklm_workspace_actions(action="list", tenant_id=tenant_id, role=effective_role)
        if not res.get("ok"):
            await sender(chat_id, f"⛔ שגיאת NotebookLM v2 (`{res.get('error_code', 'ERROR')}`).")
            return {"ok": False, "status_code": res.get("status_code", 400), "source": "telegram", "type": "nb_v2_error", "result": res}
        nbs = res.get("notebooks") or []
        lines = [f"📚 **NotebookLM v2 (`{res.get('mode')}`, Read-Only)** — מחברות: `{len(nbs)}`"]
        for nb in nbs[:10]:
            clean_title = _UNTRUSTED_TAG_RE.sub("", str(nb.get("title") or "")).strip()
            lines.append(f"• `{nb.get('notebook_id')}` — {clean_title} (`{nb.get('source_count', 0)}` מקורות)")
        await sender(chat_id, "\n".join(lines))
        return {"ok": True, "source": "telegram", "type": "nb_list", "result": res}

    if sub_cmd == "add":
        parts = arg_text.split()
        if not parts:
            await sender(chat_id, "⚠️ שימוש: `/nb add <https_url> [notebook_id]`")
            return {"ok": False, "status_code": 422, "source": "telegram", "type": "nb_v2_usage"}
        nb_id = parts[1] if len(parts) > 1 else "nb-1"
        res = notebooklm_workspace_actions(
            action="add_source", notebook_id=nb_id, source_url=parts[0],
            tenant_id=tenant_id, role=effective_role,
        )
        return await _reply_hitl_draft(sender, chat_id, "add_source", res)

    if sub_cmd == "audio":
        if not arg_text:
            await sender(chat_id, "⚠️ שימוש: `/nb audio <notebook_id>`")
            return {"ok": False, "status_code": 422, "source": "telegram", "type": "nb_v2_usage"}
        res = notebooklm_workspace_actions(
            action="audio", notebook_id=arg_text.split()[0],
            tenant_id=tenant_id, role=effective_role,
        )
        return await _reply_hitl_draft(sender, chat_id, "audio", res)

    if sub_cmd == "note":
        if not arg_text:
            await sender(chat_id, "⚠️ שימוש: `/nb note <טקסט>`")
            return {"ok": False, "status_code": 422, "source": "telegram", "type": "nb_v2_usage"}
        res = notebooklm_workspace_actions(
            action="note", notebook_id="nb-1", note_text=arg_text,
            tenant_id=tenant_id, role=effective_role,
        )
        return await _reply_hitl_draft(sender, chat_id, "note", res)

    res = notebooklm_workspace_actions(action=sub_cmd, tenant_id=tenant_id, role=effective_role)
    await sender(chat_id, f"⚠️ פעולה לא מוכרת `{sub_cmd}` (`{res.get('error_code', 'INVALID_ACTION')}`).\n{NOTEBOOKLM_V2_HELP_LINE}")
    return {"ok": False, "status_code": res.get("status_code", 400), "source": "telegram", "type": "nb_v2_invalid_action", "result": res}


async def _reply_hitl_draft(
    sender: Any, chat_id: str, action: str, res: dict[str, Any]
) -> dict[str, Any]:
    if not res.get("ok"):
        await sender(chat_id, f"⛔ שגיאת NotebookLM v2 (`{res.get('error_code', 'ERROR')}`).")
        return {"ok": False, "status_code": res.get("status_code", 400), "source": "telegram", "type": f"nb_{action}_error", "result": res}
    label = _ACTION_LABELS.get(action, action)
    msg = (
        f"🛡️ **טיוטת {label} ממתינה לאישור HITL (`{res.get('approval_id')}`)**\n"
        f"• מחברת: `{res.get('notebook_id')}` | סיכון: `{res.get('risk_level')}`\n"
        f"• סטטוס: לא בוצעה אוטומטית (`executed=False`, `allow_auto_approve=False`)."
    )
    await sender(chat_id, msg)
    return {"ok": True, "source": "telegram", "type": f"nb_{action}_draft", "result": res}
