import asyncio
import hmac
import html
import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from services.notification_service.channels import (
    NotificationDispatcher,
    NotificationRecord,
    TelegramLiveProgress,
    build_telegram_payload,
)
from services.notification_service.config import get_notification_settings
from services.notification_service.multimodal import (
    handle_photo_message,
    handle_voice_message,
    has_photo_message,
    has_voice_message,
)
from shared.errors import register_error_handlers
from shared.events import (
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    KafkaEventBus,
)
from shared.observability import register_observability
from shared.schemas import DomainEvent
from shared.tracing import init_tracing

logger = logging.getLogger(__name__)

TOPIC_CI_DIAGNOSIS_READY = "ci.diagnosis.ready"

SUBSCRIBED_TOPICS = [
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    TOPIC_CI_DIAGNOSIS_READY,
]

_HITL_ACTION_ID_RE = re.compile(
    r"(?:Action ID|מזהה)\s*:\s*`?([A-Za-z0-9_-]+)`?",
    re.IGNORECASE,
)

_HITL_APPROVE_SINGLE = {
    "תאשר",
    "אשר",
    "מאשר",
    "מאושר",
    "תאשר ושלח",
    "אשר ושלח",
    "תאשר ותשלח",
    "אשר ותשלח",
    "תאשר את זה",
    "אשר את זה",
    "תאשר בבקשה",
    "אשר בבקשה",
    "כן תאשר",
    "כן אשר",
    "כן שלח",
    "כן תשלח",
    "שלח את זה",
    "תשלח את זה",
    "בצע",
    "תבצע",
    "תאשר ותבצע",
    "אשר ובצע",
    "approve",
    "approved",
    "confirm",
    "yes approve",
    "approve it",
    "approve and send",
    "send it",
}
_HITL_APPROVE_ALL = {
    "תאשר הכל",
    "אשר הכל",
    "תאשר את הכל",
    "אשר את הכל",
    "תאשר כולם",
    "אשר כולם",
    "approve all",
    "confirm all",
}
_HITL_REJECT_SINGLE = {
    "דחה",
    "תדחה",
    "בטל",
    "תבטל",
    "דחה את זה",
    "בטל את זה",
    "תדחה את זה",
    "תבטל את זה",
    "לא לאשר",
    "אל תשלח",
    "אל תבצע",
    "reject",
    "cancel",
    "deny",
    "decline",
    "reject it",
    "cancel it",
    "no cancel",
}
_HITL_REJECT_ALL = {
    "דחה הכל",
    "תדחה הכל",
    "בטל הכל",
    "תבטל הכל",
    "בטל את הכל",
    "דחה את הכל",
    "reject all",
    "cancel all",
}


def _parse_natural_hitl_decision(text: str) -> tuple[bool, bool] | None:
    """Return (approve, apply_all) if text is a short natural-language HITL decision, else None."""
    cleaned = re.sub(r"[.!?,:;\"'`👍✅❌🙏]+", " ", text.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return None
    if cleaned in _HITL_APPROVE_ALL:
        return True, True
    if cleaned in _HITL_APPROVE_SINGLE:
        return True, False
    if cleaned in _HITL_REJECT_ALL:
        return False, True
    if cleaned in _HITL_REJECT_SINGLE:
        return False, False
    return None


def _is_recent_hitl_action(action: dict[str, Any], since: datetime) -> bool:
    """Return True if the HITL action was created at or after `since` (or has no created_at)."""
    raw_ts = action.get("created_at")
    if not raw_ts:
        return True
    try:
        parsed = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed >= (since - timedelta(seconds=10))
    except ValueError:
        return True

TELEGRAM_MAX_CHUNK_LEN = 3800
_CRON_TOKEN_RE = re.compile(r"^[\d\*,/\-]+$")
_DAILY_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})\s+(.+)$", re.DOTALL)
_INTERVAL_RE = re.compile(r"^(?:every\s+)?(\d+)\s*([mh]?)\s+(.+)$", re.IGNORECASE | re.DOTALL)

settings = get_notification_settings()
dispatcher = NotificationDispatcher(settings=settings)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


class TestNotificationRequest(BaseModel):
    message: str = Field(..., min_length=1)
    title: str | None = "Test Notification"
    action_id: str | None = None
    channels: list[str] | None = None


class SlackInteractiveRequest(BaseModel):
    action_id: str | None = None
    approve: bool | None = None
    decision: str | None = None
    note: str | None = None
    actions: list[dict[str, Any]] | None = None


def _parse_decision_token(data: str) -> tuple[bool, str]:
    """Parse 'approve:<action_id>' or 'reject:<action_id>' callback tokens."""
    if ":" not in data:
        raise HTTPException(
            status_code=400,
            detail="Invalid callback_data format; expected 'approve:<action_id>' or 'reject:<action_id>'",
        )
    verb, action_id = data.split(":", 1)
    verb_norm = verb.strip().lower()
    action_id_norm = action_id.strip()
    if verb_norm not in ("approve", "reject") or not action_id_norm:
        raise HTTPException(
            status_code=400,
            detail="Invalid callback_data; verb must be 'approve' or 'reject' with a non-empty action_id",
        )
    return verb_norm == "approve", action_id_norm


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

    # 1) 5-field cron prefix: "<m> <h> <dom> <mon> <dow> <prompt>"
    cron_parts = cleaned.split(None, 5)
    if len(cron_parts) == 6 and all(_CRON_TOKEN_RE.match(tok) for tok in cron_parts[:5]):
        prompt = cron_parts[5].strip()
        if prompt:
            return {
                "cron_expression": " ".join(cron_parts[:5]),
                "interval_minutes": 60,
                "prompt": prompt,
            }

    # 2) Daily HH:MM shorthand: "08:30 <prompt>"
    daily_match = _DAILY_TIME_RE.match(cleaned)
    if daily_match:
        hour = int(daily_match.group(1))
        minute = int(daily_match.group(2))
        prompt = daily_match.group(3).strip()
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("שעה לא תקינה — יש להזין בפורמט HH:MM (למשל 08:30).")
        if not prompt:
            raise ValueError("יש להזין תיאור משימה אחרי השעה.")
        return {
            "cron_expression": f"{minute} {hour} * * *",
            "interval_minutes": 1440,
            "prompt": prompt,
        }

    # 3) Interval in minutes/hours: "30m <prompt>", "2h <prompt>", "45 <prompt>"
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
        return {
            "cron_expression": None,
            "interval_minutes": minutes,
            "prompt": prompt,
        }

    raise ValueError(
        "פורמט תזמון לא זוהה. דוגמאות לשימוש:\n"
        "• /schedule 08:30 הכן לי בריף בוקר מהמיילים והיומן\n"
        "• /schedule 60m בדוק מיילים דחופים ותכין טיוטות\n"
        "• /schedule 2h בדוק PRs חדשים ב-GitHub\n"
        "• /schedule 0 9 * * 0-4 הכן בריף בוקר לימי עבודה"
    )


