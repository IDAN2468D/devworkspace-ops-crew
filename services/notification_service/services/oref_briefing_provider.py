"""Read-only Pikud HaOref alert summary provider for /briefing morning & drive (Phase 45)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, wrap_untrusted_oref

logger = logging.getLogger(__name__)
OVERNIGHT_WINDOW_HOURS = 10
DEFAULT_TIMEOUT_SECONDS = 2.5


def _parse_iso_utc(raw: Any) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _matches_route(cities: list[str], targets: list[str]) -> bool:
    if not targets:
        return False
    norm_targets = [t.strip().lower() for t in targets if t and t.strip()]
    for city in cities:
        c_low = str(city or "").strip().lower()
        if any(t in c_low or c_low in t for t in norm_targets):
            return True
    return False


def _unavailable_summary(reason: str = "unavailable") -> dict[str, Any]:
    return {
        "status": "unavailable",
        "overnight_count": 0,
        "route_alert_count": 0,
        "recent_cities": [],
        "last_alert_at": None,
        "poller_state": "unavailable",
        "error": reason,
        "summary_he": "סיכום התראות פיקוד העורף אינו זמין כרגע.",
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


def summarize_oref_history(
    alerts: list[dict[str, Any]],
    poller_state: str,
    *,
    city: str = "",
    route_cities: list[str] | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Compute deterministic oref_summary metadata from history alerts (excludes drills)."""
    now = now_utc or datetime.now(UTC)
    cutoff = now - timedelta(hours=OVERNIGHT_WINDOW_HOURS)
    targets = list(route_cities or [])
    if city.strip() and city.strip() not in targets:
        targets.append(city.strip())

    overnight_count = 0
    route_alert_count = 0
    recent_cities: list[str] = []
    seen_cities: set[str] = set()
    latest_ts: str | None = None
    latest_dt: datetime | None = None

    for item in alerts:
        if not isinstance(item, dict) or item.get("is_drill"):
            continue
        item_cities = [str(c).strip() for c in (item.get("cities") or []) if str(c).strip()]
        ts_raw = item.get("alert_date") or item.get("occurred_at") or item.get("created_at")
        dt = _parse_iso_utc(ts_raw)
        if dt is None or dt >= cutoff:
            overnight_count += 1
        if _matches_route(item_cities, targets):
            route_alert_count += 1
        for c in item_cities:
            if c not in seen_cities and len(recent_cities) < 8:
                seen_cities.add(c)
                recent_cities.append(c)
        if dt is not None and (latest_dt is None or dt > latest_dt):
            latest_dt = dt
            latest_ts = dt.isoformat()
        elif latest_ts is None and ts_raw:
            latest_ts = str(ts_raw)

    summary_he = (
        f"מצב דוגם: {poller_state} | לילה ({OVERNIGHT_WINDOW_HOURS}ש): {overnight_count} | "
        f"במסלול: {route_alert_count}"
    )
    if recent_cities:
        summary_he += f" | יישובים אחרונים: {', '.join(recent_cities[:4])}"
    return {
        "status": "ok",
        "overnight_count": overnight_count,
        "route_alert_count": route_alert_count,
        "recent_cities": recent_cities,
        "last_alert_at": latest_ts,
        "poller_state": poller_state or "unknown",
        "summary_he": summary_he,
        "untrusted_data": wrap_untrusted_oref(summary_he),
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


async def fetch_oref_briefing_summary(
    *,
    city: str = "",
    route_cities: list[str] | None = None,
    base_url: str | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Fetch Read-Only Oref status + recent history and return an oref_summary block."""
    from services.notification_service.services.dispatcher import settings

    target_base = (base_url or settings.oref_alerts_service_url or "http://oref-alerts-service:8017").strip().rstrip("/")
    bounded_timeout = max(0.05, min(float(timeout_seconds), 5.0))
    try:
        async with httpx.AsyncClient(timeout=bounded_timeout, transport=transport) as client:
            r_status = await client.get(f"{target_base}/api/v1/oref/status")
            r_history = await client.get(f"{target_base}/api/v1/oref/history", params={"limit": 50})
            r_status.raise_for_status()
            r_history.raise_for_status()
            status_data = r_status.json()
            history_data = r_history.json()
    except Exception as exc:
        logger.warning("Oref briefing provider unavailable: %s", type(exc).__name__)
        return _unavailable_summary(type(exc).__name__)

    alerts = history_data.get("alerts") if isinstance(history_data, dict) else []
    poller_state = str((status_data or {}).get("poller_state") or "unknown") if isinstance(status_data, dict) else "unknown"
    return summarize_oref_history(
        [a for a in (alerts or []) if isinstance(a, dict)],
        poller_state,
        city=city,
        route_cities=route_cities,
        now_utc=now_utc,
    )


__all__ = ["DEFAULT_TIMEOUT_SECONDS", "OVERNIGHT_WINDOW_HOURS", "fetch_oref_briefing_summary", "summarize_oref_history"]
