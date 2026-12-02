import asyncio
import base64
import html
import logging
import re
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

from services.notification_service.channels import NotificationDispatcher, NotificationRecord
from services.notification_service.config import NotificationSettings
from shared.google_auth import google_api_request

logger = logging.getLogger(__name__)

_cached_profile_emails: dict[str, str] = {}
_retry_tasks: set[asyncio.Task[Any]] = set()
_RETRY_AFTER_ISO_RE = re.compile(r"Retry after\s+(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)")
_MAX_429_RETRIES = 3
_MAX_RETRY_DELAY_SECONDS = 1800.0


def clear_profile_email_cache() -> None:
    """Clear cached Gmail profile addresses (used in tests)."""
    _cached_profile_emails.clear()


def parse_retry_after_seconds(resp_text: str, retry_after_header: str | None = None, attempt: int = 1) -> float:
    """Extract Gmail 429 retry delay from ISO timestamp, Retry-After header, or backoff."""
    if retry_after_header and retry_after_header.strip().isdigit():
        return min(float(retry_after_header.strip()), _MAX_RETRY_DELAY_SECONDS)

    match = _RETRY_AFTER_ISO_RE.search(resp_text or "")
    if match:
        try:
            target = datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
            delta = (target - datetime.now(UTC)).total_seconds()
            return min(max(delta + 2.0, 5.0), _MAX_RETRY_DELAY_SECONDS)
        except ValueError:
            pass

    return min(60.0 * (3 ** max(0, attempt - 1)), _MAX_RETRY_DELAY_SECONDS)


def _resolve_recipient_email_sync(settings: NotificationSettings) -> str:
    """Return configured recipient email, or auto-detect the authenticated Gmail address."""
    explicit = settings.telegram_notification_email.strip()
    if explicit:
        return explicit

    token_path = settings.google_user_token_path
    if token_path in _cached_profile_emails:
        return _cached_profile_emails[token_path]

    if not settings.use_real_mcp:
        return ""

    try:
        resp = google_api_request(
            "GET",
            "https://gmail.googleapis.com/gmail/v1/users/me/profile",
            token_path,
            timeout=10.0,
        )
        if resp is not None and resp.status_code == 200:
            addr = str(resp.json().get("emailAddress") or "").strip()
            if addr:
                _cached_profile_emails[token_path] = addr
                return addr
    except Exception as exc:
        logger.warning("Failed to resolve Gmail profile address: %s", exc)
    return ""


def _build_rtl_email_message(to_addr: str, subject: str, body: str) -> EmailMessage:
    """Create a multipart plain-text + clean RTL HTML EmailMessage."""
    msg = EmailMessage()
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)

    escaped_subject = html.escape(subject)
    escaped_body = html.escape(body).replace("\n", "<br>")
    html_doc = (
        '<!DOCTYPE html><html lang="he" dir="rtl"><body style="margin:0;padding:24px;'
        'background:#F8FAFC;font-family:-apple-system,Segoe UI,Arial,sans-serif;color:#1E293B;">'
        '<div dir="rtl" style="max-width:640px;margin:0 auto;background:#FFFFFF;'
        'border:1px solid #E2E8F0;border-radius:12px;overflow:hidden;">'
        '<div style="background:linear-gradient(135deg,#1E3A8A,#2563EB);padding:18px 24px;color:#FFFFFF;">'
        '<div style="font-size:12px;opacity:0.85;">DevWorkspace Ops Crew • Telegram Activity</div>'
        f'<h2 style="margin:6px 0 0;font-size:18px;font-weight:700;">{escaped_subject}</h2>'
        "</div>"
        f'<div style="padding:20px 24px;font-size:14px;line-height:1.7;text-align:right;">{escaped_body}</div>'
        "</div></body></html>"
    )
    msg.add_alternative(html_doc, subtype="html")
    return msg


