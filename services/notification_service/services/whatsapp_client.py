"""WhatsApp Cloud API client with 24h window tracking, Interactive HITL buttons, and mock fallback."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

from services.notification_service.config import NotificationSettings, get_notification_settings

logger = logging.getLogger(__name__)
WHATSAPP_WINDOW_TTL_SECONDS = 86400
_REDIS_KEY_PREFIX = "wa:last_inbound:"
_GRAPH_API_VERSION = "v20.0"


def normalize_phone(phone: str) -> str:
    """Normalize phone number to digits-only E.164 form without leading '+'."""
    return re.sub(r"[^\d]", "", (phone or "").strip())


class WhatsAppCloudClient:
    """Meta WhatsApp Cloud API sender with 24h customer-service window and in-memory mock fallback."""

    def __init__(
        self,
        *,
        settings: NotificationSettings | None = None,
        redis_client: Any | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.settings = settings or get_notification_settings()
        self._clock = clock or time.time
        self._inbound_windows: dict[str, float] = {}
        self.sent_messages: list[dict[str, Any]] = []
        self._redis: Any | None = redis_client
        if self._redis is None and self.settings.redis_enabled and self.settings.redis_url:
            self._redis = self._connect_redis(self.settings.redis_url)

    @staticmethod
    def _connect_redis(redis_url: str) -> Any | None:
        try:
            import redis  # type: ignore[import-not-found]

            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1.5)
            client.ping()
            return client
        except Exception as exc:
            logger.debug("WhatsAppCloudClient falling back to in-memory 24h window store: %s", exc)
            return None

    def record_inbound(self, phone: str) -> None:
        """Record an inbound message timestamp to open/refresh the 24h Meta messaging window."""
        norm = normalize_phone(phone)
        if not norm:
            return
        now = float(self._clock())
        self._inbound_windows[norm] = now
        if self._redis is not None:
            try:
                self._redis.set(f"{_REDIS_KEY_PREFIX}{norm}", str(now), ex=WHATSAPP_WINDOW_TTL_SECONDS)
            except Exception as exc:
                logger.warning("Redis write failed for wa:last_inbound:%s: %s", norm, exc)

    def is_window_open(self, phone: str) -> bool:
        """Return True if the recipient messaged within the last 24 hours."""
        norm = normalize_phone(phone)
        if not norm:
            return False
        now = float(self._clock())
        if self._redis is not None:
            try:
                raw = self._redis.get(f"{_REDIS_KEY_PREFIX}{norm}")
                if raw is not None:
                    return (now - float(raw)) < WHATSAPP_WINDOW_TTL_SECONDS
            except Exception as exc:
                logger.warning("Redis read failed for wa:last_inbound:%s: %s", norm, exc)
        last_ts = self._inbound_windows.get(norm)
        return last_ts is not None and (now - last_ts) < WHATSAPP_WINDOW_TTL_SECONDS

    def clear_state(self) -> None:
        self._inbound_windows.clear()
        self.sent_messages.clear()

    async def _dispatch_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Send payload to Meta Graph API or record in-memory when mock mode is active."""
        token = (self.settings.whatsapp_cloud_access_token or "").strip()
        phone_id = (self.settings.whatsapp_phone_number_id or "").strip()
        if not self.settings.whatsapp_cloud_enabled or not token or not phone_id:
            self.sent_messages.append(payload)
            return {"ok": True, "mode": "mock", "message_type": payload.get("type"), "to": payload.get("to"), "payload": payload}
        url = f"https://graph.facebook.com/{_GRAPH_API_VERSION}/{phone_id}/messages"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                return {"ok": True, "mode": "live", "message_type": payload.get("type"), "to": payload.get("to"), "response": resp.json()}
        except Exception as exc:
            logger.warning("WhatsApp Graph API call failed: %s", exc)
            return {"ok": False, "mode": "live", "message_type": payload.get("type"), "to": payload.get("to"), "error": str(exc)}

    async def send_template(
        self, to: str, template_name: str | None = None, *, language_code: str = "he", body_params: list[str] | None = None
    ) -> dict[str, Any]:
        """Send an approved WhatsApp Message Template (required outside the 24h window)."""
        norm = normalize_phone(to)
        tpl_name = (template_name or self.settings.whatsapp_default_template_name or "ops_morning_brief").strip()
        template_obj: dict[str, Any] = {"name": tpl_name, "language": {"code": language_code}}
        if body_params:
            template_obj["components"] = [
                {"type": "body", "parameters": [{"type": "text", "text": str(p)[:1024]} for p in body_params]}
            ]
        return await self._dispatch_payload({"messaging_product": "whatsapp", "to": norm, "type": "template", "template": template_obj})

    async def send_text(self, to: str, body: str, *, force_template: bool = False) -> dict[str, Any]:
        """Send free-form text inside the 24h window, or fall back to Message Template outside it."""
        norm = normalize_phone(to)
        if force_template or not self.is_window_open(norm):
            return await self.send_template(norm, body_params=[body[:1024]])
        return await self._dispatch_payload({"messaging_product": "whatsapp", "to": norm, "type": "text", "text": {"body": body[:4096]}})

    async def send_audio(self, to: str, *, media_id: str | None = None, link: str | None = None) -> dict[str, Any]:
        """Send an audio message inside the 24h window, or fall back to Message Template outside it."""
        norm = normalize_phone(to)
        if not self.is_window_open(norm):
            return await self.send_template(norm, body_params=["הודעה קולית חדשה מוכנה עבורך"])
        audio_obj = {"id": media_id} if media_id else {"link": link or ""}
        return await self._dispatch_payload({"messaging_product": "whatsapp", "to": norm, "type": "audio", "audio": audio_obj})

    async def send_hitl_buttons(
        self, to: str, action_id: str, body_text: str, *, header: str | None = None
    ) -> dict[str, Any]:
        """Send HITL v2 Interactive Approve/Reject buttons, or Template fallback outside 24h window."""
        norm = normalize_phone(to)
        if not self.is_window_open(norm):
            return await self.send_template(norm, body_params=[f"נדרש אישור HITL ({action_id}): {body_text[:500]}"])
        interactive: dict[str, Any] = {
            "type": "button",
            "body": {"text": body_text[:1024]},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": f"hitl_approve:{action_id}", "title": "אשר"}},
                    {"type": "reply", "reply": {"id": f"hitl_reject:{action_id}", "title": "דחה"}},
                ]
            },
        }
        if header:
            interactive["header"] = {"type": "text", "text": header[:60]}
        return await self._dispatch_payload({"messaging_product": "whatsapp", "to": norm, "type": "interactive", "interactive": interactive})


whatsapp_client = WhatsAppCloudClient()
