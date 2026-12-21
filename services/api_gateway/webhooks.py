"""Real-time webhooks router aggregating GitHub, Gmail Pub/Sub, and Alertmanager."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from services.api_gateway.webhooks_alerts import (  # noqa: F401
    register_alertmanager_webhook,
    verify_alertmanager_secret,
)
from services.api_gateway.webhooks_github import (  # noqa: F401
    UNTRUSTED_WEBHOOK_RULE,
    register_github_webhook,
    verify_github_signature,
    wrap_untrusted_data,
)
from services.api_gateway.webhooks_gmail import (  # noqa: F401
    _decode_pubsub_data,
    register_gmail_webhook,
)
from services.api_gateway.webhooks_proxy import (  # noqa: F401
    forward_webhook_to_ingestion,
    proxy_webhook_if_enabled,
    register_proxy_webhooks,
)
from shared.events import KafkaEventBus


def create_webhooks_router(settings: Any, event_bus: KafkaEventBus) -> APIRouter:
    """Create the real-time webhooks router for GitHub, Gmail, Alertmanager, WhatsApp, and ingestion proxy."""
    router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])
    register_github_webhook(router, settings, event_bus)
    register_gmail_webhook(router, settings, event_bus)
    register_alertmanager_webhook(router, settings, event_bus)
    register_proxy_webhooks(router, settings)
    return router
