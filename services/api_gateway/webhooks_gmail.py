"""Gmail Google Cloud Pub/Sub push webhook handler."""

from __future__ import annotations

import base64
import hmac
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from services.api_gateway.webhooks_github import wrap_untrusted_data
from services.api_gateway.webhooks_proxy import proxy_webhook_if_enabled
from shared.events import TOPIC_WEBHOOK_GMAIL_RECEIVED, KafkaEventBus


def _decode_pubsub_data(data_b64: str) -> dict[str, Any]:
    """Decode base64-encoded Google Cloud Pub/Sub message.data JSON."""
    padded = data_b64 + "=" * (-len(data_b64) % 4)
    try:
        decoded_bytes = base64.b64decode(padded, validate=False)
        parsed = json.loads(decoded_bytes.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid base64/JSON in Pub/Sub message.data: {exc}",
        ) from exc
    if not isinstance(parsed, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Decoded Pub/Sub message.data must be a JSON object",
        )
    return parsed


def register_gmail_webhook(router: APIRouter, settings: Any, event_bus: KafkaEventBus) -> None:
    @router.post("/gmail")
    async def gmail_webhook(request: Request) -> Any:
        proxied = await proxy_webhook_if_enabled(request, settings, "gmail")
        if proxied is not None:
            return proxied
        if settings.gmail_webhook_token:
            token = request.headers.get("x-webhook-token", "")
            if not hmac.compare_digest(token, settings.gmail_webhook_token):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or missing Gmail webhook token (X-Webhook-Token).",
                )

        try:
            body_json = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON payload: {exc}") from exc

        if not isinstance(body_json, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Gmail Pub/Sub push payload must be a JSON object.",
            )

        message = body_json.get("message")
        if not isinstance(message, dict) or not message.get("data"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing 'message.data' in Gmail Pub/Sub push payload.",
            )

        decoded = _decode_pubsub_data(str(message["data"]))
        email_address = str(decoded.get("emailAddress") or "")
        history_id = decoded.get("historyId")
        message_id = str(message.get("messageId") or "")
        publish_time = str(message.get("publishTime") or "")
        subscription = str(body_json.get("subscription") or "")

        event_payload: dict[str, Any] = {
            "email_address": email_address,
            "history_id": str(history_id) if history_id is not None else "",
            "message_id": message_id,
            "publish_time": publish_time,
            "subscription": subscription,
            "trigger_source": "webhook",
            "decoded_data": decoded,
            "untrusted_content": wrap_untrusted_data(
                json.dumps(decoded, ensure_ascii=False), source="gmail_pubsub"
            ),
        }
        domain_event = await event_bus.publish(
            topic=TOPIC_WEBHOOK_GMAIL_RECEIVED,
            event_type=TOPIC_WEBHOOK_GMAIL_RECEIVED,
            payload=event_payload,
            key=email_address or message_id or None,
        )

        return {
            "status": "accepted",
            "email_address": email_address,
            "history_id": str(history_id) if history_id is not None else "",
            "message_id": message_id,
            "subscription": subscription,
            "event_id": domain_event.event_id,
        }
