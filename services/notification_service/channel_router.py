"""Multi-channel notification dispatcher with debouncing and dry-run history."""

from __future__ import annotations

from typing import Any

from services.notification_service.config import NotificationSettings
from services.notification_service.debouncer import NotificationDebouncer
from services.notification_service.slack_sender import send_slack_message
from services.notification_service.telegram_sender import (
    NotificationRecord,
    send_telegram_message,
)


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

    def get_history(self, limit: int = 50, channel: str | None = None) -> list[NotificationRecord]:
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
        record = await send_telegram_message(
            bot_token=self.settings.telegram_bot_token,
            chat_id=self.settings.telegram_chat_id,
            text=text,
            event_type=event_type,
            action_id=action_id,
            include_edit=include_edit,
            dry_run_preview=dry_run_preview,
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
        record = await send_slack_message(
            webhook_url=self.settings.slack_webhook_url,
            text=text,
            event_type=event_type,
            action_id=action_id,
            title=title,
            dry_run_preview=dry_run_preview,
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
        """Dispatch immediately, or buffer into a debounce window when debounce_key is set."""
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
        self, *, debounce_key: str | None = None, force: bool = False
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
        if channels is not None:
            targets = channels
        elif self.telegram_configured or self.slack_configured:
            targets = [ch for ch, ok in (("telegram", self.telegram_configured), ("slack", self.slack_configured)) if ok]
        else:
            targets = ["telegram", "slack"]

        records: list[NotificationRecord] = []
        for ch in targets:
            if ch == "telegram":
                records.append(
                    await self.send_telegram(
                        text=text, event_type=event_type, action_id=action_id,
                        include_edit=include_edit, dry_run_preview=dry_run_preview,
                    )
                )
            elif ch == "slack":
                records.append(
                    await self.send_slack(
                        text=text, event_type=event_type, action_id=action_id,
                        title=title, dry_run_preview=dry_run_preview,
                    )
                )
            else:
                raise ValueError(f"Unsupported notification channel: {ch}")
        return records
