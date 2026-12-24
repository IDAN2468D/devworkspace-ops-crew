"""Telegram commands for Phase 28 External MCP Trio: `/nb`, `/scout`, `/cal`."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from services.mcp_server_service.tools_calcom import calcom_scheduling_bridge
from services.mcp_server_service.tools_exa_scout import exa_deep_tech_scout
from services.mcp_server_service.tools_notebooklm import notebooklm_research_query
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.notebooklm_v2_commands import (
    NOTEBOOKLM_V2_HELP_LINE,
    handle_nb_v2_command,
)
from services.notification_service.services.telegram_client import _telegram_send_safe

PHASE28_HELP_LINE = (
    "- `/nb ask <שאלה>` — שאילתת Read-Only מול NotebookLM MCP (#66)\n"
    f"{NOTEBOOKLM_V2_HELP_LINE}\n"
    "- `/scout <נושא>` — חיפוש טכני סמנטי Read-Only דרך Exa MCP (#67)\n"
    "- `/cal [slots|book ...]` — זמינות פגישות / טיוטת קביעה בשער HITL דרך Cal.com MCP (#68)"
)


async def handle_nb_command(
    chat_id: str,
    raw_args: str = "",
    *,
    tenant_id: str = "default",
    user_role: str = "viewer",
    user_id: int | str | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/nb ask|list|add|audio|note` commands."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    tokens = (raw_args or "").strip().split(None, 1)
    if not tokens:
        await sender(chat_id, f"⚠️ שימוש:\n- `/nb ask <שאלה>`\n{NOTEBOOKLM_V2_HELP_LINE}")
        return {"ok": False, "status_code": 422, "source": "telegram", "type": "nb_usage"}
    sub = tokens[0].lower()
    if sub in ("list", "add", "audio", "note") or sub.startswith("delete"):
        return await handle_nb_v2_command(
            chat_id, sub, tokens[1] if len(tokens) > 1 else "",
            tenant_id=tenant_id, user_role=user_role, user_id=user_id, send_fn=sender,
        )
    if sub != "ask" or len(tokens) < 2 or not tokens[1].strip():
        await sender(chat_id, "⚠️ שימוש: `/nb ask <שאלה>`")
        return {"ok": False, "status_code": 422, "source": "telegram", "type": "nb_usage"}

    res = notebooklm_research_query(
        query=tokens[1].strip(),
        tenant_id=tenant_id,
        role=user_role,
    )
    if not res.get("ok"):
        await sender(chat_id, f"⛔ שגיאת NotebookLM (`{res.get('error_code', 'ERROR')}`).")
        return {"ok": False, "status_code": res.get("status_code", 400), "source": "telegram", "type": "nb_error", "result": res}

    cits = res.get("citations") or []
    lines = [
        f"📚 **NotebookLM (`{res.get('mode')}`, Read-Only)** — מקורות: `{len(cits)}`",
        f"{res.get('answer', '')}",
    ]
    await sender(chat_id, "\n".join(lines))
    return {"ok": True, "source": "telegram", "type": "nb_ask", "result": res}


async def handle_scout_command(
    chat_id: str,
    raw_args: str = "",
    *,
    tenant_id: str = "default",
    user_role: str = "viewer",
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/scout <topic>` Read-Only Exa deep-tech search command."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    topic = (raw_args or "").strip()
    if not topic:
        await sender(chat_id, "⚠️ שימוש: `/scout <נושא טכני>`")
        return {"ok": False, "status_code": 422, "source": "telegram", "type": "scout_usage"}

    res = exa_deep_tech_scout(
        query=topic,
        max_results=5,
        tenant_id=tenant_id,
        role=user_role,
    )
    if not res.get("ok"):
        await sender(chat_id, f"⛔ שגיאת Exa Scout (`{res.get('error_code', 'ERROR')}`).")
        return {"ok": False, "status_code": res.get("status_code", 400), "source": "telegram", "type": "scout_error", "result": res}

    hits = res.get("hits") or []
    lines = [f"🔎 **Exa Deep-Tech Scout (`{res.get('mode')}`, Read-Only)** — תוצאות: `{len(hits)}`"]
    for idx, hit in enumerate(hits[:5], start=1):
        lines.append(f"{idx}. **{hit.get('title', 'Result')}** — {hit.get('url', '')}")
    await sender(chat_id, "\n".join(lines))
    return {"ok": True, "source": "telegram", "type": "scout", "result": res}


async def handle_cal_command(
    chat_id: str,
    raw_args: str = "",
    *,
    tenant_id: str = "default",
    user_role: str = "operator",
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/cal slots [from] [to]` and `/cal book <slot_start> [slug]` (HITL-gated)."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    parts = (raw_args or "").strip().split()
    sub = parts[0].lower() if parts else "slots"

    if sub == "slots":
        today = datetime.now(UTC).date()
        date_from = parts[1] if len(parts) > 1 else today.isoformat()
        date_to = parts[2] if len(parts) > 2 else (today + timedelta(days=2)).isoformat()
        res = calcom_scheduling_bridge(
            action="slots", date_from=date_from, date_to=date_to,
            tenant_id=tenant_id, role=user_role,
        )
        if not res.get("ok"):
            await sender(chat_id, f"⛔ שגיאת Cal.com (`{res.get('error_code', 'ERROR')}`).")
            return {"ok": False, "status_code": res.get("status_code", 400), "source": "telegram", "type": "cal_error", "result": res}
        slots = res.get("slots") or []
        lines = [f"📅 **חלונות פנויים (`{res.get('mode')}`, Read-Only)** — `{len(slots)}` תוצאות:"]
        lines.extend(f"• `{s.get('start')}` – `{s.get('end')}`" for s in slots[:5])
        await sender(chat_id, "\n".join(lines))
        return {"ok": True, "source": "telegram", "type": "cal_slots", "result": res}

    if sub == "book":
        if len(parts) < 2:
            await sender(chat_id, "⚠️ שימוש: `/cal book <ISO-8601-UTC> [event_type_slug]`")
            return {"ok": False, "status_code": 422, "source": "telegram", "type": "cal_usage"}
        slug = parts[2] if len(parts) > 2 else "intro-30min"
        res = calcom_scheduling_bridge(
            action="book", slot_start=parts[1], event_type_slug=slug,
            tenant_id=tenant_id, role=user_role,
        )
        if not res.get("ok"):
            await sender(chat_id, f"⛔ שגיאת Cal.com (`{res.get('error_code', 'ERROR')}`).")
            return {"ok": False, "status_code": res.get("status_code", 400), "source": "telegram", "type": "cal_error", "result": res}
        msg = (
            f"🛡️ **טיוטת פגישה ממתינה לאישור HITL (`{res.get('approval_id')}`)**\n"
            f"• מועד: `{res.get('slot_start')}` | סוג: `{res.get('event_type_slug')}`\n"
            f"• סטטוס: לא נקבעה פגישה אוטומטית (`booked=False`, `risk=HIGH`)."
        )
        await sender(chat_id, msg)
        return {"ok": True, "source": "telegram", "type": "cal_book_draft", "result": res}

    await sender(chat_id, f"⚠️ פעולה לא מוכרת `{sub}`. שימוש:\n{PHASE28_HELP_LINE}")
    return {"ok": False, "status_code": 400, "source": "telegram", "type": "cal_invalid_action"}
