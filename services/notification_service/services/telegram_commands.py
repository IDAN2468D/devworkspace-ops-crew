"""Telegram slash-command and free-text task execution handlers."""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException

from services.notification_service.channels import build_telegram_payload
from services.notification_service.email_channel import send_telegram_action_email
from services.notification_service.services.dispatcher import (
    _forward_edit_to_hitl,
    _notified_hitl_action_ids,
    dispatcher,
    resolve_hook,
    settings,
)
from services.notification_service.services.telegram_client import (
    _format_executed_actions_block,
    _telegram_api_post,
    _telegram_send_safe,
)
from services.notification_service.telegram_ui import (
    format_hitl_card,
    format_jobs_list_card,
    format_task_result_card,
)
from services.notification_service.voice_reply import send_telegram_voice_reply

logger = logging.getLogger(__name__)


async def _send_safe(chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    fn = resolve_hook("_telegram_send_safe", _telegram_send_safe)
    await fn(chat_id, text, reply_markup=reply_markup)


async def _handle_edit_command(chat_id: str, action_id: str, raw_edit: str) -> dict[str, Any]:
    """Parse an edit body (plain text or JSON) and PATCH the pending HITL action."""
    cleaned = raw_edit.strip()
    if not action_id.strip() or not cleaned:
        await _send_safe(chat_id, "⚠️ שימוש: /edit <action_id> <טקסט מעודכן או JSON>")
        return {"ok": False, "source": "telegram", "type": "edit", "error": "missing_args"}

    patch_payload: dict[str, Any]
    if cleaned.startswith("{"):
        try:
            parsed = json.loads(cleaned)
            patch_payload = parsed if isinstance(parsed, dict) else {"summary": cleaned}
        except json.JSONDecodeError:
            patch_payload = {"summary": cleaned, "payload": {"body": cleaned}}
    else:
        patch_payload = {"summary": cleaned, "payload": {"body": cleaned}}
    patch_payload.setdefault("edited_via", "telegram")

    try:
        hitl_resp = await _forward_edit_to_hitl(action_id=action_id.strip(), patch_payload=patch_payload)
    except HTTPException as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה בעדכון פעולה '{action_id}': {exc.detail}")
        return {"ok": False, "source": "telegram", "type": "edit", "action_id": action_id, "error": str(exc.detail)}

    kb = build_telegram_payload(chat_id=chat_id, text="", action_id=action_id.strip(), include_edit=True).get(
        "reply_markup"
    )
    await _send_safe(
        chat_id,
        f"✏️ פעולה `{action_id.strip()}` עודכנה בהצלחה!\n• תוכן מעודכן: {cleaned[:300]}",
        reply_markup=kb,
    )
    return {
        "ok": True,
        "source": "telegram",
        "type": "edit",
        "action_id": action_id.strip(),
        "patch": patch_payload,
        "hitl_response": hitl_resp,
    }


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
    except Exception as exc:
        logger.warning("Telegram ops task failed for chat '%s': %s", chat_id, exc)
        await _send_safe(chat_id, f"⚠️ שגיאה בהרצת המשימה מול ops-agent-service: {exc}")
        return {"ok": False, "source": "telegram", "type": "task", "chat_id": chat_id, "error": str(exc)}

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


async def _handle_schedule_command(chat_id: str, parsed: dict[str, Any]) -> dict[str, Any]:
    job_id = f"tg_{uuid4().hex[:8]}"
    prompt, cron_expr, interval_minutes = parsed["prompt"], parsed["cron_expression"], parsed["interval_minutes"]
    job_payload = {
        "job_id": job_id,
        "name": prompt[:60],
        "job_type": "ops_run",
        "interval_minutes": interval_minutes,
        "cron_expression": cron_expr,
        "enabled": True,
        "payload": {"prompt": prompt, "auto_approve": settings.telegram_auto_execute, "source": "telegram_scheduler"},
    }
    url = f"{settings.scheduler_service_url.rstrip('/')}/api/v1/scheduler/jobs"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=job_payload)
            if resp.status_code >= 400:
                raise RuntimeError(str(resp.json().get("detail", resp.text)))
            created = resp.json()
    except Exception as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה ביצירת משימה מתוזמנת: {exc}")
        return {"ok": False, "source": "telegram", "type": "schedule", "error": str(exc)}

    schedule_desc = f"Cron: {cron_expr} (UTC)" if cron_expr else f"כל {interval_minutes} דקות"
    msg = (
        "⏰ המשימה המתוזמנת נוצרה בהצלחה!\n"
        f"• מזהה: {created.get('job_id', job_id)}\n• תזמון: {schedule_desc}\n• משימה: {prompt}\n\n"
        f"להפעלה מיידית שלח: /trigger {job_id}\nלמחיקה שלח: /deletejob {job_id}"
    )
    await _send_safe(chat_id, msg)
    send_email = resolve_hook("send_telegram_action_email", send_telegram_action_email)
    await send_email(
        settings=settings,
        dispatcher=dispatcher,
        event_type="telegram.schedule.created",
        subject=f"DevWorkspace Ops — נוצרה משימה מתוזמנת ({job_id})",
        body=msg,
    )
    return {"ok": True, "source": "telegram", "type": "schedule", "job_id": job_id, "job": created}


