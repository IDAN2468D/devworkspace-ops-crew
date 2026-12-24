"""Read-Only OpenBus Stride / GTFS transit connector with offline fallback."""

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
# Verified against OpenBus Stride gtfs_stops/list (2026-12-23)
_CITY_STOP_MAP: dict[str, str] = {
    "rishon lezion": "33512", "rishon_lezion": "33512", "ראשון לציון": "33512",  # ת. מרכזית ראשל''צ/רציפים
    "tel aviv": "20001", "tel_aviv": "20001", "תל אביב": "20001",  # ת. רכבת סבידור/רציפים A
    "jerusalem": "2739", "ירושלים": "2739",  # התחנה המרכזית (בנייני האומה)
    "haifa": "42658", "חיפה": "42658",  # ת. מרכזית חוף הכרמל/בינעירוני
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


def _parse_stride_rows(
    rows: list[dict[str, Any]],
    req: ILTransitRequest,
    stop_code: str,
    ref_now: datetime,
) -> list[ILTransitDeparture]:
    out: list[ILTransitDeparture] = []
    dest_filter = req.destination.strip().lower()
    line_filter = req.line.strip().lower() if req.line else ""
    for item in rows:
        if not isinstance(item, dict):
            continue
        is_rail = str(item.get("gtfs_route__route_type") or "") == "2" or "רכבת" in str(item.get("gtfs_route__agency_name") or "")
        mode = "rail" if is_rail else "bus"
        if req.mode != "any" and req.mode != mode:
            continue
        line = str(item.get("gtfs_route__route_short_name") or "?")
        if line_filter and line_filter not in line.lower():
            continue
        long_name = str(item.get("gtfs_route__route_long_name") or "")
        parts = [p.strip() for p in long_name.split("<->", 1)]
        dest = parts[1] if len(parts) > 1 and parts[1] else (req.destination or "Israel")
        if dest_filter and dest_filter not in dest.lower() and dest_filter not in long_name.lower():
            continue
        raw_dt = str(item.get("departure_time") or item.get("arrival_time") or "")
        if not raw_dt:
            continue
        try:
            dt_utc = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
            dt_il = dt_utc.astimezone(_IL_TZ) if dt_utc.tzinfo else dt_utc.replace(tzinfo=_IL_TZ)
            eta_min = max(0, int((dt_il.astimezone(UTC) - ref_now).total_seconds() // 60))
        except ValueError:
            continue
        stop_name = str(item.get("gtfs_stop__name") or req.origin)
        out.append(ILTransitDeparture(
            mode=mode, line=line, operator=str(item.get("gtfs_route__agency_name") or "MOT"),
            origin=f"{stop_name} (#{stop_code})", destination=dest, departure_time=dt_il.strftime("%H:%M"),
            eta_minutes=eta_min, delay_minutes=0, platform=stop_code,
            untrusted_note=wrap_untrusted_data(long_name or f"Stop {stop_code} -> {dest}", "openbus_stride"),
        ))
    return sorted(out, key=lambda d: d.eta_minutes)[: req.limit]


def _fetch_openbus_stride(
    req: ILTransitRequest,
    base_url: str,
    default_city: str,
    timeout: float,
) -> tuple[list[ILTransitDeparture], str]:
    stop_code = _resolve_stop_code(req.origin, default_city)
    now_utc = datetime.now(UTC)
    for day_shift, mode_label in ((0, "live_openbus_stride"), (1, "openbus_stride_schedule"), (2, "openbus_stride_schedule")):
        ref_now = now_utc - timedelta(days=day_shift)
        resp = httpx.get(
            f"{base_url}/gtfs_ride_stops/list",
            params={"gtfs_stop__code": stop_code, "arrival_time_from": ref_now.isoformat(), "arrival_time_to": (ref_now + timedelta(hours=1)).isoformat(), "order_by": "arrival_time asc", "limit": 20},
            headers={"Accept": "application/json"}, timeout=timeout,
        )
        if resp.status_code != 200:
            logger.warning("OpenBus Stride returned HTTP %s for stop %s (shift=%dd)", resp.status_code, stop_code, day_shift)
            continue
        payload = resp.json()
        if not isinstance(payload, list) or not payload:
            continue
        parsed = _parse_stride_rows(payload, req, stop_code, ref_now)
        if parsed:
            return parsed, mode_label
    logger.warning("OpenBus Stride returned no matching departures for stop %s", stop_code)
    return [], "offline_fallback"


def _fetch_curlbus(req: ILTransitRequest, base_url: str, default_city: str, timeout: float) -> list[ILTransitDeparture]:
    stop_code = _resolve_stop_code(req.origin, default_city)
    resp = httpx.get(f"{base_url}/{stop_code}", headers={"Accept": "application/json"}, timeout=timeout)
    if resp.status_code != 200:
        logger.warning("CurlBus returned HTTP %s for stop %s", resp.status_code, stop_code)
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
        dest = str(req.destination or item.get("destination_id") or "Israel")
        out.append(ILTransitDeparture(mode="bus", line=line, operator=str(item.get("operator_id") or "MOT"), origin=f"{req.origin} (#{stop_code})", destination=dest, departure_time=dt_il.strftime("%H:%M"), eta_minutes=eta_min, delay_minutes=0, platform=stop_code, untrusted_note=wrap_untrusted_data(f"SIRI stop {stop_code} -> {dest}", "curlbus_siri")))
    return sorted(out, key=lambda d: d.eta_minutes)[: req.limit]


def get_next_departures(req: ILTransitRequest, cfg: IsraelLifeOpsSettings) -> dict[str, Any]:
    """Return upcoming Israeli rail/bus departures (OpenBus Stride / CurlBus / GTFS + offline fallback)."""
    timeout = min(max(0.5, float(cfg.il_http_timeout_seconds)), MAX_HTTP_TIMEOUT_SECONDS)
    mode_used, departures = "offline_fallback", []
    if not cfg.il_lifeops_offline_fallback and cfg.il_gtfs_api_url:
        base_url = cfg.il_gtfs_api_url.rstrip("/")
        try:
            if "open-bus-stride-api" in base_url:
                departures, mode_used = _fetch_openbus_stride(req, base_url, cfg.il_default_city, timeout)
            elif "curlbus.app" in base_url:
                departures = _fetch_curlbus(req, base_url, cfg.il_default_city, timeout)
                if departures:
                    mode_used = "live_curlbus_siri"
            else:
                headers = {"Authorization": f"Bearer {cfg.il_gtfs_api_key}"} if cfg.il_gtfs_api_key else {}
                resp = httpx.get(f"{base_url}/departures", params={"origin": req.origin, "destination": req.destination, "mode": req.mode, "limit": req.limit}, headers=headers, timeout=timeout)
                if resp.status_code != 200:
                    logger.warning("GTFS API returned HTTP %s for %s", resp.status_code, base_url)
                else:
                    for item in (resp.json().get("departures", []) if isinstance(resp.json(), dict) else [])[: req.limit]:
                        if isinstance(item, dict):
                            departures.append(ILTransitDeparture(**{**item, "untrusted_note": wrap_untrusted_data(str(item.get("note") or ""), "il_transit_gtfs")}))
                    mode_used = "live_gtfs"
        except Exception as exc:
            logger.warning("GTFS live lookup failed (%s); falling back to deterministic mock", exc)
    if not departures:
        departures, mode_used = _fallback_departures(req, cfg.il_default_city), "offline_fallback"
    serialized = [d.model_dump(mode="json") for d in departures]
    return {"mode": mode_used, "read_only": True, "origin": req.origin, "destination": req.destination or "Tel Aviv Savidor Center", "count": len(serialized), "departures": serialized, "untrusted_data": wrap_untrusted_data(json.dumps(serialized, ensure_ascii=False), "il_transit_gtfs")}
