"""Kafka event publisher for oref.alert.* and oref.poller.degraded with optional HTTP fallback."""

from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

import httpx

from shared.events import KafkaEventBus
from shared.events_topics_phase45_oref import (
    TOPIC_OREF_ALERT_CLEARED,
    TOPIC_OREF_ALERT_TRIGGERED,
    TOPIC_OREF_POLLER_DEGRADED,
)
from shared.schemas_phase45_oref import (
    SAFETY_DISCLAIMER,
    OrefAlertV2,
    OrefDebounceBatch,
    OrefKafkaEnvelope,
)

logger = logging.getLogger(__name__)


class OrefKafkaPublisher:
    """Publish canonical Phase 45 Oref events to Kafka with controlled HTTP fallback."""

    def __init__(
        self,
        *,
        kafka_enabled: bool = False,
        bootstrap_servers: str = "kafka:9092",
        direct_notify_fallback: bool = False,
        notification_service_url: str = "http://notification-service:8007",
        voice_alerts_enabled: bool = True,
        event_bus: KafkaEventBus | None = None,
        metrics: Any | None = None,
    ) -> None:
        self.kafka_enabled = kafka_enabled
        self.direct_notify_fallback = direct_notify_fallback
        self.notification_service_url = notification_service_url.rstrip("/")
        self.voice_alerts_enabled = voice_alerts_enabled
        self.metrics = metrics
        self.delivery_mode: str = "kafka" if kafka_enabled else "local"
        self.event_bus = event_bus or KafkaEventBus(
            service_name="oref-alerts-service",
            bootstrap_servers=bootstrap_servers,
            enabled=kafka_enabled,
        )

    async def start(self) -> None:
        await self.event_bus.start_producer()

    async def stop(self) -> None:
        await self.event_bus.stop()

    async def _send_http_fallback(self, title: str, message: str, cities: list[str]) -> bool:
        if not self.direct_notify_fallback or not self.notification_service_url:
            return False
        body: dict[str, Any] = {
            "title": title,
            "message": f"{message}\n\n{SAFETY_DISCLAIMER}",
            "channels": ["telegram"],
            "map_cities": cities,
        }
        if self.voice_alerts_enabled:
            body["voice_text"] = f"{title}. {message}"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(f"{self.notification_service_url}/api/v1/notifications/test", json=body)
                resp.raise_for_status()
            return True
        except httpx.HTTPError as exc:
            logger.warning("Direct HTTP fallback failed: %s", exc)
            return False

    async def _emit(
        self, topic: str, payload: dict[str, Any], *, correlation_id: str,
        fallback_title: str = "", fallback_msg: str = "", fallback_cities: list[str] | None = None,
    ) -> OrefKafkaEnvelope:
        envelope = OrefKafkaEnvelope(
            event_id=f"evt_oref_{uuid4().hex[:8]}",
            topic=topic,
            correlation_id=correlation_id,
            payload=payload,
        )
        ok = False
        try:
            await self.event_bus.publish(topic, topic, envelope.model_dump(mode="json"), key=correlation_id or envelope.event_id)
            ok = True
        except Exception as exc:
            logger.warning("Kafka publish failed topic=%s: %s", topic, exc)
        broker_live = bool(self.kafka_enabled and getattr(self.event_bus, "_producer", None) is not None and ok)
        if broker_live:
            self.delivery_mode = "kafka"
            result = "ok"
        else:
            if self.metrics is not None:
                self.metrics.record_kafka_publish(topic, "error" if not ok else "fallback")
            fell_back = await self._send_http_fallback(fallback_title, fallback_msg, fallback_cities or []) if fallback_title else False
            self.delivery_mode = "fallback" if fell_back else ("kafka" if ok and self.kafka_enabled else "local")
            return envelope
        if self.metrics is not None:
            self.metrics.record_kafka_publish(topic, result)
        return envelope

    async def publish_triggered(self, batch: OrefDebounceBatch, matched_profile_ids: list[str] | None = None) -> OrefKafkaEnvelope:
        payload = {
            "batch_id": batch.batch_id, "alert_ids": batch.alert_ids, "cat": batch.cat,
            "threat_category": batch.threat_category, "threat_label_he": batch.threat_label_he,
            "severity": batch.severity, "cities": batch.merged_cities, "migun_seconds": batch.migun_seconds,
            "wave_count": batch.wave_count, "window_seconds": batch.window_seconds,
            "matched_profile_ids": list(matched_profile_ids or []), "is_drill": batch.is_drill,
            "source": batch.source, "untrusted_data": batch.untrusted_data,
        }
        cities_txt = ", ".join(batch.merged_cities[:12]) or "כלל הארץ"
        return await self._emit(
            TOPIC_OREF_ALERT_TRIGGERED, payload, correlation_id=batch.batch_id,
            fallback_title=f"🚨 התראת פיקוד העורף: {batch.threat_label_he}",
            fallback_msg=f"יישובים: {cities_txt}", fallback_cities=batch.merged_cities,
        )

    async def publish_cleared(self, alert: OrefAlertV2, *, previous_batch_id: str = "") -> OrefKafkaEnvelope:
        payload = {
            "cleared_at": alert.alert_date, "cities": alert.cities, "previous_batch_id": previous_batch_id,
            "threat_category": alert.threat_category, "is_drill": alert.is_drill,
            "untrusted_data": alert.untrusted_data,
        }
        cities_txt = ", ".join(alert.cities[:12]) or "כלל הארץ"
        return await self._emit(
            TOPIC_OREF_ALERT_CLEARED, payload, correlation_id=previous_batch_id or alert.id,
            fallback_title="✅ סיום אירוע — פיקוד העורף",
            fallback_msg=f"חזרה לשגרה ביישובים: {cities_txt}", fallback_cities=alert.cities,
        )

    async def publish_degraded(self, degraded_payload: dict[str, Any]) -> OrefKafkaEnvelope:
        recovered = bool(degraded_payload.get("recovered"))
        title = "✅ דוגם פיקוד העורף התאושש" if recovered else "⚠️ דוגם פיקוד העורף במצב degraded"
        msg = f"משך תקלה: {degraded_payload.get('degraded_duration_seconds', 0)}s | קוד: {degraded_payload.get('error_code') or 'none'}"
        return await self._emit(
            TOPIC_OREF_POLLER_DEGRADED, degraded_payload, correlation_id="poller-degraded",
            fallback_title=title, fallback_msg=msg,
        )
