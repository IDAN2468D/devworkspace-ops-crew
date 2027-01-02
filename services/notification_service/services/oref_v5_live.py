"""Live Oref state replay, Hebrew route parsing, and shelter lookup for `/oref state | route`."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from shared.oref_map_coords import resolve_city_coords
from shared.oref_route_shield import DEFAULT_OFFLINE_SHELTERS, evaluate_route_shields
from shared.oref_state_machine import apply_event, new_state, summarize_state

logger = logging.getLogger(__name__)
DEFAULT_ROUTE_ORIGIN = {"lat": 32.0720, "lng": 34.7920}
DEFAULT_ROUTE_MAX_DISTANCE_M = 5000.0
DEFAULT_WAYPOINTS = (
    {"lat": 32.0720, "lng": 34.7920},
    {"lat": 32.0780, "lng": 34.7945},
    {"lat": 32.0850, "lng": 34.7975},
)
_COMPASS_DEG: dict[str, float] = {
    "צפון": 0.0, "צפונה": 0.0, "n": 0.0, "north": 0.0,
    "מזרח": 90.0, "מזרחה": 90.0, "e": 90.0, "east": 90.0,
    "דרום": 180.0, "דרומה": 180.0, "s": 180.0, "south": 180.0,
    "מערב": 270.0, "מערבה": 270.0, "w": 270.0, "west": 270.0,
}
_EXTRA_CACHED_SHELTERS: tuple[dict[str, Any], ...] = (
    {"id": "shl-rlz-001", "name": "מקלט ציבורי רוטשילד", "city": "ראשון לציון", "lat": 31.9642, "lng": 34.8018, "accessible": True, "source": "offline_cached"},
    {"id": "shl-rlz-002", "name": "מקלט ציבורי נאות שקמה", "city": "ראשון לציון", "lat": 31.9589, "lng": 34.7695, "accessible": True, "source": "offline_cached"},
    {"id": "shl-ash-001", "name": "מקלט ציבורי רובע א", "city": "אשדוד", "lat": 31.8014, "lng": 34.6435, "accessible": True, "source": "offline_cached"},
    {"id": "shl-sdr-001", "name": "מרחב מוגן קהילתי שדרות", "city": "שדרות", "lat": 31.5250, "lng": 34.5969, "accessible": True, "source": "offline_cached"},
    {"id": "shl-ksh-001", "name": "מקלט ציבורי צפוני", "city": "קריית שמונה", "lat": 33.2073, "lng": 35.5721, "accessible": True, "source": "offline_cached"},
    {"id": "shl-jlm-002", "name": "מקלט ציבורי יפו מרכז", "city": "ירושלים", "lat": 31.7850, "lng": 35.2145, "accessible": False, "source": "offline_cached"},
    {"id": "shl-hfa-001", "name": "מקלט ציבורי הדר הכרמל", "city": "חיפה", "lat": 32.8087, "lng": 34.9970, "accessible": True, "source": "offline_cached"},
    {"id": "shl-bsh-001", "name": "מקלט ציבורי מרכז העיר", "city": "באר שבע", "lat": 31.2529, "lng": 34.7915, "accessible": True, "source": "offline_cached"},
)


def _oref_base_url() -> str: return os.getenv("OREF_ALERTS_SERVICE_URL", "http://oref-alerts-service:8017").strip().rstrip("/")  # noqa: E704
def _lifeops_base_url() -> str: return os.getenv("IL_LIFEOPS_SERVICE_URL", "http://israel-lifeops-service:8013").strip().rstrip("/")  # noqa: E704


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


def replay_alerts_into_state(zone: str, *, history_alerts: list[dict[str, Any]], active_alerts: list[dict[str, Any]]) -> dict[str, Any]:
    """Chronologically replay history then active alerts through the Yellow/Red/Green FSM."""
    state = new_state(zone=(zone or "default"))
    hist = sorted([a for a in history_alerts if isinstance(a, dict) and _matches_zone(a, zone)], key=lambda a: str(a.get("alert_date") or ""))
    act = [a for a in active_alerts if isinstance(a, dict) and _matches_zone(a, zone)]
    for alert in hist:
        state = apply_event(state, {"event_id": str(alert.get("id") or f"h-{alert.get('alert_date')}"), "cat": alert.get("cat"), "threat_category": alert.get("threat_category"), "event_ts": alert.get("alert_date"), "zone": zone or "default", "cities": list(alert.get("cities") or [])[:5]})
    for alert in act:
        state = apply_event(state, {"event_id": str(alert.get("id") or f"a-{alert.get('alert_date')}"), "cat": alert.get("cat") or "1", "threat_category": alert.get("threat_category") or "rockets", "event_ts": alert.get("alert_date"), "zone": zone or "default", "cities": list(alert.get("cities") or [])[:5]})
    summary = summarize_state(state)
    for entry in summary.get("recent_feed") or []:
        if isinstance(entry, dict):
            entry["time_il"] = _fmt_il_ts(entry.get("timestamp"))
    return summary


async def fetch_live_state_summary(zone: str = "default", *, base_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None, timeout_s: float = 3.0) -> dict[str, Any]:
    """Fetch active/recent alerts from oref-alerts-service and return a live FSM summary."""
    target = (base_url or _oref_base_url()).strip().rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=timeout_s, transport=transport) as client:
            r_act = await client.get(f"{target}/api/v1/oref/active")
            r_hist = await client.get(f"{target}/api/v1/oref/history", params={"limit": 12})
            r_act.raise_for_status()
            r_hist.raise_for_status()
            act_data, hist_data = r_act.json(), r_hist.json()
        summary = replay_alerts_into_state(zone or "default", history_alerts=list(hist_data.get("alerts") or []), active_alerts=list(act_data.get("alerts") or []))
        summary["source_mode"] = str(act_data.get("mode") or "live")
        return summary
    except Exception as exc:
        logger.debug("Live Oref state unavailable (%s); falling back to idle", type(exc).__name__)
        fallback = summarize_state(new_state(zone=(zone or "default")))
        fallback["source_mode"] = "offline_fallback"
        return fallback


def _parse_route_params(toks: list[str]) -> tuple[float, dict[str, float], float, str]:
    heading, origin, max_dist_m, label = 0.0, dict(DEFAULT_ROUTE_ORIGIN), DEFAULT_ROUTE_MAX_DISTANCE_M, "תל אביב (ברירת מחדל)"
    city_parts: list[str] = []
    heading_set = False
    for raw in toks:
        tok = raw.strip()
        low = tok.lower()
        if not tok:
            continue
        if low in _COMPASS_DEG:
            heading, heading_set = _COMPASS_DEG[low], True
        elif "," in tok:
            lat_s, lng_s = tok.split(",", 1)
            origin, label = {"lat": float(lat_s), "lng": float(lng_s)}, "מיקום מותאם"
        else:
            try:
                num = float(tok)
            except ValueError:
                city_parts.append(tok)
                continue
            if not heading_set and 0.0 <= num <= 360.0:
                heading, heading_set = num, True
            else:
                max_dist_m = max(100.0, num)
    if city_parts:
        query = " ".join(city_parts)
        coords = resolve_city_coords(query)
        if coords is None:
            raise ValueError(f"העיר '{query}' לא זוהתה. נסה שם עיר בישראל או קואורדינטות lat,lng.")
        origin, label = {"lat": coords[0], "lng": coords[1]}, query
    return heading, origin, max_dist_m, label


def parse_and_eval_route(toks: list[str], *, shelters: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Parse `/oref route [heading|direction] [city|lat,lng] [radius_m]` with 5 km default."""
    heading, origin, max_dist_m, label = _parse_route_params(toks)
    pool = shelters if shelters is not None else [*(dict(s) for s in DEFAULT_OFFLINE_SHELTERS), *(dict(s) for s in _EXTRA_CACHED_SHELTERS)]
    res = evaluate_route_shields(heading_deg=heading, waypoints=[origin], shelters=pool, origin=origin, max_distance_m=max_dist_m)
    res.update({"max_distance_m": max_dist_m, "origin_label": label})
    return res


