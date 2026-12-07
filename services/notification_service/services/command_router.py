"""Telegram message & slash-command router for notification_service."""

from __future__ import annotations

import logging
import re
from typing import Any

from services.notification_service.multimodal import (
    handle_photo_message,
    handle_voice_message,
    has_photo_message,
    has_voice_message,
)
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.ops_commands import handle_ops_command
from services.notification_service.services.telegram_client import (
    _build_help_text,
    _extract_hitl_action_id_from_reply,
    _is_authorized_telegram_chat,
    _telegram_send_safe,
)
from services.notification_service.services.telegram_commands import (
    _handle_clear_session_command,
    _handle_delete_job_command,
    _handle_edit_command,
    _handle_jobs_command,
    _handle_pending_command,
    _handle_schedule_command,
    _handle_trigger_command,
    _run_telegram_ops_task,
)
from services.notification_service.services.weather_command import handle_weather_command
from services.notification_service.voice_reply import build_simli_avatar_markup

logger = logging.getLogger(__name__)

_CRON_TOKEN_RE = re.compile(r"^[\d\*,/\-]+$")
_DAILY_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})\s+(.+)$", re.DOTALL)
_INTERVAL_RE = re.compile(r"^(?:every\s+)?(\d+)\s*([mh]?)\s+(.+)$", re.IGNORECASE | re.DOTALL)


def parse_telegram_schedule_args(raw_args: str) -> dict[str, Any]:
    """Parse '/schedule <HH:MM | Nm | Nh | 5-field-cron> <prompt>' into scheduler parameters."""
    cleaned = raw_args.strip()
    if not cleaned:
        raise ValueError(
            "חסרים פרמטרים. דוגמאות:\n"
            "• /schedule 08:30 הכן לי בריף בוקר מהמיילים והיומן\n"
            "• /schedule 60m בדוק מיילים דחופים ותכין טיוטות\n"
            "• /schedule 0 9 * * 0-4 סקור PRs פתוחים ב-GitHub"
        )

    cron_parts = cleaned.split(None, 5)
    if len(cron_parts) == 6 and all(_CRON_TOKEN_RE.match(tok) for tok in cron_parts[:5]):
        prompt = cron_parts[5].strip()
        if prompt:
            return {
                "cron_expression": " ".join(cron_parts[:5]),
                "interval_minutes": 60,
                "prompt": prompt,
            }

    daily_match = _DAILY_TIME_RE.match(cleaned)
    if daily_match:
        hour, minute, prompt = int(daily_match.group(1)), int(daily_match.group(2)), daily_match.group(3).strip()
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("שעה לא תקינה — יש להזין בפורמט HH:MM (למשל 08:30).")
        if not prompt:
            raise ValueError("יש להזין תיאור משימה אחרי השעה.")
        return {
            "cron_expression": f"{minute} {hour} * * *",
            "interval_minutes": 1440,
            "prompt": prompt,
        }

    interval_match = _INTERVAL_RE.match(cleaned)
    if interval_match:
        amount = int(interval_match.group(1))
        unit = interval_match.group(2).lower()
        prompt = interval_match.group(3).strip()
        minutes = amount * 60 if unit == "h" else amount
        if minutes < 1:
            raise ValueError("מרווח הזמן חייב להיות דקה אחת לפחות.")
        if not prompt:
            raise ValueError("יש להזין תיאור משימה אחרי מרווח הזמן.")
        return {"cron_expression": None, "interval_minutes": minutes, "prompt": prompt}

    raise ValueError(
        "פורמט תזמון לא זוהה. דוגמאות לשימוש:\n"
        "• /schedule 08:30 הכן לי בריף בוקר מהמיילים והיומן\n"
        "• /schedule 60m בדוק מיילים דחופים ותכין טיוטות\n"
        "• /schedule 2h בדוק PRs חדשים ב-GitHub\n"
        "• /schedule 0 9 * * 0-4 הכן בריף בוקר לימי עבודה"
    )


async def _process_telegram_message(message: dict[str, Any]) -> dict[str, Any]:
    """Process an incoming Telegram text, voice, photo, reply-to-edit, or slash command."""
    if (message.get("from") or {}).get("is_bot") is True:
        return {"ok": True, "source": "telegram", "type": "ignored_bot"}

    chat_id = str((message.get("chat") or {}).get("id") or "")
    text = str(message.get("text") or "").strip()
    if not chat_id:
        return {"ok": True, "source": "telegram", "type": "ignored_empty"}

    send_safe = resolve_hook("_telegram_send_safe", _telegram_send_safe)

    if not _is_authorized_telegram_chat(chat_id):
        logger.warning("Rejected unauthorized Telegram message from chat_id='%s'", chat_id)
        await send_safe(chat_id, "⛔ צ'אט זה אינו מורשה להפעיל משימות ב-DevWorkspace Ops Crew.")
        return {"ok": False, "source": "telegram", "type": "unauthorized", "authorized": False, "chat_id": chat_id}

    if has_voice_message(message):
        return await handle_voice_message(message, settings=settings, send_reply=send_safe)

    if has_photo_message(message):
        return await handle_photo_message(message, settings=settings, send_reply=send_safe)

    if not text:
        return {"ok": True, "source": "telegram", "type": "ignored_empty"}

    reply_msg = message.get("reply_to_message")
    if isinstance(reply_msg, dict) and not text.startswith("/"):
        replied_action_id = _extract_hitl_action_id_from_reply(reply_msg)
        if replied_action_id:
            return await _handle_edit_command(chat_id, replied_action_id, text)

    if text.startswith("/"):
        sender = message.get("from") or {}
        user_role = str(message.get("user_role") or sender.get("role") or "viewer")
        requested_by = str(sender.get("username") or sender.get("id") or f"telegram:{chat_id}")
        return await _dispatch_slash_command(
            chat_id, text, send_safe, user_role=user_role, requested_by=requested_by
        )

    return await _run_telegram_ops_task(chat_id, text)