def _split_telegram_message(text: str, max_len: int = TELEGRAM_MAX_CHUNK_LEN) -> list[str]:
    """Split long agent responses on newline boundaries to stay within Telegram's 4096-char limit."""
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_len:
        split_idx = remaining.rfind("\n", 0, max_len)
        if split_idx <= 0:
            split_idx = max_len
        chunks.append(remaining[:split_idx].rstrip())
        remaining = remaining[split_idx:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


async def _forward_decision_to_hitl(
    action_id: str,
    approve: bool,
    note: str,
) -> dict[str, Any]:
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}/decide"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json={"approve": approve, "note": note})
    except httpx.HTTPError as exc:
        logger.warning("Failed to contact HITL service for action '%s': %s", action_id, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Unable to reach HITL service: {exc}",
        ) from exc

    if resp.status_code >= 400:
        detail: Any
        try:
            body = resp.json()
            detail = body.get("detail", body)
        except Exception:
            detail = resp.text or f"HITL service returned HTTP {resp.status_code}"
        raise HTTPException(status_code=resp.status_code, detail=detail)

    return resp.json()


async def _forward_edit_to_hitl(
    action_id: str,
    patch_payload: dict[str, Any],
) -> dict[str, Any]:
    """Forward a Telegram Reply-to-Edit or /edit update to PATCH /api/v1/hitl/{action_id}."""
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.patch(url, json=patch_payload)
    except httpx.HTTPError as exc:
        logger.warning("Failed to patch HITL action '%s': %s", action_id, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Unable to reach HITL service: {exc}",
        ) from exc

    if resp.status_code >= 400:
        detail: Any
        try:
            body = resp.json()
            detail = body.get("detail", body)
        except Exception:
            detail = resp.text or f"HITL service returned HTTP {resp.status_code}"
        raise HTTPException(status_code=resp.status_code, detail=detail)

    return resp.json()


def _extract_hitl_action_id_from_reply(reply_message: dict[str, Any]) -> str | None:
    """Extract a HITL action_id from a replied-to Telegram message's text or inline keyboard."""
    reply_text = str(reply_message.get("text") or reply_message.get("caption") or "")
    match = _HITL_ACTION_ID_RE.search(reply_text)
    if match:
        return match.group(1)
    keyboard = (reply_message.get("reply_markup") or {}).get("inline_keyboard") or []
    for row in keyboard:
        if not isinstance(row, list):
            continue
        for btn in row:
            cb = str((btn or {}).get("callback_data") or "")
            if cb.startswith(("approve:", "edit:", "reject:")):
                _, _, aid = cb.partition(":")
                if aid.strip():
                    return aid.strip()
    return None


