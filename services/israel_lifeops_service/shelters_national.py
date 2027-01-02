"""Fast nationwide in-memory index for 14,979 open Israeli public shelters (MIT dataset)."""

from __future__ import annotations

import csv
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

from services.israel_lifeops_service.shelters_il import (
    IL_LAT_BOUNDS,
    IL_LNG_BOUNDS,
    haversine_meters,
)
from shared.oref_map_coords import resolve_city_coords
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER

DATA_PATH = Path(__file__).resolve().parent / "assets" / "israel_shelters_il.csv"
DATASET_ATTRIBUTION = "dev-symbol/Israel-Shelters-Databas (MIT)"
MAX_NATIONAL_LIMIT = 50
MAX_NATIONAL_RADIUS_M = 50_000.0


@lru_cache(maxsize=1)
def load_national_shelters() -> tuple[dict[str, Any], ...]:
    """Load open Israeli public shelters once into memory (zero runtime network dependency)."""
    if not DATA_PATH.is_file():
        return ()
    rows: list[dict[str, Any]] = []
    with DATA_PATH.open("r", encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh):
            try:
                lat, lng = float(rec["lat"]), float(rec["lng"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (IL_LAT_BOUNDS[0] <= lat <= IL_LAT_BOUNDS[1] and IL_LNG_BOUNDS[0] <= lng <= IL_LNG_BOUNDS[1]):
                continue
            acc_raw = str(rec.get("accessible") or "").strip().lower()
            acc: bool | None = True if acc_raw == "true" else None
            rows.append({
                "id": str(rec.get("id") or f"il-{len(rows)}"),
                "name": str(rec.get("name") or f"מקלט ({lat:.3f},{lng:.3f})"),
                "address": str(rec.get("address") or ""),
                "type_he": str(rec.get("type_he") or "מקלט"),
                "lat": lat,
                "lng": lng,
                "accessible": acc,
                "accessibility_status": "accessible" if acc is True else "unknown",
                "source": "israel_shelters_db_mit",
            })
    return tuple(rows)


def query_national_shelters(
    *,
    city: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    limit: int = 20,
    radius_m: float = 5000.0,
) -> dict[str, Any]:
    """Query nearest shelters across all Israeli cities using bounding-box + Haversine sort."""
    ref_lat, ref_lng = lat, lng
    label = (city or "").strip()
    if (ref_lat is None or ref_lng is None) and label:
        resolved = resolve_city_coords(label)
        if resolved is not None:
            ref_lat, ref_lng = resolved[0], resolved[1]
    if ref_lat is None or ref_lng is None:
        return {"ok": False, "error_code": "OREF_INVALID_INPUT", "message": "נדרשת עיר מוכרת או קואורדינטות lat/lng.", "safety_disclaimer": SAFETY_DISCLAIMER}
    if not (IL_LAT_BOUNDS[0] <= ref_lat <= IL_LAT_BOUNDS[1] and IL_LNG_BOUNDS[0] <= ref_lng <= IL_LNG_BOUNDS[1]):
        return {"ok": False, "error_code": "OREF_INVALID_INPUT", "message": "קואורדינטות מחוץ לגבולות ישראל.", "safety_disclaimer": SAFETY_DISCLAIMER}

    capped_limit = max(1, min(int(limit), MAX_NATIONAL_LIMIT))
    capped_radius = max(100.0, min(float(radius_m), MAX_NATIONAL_RADIUS_M))
    dlat = capped_radius / 111_000.0
    dlng = capped_radius / max(10_000.0, 111_000.0 * math.cos(math.radians(ref_lat)))
    pool = load_national_shelters()
    matches: list[dict[str, Any]] = []
    for sh in pool:
        s_lat, s_lng = sh["lat"], sh["lng"]
        if abs(s_lat - ref_lat) > dlat or abs(s_lng - ref_lng) > dlng:
            continue
        dist = haversine_meters(ref_lat, ref_lng, s_lat, s_lng)
        if dist <= capped_radius:
            has_addr = 0 if sh["address"] else 1
            matches.append({**sh, "city": label or "ישראל", "distance_m": dist, "_rank": (dist, has_addr)})
    matches.sort(key=lambda x: x["_rank"])
    out = [{k: v for k, v in item.items() if k != "_rank"} for item in matches[:capped_limit]]
    return {
        "ok": True,
        "mode": "national_db",
        "dataset_total": len(pool),
        "attribution": DATASET_ATTRIBUTION,
        "source_note_he": "מאגר קהילתי פתוח (MIT) — אם חסר מידע על נגישות הוא מסומן לא ידוע.",
        "radius_m": capped_radius,
        "count": len(out),
        "shelters": out,
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


__all__ = [
    "DATA_PATH",
    "DATASET_ATTRIBUTION",
    "load_national_shelters",
    "query_national_shelters",
]
