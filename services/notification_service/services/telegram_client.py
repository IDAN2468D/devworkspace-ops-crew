"""Low-level Telegram Bot API helpers, message chunking, and UI utilities."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from services.notification_service.channels import TelegramLiveProgress
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.telegram_ui import format_help_card, markdown_to_telegram_html

logger = logging.getLogger(__name__)

TELEGRAM_MAX_CHUNK_LEN = 3800
_HITL_ACTION_ID_RE = re.compile(r"(?:Action ID|מזהה)\s*:\s*`?([A-Za-z0-9_-]+)`?", re.IGNORECASE)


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


def _markdown_to_telegram_html(text: str) -> str:
    """Convert Markdown into valid Telegram HTML."""
    return markdown_to_telegram_html(text)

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
        logger.warning("Telegram API '%s' call failed: %s", method, re.sub(r"/bot[^/\s'\"?]+/", "/bot<REDACTED>/", str(exc)))
        return False


async def _telegram_send_safe(chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    """Send Telegram message chunks formatted as HTML (<b>, <code>) with plain-text fallback."""
    if not chat_id:
        return
    api_post = resolve_hook("_telegram_api_post", _telegram_api_post)
    chunks = _split_telegram_message(text)
    for idx, chunk in enumerate(chunks):
        html_chunk = _markdown_to_telegram_html(chunk)
        msg_payload: dict[str, Any] = {"chat_id": chat_id, "text": html_chunk, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None and idx == len(chunks) - 1:
            msg_payload["reply_markup"] = reply_markup
        if not await api_post("sendMessage", msg_payload):
            fallback_payload: dict[str, Any] = {"chat_id": chat_id, "text": chunk}
            if reply_markup is not None and idx == len(chunks) - 1:
                fallback_payload["reply_markup"] = reply_markup
            await api_post("sendMessage", fallback_payload)


async def _telegram_send_photo(
    chat_id: str, photo_bytes: bytes, caption: str = "", *, filename: str | None = None, content_type: str | None = None,
) -> bool:
    """Send in-memory image bytes via Telegram Bot API sendPhoto (multipart)."""
    if not chat_id or not photo_bytes:
        return False
    if not settings.telegram_bot_token:
        return True
    is_png = photo_bytes.startswith(b"\x89PNG")
    fname = filename or ("screen.png" if is_png else "screen.jpg")
    ctype = content_type or ("image/png" if is_png else "image/jpeg")
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendPhoto"
    data = {"chat_id": chat_id, "caption": _markdown_to_telegram_html(caption[:900]), "parse_mode": "HTML"} if caption else {"chat_id": chat_id}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, data=data, files={"photo": (fname, photo_bytes, ctype)})
            resp.raise_for_status()
            return True
    except Exception as exc:
        logger.warning("Telegram API 'sendPhoto' failed: %s", re.sub(r"/bot[^/\s'\"?]+/", "/bot<REDACTED>/", str(exc)))
        return False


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
        {"command": "call", "description": "🎙️ שיחה קולית ליצירת משימות"},
        {"command": "avatar", "description": "פתיחת אוואטר מדבר חי (Simli Mini App)"},
        {"command": "voice", "description": "הפעלה/כיבוי של מענה קולי אוטומטי בטלגרם"},
        {"command": "email", "description": "הפעלה/כיבוי של התראות מייל אוטומטיות על פעולות"},
        {"command": "clear", "description": "ניקוי זיכרון השיחה של הצ'אט"},
    ]
    api_post = resolve_hook("_telegram_api_post", _telegram_api_post)
    await api_post("setMyCommands", {"commands": commands})


def _is_authorized_telegram_chat(chat_id: str) -> bool:
    configured = settings.telegram_chat_id.strip()
    if not configured:
        return False
    return chat_id.strip() == configured


def _build_help_text() -> str:
    return format_help_card(settings.telegram_auto_execute)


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


def _extract_hitl_result_links(hitl_response: dict[str, Any]) -> list[tuple[str, str]]:
    """Extract (label, url) pairs from HITL execution_result (e.g. Canva design/export links)."""
    exec_res = hitl_response.get("execution_result")
    if not isinstance(exec_res, dict):
        return []
    links: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(label: str, raw_url: Any) -> None:
        url = str(raw_url or "").strip()
        if url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            links.append((label, url))

    live = exec_res.get("live")
    res = live.get("result") if isinstance(live, dict) else None
    if isinstance(res, dict):
        design = res.get("design")
        if isinstance(design, dict):
            did = str(design.get("id") or "").strip()
            _add(f"🎨 עיצוב ב-Canva ({did})" if did else "🎨 פתח עיצוב ב-Canva", design.get("edit_url") or design.get("url"))
        for idx, item in enumerate(res.get("designs") or [], start=1):
            if isinstance(item, dict):
                _add(f"🎨 אופציה {idx} ב-Canva", item.get("edit_url") or item.get("url"))
        _add("⬇️ קובץ ייצוא Canva", res.get("export_url") or res.get("download_url") or res.get("url"))
        for idx, u in enumerate(res.get("urls") or [], start=1):
            _add(f"⬇️ קובץ ייצוא Canva #{idx}", u)
    _add("🔗 קישור", exec_res.get("html_link") or exec_res.get("url"))
    return links


def create_live_progress(chat_id: str, message_id: int, min_interval_seconds: float = 1.0) -> TelegramLiveProgress:
    """Create a throttled editMessageText tracker bound to the current bot token."""
    return TelegramLiveProgress(chat_id=chat_id, message_id=message_id, bot_token=settings.telegram_bot_token, min_interval_seconds=min_interval_seconds)
