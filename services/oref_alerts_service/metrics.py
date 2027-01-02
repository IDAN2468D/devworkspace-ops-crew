"""Lightweight Prometheus text exposition metrics for oref-alerts-service (Phase 44 + 45)."""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class OrefMetrics:
    polls_ok: int = 0
    polls_offline: int = 0
    polls_degraded: int = 0
    alerts_seen_total: int = 0
    alerts_dispatched_total: int = 0
    alerts_deduplicated_total: int = 0
    upstream_errors_total: int = 0
    active_alerts: int = 0
    poller_degraded: int = 0
    degraded_duration_seconds: float = 0.0
    degraded_alerts_emitted_total: int = 0
    debounce_merged_alerts_total: int = 0
    kafka_publish_failures_total: int = 0
    db_guard_blocks_total: int = 0
    last_poll_monotonic: float | None = field(default=None)
    debounce_flushed_by_cat: Counter[str] = field(default_factory=Counter)
    kafka_publish_by_label: Counter[tuple[str, str]] = field(default_factory=Counter)
    db_queries_by_label: Counter[tuple[str, str]] = field(default_factory=Counter)

    def record_poll(
        self,
        *,
        state: str,
        active_count: int,
        new_seen: int,
        dispatched: int,
        deduplicated: int,
        error: bool = False,
    ) -> None:
        self.last_poll_monotonic = time.monotonic()
        self.active_alerts = active_count
        self.alerts_seen_total += new_seen
        self.alerts_dispatched_total += dispatched
        self.alerts_deduplicated_total += deduplicated
        if error or state == "degraded":
            self.polls_degraded += 1
            self.upstream_errors_total += 1
            self.poller_degraded = 1
        elif state == "running":
            self.polls_ok += 1
            self.poller_degraded = 0
        else:
            self.polls_offline += 1
            self.poller_degraded = 0

    def record_debounce_flush(self, category: str, wave_count: int) -> None:
        self.debounce_flushed_by_cat[category] += 1
        self.debounce_merged_alerts_total += max(0, wave_count - 1)

    def record_kafka_publish(self, topic: str, result: str) -> None:
        self.kafka_publish_by_label[(topic, result)] += 1
        if result == "error":
            self.kafka_publish_failures_total += 1

    def record_db_query(self, backend: str, mode: str) -> None:
        self.db_queries_by_label[(backend, mode)] += 1

    def last_poll_age_seconds(self) -> float:
        if self.last_poll_monotonic is None:
            return -1.0
        return round(max(0.0, time.monotonic() - self.last_poll_monotonic), 3)

    def render_prometheus(self) -> str:
        age = self.last_poll_age_seconds()
        lines = [
            "# HELP oref_polls_total Total Pikud HaOref poll cycles by result.",
            "# TYPE oref_polls_total counter",
            f'oref_polls_total{{result="ok"}} {self.polls_ok}',
            f'oref_polls_total{{result="offline_fallback"}} {self.polls_offline}',
            f'oref_polls_total{{result="degraded"}} {self.polls_degraded}',
            "# HELP oref_alerts_seen_total Unique alerts observed by the poller.",
            "# TYPE oref_alerts_seen_total counter",
            f"oref_alerts_seen_total {self.alerts_seen_total}",
            "# HELP oref_alerts_dispatched_total Alerts dispatched to downstream consumers.",
            "# TYPE oref_alerts_dispatched_total counter",
            f"oref_alerts_dispatched_total {self.alerts_dispatched_total}",
            "# HELP oref_alerts_deduplicated_total Duplicate alert observations skipped.",
            "# TYPE oref_alerts_deduplicated_total counter",
            f"oref_alerts_deduplicated_total {self.alerts_deduplicated_total}",
            "# HELP oref_upstream_errors_total Upstream errors fetching Pikud HaOref feeds.",
            "# TYPE oref_upstream_errors_total counter",
            f"oref_upstream_errors_total {self.upstream_errors_total}",
            "# HELP oref_active_alerts Number of currently active alerts.",
            "# TYPE oref_active_alerts gauge",
            f"oref_active_alerts {self.active_alerts}",
            "# HELP oref_poller_degraded Whether the poller is currently degraded (1/0).",
            "# TYPE oref_poller_degraded gauge",
            f"oref_poller_degraded {self.poller_degraded}",
            "# HELP oref_last_poll_age_seconds Seconds since the last completed poll (-1 if none).",
            "# TYPE oref_last_poll_age_seconds gauge",
            f"oref_last_poll_age_seconds {age}",
            "# HELP oref_degraded_duration_seconds Continuous seconds spent in degraded state.",
            "# TYPE oref_degraded_duration_seconds gauge",
            f"oref_degraded_duration_seconds {self.degraded_duration_seconds}",
            "# HELP oref_degraded_alerts_emitted_total Proactive degraded alerts emitted.",
            "# TYPE oref_degraded_alerts_emitted_total counter",
            f"oref_degraded_alerts_emitted_total {self.degraded_alerts_emitted_total}",
            "# HELP oref_debounce_merged_alerts_total Alert waves coalesced within debounce window.",
            "# TYPE oref_debounce_merged_alerts_total counter",
            f"oref_debounce_merged_alerts_total {self.debounce_merged_alerts_total}",
            "# HELP oref_kafka_publish_failures_total Kafka publish failures.",
            "# TYPE oref_kafka_publish_failures_total counter",
            f"oref_kafka_publish_failures_total {self.kafka_publish_failures_total}",
            "# HELP oref_db_guard_blocks_total Queries blocked by Read-Only DB Guard.",
            "# TYPE oref_db_guard_blocks_total counter",
            f"oref_db_guard_blocks_total {self.db_guard_blocks_total}",
        ]
        for cat, val in sorted(self.debounce_flushed_by_cat.items()):
            lines.append(f'oref_debounce_flushed_total{{category="{cat}"}} {val}')
        for (topic, res), val in sorted(self.kafka_publish_by_label.items()):
            lines.append(f'oref_kafka_publish_total{{topic="{topic}",result="{res}"}} {val}')
        for (backend, mode), val in sorted(self.db_queries_by_label.items()):
            lines.append(f'oref_db_queries_total{{backend="{backend}",mode="{mode}"}} {val}')
        lines.append("")
        return "\n".join(lines)
