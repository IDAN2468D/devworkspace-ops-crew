"""Telegram message & slash-command router for notification_service."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service import multimodal
from services.notification_service.services import (
    briefing_v2_commands,
    budget_commands,
    career_commands,
    clipboard_commands,
    command_router_phase35,
    contract_commands,
    deals_commands,
    doctor_commands,
    file_relay_commands,
    focus_commands,
    il_commands,
    macro_commands,
    memory_commands,
    pc_commands,
    pc_health_commands,
    phase16_commands,
    phase28_commands,
    phone_commands,
    pr_review_commands,
    telegram_client,
    telegram_commands,
    tenant_commands,
    voice_call_handler,
)
from services.notification_service.services.batch_commands import handle_approve_low_command
from services.notification_service.services.deals_v2_commands import maybe_handle_store_link
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.document_forwarder import maybe_forward_document_message
from services.notification_service.services.ops_commands import handle_ops_command
from services.notification_service.services.schedule_parser import parse_telegram_schedule_args  # noqa: F401
from services.notification_service.services.telegram_client import (
    _is_authorized_telegram_chat,
    _telegram_send_safe,
)
from services.notification_service.services.weather_command import handle_weather_command
from services.notification_service.voice_reply import build_simli_avatar_markup

logger = logging.getLogger(__name__)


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
    if multimodal.has_voice_message(message):
        return await multimodal.handle_voice_message(message, settings=settings, send_reply=send_safe)
    if (doc_res := await maybe_forward_document_message(message, settings=settings, send_reply=send_safe)) is not None:
        return doc_res
    if multimodal.has_photo_message(message):
        return await multimodal.handle_photo_message(message, settings=settings, send_reply=send_safe)
    if isinstance(message.get("location"), dict):
        from services.notification_service.services.oref_v5_location import (
            handle_oref_location_message,
        )
        return await handle_oref_location_message(message, send_fn=send_safe)
    if not text:
        return {"ok": True, "source": "telegram", "type": "ignored_empty"}
    reply_msg = message.get("reply_to_message")
    if isinstance(reply_msg, dict) and not text.startswith("/"):
        replied_action_id = telegram_client._extract_hitl_action_id_from_reply(reply_msg)
        if replied_action_id:
            return await telegram_commands._handle_edit_command(chat_id, replied_action_id, text)

    raw_sender = message.get("from")
    user_id = raw_sender.get("id") if isinstance(raw_sender, dict) else chat_id
    if text == voice_call_handler.VOICE_CALL_BUTTON_TEXT:
        return await voice_call_handler.handle_voice_call_command(chat_id, user_id, send_fn=send_safe)

    if text.startswith("/"):
        sender = raw_sender if isinstance(raw_sender, dict) else {}
        user_role = str(message.get("user_role") or sender.get("role") or ("admin" if settings.telegram_chat_id.strip() and chat_id.strip() == settings.telegram_chat_id.strip() else "viewer"))
        requested_by = str(sender.get("username") or sender.get("id") or f"telegram:{chat_id}")
        tenant_id = str(message.get("tenant_id") or "default")
        return await _dispatch_slash_command(chat_id, text, send_safe, user_role=user_role, requested_by=requested_by, user_id=user_id, tenant_id=tenant_id)

    if (link_res := await maybe_handle_store_link(chat_id, text, tenant_id=str(message.get("tenant_id") or "default"), send_fn=send_safe)) is not None:
        return link_res
    return await telegram_commands._run_telegram_ops_task(chat_id, text)


async def _dispatch_slash_command(
    chat_id: str, text: str, send_safe: Any, *,
    user_role: str = "viewer", requested_by: str = "telegram_user", user_id: int | str | None = None, tenant_id: str = "default",
) -> dict[str, Any]:
    cmd_token, _, rest = text.partition(" ")
    cmd = cmd_token.split("@", 1)[0].lower()
    args = rest.strip()

    if cmd in ("/start", "/help"):
        await send_safe(
            chat_id,
            f"{telegram_client._build_help_text()}\n- `/weather [עיר | aqi | fire]` — תחזית מזג אוויר, איכות אוויר וסיכון שריפות\n- `/ops [status | cost | market | restart <service>]` — בקרת תפעול 24/7 מהנייד\n{phase16_commands.PHASE16_HELP_LINE}\n{pc_commands.PC_HELP_LINE}\n{pc_health_commands.PCHEALTH_HELP_LINE}\n{phone_commands.PHONE_HELP_LINE}\n{clipboard_commands.CLIP_HELP_LINE}\n{file_relay_commands.DROP_HELP_LINE}\n{macro_commands.MACRO_HELP_LINE}\n{briefing_v2_commands.BRIEFING_HELP_LINE}\n{pr_review_commands.PR_HELP_LINE}\n{memory_commands.MEMORY_HELP_LINE}\n{il_commands.IL_HELP_LINE}\n{deals_commands.DEALS_HELP_LINE}\n{phase28_commands.PHASE28_HELP_LINE}\n{focus_commands.FOCUS_HELP_LINE}\n{budget_commands.BUDGET_HELP_LINE}\n{doctor_commands.DOCTOR_HELP_LINE}\n{tenant_commands.TENANT_HELP_LINE}\n{contract_commands.CONTRACT_HELP_LINE}\n{career_commands.CAREER_HELP_LINE}\n{command_router_phase35.PHASE35_HELP_LINES}",
        )
        return {"ok": True, "source": "telegram", "type": "help", "chat_id": chat_id}
    simple_cmds = {
        "/weather": lambda: handle_weather_command(chat_id, args),
        "/ops": lambda: handle_ops_command(chat_id, args, user_role=user_role, requested_by=requested_by),
        "/pc": lambda: pc_commands.handle_pc_command(chat_id, args, user_role=user_role, user_id=user_id, requested_by=requested_by, send_fn=send_safe),
        "/pchealth": lambda: pc_health_commands.handle_pchealth_command(chat_id, args, send_fn=send_safe),
        "/phone": lambda: phone_commands.handle_phone_command(chat_id, args, user_role=user_role, user_id=user_id, requested_by=requested_by, send_fn=send_safe),
        "/clip": lambda: clipboard_commands.handle_clip_command(chat_id, args, user_role=user_role, user_id=user_id, send_fn=send_safe),
        "/drop": lambda: file_relay_commands.handle_drop_command(chat_id, args, user_role=user_role, user_id=user_id, send_fn=send_safe),
        "/pr": lambda: pr_review_commands.handle_pr_command(chat_id, args, send_fn=send_safe),
        "/briefing": lambda: briefing_v2_commands.handle_briefing_command(chat_id, args, send_fn=send_safe),
        "/macro": lambda: macro_commands.handle_macro_command(chat_id, args, user_role=user_role, user_id=user_id, requested_by=requested_by, send_fn=send_safe),
        "/memory": lambda: memory_commands.handle_memory_command(chat_id, args, user_role=user_role, requested_by=requested_by, send_fn=send_safe),
        "/focus": lambda: focus_commands.handle_focus_command(chat_id, args, user_role=user_role, user_id=user_id, requested_by=requested_by, send_fn=send_safe),
        "/budget": lambda: budget_commands.handle_budget_command(chat_id, args, send_fn=send_safe),
        "/doctor": lambda: doctor_commands.handle_doctor_command(chat_id, args, send_fn=send_safe),
        "/il": lambda: il_commands.handle_il_command(chat_id, args, send_fn=send_safe),
        "/deals": lambda: deals_commands.handle_deals_command(chat_id, args, tenant_id=tenant_id, user_role=user_role, send_fn=send_safe),
        "/contract": lambda: contract_commands.handle_contract_command(chat_id, args, tenant_id=tenant_id, send_fn=send_safe),
        "/career": lambda: career_commands.handle_career_command(chat_id, args, tenant_id=tenant_id, user_role=user_role, send_fn=send_safe),
        "/nb": lambda: phase28_commands.handle_nb_command(chat_id, args, user_role=user_role, user_id=user_id, send_fn=send_safe),
        "/scout": lambda: phase28_commands.handle_scout_command(chat_id, args, user_role=user_role, send_fn=send_safe),
        "/cal": lambda: phase28_commands.handle_cal_command(chat_id, args, user_role=user_role, send_fn=send_safe),
        "/tenant": lambda: tenant_commands.handle_tenant_command(chat_id, args, user_role=user_role, send_fn=send_safe),
        "/vault": lambda: tenant_commands.handle_vault_command(chat_id, args, user_role=user_role, requested_by=requested_by, send_fn=send_safe, hitl_service_url=settings.hitl_service_url),
        "/jobs": lambda: telegram_commands._handle_jobs_command(chat_id),
        "/trigger": lambda: telegram_commands._handle_trigger_command(chat_id, args),
        "/pending": lambda: telegram_commands._handle_pending_command(chat_id),
        "/approve_low": lambda: handle_approve_low_command(chat_id, args=args, send_fn=send_safe),
        "/call": lambda: voice_call_handler.handle_voice_call_command(chat_id, user_id, send_fn=send_safe),
        "/clear": lambda: telegram_commands._handle_clear_session_command(chat_id),
    }
    if cmd in simple_cmds:
        return await simple_cmds[cmd]()
    if cmd in command_router_phase35.PHASE35_COMMANDS:
        return await command_router_phase35.handle_phase35_command(cmd, chat_id, args, send_safe, user_role=user_role, user_id=user_id, requested_by=requested_by, tenant_id=tenant_id)
    if cmd in phase16_commands.PHASE16_COMMANDS:
        return await phase16_commands.handle_phase16_command(cmd, chat_id, args, send_safe, control_plane_url=settings.control_plane_url)
    if cmd in ("/task", "/run"):
        if not args:
            await send_safe(chat_id, "✍️ שלח משימה אחרי הפקודה (למשל: /task בדוק מיילים דחופים) — או פשוט כתוב הודעה רגילה בצ'אט!")
            return {"ok": False, "source": "telegram", "type": "task", "error": "empty_prompt"}
        return await telegram_commands._run_telegram_ops_task(chat_id, args)
    if cmd == "/schedule":
        try:
            parsed = parse_telegram_schedule_args(args)
        except ValueError as exc:
            await send_safe(chat_id, f"⚠️ {exc}")
            return {"ok": False, "source": "telegram", "type": "schedule", "error": str(exc)}
        return await telegram_commands._handle_schedule_command(chat_id, parsed)
    if cmd in ("/deletejob", "/unschedule"):
        return await telegram_commands._handle_delete_job_command(chat_id, args)
    if cmd == "/playbook":
        if not args:
            await send_safe(chat_id, "⚠️ שימוש: `/playbook <תיאור אוטומציה בשפה טבעית>`")
            return {"ok": False, "source": "telegram", "type": "playbook", "error": "empty_description"}
        return await _handle_playbook_command(chat_id, args, send_safe)
    if cmd == "/avatar":
        avatar_text, avatar_kb = build_simli_avatar_markup(settings.simli_mini_app_url)
        await send_safe(chat_id, avatar_text, reply_markup=avatar_kb)
        return {"ok": True, "source": "telegram", "type": "avatar", "chat_id": chat_id, "has_web_app": avatar_kb is not None}
    if cmd == "/voice":
        settings.telegram_voice_reply_enabled = True if args.lower() in ("on", "true", "1") else False if args.lower() in ("off", "false", "0") else not settings.telegram_voice_reply_enabled
        await send_safe(chat_id, f"🎙️ מענה קולי אוטומטי בטלגרם כעת: **{'מופעל 🔊' if settings.telegram_voice_reply_enabled else 'כבוי 🔇'}**")
        return {"ok": True, "source": "telegram", "type": "voice_toggle", "voice_enabled": settings.telegram_voice_reply_enabled}
    if cmd == "/email":
        settings.telegram_email_notifications_enabled = True if args.lower() in ("on", "true", "1") else False if args.lower() in ("off", "false", "0") else not settings.telegram_email_notifications_enabled
        await send_safe(chat_id, f"📬 התראות מייל אוטומטיות על פעולות בטלגרם כעת: **{'מופעלות 📧' if settings.telegram_email_notifications_enabled else 'כבויות 🔕'}**")
        return {"ok": True, "source": "telegram", "type": "email_toggle", "email_notifications_enabled": settings.telegram_email_notifications_enabled}
    if cmd == "/edit":
        return await telegram_commands._handle_edit_command(chat_id, *args.partition(" ")[::2])
    await send_safe(chat_id, f"❓ פקודה לא מוכרת '{cmd}'. שלח /help לרשימת הפקודות, או כתוב הודעה חופשית לביצוע משימה.")
    return {"ok": False, "source": "telegram", "type": "unknown_command", "command": cmd}


async def _handle_playbook_command(chat_id: str, description: str, send_safe: Any) -> dict[str, Any]:
    import httpx
    url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/playbooks/compile"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json={"description": description, "tenant_id": "default"})
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        from services.ops_agent_service.playbook_compiler import PlaybookCompiler
        data = {"playbook": PlaybookCompiler().compile(description, tenant_id="default").model_dump(mode="json"), "source": "local_fallback"}
    pb = data.get("playbook") or data
    await send_safe(chat_id, f"🧩 Playbook קומפל: `{pb.get('playbook_id', 'pb')}` ({len(pb.get('steps') or [])} שלבים) — ממתין לאישור HITL.")
    return {"ok": True, "source": "telegram", "type": "playbook", "result": data}
