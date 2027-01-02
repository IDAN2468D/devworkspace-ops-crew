"""Telegram getUpdates long-polling lifecycle manager."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

from services.notification_service.services.command_router import _process_telegram_message
from services.notification_service.services.dispatcher import settings
from services.notification_service.services.telegram_client import _register_telegram_bot_commands

logger = logging.getLogger(__name__)
_BOT_TOKEN_URL_RE = re.compile(r"/bot[^/\s'\"?]+/")


def _redact_telegram_secrets(text: str) -> str:
    return _BOT_TOKEN_URL_RE.sub("/bot<REDACTED>/", text or "")

_telegram_poll_task: asyncio.Task[None] | None = None
_telegram_bg_tasks: set[asyncio.Task[Any]] = set()


def is_telegram_polling_active() -> bool:
    return _telegram_poll_task is not None and not _telegram_poll_task.done()


def _spawn_bg_task(coro: Any) -> None:
    task = asyncio.create_task(coro)
    _telegram_bg_tasks.add(task)
    task.add_done_callback(_telegram_bg_tasks.discard)


async def _telegram_poll_loop() -> None:
    """Long-poll Telegram getUpdates for interactive task messages and HITL button clicks."""
    from services.notification_service.routers.telegram import _process_telegram_callback_query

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
                        if cb_data.startswith(("approve:", "reject:", "edit:", "k8s_refresh:", "k8s_restart:", "crm_refresh:", "crm_advance:", "mcp_discover:", "mcp_health:", "bills_anomalies:", "bills_renewals:", "bills_appeal:", "brain_digest:", "brain_contra:", "brain_query:", "oref_cmd:", "oref_prof:", "slo_burn:", "slo_timeline:", "slo_pm:")):
                            await _process_telegram_callback_query(cb)
                        continue
                    msg = update.get("message")
                    if isinstance(msg, dict):
                        _spawn_bg_task(_process_telegram_message(msg))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Telegram polling error: %s", _redact_telegram_secrets(str(exc)))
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