async def _handle_edit_command(chat_id: str, action_id: str, raw_edit: str) -> dict[str, Any]:
    """Parse an edit body (plain text or JSON) and PATCH the pending HITL action."""
    cleaned = raw_edit.strip()
    if not action_id.strip() or not cleaned:
        await _telegram_send_safe(chat_id, "⚠️ שימוש: /edit <action_id> <טקסט מעודכן או JSON>")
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
        await _telegram_send_safe(chat_id, f"⚠️ שגיאה בעדכון פעולה '{action_id}': {exc.detail}")
        return {"ok": False, "source": "telegram", "type": "edit", "action_id": action_id, "error": str(exc.detail)}

    kb = build_telegram_payload(chat_id=chat_id, text="", action_id=action_id.strip(), include_edit=True).get(
        "reply_markup"
    )
    await _telegram_send_safe(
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


async def handle_kafka_event(topic: str, event: DomainEvent) -> None:
    """Format Kafka domain events into mobile alerts and dispatch via Telegram/Slack."""
    payload = event.payload

    if topic == TOPIC_HITL_ACTION_REQUESTED or event.event_type == TOPIC_HITL_ACTION_REQUESTED:
        action_id = str(payload.get("action_id") or event.event_id[:8])
        if action_id in _notified_hitl_action_ids:
            return
        _notified_hitl_action_ids.add(action_id)
        agent_name = str(payload.get("agent_name") or "UnknownAgent")
        action_type = str(payload.get("action_type") or "action")
        summary = str(payload.get("summary") or "Pending approval required")
        text = (
            f"*HITL Approval Requested*\n"
            f"• Action ID: `{action_id}`\n"
            f"• Agent: `{agent_name}`\n"
            f"• Type: `{action_type}`\n"
            f"• Summary: {summary}"
        )
        await dispatcher.dispatch(
            text=text,
            event_type=event.event_type,
            action_id=action_id,
            title="HITL Approval Requested",
        )
        return

    if topic == TOPIC_OPS_RUN_COMPLETED or event.event_type == TOPIC_OPS_RUN_COMPLETED:
        if payload.get("source") == "telegram":
            # Interactive Telegram runs already receive the full response directly in chat
            return
        summary = str(payload.get("summary") or "Ops run finished")
        pending_count = payload.get("pending_actions_count", 0)
        text = (
            f"*Ops Crew Run Completed*\n"
            f"• Pending HITL actions: `{pending_count}`\n"
            f"• Summary: {summary[:280]}"
        )
        await dispatcher.dispatch(
            text=text,
            event_type=event.event_type,
            title="Ops Crew Run Completed",
        )
        return

    if topic == TOPIC_SCHEDULER_JOB_EXECUTED or event.event_type == TOPIC_SCHEDULER_JOB_EXECUTED:
        job_id = str(payload.get("job_id") or "unknown")
        name = str(payload.get("name") or job_id)
        status = str(payload.get("status") or "unknown")
        job_type = str(payload.get("job_type") or "job")
        result_obj = payload.get("result")
        extra_summary = ""
        if isinstance(result_obj, dict) and result_obj.get("supervisor_output"):
            out_snippet = str(result_obj["supervisor_output"])[:500]
            extra_summary = f"\n• Output:\n{out_snippet}"
        text = (
            f"*Scheduled Job Executed*\n"
            f"• Job: `{name}` (`{job_id}`)\n"
            f"• Type: `{job_type}`\n"
            f"• Status: `{status}`"
            f"{extra_summary}"
        )
        await dispatcher.dispatch(
            text=text,
            event_type=event.event_type,
            title="Scheduled Job Executed",
        )
        return

    if topic == TOPIC_CI_DIAGNOSIS_READY or event.event_type == TOPIC_CI_DIAGNOSIS_READY:
        action_id = str(payload.get("action_id") or f"ci_{event.event_id[:8]}")
        repo = str(payload.get("repository") or "unknown/repo")
        workflow = str(payload.get("workflow_name") or "CI")
        run_id = payload.get("run_id") or "n/a"
        root_cause = str(payload.get("root_cause") or "Root cause analysis unavailable")
        patch = str(payload.get("patch_suggestion") or payload.get("fix_proposal") or "No patch suggested")
        text = (
            f"*CI Self-Healing Diagnosis Ready*\n"
            f"• Action ID: `{action_id}`\n"
            f"• Repo: `{repo}` | Workflow: `{workflow}` (run `{run_id}`)\n"
            f"• Root Cause: {root_cause[:400]}\n"
            f"• Patch Suggestion:\n```\n{patch[:800]}\n```"
        )
        await dispatcher.dispatch(
            text=text,
            event_type=TOPIC_CI_DIAGNOSIS_READY,
            action_id=action_id,
            title="CI Self-Healing Diagnosis Ready",
            channels=["telegram"],
            include_edit=True,
        )
        return

    logger.debug("Ignoring unhandled topic=%s event_type=%s", topic, event.event_type)


_telegram_poll_task: asyncio.Task[None] | None = None
_telegram_bg_tasks: set[asyncio.Task[Any]] = set()
_notified_hitl_action_ids: set[str] = set()
_BOLD_MD_RE = re.compile(r"\*\*(.+?)\*\*")
_CODE_MD_RE = re.compile(r"`([^`\n]+)`")


def _markdown_to_telegram_html(text: str) -> str:
    """Escape HTML and convert Markdown **bold** and `code` into valid Telegram HTML."""
    escaped = html.escape(text, quote=False)
    escaped = _BOLD_MD_RE.sub(r"<b>\1</b>", escaped)
    escaped = _CODE_MD_RE.sub(r"<code>\1</code>", escaped)
    return escaped


async def _telegram_api_post(method: str, payload: dict[str, Any]) -> bool:
    """Best-effort call to Telegram Bot API; returns True on 2xx success."""
    if not settings.telegram_bot_token:
        return True
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            return True
    except Exception as exc:
        logger.warning("Telegram API '%s' call failed: %s", method, exc)
        return False


async def _telegram_send_safe(
    chat_id: str,
    text: str,
    reply_markup: dict[str, Any] | None = None,
) -> None:
    """Send Telegram message chunks formatted as HTML (<b>, <code>) with plain-text fallback."""
    if not chat_id:
        return
    chunks = _split_telegram_message(text)
    for idx, chunk in enumerate(chunks):
        html_chunk = _markdown_to_telegram_html(chunk)
        msg_payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": html_chunk,
            "parse_mode": "HTML",
        }
        if reply_markup is not None and idx == len(chunks) - 1:
            msg_payload["reply_markup"] = reply_markup
        ok = await _telegram_api_post("sendMessage", msg_payload)
        if not ok:
            fallback_payload: dict[str, Any] = {"chat_id": chat_id, "text": chunk}
            if reply_markup is not None and idx == len(chunks) - 1:
                fallback_payload["reply_markup"] = reply_markup
            await _telegram_api_post("sendMessage", fallback_payload)


async def _register_telegram_bot_commands() -> None:
    """Register bot slash-command menu in Telegram mobile/desktop UI."""
    commands = [
        {"command": "help", "description": "מדריך שימוש ופקודות הבוט"},
        {"command": "task", "description": "הרצת משימה מיידית בביצוע אוטומטי"},
        {"command": "schedule", "description": "יצירת משימה מתוזמנת (שעה / דקות / Cron)"},
        {"command": "jobs", "description": "רשימת כל המשימות המתוזמנות"},
        {"command": "trigger", "description": "הפעלה מיידית של משימה מתוזמנת לפי מזהה"},
        {"command": "deletejob", "description": "מחיקת משימה מתוזמנת לפי מזהה"},
        {"command": "pending", "description": "צפייה בפעולות ממתינות בתור HITL"},
        {"command": "approve", "description": "אישור וביצוע פעולה ממתינה (או /approve <id>)"},
        {"command": "reject", "description": "דחייה וביטול פעולה ממתינה (או /reject <id>)"},
        {"command": "clear", "description": "ניקוי זיכרון השיחה של הצ'אט"},
    ]
    await _telegram_api_post("setMyCommands", {"commands": commands})


def _is_authorized_telegram_chat(chat_id: str) -> bool:
    configured = settings.telegram_chat_id.strip()
    if not configured:
        return True
    return chat_id.strip() == configured


