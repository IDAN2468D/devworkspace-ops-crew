"""Telegram /call & voice button handler for launching the Voice WebRTC PWA."""

from __future__ import annotations

import logging
import time
from typing import Any
from uuid import uuid4

import jwt

from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.telegram_client import _telegram_send_safe

logger = logging.getLogger(__name__)

VOICE_CALL_BUTTON_TEXT = "🎙️ שיחה קולית"


def parse_allowed_user_ids(raw: str) -> set[str]:
    """Parse a comma-separated allowlist of Telegram user IDs into a normalized set."""
    return {part.strip() for part in (raw or "").split(",") if part.strip()}


def is_voice_user_authorized(user_id: int | str | None, allowed_raw: str) -> bool:
    """Strictly verify whether `user_id` is in the configured allowlist.

    Returns False if the allowlist is empty or `user_id` is missing/not listed.
    """
    if user_id is None:
        return False
    uid = str(user_id).strip()
    if not uid:
        return False
    allowed = parse_allowed_user_ids(allowed_raw)
    if not allowed:
        return False
    return uid in allowed


def mint_voice_launch_token(
    user_id: int | str,
    chat_id: int | str,
    secret: str,
    ttl_seconds: int = 120,
) -> str:
    """Sign a short-lived single-use HS256 JWT for launching the Voice PWA."""
    clean_secret = (secret or "").strip()
    if not clean_secret:
        raise ValueError("voice_access_secret is required to mint a voice launch token")
    now = int(time.time())
    payload = {
        "sub": str(user_id),
        "chat_id": str(chat_id),
        "jti": uuid4().hex,
        "iat": now,
        "exp": now + int(ttl_seconds),
        "purpose": "voice_launch",
    }
    token = jwt.encode(payload, clean_secret, algorithm="HS256")
    return token.decode("utf-8") if isinstance(token, bytes) else token


def build_voice_call_markup(pwa_public_url: str, launch_token: str) -> dict[str, Any]:
    """Build Telegram InlineKeyboard with both Mini App and external browser launch buttons."""
    signed_url = f"{pwa_public_url.rstrip('/')}/?launch_token={launch_token}"
    return {
        "inline_keyboard": [
            [{"text": "🎙️ פתח שיחה בטלגרם", "web_app": {"url": signed_url}}],
            [{"text": "🌐 פתח בדפדפן (לרכב/בלוטות')", "url": signed_url}],
        ]
    }


def build_persistent_voice_keyboard() -> dict[str, Any]:
    """Build a persistent Telegram reply keyboard with a one-tap voice call button."""
    return {
        "keyboard": [[{"text": VOICE_CALL_BUTTON_TEXT}]],
        "resize_keyboard": True,
        "is_persistent": True,
    }


async def handle_voice_call_command(
    chat_id: str,
    user_id: int | str | None,
    send_fn: Any = None,
) -> dict[str, Any]:
    """Authorize user, mint a 2-minute launch_token, and send Voice PWA launch buttons."""
    send = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)

    if not is_voice_user_authorized(user_id, settings.telegram_allowed_user_ids):
        logger.warning(
            "Blocked unauthorized /call attempt from user_id='%s' chat_id='%s'",
            user_id,
            chat_id,
        )
        await send(chat_id, "⛔ אין לך הרשאה לפתוח שיחה קולית.")
        return {
            "ok": False,
            "source": "telegram",
            "type": "voice_call",
            "authorized": False,
            "chat_id": chat_id,
        }

    secret = settings.voice_access_secret.strip()
    if not secret:
        logger.error("voice_access_secret is not configured; cannot mint launch token")
        await send(chat_id, "⚠️ שירות השיחה הקולית אינו מוגדר כרגע (חסר מפתח גישה).")
        return {
            "ok": False,
            "source": "telegram",
            "type": "voice_call",
            "authorized": True,
            "error": "missing_voice_access_secret",
            "chat_id": chat_id,
        }

    ttl_seconds = max(60, int(getattr(settings, "voice_launch_token_ttl_seconds", 120)))
    launch_token = mint_voice_launch_token(
        user_id=user_id,  # type: ignore[arg-type]
        chat_id=chat_id,
        secret=secret,
        ttl_seconds=ttl_seconds,
    )
    markup = build_voice_call_markup(settings.voice_pwa_public_url, launch_token)
    ttl_label = f"{ttl_seconds // 86400} ימים" if ttl_seconds >= 86400 else f"{ttl_seconds // 60} דקות"
    await send(
        chat_id,
        "🎙️ **שיחה קולית ליצירת משימות**\n"
        f"בחר כיצד לפתוח את השיחה (הקישור תקף ל-{ttl_label}):",
        reply_markup=markup,
    )
    return {
        "ok": True,
        "source": "telegram",
        "type": "voice_call",
        "authorized": True,
        "chat_id": chat_id,
        "user_id": str(user_id),
        "launch_token_issued": True,
    }
