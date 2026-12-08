"""Telegram webhook callback router, callback_query handler, and long-polling lifecycle."""

from __future__ import annotations

import asyncio
import hmac
import logging
from typing import Any

import httpx
from fastapi import APIRouter, Header, HTTPException

from services.notification_service.services.command_router import _process_telegram_message
from services.notification_service.services.dispatcher import (
    _forward_decision_to_hitl,
    _notify_decision_artifacts,
    _parse_decision_token,
    resolve_hook,
    settings,
)
from services.notification_service.services.telegram_client import (
    _extract_hitl_result_links,
    _register_telegram_bot_commands,
    _telegram_api_post,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Telegram"])

_telegram_poll_task: asyncio.Task[None] | None = None
_telegram_bg_tasks: set[asyncio.Task[Any]] = set()


def is_telegram_polling_active() -> bool:
    return _telegram_poll_task is not None and not _telegram_poll_task.done()


def _spawn_bg_task(coro: Any) -> None:
    task = asyncio.create_task(coro)
    _telegram_bg_tasks.add(task)
    task.add_done_callback(_telegram_bg_tasks.discard)


async def _process_telegram_callback_query(callback_query: dict[str, Any]) -> dict[str, Any]:
    """Process a Telegram inline-button callback_query, decide in HITL, and confirm in chat."""
    callback_query_id = str(callback_query.get("id") or "")
    raw_data = str(callback_query.get("data") or "")
    chat_id = str(
        (callback_query.get("message") or {}).get("chat", {}).get("id")
        or settings.telegram_chat_id
        or ""
    )
    api_post = resolve_hook("_telegram_api_post", _telegram_api_post)

    if raw_data.startswith("edit:"):
        action_id = raw_data.split(":", 1)[1].strip()
        prompt_text = f"✏️ השב להודעה זו או שלח `/edit {action_id} <תוכן חדש>` כדי לעדכן את פעולה {action_id}."
        if callback_query_id:
            await api_post(
                "answerCallbackQuery",
                {"callback_query_id": callback_query_id, "text": f"Reply or /edit {action_id}"},
            )
        if chat_id:
            await api_post("sendMessage", {"chat_id": chat_id, "text": prompt_text})
        return {"ok": True, "source": "telegram", "type": "edit_prompt", "action_id": action_id}

    approve, action_id = _parse_decision_token(raw_data)
    forward_decision = resolve_hook("_forward_decision_to_hitl", _forward_decision_to_hitl)

    try:
        hitl_response = await forward_decision(
            action_id=action_id,
            approve=approve,
            note="Decided via Telegram",
        )
        pdf_result = await _notify_decision_artifacts(
            action_id=action_id,
            approve=approve,
            hitl_response=hitl_response,
            source_label="בטלגרם",
        )
        pdf_url = str((pdf_result or {}).get("url") or "")
        result_links = _extract_hitl_result_links(hitl_response) if approve else []
        ack_text = (
            f"✅ Action {action_id} approved and executed"
            if approve
            else f"❌ Action {action_id} rejected"
        )
        for label, url in result_links:
            ack_text += f"\n{label}: {url}"
        if pdf_url:
            ack_text += f"\n📄 PDF בדרייב: {pdf_url}"
        result: dict[str, Any] = {
            "ok": True,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "hitl_response": hitl_response,
        }
        if pdf_result:
            result["drive_pdf"] = pdf_result
    except HTTPException as exc:
        result_links = []
        ack_text = f"⚠️ Action {action_id}: {exc.detail}"
        result = {
            "ok": False,
            "source": "telegram",
            "action_id": action_id,
            "approved": approve,
            "error": str(exc.detail),
        }

    if callback_query_id:
        await api_post("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": ack_text[:200]})
    if chat_id:
        msg_payload: dict[str, Any] = {"chat_id": chat_id, "text": ack_text}
        if result_links:
            msg_payload["reply_markup"] = {
                "inline_keyboard": [[{"text": lbl, "url": url}] for lbl, url in result_links[:4]]
            }
        await api_post("sendMessage", msg_payload)
    return result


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


def start_telegram_polling() -> None:
    global _telegram_poll_task
    if settings.telegram_polling_enabled and settings.telegram_bot_token:
        _telegram_poll_task = asyncio.create_task(_telegram_poll_loop())


async def stop_telegram_polling() -> None:
    global _telegram_poll_task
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


@router.post("/api/v1/notifications/telegram/callback")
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
        forward_decision = resolve_hook("_forward_decision_to_hitl", _forward_decision_to_hitl)
        hitl_response = await forward_decision(
            action_id=action_id,
            approve=approve,
            note="Decided via Telegram",
        )
        pdf_result = await _notify_decision_artifacts(
            action_id=action_id,
            approve=approve,
            hitl_response=hitl_response,
            source_label="בטלגרם",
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

    raise HTTPException(
        status_code=400,
        detail="Missing 'callback_query' or 'message' object in update",
    )