async def _handle_jobs_command(chat_id: str) -> dict[str, Any]:
    url = f"{settings.scheduler_service_url.rstrip('/')}/api/v1/scheduler/jobs"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            jobs = resp.json()
    except Exception as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה בשליפת משימות מתוזמנות: {exc}")
        return {"ok": False, "source": "telegram", "type": "jobs", "error": str(exc)}

    if not jobs:
        await _send_safe(chat_id, "📭 אין כרגע משימות מתוזמנות פעילות.")
        return {"ok": True, "source": "telegram", "type": "jobs", "count": 0}
    await _send_safe(chat_id, format_jobs_list_card(jobs))
    return {"ok": True, "source": "telegram", "type": "jobs", "count": len(jobs)}


async def _handle_trigger_command(chat_id: str, job_id: str) -> dict[str, Any]:
    target = job_id.strip()
    if not target:
        await _send_safe(chat_id, "⚠️ שימוש: /trigger <job_id> (למשל /trigger morning_brief)")
        return {"ok": False, "source": "telegram", "type": "trigger", "error": "missing_job_id"}

    await _send_safe(chat_id, f"⏳ מפעיל כעת את המשימה המתוזמנת '{target}'...")
    url = f"{settings.scheduler_service_url.rstrip('/')}/api/v1/scheduler/jobs/{target}/trigger"
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url)
            if resp.status_code == 404:
                await _send_safe(chat_id, f"⚠️ משימה '{target}' לא נמצאה. שלח /jobs לרשימה.")
                return {"ok": False, "source": "telegram", "type": "trigger", "error": "not_found"}
            resp.raise_for_status()
            result = resp.json()
    except Exception as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה בהפעלת '{target}': {exc}")
        return {"ok": False, "source": "telegram", "type": "trigger", "error": str(exc)}

    last_status = result.get("last_status", "unknown")
    out = (result.get("last_result") or {}).get("supervisor_output") or ""
    msg = f"✅ משימה '{target}' הסתיימה בסטטוס: {last_status}" + (f"\n\n{out}" if out else "")
    await _send_safe(chat_id, msg)
    send_email = resolve_hook("send_telegram_action_email", send_telegram_action_email)
    await send_email(
        settings=settings,
        dispatcher=dispatcher,
        event_type="telegram.schedule.triggered",
        subject=f"DevWorkspace Ops — הופעלה משימה מתוזמנת ({target})",
        body=msg,
    )
    return {"ok": True, "source": "telegram", "type": "trigger", "job_id": target, "status": last_status}


async def _handle_delete_job_command(chat_id: str, job_id: str) -> dict[str, Any]:
    target = job_id.strip()
    if not target:
        await _send_safe(chat_id, "⚠️ שימוש: /deletejob <job_id>")
        return {"ok": False, "source": "telegram", "type": "deletejob", "error": "missing_job_id"}

    url = f"{settings.scheduler_service_url.rstrip('/')}/api/v1/scheduler/jobs/{target}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(url)
            if resp.status_code == 404:
                await _send_safe(chat_id, f"⚠️ משימה '{target}' לא נמצאה.")
                return {"ok": False, "source": "telegram", "type": "deletejob", "error": "not_found"}
            resp.raise_for_status()
    except Exception as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה במחיקת '{target}': {exc}")
        return {"ok": False, "source": "telegram", "type": "deletejob", "error": str(exc)}

    await _send_safe(chat_id, f"🗑️ המשימה המתוזמנת '{target}' נמחקה בהצלחה.")
    send_email = resolve_hook("send_telegram_action_email", send_telegram_action_email)
    await send_email(
        settings=settings,
        dispatcher=dispatcher,
        event_type="telegram.schedule.deleted",
        subject=f"DevWorkspace Ops — נמחקה משימה מתוזמנת ({target})",
        body=f"המשימה המתוזמנת '{target}' נמחקה דרך הטלגרם.",
    )
    return {"ok": True, "source": "telegram", "type": "deletejob", "job_id": target}


async def _handle_pending_command(chat_id: str) -> dict[str, Any]:
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/pending"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            pending = resp.json()
    except Exception as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה בשליפת תור HITL: {exc}")
        return {"ok": False, "source": "telegram", "type": "pending", "error": str(exc)}

    if not pending:
        await _send_safe(chat_id, "✅ אין כרגע פעולות הממתינות לאישור בתור ה-HITL.")
        return {"ok": True, "source": "telegram", "type": "pending", "count": 0}

    for act in pending[:10]:
        action_id = str(act.get("action_id") or "")
        inner = act.get("payload") if isinstance(act.get("payload"), dict) else {}
        dry_run_preview = act.get("dry_run_preview") or inner.get("dry_run_preview")
        text = format_hitl_card(
            action_id=action_id,
            agent_name=str(act.get("agent_name") or "OpsAgent"),
            action_type=str(act.get("action_type") or "action"),
            summary=str(act.get("summary") or ""),
            dry_run_preview=dry_run_preview,
        )
        kb = build_telegram_payload(chat_id=chat_id, text=text, action_id=action_id, include_edit=True).get(
            "reply_markup"
        )
        await _send_safe(chat_id, text, reply_markup=kb)
    return {"ok": True, "source": "telegram", "type": "pending", "count": len(pending)}


async def _handle_clear_session_command(chat_id: str) -> dict[str, Any]:
    url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/sessions/telegram:{chat_id}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(url)
            resp.raise_for_status()
    except Exception as exc:
        await _send_safe(chat_id, f"⚠️ שגיאה בניקוי זיכרון השיחה: {exc}")
        return {"ok": False, "source": "telegram", "type": "clear", "error": str(exc)}

    await _send_safe(chat_id, "🧹 זיכרון השיחה של הצ'אט מול הסוכנים אופס בהצלחה.")
    return {"ok": True, "source": "telegram", "type": "clear", "chat_id": chat_id}
