"""Live Oref state replay and route argument parser for Telegram `/oref state | route`."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from shared.oref_route_shield import evaluate_route_shields
from shared.oref_state_machine import apply_event, new_state, summarize_state

logger = logging.getLogger(__name__)
DEFAULT_ROUTE_ORIGIN = {"lat": 32.0720, "lng": 34.7920}
DEFAULT_ROUTE_MAX_DISTANCE_M = 5000.0
DEFAULT_WAYPOINTS = (
    {"lat": 32.0720, "lng": 34.7920},
    {"lat": 32.0780, "lng": 34.7945},
    {"lat": 32.0850, "lng": 34.7975},
)


def _oref_base_url() -> str:
    return os.getenv("OREF_ALERTS_SERVICE_URL", "http://oref-alerts-service:8017").strip().rstrip("/")


def _fmt_il_ts(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        dt = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return text[:19]
    try:
        tz: Any = ZoneInfo("Asia/Jerusalem")
    except Exception:
        tz = timezone(timedelta(hours=2))
    return dt.astimezone(tz).strftime("%H:%M:%S")


def _matches_zone(alert: dict[str, Any], zone: str) -> bool:
    z = (zone or "").strip().lower()
    if not z or z in {"default", "*", "all"}:
        return True
    cities = [str(c).strip().lower() for c in (alert.get("cities") or []) if str(c).strip()]
    return any(z in c or c in z for c in cities)


def replay_alerts_into_state(
    zone: str,
    *,
    history_alerts: list[dict[str, Any]],
    active_alerts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Chronologically replay history then active alerts through the Yellow/Red/Green FSM."""
    state = new_state(zone=(zone or "default"))
    filtered_hist = [a for a in history_alerts if isinstance(a, dict) and _matches_zone(a, zone)]
    filtered_act = [a for a in active_alerts if isinstance(a, dict) and _matches_zone(a, zone)]
    # History arrives newest-first from oref-alerts-service; replay oldest-first.
    ordered_hist = sorted(filtered_hist, key=lambda a: str(a.get("alert_date") or ""))
    for alert in ordered_hist:
        state = apply_event(
            state,
            {
                "event_id": str(alert.get("id") or f"h-{alert.get('alert_date')}"),
                "cat": alert.get("cat"),
                "threat_category": alert.get("threat_category"),
                "event_ts": alert.get("alert_date"),
                "zone": zone or "default",
                "cities": list(alert.get("cities") or [])[:5],
            },
        )
    for alert in filtered_act:
        state = apply_event(
            state,
            {
                "event_id": str(alert.get("id") or f"a-{alert.get('alert_date')}"),
                "cat": alert.get("cat") or "1",
                "threat_category": alert.get("threat_category") or "rockets",
                "event_ts": alert.get("alert_date"),
                "zone": zone or "default",
                "cities": list(alert.get("cities") or [])[:5],
            },
        )
    summary = summarize_state(state)
    for entry in summary.get("recent_feed") or []:
        if isinstance(entry, dict):
            entry["time_il"] = _fmt_il_ts(entry.get("timestamp"))
    return summary


async def fetch_live_state_summary(
    zone: str = "default",
    *,
    base_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout_s: float = 3.0,
) -> dict[str, Any]:
    """Fetch active/recent alerts from oref-alerts-service and return a live FSM summary."""
    target = (base_url or _oref_base_url()).strip().rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=timeout_s, transport=transport) as client:
            r_act = await client.get(f"{target}/api/v1/oref/active")
            r_hist = await client.get(f"{target}/api/v1/oref/history", params={"limit": 12})
            r_act.raise_for_status()
            r_hist.raise_for_status()
            act_data, hist_data = r_act.json(), r_hist.json()
        summary = replay_alerts_into_state(
            zone or "default",
            history_alerts=list(hist_data.get("alerts") or []),
            active_alerts=list(act_data.get("alerts") or []),
        )
        summary["source_mode"] = str(act_data.get("mode") or "live")
        return summary
    except Exception as exc:
        logger.debug("Live Oref state unavailable (%s); falling back to idle", type(exc).__name__)
        fallback = summarize_state(new_state(zone=(zone or "default")))
        fallback["source_mode"] = "offline_fallback"
        return fallback


def parse_and_eval_route(toks: list[str]) -> dict[str, Any]:
    """Parse `/oref route [heading] [lat,lng | max_distance_m]` with a 5 km default radius."""
    heading = float(toks[0]) if toks else 0.0
    origin = dict(DEFAULT_ROUTE_ORIGIN)
    max_dist_m = DEFAULT_ROUTE_MAX_DISTANCE_M
    if len(toks) > 1:
        extra = toks[1].strip()
        if "," in extra:
            lat_s, lng_s = extra.split(",", 1)
            origin = {"lat": float(lat_s), "lng": float(lng_s)}
        else:
            max_dist_m = max(100.0, float(extra))
    if len(toks) > 2:
        max_dist_m = max(100.0, float(toks[2]))
    res = evaluate_route_shields(
        heading_deg=heading,
        waypoints=[origin],
        origin=origin,
        max_distance_m=max_dist_m,
    )
    res["max_distance_m"] = max_dist_m
    return res


__all__ = [
    "DEFAULT_ROUTE_MAX_DISTANCE_M",
    "DEFAULT_ROUTE_ORIGIN",
    "DEFAULT_WAYPOINTS",
    "fetch_live_state_summary",
    "parse_and_eval_route",
    "replay_alerts_into_state",
]