def _build_help_text() -> str:
    mode_label = "אוטומטי מלא (Auto-Execute)" if settings.telegram_auto_execute else "אישור בלחיצה (HITL)"
    return (
        "🤖 DevWorkspace Ops Crew — בוט משימות חכם\n"
        f"מצב ביצוע פעולות כתיבה: {mode_label}\n\n"
        "אפשר פשוט לשלוח כל בקשה בשפה חופשית והסוכנים יבצעו אותה מיד! לדוגמה:\n"
        "• \"מה יש לי היום ביומן?\"\n"
        "• \"תבדוק מיילים דחופים ותכין טיוטת תשובה\"\n"
        "• \"תקבע לי פגישה מחר ב-10:00 עד 10:30 בשם סנכרון צוות\"\n"
        "• \"תסקור את PR #5 ותפרסם Review\"\n\n"
        "פקודות זמינות:\n"
        "• /task <משימה> — הרצה מיידית של משימה\n"
        "• /schedule <זמן> <משימה> — יצירת משימה מתוזמנת קבועה:\n"
        "   - שעה יומית: /schedule 08:30 הכן לי בריף בוקר\n"
        "   - מרווח זמן: /schedule 60m בדוק מיילים דחופים\n"
        "   - Cron מלא: /schedule 0 9 * * 0-4 סקור PRs פתוחים\n"
        "• /jobs — צפייה בכל המשימות המתוזמנות\n"
        "• /trigger <job_id> — הרצה מיידית של משימה מתוזמנת\n"
        "• /deletejob <job_id> — מחיקת משימה מתוזמנת\n"
        "• /pending — צפייה בפעולות ממתינות לאישור\n"
        "• /approve [action_id | all] — אישור וביצוע פעולה ממתינה (או כתוב 'תאשר')\n"
        "• /reject [action_id | all] — דחייה וביטול פעולה ממתינה (או כתוב 'דחה')\n"
        "• /clear — איפוס זיכרון השיחה מול הסוכנים"
    )


def _format_executed_actions_block(executed_actions: list[dict[str, Any]]) -> str:
    if not executed_actions:
        return ""
    lines = ["\n\n⚡ פעולות שבוצעו אוטומטית:"]
    for act in executed_actions:
        action_type = act.get("action_type", "action")
        summary = act.get("summary", "")
        action_id = act.get("action_id", "")
        exec_res = act.get("execution_result") or {}
        mode = exec_res.get("mode", "")
        link = exec_res.get("html_link") or exec_res.get("url") or ""
        mode_suffix = f", מצב: {mode}" if mode else ""
        line = f"• [{action_type}] {summary} (ID: {action_id}{mode_suffix})"
        if link:
            line += f"\n  🔗 {link}"
        lines.append(line)
    return "\n".join(lines)


async def _run_telegram_ops_task(chat_id: str, prompt: str) -> dict[str, Any]:
    """Execute a free-text or /task request against ops-agent-service and reply in Telegram."""
    await _telegram_api_post("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    await _telegram_send_safe(chat_id, "⏳ קיבלתי! מפעיל את צוות הסוכנים ומבצע את המשימה...")

    run_started_at = datetime.now(UTC)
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
        err_msg = f"⚠️ שגיאה בהרצת המשימה מול ops-agent-service: {exc}"
        await _telegram_send_safe(chat_id, err_msg)
        return {
            "ok": False,
            "source": "telegram",
            "type": "task",
            "chat_id": chat_id,
            "error": str(exc),
        }

    supervisor_output = str(data.get("supervisor_output") or "המשימה הושלמה.")
    executed_actions = data.get("executed_actions") or []
    pending_actions = data.get("pending_actions") or []
    reply_text = f"✅ תוצאת המשימה:\n\n{supervisor_output}{_format_executed_actions_block(executed_actions)}"
    await _telegram_send_safe(chat_id, reply_text)

    if not settings.telegram_auto_execute and pending_actions:
        for act in pending_actions:
            action_id = str(act.get("action_id") or "").strip()
            if not action_id or action_id in _notified_hitl_action_ids:
                continue
            if not _is_recent_hitl_action(act, run_started_at):
                continue
            _notified_hitl_action_ids.add(action_id)
            card_text = (
                "🛡️ **פעולה ממתינה לאישור (HITL)**\n"
                f"• מזהה: `{action_id}`\n"
                f"• סוכן: `{act.get('agent_name') or 'OpsAgent'}`\n"
                f"• סוג: `{act.get('action_type') or 'action'}`\n"
                f"• תקציר: {act.get('summary') or ''}\n\n"
                "💡 לחץ על כפתור האישור למטה, או שלח \"תאשר\" / \"דחה\" בצ'אט."
            )
            kb = build_telegram_payload(
                chat_id=chat_id,
                text=card_text,
                action_id=action_id,
                include_edit=True,
            ).get("reply_markup")
            await _telegram_send_safe(chat_id, card_text, reply_markup=kb)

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


async def _handle_schedule_command(chat_id: str, args: str) -> dict[str, Any]:
    try:
        parsed = parse_telegram_schedule_args(args)
    except ValueError as exc:
        await _telegram_send_safe(chat_id, f"⚠️ {exc}")
        return {"ok": False, "source": "telegram", "type": "schedule", "error": str(exc)}

    job_id = f"tg_{uuid4().hex[:8]}"
    prompt = parsed["prompt"]
    cron_expr = parsed["cron_expression"]
    interval_minutes = parsed["interval_minutes"]
    job_payload = {
        "job_id": job_id,
        "name": prompt[:60],
        "job_type": "ops_run",
        "interval_minutes": interval_minutes,
        "cron_expression": cron_expr,
        "enabled": True,
        "payload": {
            "prompt": prompt,
            "auto_approve": settings.telegram_auto_execute,
            "source": "telegram_scheduler",
        },
    }
    url = f"{settings.scheduler_service_url.rstrip('/')}/api/v1/scheduler/jobs"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=job_payload)
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(str(detail))
            created = resp.json()
    except Exception as exc:
        await _telegram_send_safe(chat_id, f"⚠️ שגיאה ביצירת משימה מתוזמנת: {exc}")
        return {"ok": False, "source": "telegram", "type": "schedule", "error": str(exc)}

    schedule_desc = f"Cron: {cron_expr} (UTC)" if cron_expr else f"כל {interval_minutes} דקות"
    msg = (
        "⏰ המשימה המתוזמנת נוצרה בהצלחה!\n"
        f"• מזהה: {created.get('job_id', job_id)}\n"
        f"• תזמון: {schedule_desc}\n"
        f"• משימה: {prompt}\n\n"
        f"להפעלה מיידית שלח: /trigger {job_id}\n"
        f"למחיקה שלח: /deletejob {job_id}"
    )
    await _telegram_send_safe(chat_id, msg)
    return {"ok": True, "source": "telegram", "type": "schedule", "job_id": job_id, "job": created}


