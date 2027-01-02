"""Multi-wave alert debouncer (5-10s window, default 7s) with immediate all_clear flush."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from shared.oref_migun_data import resolve_strictest_migun
from shared.schemas_phase45_oref import (
    OrefAlertV2,
    OrefDebounceBatch,
    wrap_untrusted_oref,
)


@dataclass
class _PendingBucket:
    category: str
    first_monotonic: float
    first_seen_at: str
    alerts: list[OrefAlertV2] = field(default_factory=list)


class MultiWaveDebouncer:
    """Coalesce rapid same-category alert waves into cohesive OrefDebounceBatch events."""

    def __init__(self, window_seconds: float = 7.0) -> None:
        self.window_seconds = max(0.0, min(float(window_seconds), 10.0))
        self._buckets: dict[str, _PendingBucket] = {}

    def _build_batch(self, alerts: list[OrefAlertV2], first_seen_at: str, *, window_seconds: int) -> OrefDebounceBatch:
        head = alerts[0]
        merged_cities = list(dict.fromkeys(c for a in alerts for c in a.cities if c))
        alert_ids = list(dict.fromkeys(a.id for a in alerts if a.id))
        migun_min, _ = resolve_strictest_migun(merged_cities)
        body = json.dumps(
            {"ids": alert_ids, "title": head.title, "desc": head.desc, "cities": merged_cities},
            ensure_ascii=False,
        )
        return OrefDebounceBatch(
            batch_id=f"batch_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}_{uuid4().hex[:6]}",
            window_seconds=window_seconds,
            wave_count=len(alerts),
            alert_ids=alert_ids,
            cat=head.cat,
            threat_category=head.threat_category,
            threat_label_he=head.threat_label_he,
            severity=head.severity,
            merged_cities=merged_cities,
            migun_seconds=migun_min,
            first_seen_at=first_seen_at,
            flushed_at=datetime.now(UTC).isoformat(),
            is_drill=any(a.is_drill for a in alerts),
            source=head.source,
            untrusted_data=wrap_untrusted_oref(body),
        )

    def add(self, alert: OrefAlertV2, *, now: float | None = None) -> list[OrefDebounceBatch]:
        """Add an alert wave; flush all_clear immediately and emit any expired buckets."""
        ts = time.monotonic() if now is None else now
        if alert.is_all_clear or alert.cat == "10":
            immediate = self._build_batch([alert], alert.alert_date, window_seconds=0)
            return [immediate]
        key = alert.threat_category
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = _PendingBucket(category=key, first_monotonic=ts, first_seen_at=alert.alert_date)
            self._buckets[key] = bucket
        bucket.alerts.append(alert)
        if self.window_seconds <= 0.0:
            self._buckets.pop(key, None)
            return [self._build_batch(bucket.alerts, bucket.first_seen_at, window_seconds=0)]
        return self.flush_due(now=ts)

    def flush_due(self, *, now: float | None = None) -> list[OrefDebounceBatch]:
        """Flush any category buckets whose debounce window has elapsed."""
        ts = time.monotonic() if now is None else now
        flushed: list[OrefDebounceBatch] = []
        expired = [k for k, b in self._buckets.items() if ts - b.first_monotonic >= self.window_seconds]
        for key in expired:
            bucket = self._buckets.pop(key)
            flushed.append(self._build_batch(bucket.alerts, bucket.first_seen_at, window_seconds=int(round(self.window_seconds))))
        return flushed

    def flush_all(self) -> list[OrefDebounceBatch]:
        """Flush all pending buckets regardless of elapsed window."""
        flushed = [
            self._build_batch(b.alerts, b.first_seen_at, window_seconds=int(round(self.window_seconds)))
            for b in self._buckets.values()
        ]
        self._buckets.clear()
        return flushed

    def pending_count(self) -> int:
        return sum(len(b.alerts) for b in self._buckets.values())