async def fetch_and_eval_route(toks: list[str], *, lifeops_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """Enrich `/oref route` with the 14,979-shelter national DB (plus fallback cached list)."""
    heading, origin, max_dist_m, label = _parse_route_params(toks)
    base_pool: list[dict[str, Any]] = []
    seen: set[str] = set()
    live_mode = "offline_cached"
    root = (lifeops_url or _lifeops_base_url()).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=2.5, transport=transport) as client:
            r_nat = await client.get(f"{root}/api/v1/lifeops/shelters/national", params={"lat": origin["lat"], "lng": origin["lng"], "city": label, "limit": 40, "radius_m": max_dist_m})
            if r_nat.status_code == 200:
                p_nat = r_nat.json()
                for sh in p_nat.get("shelters") or []:
                    if isinstance(sh, dict) and sh.get("lat") is not None and sh.get("lng") is not None and str(sh.get("id")) not in seen:
                        base_pool.append(sh)
                        seen.add(str(sh.get("id")))
                if base_pool:
                    live_mode = f"national_db ({int(p_nat.get('dataset_total') or len(base_pool))})"
            if not base_pool:
                resp = await client.get(f"{root}/api/v1/lifeops/shelters", params={"lat": origin["lat"], "lng": origin["lng"], "limit": 10})
                resp.raise_for_status()
                payload = resp.json()
                for sh in payload.get("shelters") or []:
                    if isinstance(sh, dict) and sh.get("lat") is not None and sh.get("lng") is not None and str(sh.get("id")) not in seen:
                        base_pool.append(sh)
                        seen.add(str(sh.get("id")))
                if payload.get("mode") == "live":
                    live_mode = "live_shelters"
    except Exception as exc:
        logger.debug("Shelter enrichment fallback (%s)", type(exc).__name__)
    if not base_pool:
        base_pool = [*(dict(s) for s in DEFAULT_OFFLINE_SHELTERS), *(dict(s) for s in _EXTRA_CACHED_SHELTERS)]
    res = evaluate_route_shields(heading_deg=heading, waypoints=[origin], shelters=base_pool, origin=origin, max_distance_m=max_dist_m)
    res.update({"max_distance_m": max_dist_m, "origin_label": label, "mode": live_mode})
    return res


__all__ = [
    "DEFAULT_ROUTE_MAX_DISTANCE_M", "DEFAULT_ROUTE_ORIGIN", "DEFAULT_WAYPOINTS",
    "fetch_and_eval_route", "fetch_live_state_summary", "parse_and_eval_route", "replay_alerts_into_state",
]
