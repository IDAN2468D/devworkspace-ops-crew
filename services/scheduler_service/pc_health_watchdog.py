"""Proactive PC & Bridge Health Watchdog evaluator with state transitions & 900s cooldown."""

from __future__ import annotations

import time

from shared.schemas_pc_watchdog import (
    PCHealthSnapshot,
    WatchdogAlert,
    WatchdogEvaluationResult,
    WatchdogThresholds,
)


class PCHealthWatchdog:
    """Stateful threshold & online/offline transition evaluator with anti-spam cooldown."""

    def __init__(self, thresholds: WatchdogThresholds | None = None) -> None:
        self.thresholds = thresholds or WatchdogThresholds()
        self._last_bridge_online: bool | None = None
        self._last_alert_ts: dict[str, float] = {}
        self.last_snapshot: PCHealthSnapshot | None = None

    def set_thresholds(self, thresholds: WatchdogThresholds) -> WatchdogThresholds:
        """Update watchdog thresholds (caller must enforce admin RBAC)."""
        self.thresholds = thresholds
        return self.thresholds

    def _should_emit(self, alert_type: str, now_ts: float) -> bool:
        last_ts = self._last_alert_ts.get(alert_type)
        if last_ts is not None and (now_ts - last_ts) < self.thresholds.cooldown_seconds:
            return False
        self._last_alert_ts[alert_type] = now_ts
        return True

    def evaluate(
        self,
        snapshot: PCHealthSnapshot | None,
        *,
        bridge_online: bool = True,
        now_ts: float | None = None,
    ) -> WatchdogEvaluationResult:
        """Evaluate PC health metrics and online/offline transitions with 900s cooldown."""
        ts = time.monotonic() if now_ts is None else float(now_ts)
        emitted: list[WatchdogAlert] = []
        suppressed = False

        if self._last_bridge_online is True and not bridge_online:
            if self._should_emit("bridge_offline", ts):
                emitted.append(
                    WatchdogAlert(
                        alert_type="bridge_offline",
                        severity="critical",
                        message="Local PC Bridge transitioned from online to offline.",
                    )
                )
            else:
                suppressed = True
        elif self._last_bridge_online is False and bridge_online:
            if self._should_emit("bridge_online", ts):
                emitted.append(
                    WatchdogAlert(
                        alert_type="bridge_online",
                        severity="info",
                        message="Local PC Bridge is back online.",
                    )
                )
            else:
                suppressed = True

        self._last_bridge_online = bool(bridge_online)

        if not bridge_online or snapshot is None:
            return WatchdogEvaluationResult(
                ok=True,
                bridge_online=bool(bridge_online),
                alerts=emitted,
                suppressed_by_cooldown=suppressed,
            )

        self.last_snapshot = snapshot
        checks = (
            ("high_cpu", snapshot.cpu_percent, self.thresholds.cpu_percent, "CPU"),
            ("high_ram", snapshot.ram_percent, self.thresholds.ram_percent, "RAM"),
            ("high_disk", snapshot.disk_percent, self.thresholds.disk_percent, "Disk"),
        )
        for alert_type, value, limit, label in checks:
            if value >= limit:
                if self._should_emit(alert_type, ts):
                    emitted.append(
                        WatchdogAlert(
                            alert_type=alert_type,
                            severity="warning",
                            value=value,
                            threshold=limit,
                            message=f"{label} usage {value:.1f}% exceeded threshold {limit:.1f}%.",
                        )
                    )
                else:
                    suppressed = True
                    emitted.append(
                        WatchdogAlert(
                            alert_type=alert_type,
                            severity="warning",
                            value=value,
                            threshold=limit,
                            message=f"{label} alert suppressed by cooldown.",
                            suppressed_by_cooldown=True,
                        )
                    )

        return WatchdogEvaluationResult(
            ok=True,
            bridge_online=True,
            cpu_percent=snapshot.cpu_percent,
            ram_percent=snapshot.ram_percent,
            disk_percent=snapshot.disk_percent,
            top_processes=snapshot.top_processes[:5],
            alerts=emitted,
            suppressed_by_cooldown=suppressed,
        )


DEFAULT_WATCHDOG = PCHealthWatchdog()


def evaluate_pc_health(
    snapshot: PCHealthSnapshot | None,
    *,
    bridge_online: bool = True,
    now_ts: float | None = None,
    watchdog: PCHealthWatchdog | None = None,
) -> WatchdogEvaluationResult:
    """Convenience helper evaluating PC health against the active watchdog instance."""
    wd = watchdog if watchdog is not None else DEFAULT_WATCHDOG
    return wd.evaluate(snapshot, bridge_online=bridge_online, now_ts=now_ts)
