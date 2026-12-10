"""Backwards-compatible facade for notification channels and dispatcher."""

import httpx  # noqa: F401

from services.notification_service.channel_router import NotificationDispatcher
from services.notification_service.debouncer import (
    ConsolidatedAlert,
    DebounceResult,
    NotificationDebouncer,
)
from services.notification_service.slack_sender import build_slack_payload
from services.notification_service.telegram_sender import (
    NotificationRecord,
    TelegramLiveProgress,
    build_telegram_payload,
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
