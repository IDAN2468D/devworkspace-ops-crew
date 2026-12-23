"""MCP Gateway tool #59: pc_health_watchdog (status Read-Only, set_thresholds admin-only)."""

from __future__ import annotations

from typing import Any

from services.local_pc_bridge.health_watchdog_router import collect_sanitized_health_metrics
from services.scheduler_service.pc_health_watchdog import DEFAULT_WATCHDOG, evaluate_pc_health
from shared.schemas_pc_watchdog import WatchdogThresholds


def pc_health_watchdog(
    action: str = "status",
    cpu_threshold: float | None = None,
    ram_threshold: float | None = None,
    disk_threshold: float | None = None,
    caller_role: str = "viewer",
) -> dict[str, Any]:
    """Return bounded PC health telemetry and watchdog alerts, or update thresholds (admin)."""
    act = (action or "status").strip().lower()
    if act == "status":
        snap = collect_sanitized_health_metrics(scan_deadline_seconds=0.5)
        result = evaluate_pc_health(snap, bridge_online=snap.bridge_online)
        return result.model_dump(mode="json")

    if act == "set_thresholds":
        if (caller_role or "viewer").strip().lower() != "admin":
            return {
                "ok": False,
                "status_code": 403,
                "error": "forbidden_admin_only",
                "detail": "Updating watchdog thresholds requires admin role.",
            }
        cur = DEFAULT_WATCHDOG.thresholds
        updated = WatchdogThresholds(
            cpu_percent=cur.cpu_percent if cpu_threshold is None else float(cpu_threshold),
            ram_percent=cur.ram_percent if ram_threshold is None else float(ram_threshold),
            disk_percent=cur.disk_percent if disk_threshold is None else float(disk_threshold),
            cooldown_seconds=cur.cooldown_seconds,
        )
        DEFAULT_WATCHDOG.set_thresholds(updated)
        return {"ok": True, "action": "set_thresholds", "thresholds": updated.model_dump(mode="json")}

    return {"ok": False, "status_code": 400, "error": "invalid_action", "action": act}
