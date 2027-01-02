"""Proactive poller degraded-state monitor (>60s threshold, cooldown, single recovery event)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any


class DegradedMonitor:
    """Emit at most one degraded alert per cooldown window and one recovery event on clear."""

    def __init__(self, *, threshold_seconds: float = 60.0, cooldown_seconds: float = 900.0) -> None:
        self.threshold_seconds = max(0.0, float(threshold_seconds))
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self._degraded_since_mono: float | None = None
        self._degraded_since_iso: str | None = None
        self._last_alert_mono: float | None = None
        self._alert_active: bool = False
        self._last_error_code: str | None = None

    def degraded_duration_seconds(self, *, now: float | None = None) -> float:
        if self._degraded_since_mono is None:
            return 0.0
        ts = time.monotonic() if now is None else now
        return round(max(0.0, ts - self._degraded_since_mono), 3)

    def record_state(
        self,
        state: str,
        *,
        error_code: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Record poller state and return a Kafka/Telegram payload if an alert or recovery should fire."""
        ts = time.monotonic() if now is None else now
        if state == "degraded":
            if self._degraded_since_mono is None:
                self._degraded_since_mono = ts
                self._degraded_since_iso = datetime.now(UTC).isoformat()
            self._last_error_code = error_code or self._last_error_code or "OREF_UPSTREAM_UNAVAILABLE"
            duration = self.degraded_duration_seconds(now=ts)
            if duration < self.threshold_seconds:
                return None
            if self._last_alert_mono is not None and (ts - self._last_alert_mono) < self.cooldown_seconds:
                return None
            self._last_alert_mono = ts
            self._alert_active = True
            return {
                "poller_state": "degraded",
                "error_code": self._last_error_code,
                "degraded_since": self._degraded_since_iso,
                "degraded_duration_seconds": duration,
                "cooldown_seconds": int(self.cooldown_seconds),
                "recovered": False,
            }

        # Recovered (running / offline_fallback / idle)
        duration = self.degraded_duration_seconds(now=ts)
        since_iso = self._degraded_since_iso
        was_alert_active = self._alert_active
        self._degraded_since_mono = None
        self._degraded_since_iso = None
        self._last_error_code = None
        self._alert_active = False
        self._last_alert_mono = None
        if not was_alert_active:
            return None
        return {
            "poller_state": state,
            "error_code": None,
            "degraded_since": since_iso,
            "degraded_duration_seconds": duration,
            "cooldown_seconds": int(self.cooldown_seconds),
            "recovered": True,
        }
