"""Read-Only public shelters lookup (data.gov.il SSRF allowlist + offline fallback)."""

from __future__ import annotations

import ipaddress
import logging
import math
from typing import Any
from urllib.parse import urlsplit

import httpx

from services.israel_lifeops_service.config import IsraelLifeOpsSettings, wrap_untrusted_data
from shared.oref_zones_data import resolve_zone_coords
from shared.schemas_phase45_oref import (
    OREF_INVALID_INPUT,
    OREF_SHELTER_SOURCE_DENIED,
    OREF_SHELTER_UPSTREAM_UNAVAILABLE,
    SAFETY_DISCLAIMER,
    OrefShelterRecord,
    OrefSheltersResponse,
)

logger = logging.getLogger(__name__)
MAX_SHELTER_TIMEOUT_SECONDS = 5.0
IL_LAT_BOUNDS = (29.0, 33.6)
IL_LNG_BOUNDS = (34.0, 36.0)
_CITY_ALIASES: dict[str, str] = {
    "tel aviv": "תל אביב", "tlv": "תל אביב", "תל אביב - מרכז העיר": "תל אביב",
    "rishon": "ראשון לציון", "rishon lezion": "ראשון לציון", "ראשון לציון - מרכז": "ראשון לציון",
    "jerusalem": "ירושלים", "haifa": "חיפה", "beer sheva": "באר שבע", "beersheba": "באר שבע",
    "ashdod": "אשדוד", "sderot": "שדרות", "kiryat shmona": "קריית שמונה",
}
_OFFLINE_SHELTERS: tuple[dict[str, Any], ...] = (
    {"id": "shl-tlv-001", "name": "מקלט ציבורי 101", "city": "תל אביב", "address": "רחוב אבן גבירול 50", "lat": 32.0808, "lng": 34.7810, "accessible": True},
    {"id": "shl-tlv-002", "name": "מקלט ציבורי גן מאיר", "city": "תל אביב", "address": "רחוב קינג ג'ורג' 37", "lat": 32.0731, "lng": 34.7734, "accessible": True},
    {"id": "shl-tlv-003", "name": "חניון מיגון דיזנגוף", "city": "תל אביב", "address": "רחוב דיזנגוף 99", "lat": 32.0785, "lng": 34.7738, "accessible": False},
    {"id": "shl-rlz-001", "name": "מקלט ציבורי רוטשילד", "city": "ראשון לציון", "address": "שדרות רוטשילד 42", "lat": 31.9642, "lng": 34.8018, "accessible": True},
    {"id": "shl-rlz-002", "name": "מקלט ציבורי נאות שקמה", "city": "ראשון לציון", "address": "רחוב מורשת ישראל 12", "lat": 31.9589, "lng": 34.7695, "accessible": True},
    {"id": "shl-jlm-001", "name": "מקלט ציבורי גן סאקר", "city": "ירושלים", "address": "שדרות יצחק בן צבי 2", "lat": 31.7801, "lng": 35.2096, "accessible": True},
    {"id": "shl-jlm-002", "name": "מקלט ציבורי יפו מרכז", "city": "ירושלים", "address": "רחוב יפו 86", "lat": 31.7850, "lng": 35.2145, "accessible": False},
    {"id": "shl-hfa-001", "name": "מקלט ציבורי הדר הכרמל", "city": "חיפה", "address": "רחוב הרצל 30", "lat": 32.8087, "lng": 34.9970, "accessible": True},
    {"id": "shl-bsh-001", "name": "מקלט ציבורי מרכז העיר", "city": "באר שבע", "address": "שדרות רגר 20", "lat": 31.2529, "lng": 34.7915, "accessible": True},
    {"id": "shl-ash-001", "name": "מקלט ציבורי רובע א", "city": "אשדוד", "address": "שדרות הרצל 15", "lat": 31.8014, "lng": 34.6435, "accessible": True},
    {"id": "shl-sdr-001", "name": "מרחב מוגן קהילתי שדרות", "city": "שדרות", "address": "רחוב הרצל 18", "lat": 31.5250, "lng": 34.5969, "accessible": True},
    {"id": "shl-ksh-001", "name": "מקלט ציבורי צפוני", "city": "קריית שמונה", "address": "שדרות תל חי 48", "lat": 33.2073, "lng": 35.5721, "accessible": True},
)