async def _handle_jobs_command(chat_id: str) -> dict[str, Any]:
    url = f"{settings.scheduler_service_url.rstrip('/')}/api/v1/scheduler/jobs"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            jobs = resp.json()
    except Exception as exc:
        await _telegram_send_safe(chat_id, f"⚠️ שגיאה בשליפת משימות מתוזמנות: {exc}")
        return {"ok": False, "source": "telegram", "type": "jobs", "error": str(exc)}

    if not jobs:
        await _telegram_send_safe(chat_id, "📭 אין כרגע משימות מתוזמנות פעילות.")
        return {"ok": True, "source": "telegram", "type": "jobs", "count": 0}

    lines = [f"⏰ משימות מתוזמנות ({len(jobs)}):"]
    for job in jobs:
        jid = job.get("job_id", "")
        name = job.get("name", jid)
        cron = job.get("cron_expression")
        sched = f"Cron: {cron}" if cron else f"כל {job.get('interval_minutes')} דק'"
        status = job.get("last_status") or "טרם רץ"
        lines.append(f"• {jid} — {name}\n  תזמון: {sched} | סטטוס אחרון: {status}")
    await _telegram_send_safe(chat_id, "\n".join(lines))
    return {"ok": True, "source": "telegram", "type": "jobs", "count": len(jobs)}


async def _handle_trigger_command(chat_id: str, job_id: str) -> dict[str, Any]:
    target = job_id.strip()
    if not target:
        await _telegram_send_safe(chat_id, "⚠️ שימוש: /trigger <job_id> (למשל /trigger morning_brief)")
        return {"ok": False, "source": "telegram", "type": "trigger", "error": "missing_job_id"}

    await _telegram_send_safe(chat_id, f"⏳ מפעיל כעת את המשימה המתוזמנת '{target}'...")
    url = f"{settings.scheduler_service_url.rstrip('/')}/api/v1/scheduler/jobs/{target}/trigger"
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url)
            if resp.status_code == 404:
                await _telegram_send_safe(chat_id, f"⚠️ משימה '{target}' לא נמצאה. שלח /jobs לרשימה.")
                return {"ok": False, "source": "telegram", "type": "trigger", "error": "not_found"}
            resp.raise_for_status()
            result = resp.json()
    except Exception as exc:
        await _telegram_send_safe(chat_id, f"⚠️ שגיאה בהפעלת '{target}': {exc}")
        return {"ok": False, "source": "telegram", "type": "trigger", "error": str(exc)}

    last_status = result.get("last_status", "unknown")
    last_res = result.get("last_result") or {}
    out = last_res.get("supervisor_output") or ""
    msg = f"✅ משימה '{target}' הסתיימה בסטטוס: {last_status}"
    if out:
        msg += f"\n\n{out}"
    await _telegram_send_safe(chat_id, msg)
    return {"ok": True, "source": "telegram", "type": "trigger", "job_id": target, "status": last_status}


async def _handle_delete_job_command(chat_id: str, job_id: str) -> dict[str, Any]:
    target = job_id.strip()
    if not target:
        await _telegram_send_safe(chat_id, "⚠️ שימוש: /deletejob <job_id>")
        return {"ok": False, "source": "telegram", "type": "deletejob", "error": "missing_job_id"}

    url = f"{settings.scheduler_service_url.rstrip('/')}/api/v1/scheduler/jobs/{target}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(url)
            if resp.status_code == 404:
                await _telegram_send_safe(chat_id, f"⚠️ משימה '{target}' לא נמצאה.")
                return {"ok": False, "source": "telegram", "type": "deletejob", "error": "not_found"}
            resp.raise_for_status()
    except Exception as exc:
        await _telegram_send_safe(chat_id, f"⚠️ שגיאה במחיקת '{target}': {exc}")
        return {"ok": False, "source": "telegram", "type": "deletejob", "error": str(exc)}

    await _telegram_send_safe(chat_id, f"🗑️ המשימה המתוזמנת '{target}' נמחקה בהצלחה.")
    return {"ok": True, "source": "telegram", "type": "deletejob", "job_id": target}


async def _handle_pending_command(chat_id: str) -> dict[str, Any]:
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/pending"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            pending = resp.json()
    except Exception as exc:
        await _telegram_send_safe(chat_id, f"⚠️ שגיאה בשליפת תור HITL: {exc}")
        return {"ok": False, "source": "telegram", "type": "pending", "error": str(exc)}

    if not pending:
        await _telegram_send_safe(chat_id, "✅ אין כרגע פעולות הממתינות לאישור בתור ה-HITL.")
        return {"ok": True, "source": "telegram", "type": "pending", "count": 0}

    for act in pending[:10]:
        action_id = str(act.get("action_id") or "")
        text = (
            f"🛡️ פעולה ממתינה לאישור\n"
            f"• מזהה: {action_id}\n"
            f"• סוכן: {act.get('agent_name')}\n"
            f"• סוג: {act.get('action_type')}\n"
            f"• תקציר: {act.get('summary')}"
        )
        kb = build_telegram_payload(
            chat_id=chat_id,
            text=text,
            action_id=action_id,
            include_edit=True,
        ).get("reply_markup")
        await _telegram_send_safe(chat_id, text, reply_markup=kb)
    return {"ok": True, "source": "telegram", "type": "pending", "count": len(pending)}


