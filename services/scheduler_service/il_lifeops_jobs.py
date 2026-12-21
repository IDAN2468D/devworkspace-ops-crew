"""Phase 23 proactive Israel Life-Ops morning briefing scheduled job (offline-safe)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

import httpx

from services.scheduler_service.config import SchedulerSettings, get_scheduler_settings
from services.scheduler_service.schemas import ScheduledJobResponse
from services.scheduler_service.services.store import jobs_store
from shared.events import KafkaEventBus
from shared.events_topics import TOPIC_LIFEOPS_IL_BRIEFING

IL_LIFEOPS_MORNING_BRIEF_JOB_ID = "il_lifeops_morning_brief"
IL_LIFEOPS_JOB_TYPES: tuple[str, ...] = (IL_LIFEOPS_MORNING_BRIEF_JOB_ID,)


def build_il_lifeops_jobs() -> dict[str, ScheduledJobResponse]:
    """Return Phase 23 daily Israel Life-Ops morning briefing job (transit + active parcels)."""
    return {
        IL_LIFEOPS_MORNING_BRIEF_JOB_ID: ScheduledJobResponse(
            job_id=IL_LIFEOPS_MORNING_BRIEF_JOB_ID,
            name="Israel Life-Ops Morning Briefing (07:15)",
            job_type=IL_LIFEOPS_MORNING_BRIEF_JOB_ID,
            interval_minutes=1440,
            cron_expression="15 7 * * 0-5",
            enabled=True,
            payload={
                "origin": "Rishon LeZion",
                "destination": "Tel Aviv Savidor",
                "tracked_packages": ["RR123456789IL"],
                "use_mock": True,
            },
        ),
    }


def register_il_lifeops_jobs(store: Any | None = None) -> list[str]:
    """Register Phase 23 briefing job into scheduler store without overwriting edits."""
    target = store if store is not None else jobs_store
    registered: list[str] = []
    for job_id, job in build_il_lifeops_jobs().items():
        if job_id not in target:
            target[job_id] = job
            registered.append(job_id)
    return registered


async def _fetch_live_section(
    client: httpx.AsyncClient | None, url: str, payload: dict[str, Any], timeout: float
) -> dict[str, Any] | None:
    try:
        if client is not None:
            resp = await client.post(url, json=payload, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        async with httpx.AsyncClient(timeout=timeout) as http_client:
            resp = await http_client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()
    except Exception:
        return None


async def run_il_lifeops_morning_briefing(
    client: httpx.AsyncClient | None = None,
    payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None,
    event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Assemble Israel Life-Ops morning briefing (transit + parcels) and publish lifeops.il.briefing."""
    _ = settings or get_scheduler_settings()
    p = dict(payload or {})
    origin = str(p.get("origin") or "Rishon LeZion")
    destination = str(p.get("destination") or "Tel Aviv Savidor")
    packages = list(p.get("tracked_packages") or [])
    use_mock = bool(p.get("use_mock", True))
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip().rstrip("/")
    timeout = max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))

    mode = "offline_fallback"
    departures: list[dict[str, Any]] = [{"line": "IC-142", "departure_time": "08:12", "eta_minutes": 28, "delay_minutes": 2}]
    package_updates: list[dict[str, Any]] = [{"tracking_number": tn, "status": "in_transit"} for tn in packages]

    if not use_mock and enabled and base_url:
        live_t = await _fetch_live_section(client, f"{base_url}/api/v1/il/transit", {"origin": origin, "destination": destination, "limit": 3}, timeout)
        if live_t and live_t.get("departures") is not None:
            departures, mode = list(live_t["departures"]), "live"
        live_pkgs: list[dict[str, Any]] = []
        for tn in packages:
            lp = await _fetch_live_section(client, f"{base_url}/api/v1/il/packages", {"tracking_number": str(tn)}, timeout)
            if lp and lp.get("package"):
                live_pkgs.append(dict(lp["package"]))
        if live_pkgs:
            package_updates = live_pkgs

    result: dict[str, Any] = {
        "job": IL_LIFEOPS_MORNING_BRIEF_JOB_ID,
        "topic": TOPIC_LIFEOPS_IL_BRIEFING,
        "mode": mode,
        "read_only": True,
        "generated_at": datetime.now(UTC).isoformat(),
        "origin": origin,
        "destination": destination,
        "departures": departures,
        "packages": package_updates,
        "summary_he": f"תדריך בוקר ישראל: {len(departures)} יציאות תחבורה מ-{origin}, {len(package_updates)} חבילות במעקב.",
    }
    if event_bus is not None:
        await event_bus.publish(topic=TOPIC_LIFEOPS_IL_BRIEFING, event_type=TOPIC_LIFEOPS_IL_BRIEFING, key=IL_LIFEOPS_MORNING_BRIEF_JOB_ID, payload=result)
    return result


async def dispatch_il_lifeops_job(
    job_type: str, client: httpx.AsyncClient | None, payload: dict[str, Any],
    settings: SchedulerSettings, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    if job_type == IL_LIFEOPS_MORNING_BRIEF_JOB_ID:
        return await run_il_lifeops_morning_briefing(client=client, payload=payload, settings=settings, event_bus=event_bus)
    raise ValueError(f"Unsupported Israel Life-Ops job_type: {job_type}")