class ShelterLookupError(Exception):
    """Domain error mapped deterministically to Phase 45 HTTP statuses."""

    def __init__(self, error_code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code


def haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    """Return great-circle distance in meters between two WGS84 coordinates."""
    r = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi, d_lam = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    return int(round(2 * r * math.asin(min(1.0, math.sqrt(a)))))


def validate_shelter_source_url(url: str, allowed_hosts_csv: str) -> str:
    """Enforce HTTPS-only data.gov.il allowlist and reject private/literal IPs."""
    cleaned = (url or "").strip()
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower().rstrip(".")
    allowed = {h.strip().lower().rstrip(".") for h in (allowed_hosts_csv or "").split(",") if h.strip()}
    if not allowed:
        allowed = {"data.gov.il"}
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise ShelterLookupError(OREF_SHELTER_SOURCE_DENIED, "Shelter source must be HTTPS without credentials.", 403)
    try:
        ipaddress.ip_address(host)
        raise ShelterLookupError(OREF_SHELTER_SOURCE_DENIED, "IP literal shelter source denied.", 403)
    except ValueError:
        pass
    if host not in allowed:
        raise ShelterLookupError(OREF_SHELTER_SOURCE_DENIED, f"Shelter host '{host}' not in allowlist.", 403)
    return cleaned


def validate_coords_and_limit(lat: float | None, lng: float | None, limit: int) -> tuple[float | None, float | None, int]:
    """Validate optional WGS84 coordinates within Israel bounds and result limit."""
    if not (1 <= limit <= 50):
        raise ShelterLookupError(OREF_INVALID_INPUT, "limit must be between 1 and 50.", 400)
    if (lat is None) != (lng is None):
        raise ShelterLookupError(OREF_INVALID_INPUT, "Both lat and lng must be provided together.", 400)
    if lat is not None and lng is not None:
        if not (math.isfinite(lat) and math.isfinite(lng)):
            raise ShelterLookupError(OREF_INVALID_INPUT, "Coordinates must be finite numbers.", 400)
        if not (IL_LAT_BOUNDS[0] <= lat <= IL_LAT_BOUNDS[1] and IL_LNG_BOUNDS[0] <= lng <= IL_LNG_BOUNDS[1]):
            raise ShelterLookupError(OREF_INVALID_INPUT, "Coordinates out of valid Israel bounds.", 400)
    return lat, lng, limit


def _normalize_city(city: str | None) -> str:
    raw = (city or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    if low in _CITY_ALIASES:
        return _CITY_ALIASES[low]
    return raw.split(" - ")[0].strip() if " - " in raw else raw


def _wrap_shelter(raw: dict[str, Any], source: str, ref_lat: float | None, ref_lng: float | None) -> OrefShelterRecord:
    lat, lng = float(raw["lat"]), float(raw["lng"])
    dist = haversine_meters(ref_lat, ref_lng, lat, lng) if ref_lat is not None and ref_lng is not None else None
    summary = f"{raw['name']} | {raw['city']} | {raw.get('address', '')}"
    return OrefShelterRecord(
        id=str(raw["id"]), name=str(raw["name"]), city=str(raw["city"]),
        address=str(raw.get("address", "")), lat=lat, lng=lng, distance_m=dist,
        accessible=bool(raw.get("accessible", False)), source=source,
        untrusted_data=wrap_untrusted_data(summary, "data_gov_il"),
    )


def _fetch_live_shelters(url: str, city: str, limit: int, cfg: IsraelLifeOpsSettings) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"limit": limit}
    if cfg.il_shelters_resource_id:
        params["resource_id"] = cfg.il_shelters_resource_id
    if city:
        params["q"] = city
    timeout = min(float(cfg.il_http_timeout_seconds), MAX_SHELTER_TIMEOUT_SECONDS)
    resp = httpx.get(url, params=params, timeout=timeout, follow_redirects=False)
    if resp.status_code != 200:
        raise RuntimeError(f"data.gov.il returned HTTP {resp.status_code}")
    data = resp.json()
    records = ((data.get("result") or {}).get("records")) or []
    out: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            continue
        r_lat = rec.get("lat")
        r_lng = rec.get("lng") if rec.get("lng") is not None else rec.get("lon")
        if r_lat is None or r_lng is None:
            continue
        out.append({
            "id": str(rec.get("_id") or rec.get("id") or f"dgov-{idx}"),
            "name": str(rec.get("name") or rec.get("title") or "מקלט ציבורי"),
            "city": str(rec.get("city") or city or "ישראל"),
            "address": str(rec.get("address") or ""),
            "lat": float(r_lat), "lng": float(r_lng),
            "accessible": bool(rec.get("accessible", False)),
        })
    return out


def lookup_shelters(
    cfg: IsraelLifeOpsSettings, *, city: str | None = None,
    lat: float | None = None, lng: float | None = None, limit: int = 5,
) -> OrefSheltersResponse:
    """Lookup nearby public shelters with SSRF guard, Haversine sort, and offline fallback."""
    url = validate_shelter_source_url(cfg.il_shelters_api_url, cfg.il_shelters_allowed_hosts)
    v_lat, v_lng, v_limit = validate_coords_and_limit(lat, lng, limit)
    norm_city = _normalize_city(city)
    ref_lat, ref_lng = v_lat, v_lng
    if ref_lat is None and norm_city:
        resolved = resolve_zone_coords(norm_city)
        if resolved is not None:
            ref_lat, ref_lng = resolved[0], resolved[1]

    mode: str = "offline_fallback"
    source = "data.gov.il_offline_fallback"
    raw_items: list[dict[str, Any]] = []
    if cfg.il_shelters_live_enabled:
        try:
            raw_items = _fetch_live_shelters(url, norm_city, v_limit, cfg)
            mode, source = "live", "data.gov.il"
        except Exception as exc:
            logger.warning("data.gov.il shelters lookup failed: %s", exc)
            if not cfg.il_lifeops_offline_fallback:
                raise ShelterLookupError(OREF_SHELTER_UPSTREAM_UNAVAILABLE, "data.gov.il unavailable.", 503) from exc

    if mode == "offline_fallback":
        raw_items = [s for s in _OFFLINE_SHELTERS if not norm_city or norm_city in s["city"] or s["city"] in norm_city]
        if not raw_items and ref_lat is not None and ref_lng is not None:
            raw_items = list(_OFFLINE_SHELTERS)

    records = [_wrap_shelter(item, source, ref_lat, ref_lng) for item in raw_items]
    if ref_lat is not None and ref_lng is not None:
        records.sort(key=lambda r: (r.distance_m if r.distance_m is not None else 999_999_999, r.id))
    trimmed = records[:v_limit]
    return OrefSheltersResponse(
        ok=True, mode=mode, count=len(trimmed), shelters=trimmed, safety_disclaimer=SAFETY_DISCLAIMER,  # type: ignore[arg-type]
    )
