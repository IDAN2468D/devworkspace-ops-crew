"""Lean FastAPI entrypoint for DevWorkspace Notification Service."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from services.notification_service.email_channel import send_telegram_action_email
from services.notification_service.routers.alerts import TestNotificationRequest
from services.notification_service.routers.alerts import router as alerts_router
from services.notification_service.routers.slack import SlackInteractiveRequest
from services.notification_service.routers.slack import router as slack_router
from services.notification_service.routers.telegram import (
    _process_telegram_callback_query,
    _telegram_poll_loop,
    start_telegram_polling,
    stop_telegram_polling,
)
from services.notification_service.routers.telegram import router as telegram_router
from services.notification_service.services.command_router import (
    _process_telegram_message,
    parse_telegram_schedule_args,
)
from services.notification_service.services.dispatcher import (
    SUBSCRIBED_TOPICS,
    TOPIC_CI_DIAGNOSIS_READY,
    _forward_decision_to_hitl,
    _forward_edit_to_hitl,
    _notified_hitl_action_ids,
    _notify_decision_artifacts,
    _parse_decision_token,
    dispatcher,
    event_bus,
    handle_kafka_event,
    settings,
)
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_photo,
    _telegram_send_safe,
    create_live_progress,
)
from shared.errors import register_error_handlers
from shared.observability import register_observability
from shared.tracing import init_tracing

__all__ = [
    "SUBSCRIBED_TOPICS",
    "SlackInteractiveRequest",
    "TOPIC_CI_DIAGNOSIS_READY",
    "TestNotificationRequest",
    "_forward_decision_to_hitl",
    "_forward_edit_to_hitl",
    "_notified_hitl_action_ids",
    "_notify_decision_artifacts",
    "_parse_decision_token",
    "_process_telegram_callback_query",
    "_process_telegram_message",
    "_telegram_api_post",
    "_telegram_poll_loop",
    "_telegram_send_photo",
    "_telegram_send_safe",
    "app",
    "create_live_progress",
    "dispatcher",
    "event_bus",
    "handle_kafka_event",
    "httpx",
    "parse_telegram_schedule_args",
    "send_telegram_action_email",
    "settings",
]


@asynccontextmanager
async def lifespan(_: FastAPI):
    await event_bus.start_consumer(
        topics=SUBSCRIBED_TOPICS,
        group_id=settings.kafka_group_id,
        handler=handle_kafka_event,
    )
    from services.notification_service.services.oref_news_poller import (
        start_news_poller,
        stop_news_poller,
    )

    start_telegram_polling()
    start_news_poller(settings)
    try:
        yield
    finally:
        await stop_news_poller()
        await stop_telegram_polling()
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace Notification Service",
    version="2.0.0",
    description="Kafka alert dispatcher, interactive Telegram task runner, and Telegram/Slack mobile HITL callbacks",
    lifespan=lifespan,
)
register_error_handlers(app, settings.service_name)
register_observability(app, settings.service_name)
init_tracing(app, settings.service_name)

app.include_router(alerts_router)
app.include_router(telegram_router)
app.include_router(slack_router)

# Prevent httpx/httpcore from logging Telegram Bot API URLs that contain the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
