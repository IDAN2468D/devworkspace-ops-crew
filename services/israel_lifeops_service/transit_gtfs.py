"""Read-Only GTFS / Israel Railways / bus connector with offline deterministic fallback."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from services.israel_lifeops_service.config import (
    MAX_HTTP_TIMEOUT_SECONDS,
    IsraelLifeOpsSettings,
    wrap_untrusted_data,
)
from shared.schemas_phase23 import ILTransitDeparture, ILTransitRequest

logger = logging.getLogger(__name__)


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


def get_next_departures(req: ILTransitRequest, cfg: IsraelLifeOpsSettings) -> dict[str, Any]:
    """Return upcoming Israeli rail/bus departures (Read-Only + offline fallback)."""
    timeout = min(max(0.5, float(cfg.il_http_timeout_seconds)), MAX_HTTP_TIMEOUT_SECONDS)
    mode_used = "offline_fallback"
    departures: list[ILTransitDeparture] = []

    if not cfg.il_lifeops_offline_fallback and cfg.il_gtfs_api_url:
        headers = {"Authorization": f"Bearer {cfg.il_gtfs_api_key}"} if cfg.il_gtfs_api_key else {}
        try:
            resp = httpx.get(
                f"{cfg.il_gtfs_api_url.rstrip('/')}/departures",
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