def _format_hitl_decision_message(action_id: str, approve: bool, hitl_resp: dict[str, Any]) -> str:
    summary = str(hitl_resp.get("summary") or "").strip()
    summary_line = f"\n• תקציר: {summary}" if summary else ""
    if not approve:
        return f"❌ פעולה `{action_id}` נדחתה ובוטלה.{summary_line}"
    exec_res = hitl_resp.get("execution_result") or {}
    mode = exec_res.get("mode", "")
    link = exec_res.get("html_link") or exec_res.get("url") or ""
    details: list[str] = []
    if mode:
        details.append(f"מצב: `{mode}`")
    if exec_res.get("message_id"):
        details.append(f"Message ID: `{exec_res['message_id']}`")
    if exec_res.get("draft_id"):
        details.append(f"Draft ID: `{exec_res['draft_id']}`")
    detail_line = f"\n• פרטים: {', '.join(details)}" if details else ""
    link_line = f"\n🔗 {link}" if link else ""
    return f"✅ פעולה `{action_id}` אושרה ובוצעה בהצלחה!{summary_line}{detail_line}{link_line}"


async def _handle_decide_command(
    chat_id: str,
    approve: bool,
    target: str = "",
    apply_all: bool = False,
) -> dict[str, Any]:
    """Approve or reject a specific, latest, or all pending HITL actions from Telegram."""
    cleaned_target = target.strip()
    is_all = apply_all or cleaned_target.lower() in ("all", "הכל")
    note = "Decided via Telegram chat"

    if cleaned_target and not is_all:
        try:
            hitl_resp = await _forward_decision_to_hitl(
                action_id=cleaned_target,
                approve=approve,
                note=note,
            )
        except HTTPException as exc:
            await _telegram_send_safe(chat_id, f"⚠️ שגיאה בעדכון פעולה `{cleaned_target}`: {exc.detail}")
            return {
                "ok": False,
                "source": "telegram",
                "type": "hitl_decide",
                "action_id": cleaned_target,
                "approved": approve,
                "error": str(exc.detail),
            }
        await _telegram_send_safe(chat_id, _format_hitl_decision_message(cleaned_target, approve, hitl_resp))
        return {
            "ok": True,
            "source": "telegram",
            "type": "hitl_decide",
            "action_id": cleaned_target,
            "approved": approve,
            "hitl_response": hitl_resp,
        }

    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/pending"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            pending = resp.json()
    except Exception as exc:
        await _telegram_send_safe(chat_id, f"⚠️ שגיאה בשליפת תור HITL: {exc}")
        return {"ok": False, "source": "telegram", "type": "hitl_decide", "error": str(exc)}

    if not pending:
        await _telegram_send_safe(chat_id, "ℹ️ אין כרגע פעולות הממתינות לאישור בתור ה-HITL.")
        return {"ok": True, "source": "telegram", "type": "hitl_decide", "count": 0, "approved": approve}

    targets = pending[:10] if is_all else [pending[0]]
    decided_ids: list[str] = []
    messages: list[str] = []
    for act in targets:
        aid = str(act.get("action_id") or "").strip()
        if not aid:
            continue
        try:
            hitl_resp = await _forward_decision_to_hitl(action_id=aid, approve=approve, note=note)
            decided_ids.append(aid)
            messages.append(_format_hitl_decision_message(aid, approve, hitl_resp))
        except HTTPException as exc:
            messages.append(f"⚠️ פעולה `{aid}`: {exc.detail}")

    remaining = max(0, len(pending) - len(targets))
    reply = "\n\n".join(messages) if messages else "⚠️ לא נמצאו פעולות תקפות לעדכון."
    if remaining > 0:
        reply += f"\n\n📋 נותרו עוד {remaining} פעולות ממתינות. שלח `/pending` לצפייה או \"תאשר הכל\" / \"בטל הכל\"."
    await _telegram_send_safe(chat_id, reply)
    return {
        "ok": bool(decided_ids),
        "source": "telegram",
        "type": "hitl_decide",
        "approved": approve,
        "apply_all": is_all,
        "decided_ids": decided_ids,
        "remaining": remaining,
    }


async def _handle_clear_session_command(chat_id: str) -> dict[str, Any]:
    url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/sessions/telegram:{chat_id}"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(url)
            resp.raise_for_status()
    except Exception as exc:
        await _telegram_send_safe(chat_id, f"⚠️ שגיאה בניקוי זיכרון השיחה: {exc}")
        return {"ok": False, "source": "telegram", "type": "clear", "error": str(exc)}

    await _telegram_send_safe(chat_id, "🧹 זיכרון השיחה של הצ'אט מול הסוכנים אופס בהצלחה.")
    return {"ok": True, "source": "telegram", "type": "clear", "chat_id": chat_id}


def create_live_progress(
    chat_id: str,
    message_id: int,
    min_interval_seconds: float = 1.0,
) -> TelegramLiveProgress:
    """Create a throttled editMessageText tracker bound to the current bot token."""
    return TelegramLiveProgress(
        chat_id=chat_id,
        message_id=message_id,
        bot_token=settings.telegram_bot_token,
        min_interval_seconds=min_interval_seconds,
    )


