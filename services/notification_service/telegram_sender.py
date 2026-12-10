"""Telegram Bot API payload builder, sender, and live progress updater."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field

from services.notification_service.telegram_ui import (
    format_dry_run_preview,
    markdown_to_telegram_html,
)

logger = logging.getLogger(__name__)


class NotificationRecord(BaseModel):
    notification_id: str = Field(default_factory=lambda: str(uuid4()))
    channel: str
    event_type: str
    mode: str  # "dry_run" | "live"
    delivered: bool
    payload: dict[str, Any]
    action_id: str | None = None
    error: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


def build_telegram_payload(
    chat_id: str,
    text: str,
    action_id: str | None = None,
    include_edit: bool = False,
    dry_run_preview: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a Telegram Bot API sendMessage payload with clean HTML & optional HITL inline keyboard."""
    full_text = text or ""
    rendered_preview = format_dry_run_preview(dry_run_preview)
    if rendered_preview and "Dry-Run" not in full_text:
        full_text = (
            f"{full_text}\n\n🔍 **תצוגה מקדימה (Dry-Run):**\n{rendered_preview}"
            if full_text
            else rendered_preview
        )
    payload: dict[str, Any] = {
        "chat_id": chat_id or "dry-run-chat",
        "text": markdown_to_telegram_html(full_text) if full_text else "",
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if action_id:
        buttons = [{"text": "✅ אישור", "callback_data": f"approve:{action_id}"}]
        if include_edit:
            buttons.append({"text": "✏️ עריכה", "callback_data": f"edit:{action_id}"})
        buttons.append({"text": "❌ דחייה", "callback_data": f"reject:{action_id}"})
        payload["reply_markup"] = {"inline_keyboard": [buttons]}
    return payload


async def send_telegram_message(
    *,
    bot_token: str,
    chat_id: str,
    text: str,
    event_type: str,
    action_id: str | None = None,
    include_edit: bool = False,
    dry_run_preview: str | dict[str, Any] | None = None,
) -> NotificationRecord:
    payload = build_telegram_payload(
        chat_id=chat_id,
        text=text,
        action_id=action_id,
        include_edit=include_edit,
        dry_run_preview=dry_run_preview,
    )
    if not (bot_token and chat_id):
        return NotificationRecord(
            channel="telegram",
            event_type=event_type,
            mode="dry_run",
            delivered=True,
            payload=payload,
            action_id=action_id,
        )

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        from services.notification_service import channels as notif_channels

        async with notif_channels.httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 400 and payload.get("parse_mode"):
                fallback_payload = {k: v for k, v in payload.items() if k != "parse_mode"}
                resp = await client.post(url, json=fallback_payload)
            resp.raise_for_status()
        return NotificationRecord(
            channel="telegram",
            event_type=event_type,
            mode="live",
            delivered=True,
            payload=payload,
            action_id=action_id,
        )
    except Exception as exc:
        logger.warning("Telegram notification dispatch failed: %s", exc)
        return NotificationRecord(
            channel="telegram",
            event_type=event_type,
            mode="live",
            delivered=False,
            payload=payload,
            action_id=action_id,
            error=str(exc),
        )


class TelegramLiveProgress:
    """Throttled Telegram editMessageText helper for streaming progress updates."""

    def __init__(
        self,
        chat_id: str,
        message_id: int,
        bot_token: str = "",
        *,
        min_interval_seconds: float = 1.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.chat_id = chat_id
        self.message_id = message_id
        self.bot_token = bot_token
        self.min_interval_seconds = max(0.0, min_interval_seconds)
        self._clock = clock or time.monotonic
        self._last_edit_ts: float | None = None
        self.last_text: str = ""
        self.edit_count: int = 0
        self.skipped_count: int = 0
        self.edits: list[dict[str, Any]] = []

    async def update(self, text: str, *, force: bool = False) -> bool:
        """Edit the live progress message unless throttled or unchanged."""
        now = self._clock()
        if not force and text == self.last_text:
            self.skipped_count += 1
            return False
        if not force and self._last_edit_ts is not None and (now - self._last_edit_ts) < self.min_interval_seconds:
            self.skipped_count += 1
            return False

        payload = {"chat_id": self.chat_id, "message_id": self.message_id, "text": text}
        mode = "dry_run"
        if self.bot_token:
            mode = "live"
            url = f"https://api.telegram.org/bot{self.bot_token}/editMessageText"
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(url, json=payload)
                    resp.raise_for_status()
            except Exception as exc:
                logger.warning("Telegram editMessageText failed: %s", exc)
                return False

        self._last_edit_ts = now
        self.last_text = text
        self.edit_count += 1
        self.edits.append({"mode": mode, "payload": payload, "ts": now})
        return True
