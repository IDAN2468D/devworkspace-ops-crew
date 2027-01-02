"""Telegram webhook callback router delegating inline queries to telegram_callbacks."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Header, HTTPException

from services.notification_service.routers.telegram_callbacks import (
    CALLBACK_PREFIXES,
    process_telegram_callback_query,
)
from services.notification_service.routers.telegram_polling import (  # noqa: F401
    _spawn_bg_task,
    _telegram_poll_loop,
    is_telegram_polling_active,
    start_telegram_polling,
    stop_telegram_polling,
)
from services.notification_service.services.command_router import _process_telegram_message
from services.notification_service.services.dispatcher import (
    _forward_decision_to_hitl,
    _notify_decision_artifacts,
    _parse_decision_token,
    resolve_hook,
    settings,
)
from services.notification_service.services.telegram_client import (  # noqa: F401
    _telegram_api_post,
)

router = APIRouter(tags=["Telegram"])
_process_telegram_callback_query = process_telegram_callback_query


@router.post("/api/v1/notifications/telegram/callback")
async def telegram_callback(
    update: dict[str, Any],
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, Any]:
    if settings.telegram_webhook_secret:
        if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
            x_telegram_bot_api_secret_token, settings.telegram_webhook_secret
        ):
            raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret token")

    callback_query = update.get("callback_query")
    if isinstance(callback_query, dict):
        raw_data = str(callback_query.get("data") or "")
        if raw_data.startswith(CALLBACK_PREFIXES):
            return await _process_telegram_callback_query(callback_query)
        approve, action_id = _parse_decision_token(raw_data)
        forward_decision = resolve_hook("_forward_decision_to_hitl", _forward_decision_to_hitl)
        hitl_response = await forward_decision(action_id=action_id, approve=approve, note="Decided via Telegram")
        pdf_result = await _notify_decision_artifacts(
            action_id=action_id, approve=approve, hitl_response=hitl_response, source_label="בטלגרם"
        )
        resp_body: dict[str, Any] = {
            "ok": True,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "hitl_response": hitl_response,
        }
        if pdf_result:
            resp_body["drive_pdf"] = pdf_result
        return resp_body

    message = update.get("message")
    if isinstance(message, dict):
        return await _process_telegram_message(message)

    raise HTTPException(status_code=400, detail="Missing 'callback_query' or 'message' object in update")