async def _dispatch_slash_command(
    chat_id: str,
    text: str,
    send_safe: Any,
    *,
    user_role: str = "viewer",
    requested_by: str = "telegram_user",
) -> dict[str, Any]:
    cmd_token, _, rest = text.partition(" ")
    cmd = cmd_token.split("@", 1)[0].lower()
    args = rest.strip()

    if cmd in ("/start", "/help"):
        await send_safe(
            chat_id,
            f"{_build_help_text()}\n"
            "- `/weather [עיר | aqi | fire]` — תחזית מזג אוויר, איכות אוויר וסיכון שריפות\n"
            "- `/ops [status | cost | market | restart <service>]` — בקרת תפעול 24/7 מהנייד",
        )
        return {"ok": True, "source": "telegram", "type": "help", "chat_id": chat_id}

    if cmd == "/weather":
        return await handle_weather_command(chat_id, args)

    if cmd == "/ops":
        return await handle_ops_command(chat_id, args, user_role=user_role, requested_by=requested_by)

    if cmd in ("/task", "/run"):
        if not args:
            await send_safe(
                chat_id,
                "✍️ שלח משימה אחרי הפקודה (למשל: /task בדוק מיילים דחופים) — או פשוט כתוב הודעה רגילה בצ'אט!",
            )
            return {"ok": False, "source": "telegram", "type": "task", "error": "empty_prompt"}
        return await _run_telegram_ops_task(chat_id, args)

    if cmd == "/schedule":
        try:
            parsed = parse_telegram_schedule_args(args)
        except ValueError as exc:
            await send_safe(chat_id, f"⚠️ {exc}")
            return {"ok": False, "source": "telegram", "type": "schedule", "error": str(exc)}
        return await _handle_schedule_command(chat_id, parsed)

    if cmd == "/jobs":
        return await _handle_jobs_command(chat_id)
    if cmd == "/trigger":
        return await _handle_trigger_command(chat_id, args)
    if cmd in ("/deletejob", "/unschedule"):
        return await _handle_delete_job_command(chat_id, args)
    if cmd == "/pending":
        return await _handle_pending_command(chat_id)

    if cmd == "/avatar":
        avatar_text, avatar_kb = build_simli_avatar_markup(settings.simli_mini_app_url)
        await send_safe(chat_id, avatar_text, reply_markup=avatar_kb)
        return {"ok": True, "source": "telegram", "type": "avatar", "chat_id": chat_id, "has_web_app": avatar_kb is not None}

    if cmd == "/voice":
        if args.lower() in ("on", "true", "1"):
            settings.telegram_voice_reply_enabled = True
        elif args.lower() in ("off", "false", "0"):
            settings.telegram_voice_reply_enabled = False
        else:
            settings.telegram_voice_reply_enabled = not settings.telegram_voice_reply_enabled
        state_txt = "מופעל 🔊" if settings.telegram_voice_reply_enabled else "כבוי 🔇"
        await send_safe(chat_id, f"🎙️ מענה קולי אוטומטי בטלגרם כעת: **{state_txt}**")
        return {"ok": True, "source": "telegram", "type": "voice_toggle", "voice_enabled": settings.telegram_voice_reply_enabled}

    if cmd == "/email":
        if args.lower() in ("on", "true", "1"):
            settings.telegram_email_notifications_enabled = True
        elif args.lower() in ("off", "false", "0"):
            settings.telegram_email_notifications_enabled = False
        else:
            settings.telegram_email_notifications_enabled = not settings.telegram_email_notifications_enabled
        state_txt = "מופעלות 📧" if settings.telegram_email_notifications_enabled else "כבויות 🔕"
        await send_safe(chat_id, f"📬 התראות מייל אוטומטיות על פעולות בטלגרם כעת: **{state_txt}**")
        return {"ok": True, "source": "telegram", "type": "email_toggle", "email_notifications_enabled": settings.telegram_email_notifications_enabled}

    if cmd == "/edit":
        target_id, _, edit_body = args.partition(" ")
        return await _handle_edit_command(chat_id, target_id, edit_body)
    if cmd == "/clear":
        return await _handle_clear_session_command(chat_id)

    await send_safe(
        chat_id,
        f"❓ פקודה לא מוכרת '{cmd}'. שלח /help לרשימת הפקודות, או כתוב הודעה חופשית לביצוע משימה.",
    )
    return {"ok": False, "source": "telegram", "type": "unknown_command", "command": cmd}
