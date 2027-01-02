"""Authorization-gated Telegram inline callback handler for Phase 46 `/slo`."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import settings
from services.notification_service.services.telegram_client import _is_authorized_telegram_chat

logger = logging.getLogger(__name__)
SLO_CALLBACK_PREFIXES = ("slo_burn:", "slo_timeline:", "slo_pm:")


def is_authorized_slo_chat(chat_id: str) -> bool:
    """Return True only when chat_id is non-empty and matches configured authorized chat."""
    return bool((chat_id or "").strip()) and _is_authorized_telegram_chat(chat_id)


def unauthorized_slo_response(chat_id: str) -> dict[str, Any]:
    """Return standard HTTP 403 unauthorized payload for rejected Telegram SLO requests."""
    return {
        "ok": False,
        "source": "telegram",
        "type": "unauthorized",
        "authorized": False,
        "status_code": 403,
        "chat_id": chat_id,
    }


async def handle_slo_callback(
    callback_query: dict[str, Any], *, api_post: Any
) -> dict[str, Any]:
    """Gate Phase 46 inline callbacks on chat.id authorization before executing."""
    callback_query_id = str(callback_query.get("id") or "")
    raw_data = str(callback_query.get("data") or "")
    raw_chat_id = str((callback_query.get("message") or {}).get("chat", {}).get("id") or "")

    if not is_authorized_slo_chat(raw_chat_id):
        logger.warning("Rejected unauthorized Telegram SLO callback from chat_id='%s'", raw_chat_id)
        if callback_query_id:
            await api_post(
                "answerCallbackQuery",
                {"callback_query_id": callback_query_id, "text": "⛔ צ'אט זה אינו מורשה.", "show_alert": True},
            )
        return unauthorized_slo_response(raw_chat_id)

    from services.notification_service.services.slo_commands import handle_slo_command

    prefix, tok = raw_data.split(":", 1)
    tok = tok.strip()
    if prefix == "slo_burn":
        sub_arg = f"burn {'' if tok == 'all' else tok}".strip()
    elif prefix == "slo_timeline":
        sub_arg = f"timeline {tok}".strip()
    else:
        sub_arg = f"postmortem {tok}".strip()
    role = (
        "admin"
        if settings.telegram_chat_id.strip()
        and raw_chat_id.strip() == settings.telegram_chat_id.strip()
        else "viewer"
    )
    if callback_query_id:
        await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": f"/slo {sub_arg}"[:180]})
    return await handle_slo_command(raw_chat_id, sub_arg, user_role=role)


__all__ = ["SLO_CALLBACK_PREFIXES", "handle_slo_callback", "is_authorized_slo_chat", "unauthorized_slo_response"]
