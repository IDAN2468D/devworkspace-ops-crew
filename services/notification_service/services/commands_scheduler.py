"""Telegram scheduler slash-command handlers (/schedule, /jobs, /trigger, /deletejob)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx

from services.notification_service.email_channel import send_telegram_action_email
from services.notification_service.services.commands_hitl import _send_safe
from services.notification_service.services.dispatcher import dispatcher, resolve_hook, settings
from services.notification_service.telegram_ui import format_jobs_list_card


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
        settings=settings, dispatcher=dispatcher, event_type="telegram.schedule.created",
        subject=f"DevWorkspace Ops — נוצרה משימה מתוזמנת ({job_id})", body=msg,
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
        settings=settings, dispatcher=dispatcher, event_type="telegram.schedule.triggered",
        subject=f"DevWorkspace Ops — הופעלה משימה מתוזמנת ({target})", body=msg,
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
        settings=settings, dispatcher=dispatcher, event_type="telegram.schedule.deleted",
        subject=f"DevWorkspace Ops — נמחקה משימה מתוזמנת ({target})",
        body=f"המשימה המתוזמנת '{target}' נמחקה דרך הטלגרם.",
    )
    return {"ok": True, "source": "telegram", "type": "deletejob", "job_id": target}
