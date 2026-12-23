"""Telegram `/clip get | set <text> | send <target> <text>` command handler."""

from __future__ import annotations

import logging
from typing import Any

from services.local_pc_bridge.clipboard_executors import (
    VolatileClipboardStore,
    get_clipboard_text,
    set_clipboard_text,
)
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.pc_actions import resolve_pc_admin_role
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.events_topics import TOPIC_CLIPBOARD_RELAYED
from shared.rbac import Role
from shared.schemas_clipboard import ClipboardResult

logger = logging.getLogger(__name__)
CLIP_HELP_LINE = "- `/clip [get | set <text> | send phone|pc <text>]` — העברת טקסט/קוד מאובטחת בין מכשירים (`admin`)"


async def _publish_clipboard_event(event_bus: Any | None, result: ClipboardResult, *, tenant_id: str) -> bool:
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
        await bus.publish(
            topic=TOPIC_CLIPBOARD_RELAYED,
            event_type=TOPIC_CLIPBOARD_RELAYED,
            key=tenant_id,
            payload=result.to_audit_metadata(),
        )
        return True
    except Exception as exc:
        logger.warning("Failed publishing %s event: %s", TOPIC_CLIPBOARD_RELAYED, exc)
        return False


async def handle_clip_command(
    chat_id: str,
    raw_args: str = "",
    *,
    user_role: str | Role = Role.VIEWER,
    user_id: int | str | None = None,
    tenant_id: str = "default",
    store: VolatileClipboardStore | None = None,
    event_bus: Any | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle `/clip` with strict admin RBAC, secret blocking, and metadata-only Kafka audit."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    resolved_role = resolve_pc_admin_role(user_role, chat_id=chat_id, user_id=user_id)
    if resolved_role is not Role.ADMIN:
        await sender(
            chat_id,
            f"⛔ גישה נדחתה (403): הפקודה `/clip` מותרת לתפקיד `admin` בלבד (נוכחי: `{resolved_role.value}`).",
        )
        return {
            "ok": False,
            "status_code": 403,
            "source": "telegram",
            "type": "clip_forbidden",
            "error": "forbidden_admin_only",
            "role": resolved_role.value,
        }

    sub_tok, _, rest = (raw_args or "").strip().partition(" ")
    sub = sub_tok.strip().lower()
    tail = rest.strip()

    if sub == "get":
        res = get_clipboard_text(store=store, source_device="pc", target_device="telegram")
        if not res.ok:
            await sender(chat_id, f"⛔ קריאת ה-Clipboard נחסמה (`{res.error}`): {res.detail}")
            return {"ok": False, "status_code": 403, "source": "telegram", "type": "clip_get", "error": res.error, "result": res.model_dump(mode="json")}
        if res.status == "empty":
            await sender(chat_id, "📋 ה-Clipboard ריק כרגע (או שפג ה-TTL).")
        else:
            note = " (PII/סודות מוסכו)" if res.redacted else ""
            await sender(chat_id, f"📋 **תוכן Clipboard{note} ({res.char_count} תווים):**\n{res.text}")
        res.event_published = await _publish_clipboard_event(event_bus, res, tenant_id=tenant_id)
        return {"ok": True, "source": "telegram", "type": "clip_get", "result": res.model_dump(mode="json")}

    if sub == "set":
        if not tail:
            await sender(chat_id, "⚠️ שימוש: `/clip set <טקסט או קישור>`")
            return {"ok": False, "status_code": 400, "source": "telegram", "type": "clip_set", "error": "empty_text"}
        res = set_clipboard_text(tail, store=store, source_device="telegram", target_device="pc")
        if not res.ok:
            await sender(chat_id, f"⛔ פעולת `/clip set` נחסמה (`{res.error}`): {res.detail}")
            return {"ok": False, "status_code": 403, "source": "telegram", "type": "clip_set", "error": res.error, "result": res.model_dump(mode="json")}
        res.event_published = await _publish_clipboard_event(event_bus, res, tenant_id=tenant_id)
        await sender(chat_id, f"📋 נשמר ב-Clipboard נדיף ל-`{res.ttl_seconds}s` ({res.char_count} תווים, SHA `{res.sha256_prefix}`).")
        return {"ok": True, "source": "telegram", "type": "clip_set", "result": res.model_dump(mode="json")}

    if sub == "send":
        target_tok, _, body = tail.partition(" ")
        target = target_tok.strip().lower()
        if target not in ("pc", "phone", "telegram") or not body.strip():
            await sender(chat_id, "⚠️ שימוש: `/clip send phone|pc <טקסט>`")
            return {"ok": False, "status_code": 400, "source": "telegram", "type": "clip_send", "error": "invalid_target_or_text"}
        res = set_clipboard_text(body.strip(), store=store, source_device="telegram", target_device=target)  # type: ignore[arg-type]
        if not res.ok:
            await sender(chat_id, f"⛔ שליחה ל-`{target}` נחסמה (`{res.error}`): {res.detail}")
            return {"ok": False, "status_code": 403, "source": "telegram", "type": "clip_send", "error": res.error, "result": res.model_dump(mode="json")}
        res.event_published = await _publish_clipboard_event(event_bus, res, tenant_id=tenant_id)
        await sender(chat_id, f"📲 התוכן הועבר בבטחה ליעד `{target}` ({res.char_count} תווים, TTL `{res.ttl_seconds}s`).")
        return {"ok": True, "source": "telegram", "type": "clip_send", "result": res.model_dump(mode="json")}

    await sender(chat_id, f"📋 שימוש:\n{CLIP_HELP_LINE}")
    return {"ok": False, "status_code": 400, "source": "telegram", "type": "clip_help", "error": "unknown_subcommand"}
