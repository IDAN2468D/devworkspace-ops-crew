"""Authorization-gated Telegram inline callback handler for Phase 43 `/brain`."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import settings
from services.notification_service.services.telegram_client import _is_authorized_telegram_chat

logger = logging.getLogger(__name__)
BRAIN_CALLBACK_PREFIXES = ("brain_digest:", "brain_contra:", "brain_query:")


async def handle_brain_callback(
    callback_query: dict[str, Any], *, api_post: Any
) -> dict[str, Any]:
    """Gate Phase 43 inline callbacks on chat authorization before executing."""
    callback_query_id = str(callback_query.get("id") or "")
    raw_data = str(callback_query.get("data") or "")
    raw_chat_id = str((callback_query.get("message") or {}).get("chat", {}).get("id") or "")

    if not _is_authorized_telegram_chat(raw_chat_id):
        logger.warning("Rejected unauthorized Telegram brain callback from chat_id='%s'", raw_chat_id)
        if callback_query_id:
            await api_post(
                "answerCallbackQuery",
                {
                    "callback_query_id": callback_query_id,
                    "text": "⛔ צ'אט זה אינו מורשה.",
                    "show_alert": True,
                },
            )
        return {
            "ok": False,
            "source": "telegram",
            "type": "unauthorized",
            "authorized": False,
            "status_code": 403,
            "chat_id": raw_chat_id,
        }

    from services.notification_service.services.brain_commands import handle_brain_command

    prefix, tok = raw_data.split(":", 1)
    tok = tok.strip()
    if prefix == "brain_digest":
        sub_arg = f"digest {tok}" if tok.isdigit() else "digest"
    elif prefix == "brain_contra":
        sub_arg = "contradictions"
    else:
        sub_arg = f"query {'' if tok == 'all' else tok}".strip()
    role = (
        "admin"
        if settings.telegram_chat_id.strip()
        and raw_chat_id.strip() == settings.telegram_chat_id.strip()
        else "viewer"
    )
    if callback_query_id:
        await api_post(
            "answerCallbackQuery",
            {"callback_query_id": callback_query_id, "text": f"/brain {sub_arg}"[:180]},
        )
    return await handle_brain_command(raw_chat_id, sub_arg, user_role=role)


__all__ = ["BRAIN_CALLBACK_PREFIXES", "handle_brain_callback"]
