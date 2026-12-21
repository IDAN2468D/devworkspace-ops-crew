"""Read-Only GTFS / CurlBus SIRI transit connector with offline deterministic fallback."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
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
_CITY_STOP_MAP: dict[str, str] = {
    "rishon lezion": "36606",
    "rishon_lezion": "36606",
    "ראשון לציון": "36606",
    "tel aviv": "20001",
    "tel_aviv": "20001",
    "תל אביב": "20001",
    "jerusalem": "1000",
    "ירושלים": "1000",
    "haifa": "40001",
    "חיפה": "40001",
}


def _resolve_stop_code(origin: str, default_city: str) -> str:
    clean = (origin or default_city or "20001").strip()
    if clean.isdigit() and 3 <= len(clean) <= 6:
        return clean
    return _CITY_STOP_MAP.get(clean.lower(), "20001")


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


def _fetch_curlbus(req: ILTransitRequest, base_url: str, default_city: str, timeout: float) -> list[ILTransitDeparture]:
    stop_code = _resolve_stop_code(req.origin, default_city)
    resp = httpx.get(f"{base_url}/{stop_code}", headers={"Accept": "application/json"}, timeout=timeout)
    if resp.status_code != 200:
        return []
    body = resp.json()
    visits = (body.get("visits") or {}).get(stop_code) if isinstance(body, dict) else None
    if not isinstance(visits, list):
        return []
    now_utc = datetime.now(UTC)
    out: list[ILTransitDeparture] = []
    for item in visits:
        if not isinstance(item, dict):
            continue
        line = str(item.get("line_name") or "?")
        if req.line and req.line.strip().lower() not in line.lower():
            continue
        eta_raw = str(item.get("eta") or item.get("timestamp") or "")
        if not eta_raw:
            continue
        try:
            dt = datetime.fromisoformat(eta_raw.replace("Z", "+00:00"))
            dt_il = dt.astimezone(_IL_TZ) if dt.tzinfo else dt.replace(tzinfo=_IL_TZ)
            eta_min = max(0, int((dt_il.astimezone(UTC) - now_utc).total_seconds() // 60))
        except ValueError:
            continue
        static = item.get("static_info") if isinstance(item.get("static_info"), dict) else {}
        route_info = static.get("route") if isinstance(static.get("route"), dict) else {}
        dest_obj = route_info.get("destination") if isinstance(route_info.get("destination"), dict) else {}
        dest_name = (dest_obj.get("name") or {}).get("HE") if isinstance(dest_obj.get("name"), dict) else None
        dest = str(dest_name or req.destination or item.get("destination_id") or "Israel")
        out.append(
            ILTransitDeparture(
                mode="bus",
                line=line,
                operator=str(item.get("operator_id") or "MOT"),
                origin=f"{req.origin} (#{stop_code})",
                destination=dest,
                departure_time=dt_il.strftime("%H:%M"),
                eta_minutes=eta_min,
                delay_minutes=0,
                platform=stop_code,
                untrusted_note=wrap_untrusted_data(f"SIRI stop {stop_code} -> {dest}", "curlbus_siri"),
            )
        )
    return sorted(out, key=lambda d: d.eta_minutes)[: req.limit]


def get_next_departures(req: ILTransitRequest, cfg: IsraelLifeOpsSettings) -> dict[str, Any]:
    """Return upcoming Israeli rail/bus departures (CurlBus SIRI / GTFS + offline fallback)."""
    timeout = min(max(0.5, float(cfg.il_http_timeout_seconds)), MAX_HTTP_TIMEOUT_SECONDS)
    mode_used = "offline_fallback"
    departures: list[ILTransitDeparture] = []

    if not cfg.il_lifeops_offline_fallback and cfg.il_gtfs_api_url:
        base_url = cfg.il_gtfs_api_url.rstrip("/")
        try:
            if "curlbus.app" in base_url:
                departures = _fetch_curlbus(req, base_url, cfg.il_default_city, timeout)
                if departures:
                    mode_used = "live_curlbus_siri"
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
