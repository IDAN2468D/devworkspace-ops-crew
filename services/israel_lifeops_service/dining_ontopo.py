"""Read-Only Ontopo restaurant availability lookup (safe booking URL ONLY; NO auto-booking)."""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import urlparse

import httpx

from services.israel_lifeops_service.config import (
    MAX_HTTP_TIMEOUT_SECONDS,
    IsraelLifeOpsSettings,
    wrap_untrusted_data,
)
from shared.schemas_phase23 import ILDiningSearchRequest

logger = logging.getLogger(__name__)
ALLOWED_BOOKING_HOSTS: frozenset[str] = frozenset({
    "ontopo.com",
    "www.ontopo.com",
    "ontopo.co.il",
    "www.ontopo.co.il",
})

_MOCK_RESTAURANTS: tuple[dict[str, Any], ...] = (
    {"name": "North Abraxas", "city": "Tel Aviv", "cuisine": "Mediterranean", "available_slots": ["19:30", "20:00", "21:15"], "booking_url": "https://ontopo.co.il/north-abraxas"},
    {"name": "Taizu", "city": "Tel Aviv", "cuisine": "Asian", "available_slots": ["19:45", "21:00"], "booking_url": "https://ontopo.co.il/taizu"},
    {"name": "Machneyuda", "city": "Jerusalem", "cuisine": "Israeli", "available_slots": ["20:00", "21:30"], "booking_url": "https://ontopo.co.il/machneyuda"},
    {"name": "Soho", "city": "Rishon LeZion", "cuisine": "Sushi", "available_slots": ["19:30", "20:15", "20:45"], "booking_url": "https://ontopo.co.il/soho-rishon"},
    {"name": "Rola", "city": "Haifa", "cuisine": "Levantine", "available_slots": ["19:30", "20:30"], "booking_url": "https://ontopo.co.il/rola-haifa"},
)


def _sanitize_booking_url(raw_url: str) -> str:
    """Allow ONLY https:// links targeting Ontopo official domains."""
    candidate = (raw_url or "").strip()
    if not candidate:
        return ""
    parsed = urlparse(candidate)
    if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in ALLOWED_BOOKING_HOSTS:
        return ""
    return candidate


def _fallback_restaurants(req: ILDiningSearchRequest) -> list[dict[str, Any]]:
    city_low = req.city.strip().lower().replace("_", " ")
    cuisine_low = (req.cuisine or "").strip().lower()
    rows = [dict(r) for r in _MOCK_RESTAURANTS]
    city_hits = [r for r in rows if city_low in r["city"].lower()]
    if city_hits:
        rows = city_hits
    if cuisine_low:
        cuisine_hits = [r for r in rows if cuisine_low in r["cuisine"].lower()]
        rows = cuisine_hits or rows
    output: list[dict[str, Any]] = []
    for row in rows[: req.limit]:
        safe_url = _sanitize_booking_url(row["booking_url"])
        output.append({
            **row,
            "party_size": req.party_size,
            "booking_url": safe_url,
            "untrusted_summary": wrap_untrusted_data(f"{row['name']} ({row['cuisine']}) slots: {', '.join(row['available_slots'])}", "il_dining_ontopo"),
        })
    return output


def find_restaurant_tables(req: ILDiningSearchRequest, cfg: IsraelLifeOpsSettings) -> dict[str, Any]:
    """Search Ontopo table availability (Read-Only; returns booking link only, never auto-books)."""
    timeout = min(max(0.5, float(cfg.il_http_timeout_seconds)), MAX_HTTP_TIMEOUT_SECONDS)
    mode_used = "offline_fallback"
    restaurants: list[dict[str, Any]] = []

    if not cfg.il_lifeops_offline_fallback and cfg.il_ontopo_api_url:
        headers = {"Authorization": f"Bearer {cfg.il_ontopo_api_key}"} if cfg.il_ontopo_api_key else {}
        try:
            resp = httpx.get(
                f"{cfg.il_ontopo_api_url.rstrip('/')}/availability",
                params={"city": req.city, "cuisine": req.cuisine or "", "party_size": req.party_size, "date": req.date, "time": req.time},
                headers=headers,
                timeout=timeout,
            )
            if resp.status_code == 200:
                body = resp.json()
                raw_list = body.get("restaurants", []) if isinstance(body, dict) else []
                for item in raw_list[: req.limit]:
                    if isinstance(item, dict):
                        safe_url = _sanitize_booking_url(str(item.get("booking_url") or ""))
                        name = str(item.get("name") or "")
                        restaurants.append({**item, "booking_url": safe_url, "untrusted_summary": wrap_untrusted_data(name, "il_dining_ontopo")})
                mode_used = "live_ontopo"
        except Exception as exc:
            logger.warning("Ontopo live lookup failed (%s); falling back to deterministic mock", exc)

    if not restaurants:
        restaurants = _fallback_restaurants(req)
        mode_used = "offline_fallback"

    return {
        "mode": mode_used,
        "read_only": True,
        "auto_booking": False,
        "city": req.city,
        "party_size": req.party_size,
        "time": req.time,
        "count": len(restaurants),
        "restaurants": restaurants,
        "untrusted_data": wrap_untrusted_data(json.dumps(restaurants, ensure_ascii=False), "il_dining_ontopo"),
    }
