"""Authorization-gated Telegram inline callback handler for Phase 42 `/bills`."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import settings
from services.notification_service.services.telegram_client import _is_authorized_telegram_chat

logger = logging.getLogger(__name__)
IL_BILLS_CALLBACK_PREFIXES = ("bills_anomalies:", "bills_renewals:", "bills_appeal:")


async def handle_il_bills_callback(
    callback_query: dict[str, Any], *, api_post: Any
) -> dict[str, Any]:
    """Gate Phase 42 inline callbacks on chat authorization before executing."""
    callback_query_id = str(callback_query.get("id") or "")
    raw_data = str(callback_query.get("data") or "")
    chat_id = str((callback_query.get("message") or {}).get("chat", {}).get("id") or "")

    if not _is_authorized_telegram_chat(chat_id):
        logger.warning("Rejected unauthorized Telegram bills callback from chat_id='%s'", chat_id)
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
            "chat_id": chat_id,
        }

    from services.notification_service.services.il_bills_commands import handle_il_bills_command

    prefix, bid = raw_data.split(":", 1)
    if prefix == "bills_anomalies":
        sub_arg = "anomalies"
    elif prefix == "bills_renewals":
        sub_arg = "renewals"
    else:
        sub_arg = f"appeal {'' if bid.strip() == 'all' else bid.strip()}".strip()
    role = (
        "admin"
        if settings.telegram_chat_id.strip() and chat_id.strip() == settings.telegram_chat_id.strip()
        else "viewer"
    )
    if callback_query_id:
        await api_post(
            "answerCallbackQuery",
            {"callback_query_id": callback_query_id, "text": f"/bills {sub_arg}"[:180]},
        )
    return await handle_il_bills_command(chat_id, sub_arg, user_role=role)


__all__ = ["IL_BILLS_CALLBACK_PREFIXES", "handle_il_bills_callback"]