def _send_gmail_sync(
    settings: NotificationSettings,
    to_addr: str,
    subject: str,
    body: str,
    attempt: int = 1,
) -> tuple[str, bool, str | None, str | None, float | None]:
    """Send an email via Gmail REST API; returns (mode, delivered, message_id, error, retry_after)."""
    if not settings.use_real_mcp or not to_addr:
        return "dry_run", True, None, None, None

    msg = _build_rtl_email_message(to_addr=to_addr, subject=subject, body=body)
    raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    try:
        resp = google_api_request(
            "POST",
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            settings.google_user_token_path,
            json_body={"raw": raw_message},
            timeout=15.0,
        )
        if resp is None:
            return "dry_run", True, None, None, None
        if resp.status_code == 429:
            delay = parse_retry_after_seconds(resp.text, resp.headers.get("Retry-After"), attempt=attempt)
            return "live", False, None, f"429 rate-limited (retrying in {int(delay)}s)", delay
        resp.raise_for_status()
        msg_id = str(resp.json().get("id") or "") or None
        return "live", True, msg_id, None, None
    except Exception as exc:
        logger.warning("Telegram email notification failed: %s", exc)
        return "live", False, None, str(exc), None


async def _retry_email_later(
    *,
    delay_seconds: float,
    attempt: int,
    settings: NotificationSettings,
    dispatcher: NotificationDispatcher,
    event_type: str,
    to_addr: str,
    subject: str,
    body: str,
    action_id: str | None,
) -> None:
    """Background retry worker for temporarily rate-limited (429) Gmail notifications."""
    await asyncio.sleep(delay_seconds)
    mode, delivered, message_id, error, retry_after = await asyncio.to_thread(
        _send_gmail_sync, settings, to_addr, subject, body, attempt
    )
    payload: dict[str, Any] = {"to": to_addr, "subject": subject, "body": body, "retry_attempt": attempt}
    if message_id:
        payload["message_id"] = message_id
    if retry_after is not None and attempt < _MAX_429_RETRIES:
        payload["retry_scheduled"] = True
        payload["retry_after_seconds"] = round(retry_after, 1)
        _schedule_retry(
            delay_seconds=retry_after, attempt=attempt + 1, settings=settings, dispatcher=dispatcher,
            event_type=event_type, to_addr=to_addr, subject=subject, body=body, action_id=action_id,
        )
    dispatcher.history.append(
        NotificationRecord(
            channel="email", event_type=event_type, mode=mode, delivered=delivered,
            payload=payload, action_id=action_id, error=error,
        )
    )


def _schedule_retry(**kwargs: Any) -> None:
    task = asyncio.create_task(_retry_email_later(**kwargs))
    _retry_tasks.add(task)
    task.add_done_callback(_retry_tasks.discard)


async def send_telegram_action_email(
    *,
    settings: NotificationSettings,
    dispatcher: NotificationDispatcher,
    event_type: str,
    subject: str,
    body: str,
    action_id: str | None = None,
) -> NotificationRecord | None:
    """Send a best-effort email summary for a Telegram action, auto-retrying on Gmail 429."""
    if not settings.telegram_email_notifications_enabled:
        return None

    to_addr = await asyncio.to_thread(_resolve_recipient_email_sync, settings)
    mode, delivered, message_id, error, retry_after = await asyncio.to_thread(
        _send_gmail_sync, settings, to_addr, subject, body, 1
    )
    payload: dict[str, Any] = {"to": to_addr or "auto-detect-gmail", "subject": subject, "body": body}
    if message_id:
        payload["message_id"] = message_id
    if retry_after is not None and to_addr:
        payload["retry_scheduled"] = True
        payload["retry_after_seconds"] = round(retry_after, 1)
        _schedule_retry(
            delay_seconds=retry_after, attempt=2, settings=settings, dispatcher=dispatcher,
            event_type=event_type, to_addr=to_addr, subject=subject, body=body, action_id=action_id,
        )

    record = NotificationRecord(
        channel="email", event_type=event_type, mode=mode, delivered=delivered,
        payload=payload, action_id=action_id, error=error,
    )
    dispatcher.history.append(record)
    return record
