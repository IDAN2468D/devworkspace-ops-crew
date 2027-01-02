"""Pure-Python forward route shelter filter, dead-zone detector, and driving cues (Phase 49)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from shared.schemas_phase45_oref import SAFETY_DISCLAIMER

EARTH_RADIUS_M = 6_371_000.0
FORWARD_CONE_DEG = 75.0
MAX_VOICE_WORDS = 12

DEFAULT_OFFLINE_SHELTERS: tuple[dict[str, Any], ...] = (
    {"id": "sh-tlv-1", "name": "חניון דיזנגוף", "city": "תל אביב", "lat": 32.0755, "lng": 34.7751, "accessible": True, "source": "offline_cached"},
    {"id": "sh-tlv-2", "name": "מקלט ארלוזורוב", "city": "תל אביב", "lat": 32.0836, "lng": 34.7975, "accessible": True, "source": "offline_cached"},
    {"id": "sh-tlv-3", "name": "חניון עזריאלי", "city": "תל אביב", "lat": 32.0741, "lng": 34.7922, "accessible": True, "source": "offline_cached"},
    {"id": "sh-jlm-1", "name": "חניון בנייני האומה", "city": "ירושלים", "lat": 31.7867, "lng": 35.2026, "accessible": True, "source": "offline_cached"},
    {"id": "sh-hfa-1", "name": "מנהרת הכרמל", "city": "חיפה", "lat": 32.7858, "lng": 35.0124, "accessible": False, "source": "offline_cached"},
    {"id": "sh-bsh-1", "name": "חניון גרנד באר שבע", "city": "באר שבע", "lat": 31.2518, "lng": 34.7747, "accessible": True, "source": "offline_cached"},
)


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in meters between two WGS84 coordinates."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi, d_lam = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute initial forward azimuth bearing in degrees [0, 360)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_lam = math.radians(lng2 - lng1)
    y = math.sin(d_lam) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lam)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def angle_delta_deg(heading_deg: float, target_bearing_deg: float) -> float:
    """Return shortest signed angular difference in degrees within (-180, 180]."""
    delta = (target_bearing_deg - heading_deg + 180.0) % 360.0 - 180.0
    return 180.0 if delta == -180.0 else delta


def _extract_point(item: Any) -> tuple[float, float]:
    if isinstance(item, dict):
        lat, lng = item.get("lat"), item.get("lng", item.get("lon"))
        if lat is None or lng is None:
            raise ValueError("Waypoint/origin dict must include lat and lng.")
        return float(lat), float(lng)
    if isinstance(item, tuple | list) and len(item) >= 2:
        return float(item[0]), float(item[1])
    raise ValueError("Unsupported coordinate format; expected {lat, lng} or (lat, lng).")


def _clamp_words(text: str, limit: int = MAX_VOICE_WORDS) -> str:
    return " ".join([w for w in str(text or "").strip().split() if w][:limit])


def voice_driving_cue(shield_result: dict[str, Any]) -> str:
    """Build a concise hands-free Hebrew driving cue strictly <= 12 words."""
    nearest = shield_result.get("nearest_shelter")
    if nearest is None:
        ahead_list = shield_result.get("ahead_shelters") or shield_result.get("shelters") or []
        nearest = ahead_list[0] if ahead_list else None
    if isinstance(nearest, dict):
        dist = int(round(float(nearest.get("distance_m") or 0)))
        short_name = " ".join(str(nearest.get("name") or "מחסה").strip().split()[:2])
        return _clamp_words(f"מחסה קדימה בעוד {dist} מטר ב{short_name}. האט והתכונן לעצירה.")
    if int(shield_result.get("dead_zone_count") or len(shield_result.get("dead_zones") or [])) > 0:
        return _clamp_words("אזהרה: מקטע ללא מחסה קרוב. צמצם מהירות ועצור בבטחה בצד.")
    return _clamp_words("אין מקלט בטווח קדימה. עצור בבטחה לצד הדרך והתכופף.")


def evaluate_route_shields(
    heading_deg: float,
    waypoints: Sequence[Any],
    shelters: Sequence[dict[str, Any]] | None = None,
    origin: Any = None,
    *,
    max_distance_m: float | None = None,
) -> dict[str, Any]:
    """Filter shelters strictly ahead of the vehicle heading (|angle_delta| <= 75 deg)."""
    heading = float(heading_deg) % 360.0
    if origin is not None:
        o_lat, o_lng = _extract_point(origin)
    elif waypoints:
        o_lat, o_lng = _extract_point(waypoints[0])
    else:
        empty: dict[str, Any] = {
            "ok": True, "mode": "offline_cached", "heading_deg": round(heading, 1),
            "origin": None, "forward_cone_deg": FORWARD_CONE_DEG, "ahead_count": 0,
            "excluded_behind_count": 0, "shelters": [], "nearest_shelter": None,
            "safety_disclaimer": SAFETY_DISCLAIMER,
        }
        empty["voice_cue_he"] = voice_driving_cue(empty)
        return empty

    pool = list(shelters) if shelters is not None else [dict(s) for s in DEFAULT_OFFLINE_SHELTERS]
    ahead: list[dict[str, Any]] = []
    excluded_behind = 0
    for item in pool:
        s_lat, s_lng = _extract_point(item)
        dist = int(round(haversine_m(o_lat, o_lng, s_lat, s_lng)))
        brg = bearing_deg(o_lat, o_lng, s_lat, s_lng)
        delta = angle_delta_deg(heading, brg)
        if abs(delta) <= FORWARD_CONE_DEG:
            if max_distance_m is not None and dist > max_distance_m:
                continue
            ahead.append({
                **item, "lat": s_lat, "lng": s_lng, "direction": "ahead",
                "distance_m": dist, "bearing_deg": round(brg, 1), "angle_delta_deg": round(delta, 1),
            })
        else:
            excluded_behind += 1

    ahead.sort(key=lambda s: int(s["distance_m"]))
    result: dict[str, Any] = {
        "ok": True, "mode": "offline_cached", "heading_deg": round(heading, 1),
        "origin": {"lat": o_lat, "lng": o_lng}, "forward_cone_deg": FORWARD_CONE_DEG,
        "ahead_count": len(ahead), "excluded_behind_count": excluded_behind,
        "shelters": ahead, "nearest_shelter": ahead[0] if ahead else None,
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }
    result["voice_cue_he"] = voice_driving_cue(result)
    return result


def _min_dist_to_shelters(lat: float, lng: float, pool: Sequence[tuple[float, float]]) -> int:
    if not pool:
        return 999_999
    return int(round(min(haversine_m(lat, lng, s_lat, s_lng) for s_lat, s_lng in pool)))


def _zone_entry(idx: int, a: tuple[float, float], b: tuple[float, float], seg_len: int, nearest: int, gap: float) -> dict[str, Any]:
    return {
        "segment_index": idx,
        "from": {"lat": a[0], "lng": a[1]},
        "to": {"lat": b[0], "lng": b[1]},
        "segment_length_m": seg_len,
        "min_shelter_distance_m": nearest,
        "risk": "high" if nearest > gap * 2 else "medium",
    }


def detect_dead_zones(
    waypoints: Sequence[Any],
    shelters: Sequence[dict[str, Any]] | None = None,
    max_gap_m: float = 1200.0,
) -> dict[str, Any]:
    """Identify route segments lacking any cached shelter within max_gap_m."""
    points = [_extract_point(wp) for wp in waypoints]
    pool_raw = list(shelters) if shelters is not None else list(DEFAULT_OFFLINE_SHELTERS)
    pool = [_extract_point(s) for s in pool_raw]
    gap = max(1.0, float(max_gap_m))
    dead_zones: list[dict[str, Any]] = []

    if len(points) == 1:
        p = points[0]
        nearest = _min_dist_to_shelters(p[0], p[1], pool)
        if nearest > gap:
            dead_zones.append(_zone_entry(0, p, p, 0, nearest, gap))
    else:
        for idx in range(len(points) - 1):
            a, b = points[idx], points[idx + 1]
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            seg_len = int(round(haversine_m(a[0], a[1], b[0], b[1])))
            nearest = max(
                _min_dist_to_shelters(a[0], a[1], pool),
                _min_dist_to_shelters(mid[0], mid[1], pool),
                _min_dist_to_shelters(b[0], b[1], pool),
            )
            if nearest > gap:
                dead_zones.append(_zone_entry(idx, a, b, seg_len, nearest, gap))

    result: dict[str, Any] = {
        "ok": True, "mode": "offline_cached", "max_gap_m": gap,
        "dead_zone_count": len(dead_zones), "dead_zones": dead_zones,
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }
    result["voice_cue_he"] = voice_driving_cue(result)
    return result
