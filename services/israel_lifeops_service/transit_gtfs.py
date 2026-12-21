"""Read-Only GTFS / Israel Railways / bus connector (OpenBus Stride + offline fallback)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from services.israel_lifeops_service.config import (
    MAX_HTTP_TIMEOUT_SECONDS,
    IsraelLifeOpsSettings,
    wrap_untrusted_data,
)
from shared.schemas_phase23 import ILTransitDeparture, ILTransitRequest

logger = logging.getLogger(__name__)
_IL_TZ = ZoneInfo("Asia/Jerusalem")
_CITY_HE_MAP: dict[str, str] = {
    "rishon lezion": "ראשון לציון",
    "rishon_lezion": "ראשון לציון",
    "tel aviv": "תל אביב",
    "tel_aviv": "תל אביב",
    "jerusalem": "ירושלים",
    "haifa": "חיפה",
    "beer sheva": "באר שבע",
    "petah tikva": "פתח תקווה",
    "holon": "חולון",
    "bat yam": "בת ים",
    "netanya": "נתניה",
    "ashdod": "אשדוד",
    "rehovot": "רחובות",
    "ramat gan": "רמת גן",
    "herzliya": "הרצליה",
}


def _normalize_he_city(name: str) -> str:
    clean = (name or "").strip().replace("-", " ")
    return _CITY_HE_MAP.get(clean.lower(), clean)


def _fallback_departures(req: ILTransitRequest, default_city: str) -> list[ILTransitDeparture]:
    origin = req.origin.strip() or default_city
    dest = req.destination.strip() or "Tel Aviv Savidor Center"
    rows = [
        ILTransitDeparture(mode="rail", line="IR-120", operator="Israel Railways", origin=origin, destination=dest, departure_time="08:05", eta_minutes=7, delay_minutes=0, platform="2", untrusted_note=wrap_untrusted_data("On time via Tel Aviv corridor", "il_transit_gtfs")),
        ILTransitDeparture(mode="rail", line="IR-124", operator="Israel Railways", origin=origin, destination=dest, departure_time="08:22", eta_minutes=24, delay_minutes=3, platform="1", untrusted_note=wrap_untrusted_data("Minor 3m delay reported", "il_transit_gtfs")),
        ILTransitDeparture(mode="bus", line="201", operator="Egged", origin=origin, destination=dest, departure_time="08:02", eta_minutes=4, delay_minutes=0, platform="Bay A", untrusted_note=wrap_untrusted_data("Regular service", "il_transit_gtfs")),
        ILTransitDeparture(mode="bus", line="19", operator="Dan", origin=origin, destination=dest, departure_time="08:11", eta_minutes=13, delay_minutes=1, platform="Bay C", untrusted_note=wrap_untrusted_data("Low traffic", "il_transit_gtfs")),
        ILTransitDeparture(mode="bus", line="11", operator="Kavim", origin=origin, destination=dest, departure_time="08:18", eta_minutes=20, delay_minutes=0, platform="Bay B", untrusted_note=wrap_untrusted_data("Regular service", "il_transit_gtfs")),
    ]
    if req.mode != "any":
        rows = [r for r in rows if r.mode == req.mode]
    if req.line:
        needle = req.line.strip().lower()
        rows = [r for r in rows if needle in r.line.lower()]
    return rows[: req.limit]


def _fetch_openbus_stride(req: ILTransitRequest, base_url: str, timeout: float) -> list[ILTransitDeparture]:
    now_utc = datetime.now(UTC)
    today = now_utc.astimezone(_IL_TZ).strftime("%Y-%m-%d")
    origin_he = _normalize_he_city(req.origin)
    dest_he = _normalize_he_city(req.destination) if req.destination else ""
    r_params: dict[str, Any] = {"date_from": today, "date_to": today, "limit": 25}
    if req.line:
        r_params["route_short_name"] = req.line.strip()
    if origin_he:
        r_params["route_long_name_contains"] = origin_he
    resp = httpx.get(f"{base_url}/gtfs_routes/list", params=r_params, timeout=timeout)
    if resp.status_code != 200 or not isinstance(resp.json(), list):
        return []
    routes = resp.json()
    if dest_he:
        filtered = [r for r in routes if dest_he in str(r.get("route_long_name") or "")]
        if filtered:
            routes = filtered
    start_from = now_utc.isoformat()
    start_to = (now_utc + timedelta(hours=3)).isoformat()
    out: list[ILTransitDeparture] = []
    for route in routes[:6]:
        is_rail = str(route.get("route_type") or "") == "2" or "רכבת" in str(route.get("agency_name") or "")
        mode = "rail" if is_rail else "bus"
        if req.mode != "any" and req.mode != mode:
            continue
        rides_resp = httpx.get(
            f"{base_url}/gtfs_rides/list",
            params={"gtfs_route_id": route.get("id"), "start_time_from": start_from, "start_time_to": start_to, "limit": 2, "order_by": "start_time asc"},
            timeout=timeout,
        )
        if rides_resp.status_code != 200 or not isinstance(rides_resp.json(), list):
            continue
        long_name = str(route.get("route_long_name") or "")
        parts = [p.strip() for p in long_name.split("<->", 1)]
        r_origin = parts[0] if parts and parts[0] else req.origin
        r_dest = parts[1] if len(parts) > 1 and parts[1] else (req.destination or "Israel")
        for ride in rides_resp.json():
            raw_st = str(ride.get("start_time") or "")
            if not raw_st:
                continue
            dt_utc = datetime.fromisoformat(raw_st.replace("Z", "+00:00"))
            dt_il = dt_utc.astimezone(_IL_TZ)
            eta = max(0, int((dt_utc - now_utc).total_seconds() // 60))
            out.append(
                ILTransitDeparture(
                    mode=mode,
                    line=str(route.get("route_short_name") or "?"),
                    operator=str(route.get("agency_name") or "MOT"),
                    origin=r_origin,
                    destination=r_dest,
                    departure_time=dt_il.strftime("%H:%M"),
                    eta_minutes=eta,
                    delay_minutes=0,
                    platform="",
                    untrusted_note=wrap_untrusted_data(long_name, "openbus_stride"),
                )
            )
            if len(out) >= req.limit:
                return sorted(out, key=lambda d: d.eta_minutes)[: req.limit]
    return sorted(out, key=lambda d: d.eta_minutes)[: req.limit]


def get_next_departures(req: ILTransitRequest, cfg: IsraelLifeOpsSettings) -> dict[str, Any]:
    """Return upcoming Israeli rail/bus departures (OpenBus Stride / GTFS + offline fallback)."""
    timeout = min(max(0.5, float(cfg.il_http_timeout_seconds)), MAX_HTTP_TIMEOUT_SECONDS)
    mode_used = "offline_fallback"
    departures: list[ILTransitDeparture] = []

    if not cfg.il_lifeops_offline_fallback and cfg.il_gtfs_api_url:
        base_url = cfg.il_gtfs_api_url.rstrip("/")
        try:
            if "open-bus-stride-api" in base_url:
                departures = _fetch_openbus_stride(req, base_url, timeout)
                if departures:
                    mode_used = "live_openbus_stride"
            else:
                headers = {"Authorization": f"Bearer {cfg.il_gtfs_api_key}"} if cfg.il_gtfs_api_key else {}
                resp = httpx.get(
                    f"{base_url}/departures",
                    params={"origin": req.origin, "destination": req.destination, "mode": req.mode, "limit": req.limit},
                    headers=headers,
                    timeout=timeout,
                )
                if resp.status_code == 200:
                    body = resp.json()
                    raw_items = body.get("departures", []) if isinstance(body, dict) else []
                    for item in raw_items[: req.limit]:
                        if isinstance(item, dict):
                            note = wrap_untrusted_data(str(item.get("note") or ""), "il_transit_gtfs")
                            departures.append(ILTransitDeparture(**{**item, "untrusted_note": note}))
                    mode_used = "live_gtfs"
        except Exception as exc:
            logger.warning("GTFS live lookup failed (%s); falling back to deterministic mock", exc)

    if not departures:
        departures = _fallback_departures(req, cfg.il_default_city)
        mode_used = "offline_fallback"

    serialized = [d.model_dump(mode="json") for d in departures]
    return {
        "mode": mode_used,
        "read_only": True,
        "origin": req.origin,
        "destination": req.destination or "Tel Aviv Savidor Center",
        "count": len(serialized),
        "departures": serialized,
        "untrusted_data": wrap_untrusted_data(json.dumps(serialized, ensure_ascii=False), "il_transit_gtfs"),
    }
