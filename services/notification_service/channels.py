import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field

from services.notification_service.config import NotificationSettings
from services.notification_service.debouncer import (
    ConsolidatedAlert,
    DebounceResult,
    NotificationDebouncer,
)
from services.notification_service.telegram_ui import (
    format_dry_run_preview,
    markdown_to_telegram_html,
)

__all__ = [
    "ConsolidatedAlert",
    "DebounceResult",
    "NotificationDebouncer",
    "NotificationDispatcher",
    "NotificationRecord",
    "TelegramLiveProgress",
    "build_slack_payload",
    "build_telegram_payload",
]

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
        full_text = f"{full_text}\n\n🔍 **תצוגה מקדימה (Dry-Run):**\n{rendered_preview}" if full_text else rendered_preview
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
        if (
            not force
            and self._last_edit_ts is not None
            and (now - self._last_edit_ts) < self.min_interval_seconds
        ):
            self.skipped_count += 1
            return False

        payload = {
            "chat_id": self.chat_id,
            "message_id": self.message_id,
            "text": text,
        }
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


def build_slack_payload(
    text: str,
    action_id: str | None = None,
    title: str | None = None,
    dry_run_preview: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a Slack Incoming Webhook Block Kit payload with optional HITL preview & action buttons."""
    blocks: list[dict[str, Any]] = []
    if title:
        blocks.append(
            {
                "type": "header",
                "text": {"type": "plain_text", "text": title[:150]},
            }
        )
    blocks.append(
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": text},
        }
    )
    rendered_preview = format_dry_run_preview(dry_run_preview)
    if rendered_preview:
        blocks.append(
            {
                "type": "section",
                "block_id": f"dry_run_{action_id}" if action_id else "dry_run_preview",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*🔍 Dry-Run Preview*\n{rendered_preview}",
                },
            }
        )
    if action_id:
        blocks.append(
            {
                "type": "actions",
                "block_id": f"hitl_{action_id}",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve"},
                        "style": "primary",
                        "action_id": "hitl_approve",
                        "value": f"approve:{action_id}",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Reject"},
                        "style": "danger",
                        "action_id": "hitl_reject",
                        "value": f"reject:{action_id}",
                    },
                ],
            }
        )
    return {"text": text, "blocks": blocks}


class NotificationDispatcher:
    """Async multi-channel dispatcher for Telegram & Slack with debouncing and dry-run history."""

    def __init__(
        self,
        settings: NotificationSettings,
        *,
        debouncer: NotificationDebouncer | None = None,
    ) -> None:
        self.settings = settings
        self.history: list[NotificationRecord] = []
        self.debouncer = debouncer or NotificationDebouncer(
            window_seconds=getattr(settings, "notification_debounce_window_seconds", 60),
            redis_url=getattr(settings, "redis_url", ""),
            redis_enabled=bool(getattr(settings, "redis_enabled", False)),
        )

    @property
    def telegram_configured(self) -> bool:
        return bool(self.settings.telegram_bot_token and self.settings.telegram_chat_id)

    @property
    def slack_configured(self) -> bool:
        return bool(self.settings.slack_webhook_url)

    def get_history(
        self,
        limit: int = 50,
        channel: str | None = None,
    ) -> list[NotificationRecord]:
        items = self.history
        if channel:
            items = [r for r in items if r.channel == channel]
        return list(reversed(items))[:limit]

    def clear_history(self) -> None:
        self.history.clear()
        self.debouncer.clear()

    async def send_telegram(
        self,
        text: str,
        event_type: str,
        action_id: str | None = None,
        include_edit: bool = False,
        dry_run_preview: str | dict[str, Any] | None = None,
    ) -> NotificationRecord:
        payload = build_telegram_payload(
            chat_id=self.settings.telegram_chat_id,
            text=text,
            action_id=action_id,
            include_edit=include_edit,
            dry_run_preview=dry_run_preview,
        )
        if not self.telegram_configured:
            record = NotificationRecord(
                channel="telegram",
                event_type=event_type,
                mode="dry_run",
                delivered=True,
                payload=payload,
                action_id=action_id,
            )
            self.history.append(record)
            return record

        url = f"https://api.telegram.org/bot{self.settings.telegram_bot_token}/sendMessage"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 400 and payload.get("parse_mode"):
                    fallback_payload = {k: v for k, v in payload.items() if k != "parse_mode"}
                    resp = await client.post(url, json=fallback_payload)
                resp.raise_for_status()
            record = NotificationRecord(
                channel="telegram",
                event_type=event_type,
                mode="live",
                delivered=True,
                payload=payload,
                action_id=action_id,
            )
        except Exception as exc:
            logger.warning("Telegram notification dispatch failed: %s", exc)
            record = NotificationRecord(
                channel="telegram",
                event_type=event_type,
                mode="live",
                delivered=False,
                payload=payload,
                action_id=action_id,
                error=str(exc),
            )
        self.history.append(record)
        return record

    async def send_slack(
        self,
        text: str,
        event_type: str,
        action_id: str | None = None,
        title: str | None = None,
        dry_run_preview: str | dict[str, Any] | None = None,
    ) -> NotificationRecord:
        payload = build_slack_payload(
            text=text,
            action_id=action_id,
            title=title,
            dry_run_preview=dry_run_preview,
        )
        if not self.slack_configured:
            record = NotificationRecord(
                channel="slack",
                event_type=event_type,
                mode="dry_run",
                delivered=True,
                payload=payload,
                action_id=action_id,
            )
            self.history.append(record)
            return record

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(self.settings.slack_webhook_url, json=payload)
                resp.raise_for_status()
            record = NotificationRecord(
                channel="slack",
                event_type=event_type,
                mode="live",
                delivered=True,
                payload=payload,
                action_id=action_id,
            )
        except Exception as exc:
            logger.warning("Slack notification dispatch failed: %s", exc)
            record = NotificationRecord(
                channel="slack",
                event_type=event_type,
                mode="live",
                delivered=False,
                payload=payload,
                action_id=action_id,
                error=str(exc),
            )
        self.history.append(record)
        return record

    async def dispatch(
        self,
        text: str,
        event_type: str,
        action_id: str | None = None,
        title: str | None = None,
        channels: list[str] | None = None,
        include_edit: bool = False,
        dry_run_preview: str | dict[str, Any] | None = None,
        debounce_key: str | None = None,
        debounce_window_seconds: float | None = None,
    ) -> list[NotificationRecord]:
        """Dispatch a notification immediately, or buffer into a 60s debounce window when debounce_key is set."""
        if debounce_key:
            self.debouncer.record(
                debounce_key=debounce_key,
                text=text,
                event_type=event_type,
                title=title,
                action_id=action_id,
                channels=channels,
                include_edit=include_edit,
                dry_run_preview=dry_run_preview,
                window_seconds=debounce_window_seconds,
            )
            return await self.flush_debounced(debounce_key=debounce_key, force=False)

        return await self._dispatch_immediate(
            text=text,
            event_type=event_type,
            action_id=action_id,
            title=title,
            channels=channels,
            include_edit=include_edit,
            dry_run_preview=dry_run_preview,
        )

    async def flush_debounced(
        self,
        *,
        debounce_key: str | None = None,
        force: bool = False,
    ) -> list[NotificationRecord]:
        """Flush due (or forced) debounced alert buckets as single consolidated notifications."""
        if debounce_key is not None:
            single = self.debouncer.flush_key(debounce_key, force=force)
            alerts = [single] if single is not None else []
        else:
            alerts = self.debouncer.flush_due(force=force)

        records: list[NotificationRecord] = []
        for alert in alerts:
            records.extend(
                await self._dispatch_immediate(
                    text=alert.text,
                    event_type=alert.event_type,
                    action_id=alert.action_id,
                    title=alert.title,
                    channels=alert.channels,
                    include_edit=alert.include_edit,
                    dry_run_preview=alert.dry_run_preview,
                )
            )
        return records

    async def _dispatch_immediate(
        self,
        *,
        text: str,
        event_type: str,
        action_id: str | None = None,
        title: str | None = None,
        channels: list[str] | None = None,
        include_edit: bool = False,
        dry_run_preview: str | dict[str, Any] | None = None,
    ) -> list[NotificationRecord]:
        """Dispatch a notification to configured channels, or to both channels in dry_run mode."""
        if channels is not None:
            targets = channels
        elif self.telegram_configured or self.slack_configured:
            targets = []
            if self.telegram_configured:
                targets.append("telegram")
            if self.slack_configured:
                targets.append("slack")
        else:
            targets = ["telegram", "slack"]

        records: list[NotificationRecord] = []
        for ch in targets:
            if ch == "telegram":
                records.append(
                    await self.send_telegram(
                        text=text,
                        event_type=event_type,
                        action_id=action_id,
                        include_edit=include_edit,
                        dry_run_preview=dry_run_preview,
                    )
                )
            elif ch == "slack":
                records.append(
                    await self.send_slack(
                        text=text,
                        event_type=event_type,
                        action_id=action_id,
                        title=title,
                        dry_run_preview=dry_run_preview,
                    )
                )
            else:
                raise ValueError(f"Unsupported notification channel: {ch}")
        return records
