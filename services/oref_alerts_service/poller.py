"""Background Pikud HaOref poller orchestrating client, debounce, storage, Kafka, and degraded monitor."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import UTC, datetime

import httpx

from services.oref_alerts_service.client import OrefClient
from services.oref_alerts_service.debounce import MultiWaveDebouncer
from services.oref_alerts_service.degraded_monitor import DegradedMonitor
from services.oref_alerts_service.kafka_publisher import OrefKafkaPublisher
from services.oref_alerts_service.metrics import OrefMetrics
from services.oref_alerts_service.storage import OrefStorage
from shared.events import KafkaEventBus
from shared.schemas_phase44_oref import (
    SAFETY_DISCLAIMER,
    OrefAlertError,
    OrefStatusResponse,
    normalize_cities,
)
from shared.schemas_phase45_oref import OrefAlertV2, OrefDebounceBatch

logger = logging.getLogger(__name__)


class OrefAlertPoller:
    """Single-instance poller enforcing >=1s cadence, ID dedup, debounce, storage, and Kafka emit."""

    def __init__(
        self, client: OrefClient, *, poll_interval_seconds: float = 1.0,
        target_cities: str | list[str] = "*", notify_enabled: bool = False,
        voice_alerts_enabled: bool = False, notification_service_url: str = "http://notification-service:8007",
        state_db_path: str = "/app/data/oref_alerts.db", history_limit: int = 100,
        database_url: str = "", debounce_seconds: float = 7.0,
        degraded_alert_seconds: float = 60.0, degraded_cooldown_seconds: float = 900.0,
        kafka_enabled: bool = False, kafka_bootstrap_servers: str = "kafka:9092",
        direct_notify_fallback: bool = False, db_query_timeout_seconds: float = 5.0,
        event_bus: KafkaEventBus | None = None, kafka_publisher: OrefKafkaPublisher | None = None,
    ) -> None:
        self.client, self.notify_enabled, self.voice_alerts_enabled = client, notify_enabled, voice_alerts_enabled
        self.poll_interval_seconds = max(1.0, float(poll_interval_seconds))
        self.notification_service_url = notification_service_url.rstrip("/")
        self.history_limit = max(10, min(int(history_limit), 500))
        self.db_query_timeout_seconds = max(0.05, min(float(db_query_timeout_seconds), 15.0))
        self.metrics = OrefMetrics()
        self.storage = OrefStorage(state_db_path=state_db_path, database_url=database_url)
        self.debouncer = MultiWaveDebouncer(window_seconds=debounce_seconds)
        self.degraded_monitor = DegradedMonitor(threshold_seconds=degraded_alert_seconds, cooldown_seconds=degraded_cooldown_seconds)
        self.kafka_publisher = kafka_publisher or OrefKafkaPublisher(
            kafka_enabled=kafka_enabled, bootstrap_servers=kafka_bootstrap_servers,
            direct_notify_fallback=direct_notify_fallback, notification_service_url=self.notification_service_url,
            voice_alerts_enabled=voice_alerts_enabled, event_bus=event_bus, metrics=self.metrics,
        )
        self._active: list[OrefAlertV2] = []
        self._history: deque[OrefAlertV2] = deque(maxlen=self.history_limit)
        self._seen_ids: deque[str] = deque(maxlen=1000)
        self._seen_set: set[str] = set()
        self._subscriptions: list[str] = self.storage.load_subscriptions() or normalize_cities(target_cities)
        self._last_poll_at = self._last_error_code = self._last_error = None
        self._mode, self._poller_state, self._last_batch_id, self._consecutive_failures = ("live" if client.live_enabled else "offline_fallback"), "idle", "", 0
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def list_subscriptions(self) -> list[str]:
        return list(self._subscriptions)

    def add_subscription(self, city: str) -> list[str]:
        cleaned = city.strip()
        if not cleaned:
            return self.list_subscriptions()
        self._subscriptions = ["*"] if cleaned == "*" else sorted({c for c in self._subscriptions if c != "*"} | {cleaned})
        self.storage.save_subscriptions(self._subscriptions)
        return self.list_subscriptions()

    def remove_subscription(self, city: str) -> list[str]:
        cleaned = city.strip()
        self._subscriptions = [c for c in self._subscriptions if c != cleaned] or ["*"]
        self.storage.save_subscriptions(self._subscriptions)
        return self.list_subscriptions()

    def matches_subscriptions(self, alert: OrefAlertV2) -> bool:
        return True if "*" in self._subscriptions else any(sub in c or c in sub for sub in self._subscriptions for c in alert.cities)

    def _record_seen(self, alert_id: str) -> bool:
        if alert_id in self._seen_set: return False  # noqa: E701
        if len(self._seen_ids) == self._seen_ids.maxlen: self._seen_set.discard(self._seen_ids.popleft())  # noqa: E701
        self._seen_ids.append(alert_id); self._seen_set.add(alert_id); return True  # noqa: E702

    async def _dispatch_notification(self, alert: OrefAlertV2) -> None:
        if not self.notify_enabled or not self.notification_service_url:
            return
        cities_txt = ", ".join(alert.cities[:12]) or "כלל הארץ"
        label = alert.title or getattr(alert, "threat_label_he", "צבע אדום")
        body: dict[str, object] = {
            "title": f"🚨 התראת פיקוד העורף: {label}",
            "message": f"יישובים: {cities_txt}\n{alert.desc}\n\n{SAFETY_DISCLAIMER}",
            "channels": ["telegram"], "map_cities": alert.cities,
        }
        if self.voice_alerts_enabled:
            body["voice_text"] = f"עדכון מפיקוד העורף: {label}. באזורים: {cities_txt}. {alert.desc}"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(f"{self.notification_service_url}/api/v1/notifications/test", json=body)
        except httpx.HTTPError as exc:
            logger.warning("Failed dispatching Oref notification for %s: %s", alert.id, exc)

    async def _emit_batch(self, batch: OrefDebounceBatch) -> None:
        self.metrics.record_debounce_flush(batch.threat_category, batch.wave_count)
        self._last_batch_id = batch.batch_id
        await self.kafka_publisher.publish_triggered(batch)

    async def _check_degraded(self, *, now: float | None = None) -> None:
        self.metrics.degraded_duration_seconds = self.degraded_monitor.degraded_duration_seconds(now=now)
        evt = self.degraded_monitor.record_state(self._poller_state, error_code=self._last_error_code, now=now)
        self.metrics.degraded_duration_seconds = self.degraded_monitor.degraded_duration_seconds(now=now)
        if evt is not None:
            if not evt.get("recovered"):
                self.metrics.degraded_alerts_emitted_total += 1
            await self.kafka_publisher.publish_degraded(evt)

    async def poll_once(self, *, now: float | None = None) -> tuple[list[OrefAlertV2], int]:
        """Run one poll cycle; return (new_matching_alerts, deduplicated_count)."""
        self._last_poll_at = datetime.now(UTC).isoformat()
        dedup_count, new_alerts, new_seen = 0, [], 0
        try:
            alerts, mode = await self.client.fetch_active_alerts()
            if self.client.live_enabled and mode == "offline_fallback" and self._mode == "live" and self._consecutive_failures < 2:
                self._consecutive_failures += 1; alerts, mode = list(self._active), "live"  # noqa: E702
            else:
                self._consecutive_failures = 0 if mode == "live" else self._consecutive_failures + 1
            self._mode, self._poller_state = mode, ("running" if mode == "live" else "offline_fallback")
            self._last_error_code, self._last_error, self._active = None, None, alerts
            for alert in alerts:
                if self._record_seen(alert.id):
                    new_seen += 1
                    self._history.appendleft(alert)
                    self.storage.record_alert(alert)
                    if self.matches_subscriptions(alert):
                        new_alerts.append(alert)
                        await self._dispatch_notification(alert)
                        if alert.is_all_clear or alert.cat == "10":
                            await self.kafka_publisher.publish_cleared(alert, previous_batch_id=self._last_batch_id)
                        else:
                            for batch in self.debouncer.add(alert, now=now):
                                await self._emit_batch(batch)
                else:
                    dedup_count += 1
            for batch in self.debouncer.flush_due(now=now):
                await self._emit_batch(batch)
            self.metrics.record_poll(state=self._poller_state, active_count=len(self._active), new_seen=new_seen, dispatched=len(new_alerts), deduplicated=dedup_count)
        except OrefAlertError as exc:
            self._poller_state, self._last_error_code, self._last_error = "degraded", exc.code, str(exc)
            self.metrics.record_poll(state="degraded", active_count=len(self._active), new_seen=0, dispatched=0, deduplicated=0, error=True)
        await self._check_degraded(now=now)
        return new_alerts, dedup_count

    def _filter_by_city(self, items: list[OrefAlertV2], city: str | None) -> list[OrefAlertV2]:
        if not city or city.strip() == "*":
            return items
        needle = city.strip()
        return [a for a in items if any(needle in c or c in needle for c in a.cities)]

    def get_active(self, city: str | None = None) -> list[OrefAlertV2]:
        return self._filter_by_city(list(self._active), city)

    def get_history(self, city: str | None = None, limit: int = 20) -> list[OrefAlertV2]:
        return self._filter_by_city(list(self._history), city)[: max(1, min(int(limit), self.history_limit))]

    def status(self) -> OrefStatusResponse:
        return OrefStatusResponse(
            status="ok", poller_state=self._poller_state,  # type: ignore[arg-type]
            mode="live" if self._mode == "live" else "offline_fallback", live_enabled=self.client.live_enabled,
            last_poll_at=self._last_poll_at, last_error_code=self._last_error_code, last_error=self._last_error,
            active_count=len(self._active), history_count=len(self._history),
            dedup_cache_size=len(self._seen_set), target_cities=self.list_subscriptions(),
        )

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            await self.poll_once()
            try: await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval_seconds)  # noqa: E701
            except TimeoutError: continue  # noqa: E701

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear(); self._task = asyncio.create_task(self._loop(), name="oref-alerts-poller")  # noqa: E702

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try: await self._task  # noqa: E701
            except asyncio.CancelledError: pass  # noqa: E701
            self._task = None
