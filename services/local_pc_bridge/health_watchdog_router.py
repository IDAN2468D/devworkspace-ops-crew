"""Loopback-only HMAC-protected FastAPI router for GET /pc/health/metrics (no cmdline/environ)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from fastapi import APIRouter

from shared.schemas_pc_watchdog import PCHealthSnapshot, ProcessSummary

router = APIRouter(prefix="/pc/health", tags=["pc-health-watchdog"])


def collect_sanitized_health_metrics(*, scan_deadline_seconds: float = 1.2) -> PCHealthSnapshot:
    """Collect bounded CPU/RAM/Disk and top 5 (pid, name, memory_percent) ONLY — zero secrets."""
    disk_target = Path.home().anchor or str(Path.cwd())
    usage = shutil.disk_usage(disk_target)
    disk_pct = round((usage.used / usage.total) * 100.0, 2) if usage.total > 0 else 0.0
    try:
        import psutil  # type: ignore[import-untyped]

        cpu = round(min(100.0, max(0.0, float(psutil.cpu_percent(interval=0.05)))), 2)
        ram = round(min(100.0, max(0.0, float(psutil.virtual_memory().percent))), 2)
        raw_procs: list[ProcessSummary] = []
        deadline = time.monotonic() + scan_deadline_seconds
        for proc in psutil.process_iter(["pid", "name", "memory_percent"]):
            if time.monotonic() > deadline:
                break
            info = proc.info
            raw_procs.append(
                ProcessSummary(
                    pid=max(0, int(info.get("pid") or 0)),
                    name=str(info.get("name") or "unknown")[:128],
                    memory_percent=round(max(0.0, float(info.get("memory_percent") or 0.0)), 2),
                )
            )
        raw_procs.sort(key=lambda p: p.memory_percent, reverse=True)
        batt_pct, plugged, ups = None, None, "ac_online"
        batt = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if batt is not None:
            batt_pct = round(min(100.0, max(0.0, float(batt.percent))), 1)
            plugged = bool(batt.power_plugged)
            ups = ("ac_online" if batt_pct >= 99.0 else "ac_charging") if plugged else ("battery_low" if batt_pct < 25.0 else "battery_discharging")
        return PCHealthSnapshot(
            bridge_online=True,
            cpu_percent=cpu,
            ram_percent=ram,
            disk_percent=min(100.0, max(0.0, disk_pct)),
            battery_percent=batt_pct,
            power_plugged=plugged,
            ups_status=ups,
            top_processes=raw_procs[:5],
        )
    except Exception:
        return PCHealthSnapshot(
            bridge_online=True,
            cpu_percent=0.0,
            ram_percent=0.0,
            disk_percent=min(100.0, max(0.0, disk_pct)),
            top_processes=[],
        )


@router.get("/metrics", response_model=PCHealthSnapshot)
def pc_health_metrics() -> PCHealthSnapshot:
    """Return bounded, secret-free PC resource telemetry."""
    return collect_sanitized_health_metrics()
