"""Telegram Location Pin handler and Waze/Google Maps buttons for `/oref route`."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from shared.schemas_phase45_oref import mask_chat_id

logger = logging.getLogger(__name__)


def _valid_coord(lat: Any, lng: Any) -> tuple[float, float] | None:
    try:
        la, lo = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= la <= 90.0 and -180.0 <= lo <= 180.0):
        return None
    return la, lo


def build_nav_buttons_row(shelter: dict[str, Any] | None) -> list[dict[str, str]]:
    """Build safe HTTPS Waze and Google Maps navigation buttons for a shelter."""
    if not isinstance(shelter, dict):
        return []
    coords = _valid_coord(shelter.get("lat"), shelter.get("lng"))
    if coords is None:
        return []
    la, lo = coords
    return [
        {"text": "🚗 פתח ב-Waze", "url": f"https://waze.com/ul?ll={la:.5f},{lo:.5f}&navigate=yes"},
        {"text": "🗺️ Google Maps", "url": f"https://www.google.com/maps/dir/?api=1&destination={la:.5f},{lo:.5f}"},
    ]


def build_route_nav_markup(res: dict[str, Any], base_kb: dict[str, Any]) -> dict[str, Any]:
    """Prepend Waze/Google Maps navigation row when `/oref route` finds a nearest shelter."""
    row = build_nav_buttons_row(res.get("nearest_shelter") if isinstance(res, dict) else None)
    if not row:
        return base_kb
    rows = list((base_kb or {}).get("inline_keyboard") or [])
    return {"inline_keyboard": [row, *rows]}


async def handle_oref_location_message(
    message: dict[str, Any],
    *,
    send_fn: Any | None = None,
    lifeops_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Handle an incoming Telegram Location Pin and return nearest forward shelters + nav links."""
    from services.notification_service.services import oref_v5_commands as _v5
    from services.notification_service.services import oref_v5_live as _v5_live

    chat_id = str((message.get("chat") or {}).get("id") or "").strip()
    loc = message.get("location") if isinstance(message.get("location"), dict) else {}
    coords = _valid_coord(loc.get("latitude"), loc.get("longitude"))
    if not chat_id or coords is None:
        return {"ok": False, "source": "telegram", "type": "oref_location_invalid", "status_code": 400}
    la, lo = coords
    heading_raw = loc.get("heading")
    try:
        heading = float(heading_raw) % 360.0 if heading_raw is not None else 0.0
    except (TypeError, ValueError):
        heading = 0.0
    # Never log raw GPS coordinates (PII hygiene).
    logger.info("Processing Telegram location pin for chat=%s", mask_chat_id(chat_id))
    toks = [str(heading), f"{la:.5f},{lo:.5f}", "5000"]
    res = await _v5_live.fetch_and_eval_route(toks, lifeops_url=lifeops_url, transport=transport)
    res["origin_label"] = "המיקום ששיתפת (GPS)"
    if not res.get("shelters"):
        # Retry with wider radius (15 km) if no shelter within 5 km forward cone.
        res = await _v5_live.fetch_and_eval_route([str(heading), f"{la:.5f},{lo:.5f}", "15000"], lifeops_url=lifeops_url, transport=transport)
        res["origin_label"] = "המיקום ששיתפת (GPS)"
    card = _v5.format_oref_v5_html_card("route", res)
    kb = build_route_nav_markup(res, _v5._DEFAULT_KB)
    await _v5._send_html(chat_id, card, send_fn=send_fn, reply_markup=kb)
    return {
        "ok": True,
        "source": "telegram",
        "type": "oref_route_location",
        "status_code": 200,
        "mode": res.get("mode", "offline_cached"),
        "ahead_count": int(res.get("ahead_count") or 0),
        "html": card,
        "reply_markup": kb,
    }


__all__ = ["build_nav_buttons_row", "build_route_nav_markup", "handle_oref_location_message"]
