"""Telegram task execution handler and re-exports for scheduler commands."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from services.notification_service.channels import build_telegram_payload
from services.notification_service.email_channel import send_telegram_action_email
from services.notification_service.services.commands_hitl import _send_safe
from services.notification_service.services.commands_scheduler import (  # noqa: F401
    _handle_delete_job_command,
    _handle_jobs_command,
    _handle_schedule_command,
    _handle_trigger_command,
)
from services.notification_service.services.dispatcher import (
    _notified_hitl_action_ids,
    dispatcher,
    resolve_hook,
    settings,
)
from services.notification_service.services.telegram_client import (
    _format_executed_actions_block,
    _telegram_api_post,
)
from services.notification_service.telegram_ui import format_hitl_card, format_task_result_card
from services.notification_service.voice_reply import send_telegram_voice_reply

logger = logging.getLogger(__name__)


async def _run_telegram_ops_task(chat_id: str, prompt: str) -> dict[str, Any]:
    """Execute a free-text or /task request against ops-agent-service and reply in Telegram."""
    api_post = resolve_hook("_telegram_api_post", _telegram_api_post)
    await api_post("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    await _send_safe(chat_id, "⏳ קיבלתי! מפעיל את צוות הסוכנים ומבצע את המשימה...")

    url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run"
    req_json = {
        "prompt": prompt,
        "session_id": f"telegram:{chat_id}",
        "auto_approve": settings.telegram_auto_execute,
        "source": "telegram",
    }
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, json=req_json)
            resp.raise_for_status()
            data = resp.json()
    except httpx.TimeoutException as exc:
        logger.warning("Telegram ops task timed out for chat '%s': %s", chat_id, exc or type(exc).__name__)
        await _send_safe(
            chat_id,
            "⏳ הבקשה ל-ops-agent-service חרגה מזמן ההמתנה (Timeout — ייתכן עומס זמני ב-Gemini). נסה לשלוח שוב בעוד רגע.",
        )
        return {"ok": False, "source": "telegram", "type": "task", "chat_id": chat_id, "error": str(exc) or type(exc).__name__}
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        logger.warning("Telegram ops task failed for chat '%s': %s", chat_id, detail)
        await _send_safe(chat_id, f"⚠️ שגיאה בהרצת המשימה מול ops-agent-service: {detail}")
        return {"ok": False, "source": "telegram", "type": "task", "chat_id": chat_id, "error": detail}

    supervisor_output = str(data.get("supervisor_output") or "המשימה הושלמה.")
    executed_actions = data.get("executed_actions") or []
    pending_actions = data.get("pending_actions") or []
    reply_text = format_task_result_card(supervisor_output, _format_executed_actions_block(executed_actions))
    await _send_safe(chat_id, reply_text)

    if settings.telegram_voice_reply_enabled and settings.telegram_bot_token:
        await send_telegram_voice_reply(chat_id, supervisor_output, settings)

    for act in pending_actions:
        action_id = str(act.get("action_id") or "").strip()
        if not action_id or action_id in _notified_hitl_action_ids:
            continue
        _notified_hitl_action_ids.add(action_id)
        inner = act.get("payload") if isinstance(act.get("payload"), dict) else {}
        dry_run_preview = act.get("dry_run_preview") or inner.get("dry_run_preview")
        card_text = format_hitl_card(
            action_id=action_id,
            agent_name=str(act.get("agent_name") or "OpsAgent"),
            action_type=str(act.get("action_type") or "action"),
            summary=str(act.get("summary") or ""),
            dry_run_preview=dry_run_preview,
        )
        kb = build_telegram_payload(chat_id=chat_id, text=card_text, action_id=action_id, include_edit=True).get(
            "reply_markup"
        )
        await _send_safe(chat_id, card_text, reply_markup=kb)

    email_body = f"בקשה מהטלגרם: {prompt}\n\n{reply_text}"
    if pending_actions:
        pending_lines = [
            f"• [{a.get('action_type') or 'action'}] {a.get('summary') or ''} (ID: {a.get('action_id') or ''})"
            for a in pending_actions
        ]
        email_body += "\n\n🛡️ פעולות הממתינות לאישור (HITL):\n" + "\n".join(pending_lines)
    send_email = resolve_hook("send_telegram_action_email", send_telegram_action_email)
    await send_email(
        settings=settings,
        dispatcher=dispatcher,
        event_type="telegram.task.completed",
        subject=f"DevWorkspace Ops — סיכום פעולה מהטלגרם: {prompt[:60]}",
        body=email_body,
    )
    return {
        "ok": True,
        "source": "telegram",
        "type": "task",
        "chat_id": chat_id,
        "auto_approve": settings.telegram_auto_execute,
        "executed_actions_count": len(executed_actions),
        "pending_actions_count": len(pending_actions),
        "supervisor_output": supervisor_output,
    }