async def _process_telegram_message(message: dict[str, Any]) -> dict[str, Any]:
    """Process an incoming Telegram text, voice, photo, reply-to-edit, or slash command."""
    if (message.get("from") or {}).get("is_bot") is True:
        return {"ok": True, "source": "telegram", "type": "ignored_bot"}

    chat_id = str((message.get("chat") or {}).get("id") or "")
    text = str(message.get("text") or "").strip()
    if not chat_id:
        return {"ok": True, "source": "telegram", "type": "ignored_empty"}

    if not _is_authorized_telegram_chat(chat_id):
        logger.warning("Rejected unauthorized Telegram message from chat_id='%s'", chat_id)
        await _telegram_send_safe(
            chat_id,
            "⛔ צ'אט זה אינו מורשה להפעיל משימות ב-DevWorkspace Ops Crew.",
        )
        return {
            "ok": False,
            "source": "telegram",
            "type": "unauthorized",
            "authorized": False,
            "chat_id": chat_id,
        }

    if has_voice_message(message):
        return await handle_voice_message(message, settings=settings, send_reply=_telegram_send_safe)

    if has_photo_message(message):
        return await handle_photo_message(message, settings=settings, send_reply=_telegram_send_safe)

    if not text:
        return {"ok": True, "source": "telegram", "type": "ignored_empty"}

    reply_msg = message.get("reply_to_message")
    if isinstance(reply_msg, dict) and not text.startswith("/"):
        replied_action_id = _extract_hitl_action_id_from_reply(reply_msg)
        if replied_action_id:
            reply_decision = _parse_natural_hitl_decision(text)
            if reply_decision is not None:
                return await _handle_decide_command(
                    chat_id,
                    approve=reply_decision[0],
                    target=replied_action_id,
                )
            return await _handle_edit_command(chat_id, replied_action_id, text)

    if text.startswith("/"):
        cmd_token, _, rest = text.partition(" ")
        cmd = cmd_token.split("@", 1)[0].lower()
        args = rest.strip()

        if cmd in ("/start", "/help"):
            await _telegram_send_safe(chat_id, _build_help_text())
            return {"ok": True, "source": "telegram", "type": "help", "chat_id": chat_id}

        if cmd in ("/task", "/run"):
            if not args:
                await _telegram_send_safe(
                    chat_id,
                    "✍️ שלח משימה אחרי הפקודה (למשל: /task בדוק מיילים דחופים) — או פשוט כתוב הודעה רגילה בצ'אט!",
                )
                return {"ok": False, "source": "telegram", "type": "task", "error": "empty_prompt"}
            return await _run_telegram_ops_task(chat_id, args)

        if cmd == "/schedule":
            return await _handle_schedule_command(chat_id, args)

        if cmd == "/jobs":
            return await _handle_jobs_command(chat_id)

        if cmd == "/trigger":
            return await _handle_trigger_command(chat_id, args)

        if cmd in ("/deletejob", "/unschedule"):
            return await _handle_delete_job_command(chat_id, args)

        if cmd == "/pending":
            return await _handle_pending_command(chat_id)

        if cmd == "/approve":
            return await _handle_decide_command(chat_id, approve=True, target=args)

        if cmd in ("/reject", "/cancel"):
            return await _handle_decide_command(chat_id, approve=False, target=args)

        if cmd == "/edit":
            target_id, _, edit_body = args.partition(" ")
            return await _handle_edit_command(chat_id, target_id, edit_body)

        if cmd == "/clear":
            return await _handle_clear_session_command(chat_id)

        await _telegram_send_safe(
            chat_id,
            f"❓ פקודה לא מוכרת '{cmd}'. שלח /help לרשימת הפקודות, או כתוב הודעה חופשית לביצוע משימה.",
        )
        return {"ok": False, "source": "telegram", "type": "unknown_command", "command": cmd}

    natural_decision = _parse_natural_hitl_decision(text)
    if natural_decision is not None:
        approve_flag, apply_all_flag = natural_decision
        return await _handle_decide_command(chat_id, approve=approve_flag, apply_all=apply_all_flag)

    # Any regular free-text message runs OpsSupervisor immediately!
    return await _run_telegram_ops_task(chat_id, text)


async def _process_telegram_callback_query(callback_query: dict[str, Any]) -> dict[str, Any]:
    """Process a Telegram inline-button callback_query, decide in HITL, and confirm in chat."""
    callback_query_id = str(callback_query.get("id") or "")
    raw_data = str(callback_query.get("data") or "")
    chat_id = str(
        (callback_query.get("message") or {}).get("chat", {}).get("id")
        or settings.telegram_chat_id
        or ""
    )

    if raw_data.startswith("edit:"):
        action_id = raw_data.split(":", 1)[1].strip()
        prompt_text = f"✏️ השב להודעה זו או שלח `/edit {action_id} <תוכן חדש>` כדי לעדכן את פעולה {action_id}."
        if callback_query_id:
            await _telegram_api_post(
                "answerCallbackQuery",
                {"callback_query_id": callback_query_id, "text": f"Reply or /edit {action_id}"},
            )
        if chat_id:
            await _telegram_api_post("sendMessage", {"chat_id": chat_id, "text": prompt_text})
        return {"ok": True, "source": "telegram", "type": "edit_prompt", "action_id": action_id}

    approve, action_id = _parse_decision_token(raw_data)

    try:
        hitl_response = await _forward_decision_to_hitl(
            action_id=action_id,
            approve=approve,
            note="Decided via Telegram",
        )
        ack_text = (
            f"✅ Action {action_id} approved and executed"
            if approve
            else f"❌ Action {action_id} rejected"
        )
        result: dict[str, Any] = {
            "ok": True,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "hitl_response": hitl_response,
        }
    except HTTPException as exc:
        ack_text = f"⚠️ Action {action_id}: {exc.detail}"
        result = {
            "ok": False,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "error": str(exc.detail),
        }

    if callback_query_id:
        await _telegram_api_post(
            "answerCallbackQuery",
            {"callback_query_id": callback_query_id, "text": ack_text[:200]},
        )
    if chat_id:
        await _telegram_api_post(
            "sendMessage",
            {"chat_id": chat_id, "text": ack_text},
        )
    return result


def _spawn_bg_task(coro: Any) -> None:
    task = asyncio.create_task(coro)
    _telegram_bg_tasks.add(task)
    task.add_done_callback(_telegram_bg_tasks.discard)


async def _telegram_poll_loop() -> None:
    """Long-poll Telegram getUpdates for interactive task messages and HITL button clicks."""
    offset: int | None = None
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/getUpdates"
    logger.info("Telegram getUpdates long-polling started for %s", settings.service_name)
    await _register_telegram_bot_commands()
    try:
        while True:
            req_payload: dict[str, Any] = {
                "timeout": 15,
                "allowed_updates": ["message", "callback_query"],
            }
            if offset is not None:
                req_payload["offset"] = offset
            try:
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.post(url, json=req_payload)
                    resp.raise_for_status()
                    data = resp.json()
                for update in data.get("result", []):
                    update_id = update.get("update_id")
                    if update_id is not None:
                        offset = int(update_id) + 1
                    cb = update.get("callback_query")
                    if isinstance(cb, dict):
                        cb_data = str(cb.get("data") or "")
                        if cb_data.startswith(("approve:", "reject:", "edit:")):
                            await _process_telegram_callback_query(cb)
                        continue
                    msg = update.get("message")
                    if isinstance(msg, dict):
                        _spawn_bg_task(_process_telegram_message(msg))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Telegram polling error: %s", exc)
                await asyncio.sleep(3)
    except asyncio.CancelledError:
        logger.info("Telegram getUpdates long-polling stopped")


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _telegram_poll_task
    await event_bus.start_consumer(
        topics=SUBSCRIBED_TOPICS,
        group_id=settings.kafka_group_id,
        handler=handle_kafka_event,
    )
    if settings.telegram_polling_enabled and settings.telegram_bot_token:
        _telegram_poll_task = asyncio.create_task(_telegram_poll_loop())
    try:
        yield
    finally:
        if _telegram_poll_task is not None:
            _telegram_poll_task.cancel()
            try:
                await _telegram_poll_task
            except asyncio.CancelledError:
                pass
            _telegram_poll_task = None
        for bg in list(_telegram_bg_tasks):
            bg.cancel()
        if _telegram_bg_tasks:
            await asyncio.gather(*_telegram_bg_tasks, return_exceptions=True)
            _telegram_bg_tasks.clear()
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace Notification Service",
    version="2.0.0",
    description="Kafka alert dispatcher, interactive Telegram task runner, and Telegram/Slack mobile HITL callbacks",
    lifespan=lifespan,
)
register_error_handlers(app, settings.service_name)
register_observability(app, settings.service_name)
init_tracing(app, settings.service_name)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "telegram_configured": dispatcher.telegram_configured,
        "telegram_polling_active": _telegram_poll_task is not None and not _telegram_poll_task.done(),
        "telegram_auto_execute": settings.telegram_auto_execute,
        "slack_configured": dispatcher.slack_configured,
        "history_count": len(dispatcher.history),
    }


@app.get("/api/v1/notifications/history")
def list_notification_history(
    limit: int = Query(default=50, ge=1, le=200),
    channel: str | None = None,
) -> dict[str, Any]:
    records: list[NotificationRecord] = dispatcher.get_history(limit=limit, channel=channel)
    return {
        "total": len(records),
        "notifications": [r.model_dump(mode="json") for r in records],
    }


@app.post("/api/v1/notifications/test")
async def send_test_notification(req: TestNotificationRequest) -> dict[str, Any]:
    try:
        records = await dispatcher.dispatch(
            text=req.message,
            event_type="notification.test",
            action_id=req.action_id,
            title=req.title,
            channels=req.channels,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "dispatched": len(records),
        "records": [r.model_dump(mode="json") for r in records],
    }


@app.post("/api/v1/notifications/telegram/callback")
async def telegram_callback(
    update: dict[str, Any],
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, Any]:
    if settings.telegram_webhook_secret:
        if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
            x_telegram_bot_api_secret_token,
            settings.telegram_webhook_secret,
        ):
            raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret token")

    callback_query = update.get("callback_query")
    if isinstance(callback_query, dict):
        raw_data = str(callback_query.get("data") or "")
        if raw_data.startswith("edit:"):
            return await _process_telegram_callback_query(callback_query)
        approve, action_id = _parse_decision_token(raw_data)

        hitl_response = await _forward_decision_to_hitl(
            action_id=action_id,
            approve=approve,
            note="Decided via Telegram",
        )
        return {
            "ok": True,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "hitl_response": hitl_response,
        }

    message = update.get("message")
    if isinstance(message, dict):
        return await _process_telegram_message(message)

    raise HTTPException(
        status_code=400,
        detail="Missing 'callback_query' or 'message' object in update",
    )


@app.post("/api/v1/notifications/slack/interactive")
async def slack_interactive(req: SlackInteractiveRequest) -> dict[str, Any]:
    action_id = req.action_id
    approve = req.approve

    # Also support Slack Block Kit interactive payload format: {"actions": [{"value": "approve:<id>"}]}
    if (not action_id or approve is None) and req.actions:
        first_value = str(req.actions[0].get("value") or "")
        if first_value:
            approve, action_id = _parse_decision_token(first_value)

    if approve is None and req.decision is not None:
        decision_norm = req.decision.strip().lower()
        if decision_norm in ("approve", "approved", "true", "yes"):
            approve = True
        elif decision_norm in ("reject", "rejected", "false", "no"):
            approve = False
        else:
            raise HTTPException(
                status_code=400,
                detail="Invalid 'decision'; expected 'approve' or 'reject'",
            )

    if not action_id or approve is None:
        raise HTTPException(
            status_code=400,
            detail="Payload must include 'action_id' and 'approve' (or 'decision'), or Slack 'actions'",
        )

    note = req.note or "Decided via Slack"
    hitl_response = await _forward_decision_to_hitl(
        action_id=action_id,
        approve=approve,
        note=note,
    )
    return {
        "ok": True,
        "source": "slack",
        "action_id": action_id,
        "approved": approve,
        "hitl_response": hitl_response,
    }
