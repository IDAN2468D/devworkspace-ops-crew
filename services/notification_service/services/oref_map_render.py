"""Phase 45: Hebrew RTL font detection, threat-category colors, and auto-zoom bbox helpers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from shared.oref_map_coords import CITY_COORDS, resolve_city_coords
from shared.oref_zones_data import resolve_zone_coords
from shared.schemas_phase45_oref import classify_threat_category

DEFAULT_BBOX: tuple[float, float, float, float] = (29.35, 33.48, 34.05, 36.10)
_CANDIDATE_FONTS: tuple[str, ...] = (
    "/usr/share/fonts/truetype/noto/NotoSansHebrew-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
)


def hex_to_rgb(hex_color: str, default: tuple[int, int, int] = (220, 38, 38)) -> tuple[int, int, int]:
    """Parse a `#RRGGBB` string into an RGB tuple."""
    raw = (hex_color or "").strip().lstrip("#")
    if len(raw) != 6:
        return default
    try:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    except ValueError:
        return default


def resolve_threat_style(cat: str | int | None = None, threat_category: str | None = None) -> dict[str, Any]:
    """Resolve threat color RGB, hex, label, and metadata from raw `cat` or `threat_category`."""
    cat_key = cat
    if cat_key is None and threat_category:
        from shared.schemas_phase45_oref import THREAT_CATEGORY_MAP

        for k, meta in THREAT_CATEGORY_MAP.items():
            if meta[0] == threat_category:
                cat_key = k
                break
    info = classify_threat_category(cat_key if cat_key is not None else "1")
    return {**info, "rgb": hex_to_rgb(str(info["map_color_hex"]))}


def find_hebrew_font_path(preferred_path: str | None = None) -> str | None:
    """Locate an installed TTF font capable of rendering Hebrew glyphs, or None."""
    env_path = os.getenv("OREF_MAP_FONT_PATH", "").strip()
    candidates = [p for p in (preferred_path, env_path) if p] + list(_CANDIDATE_FONTS)
    for cand in candidates:
        try:
            if Path(cand).is_file():
                return cand
        except OSError:
            continue
    return None


def _has_bidi() -> bool:
    try:
        import bidi.algorithm  # noqa: F401

        return True
    except Exception:
        return False


def load_map_font(size: int, font_path: str | None = None) -> tuple[Any, bool]:
    """Return `(PIL_font, rtl_ready)` where `rtl_ready` requires both a TTF font and python-bidi."""
    from PIL import ImageFont

    resolved = find_hebrew_font_path(font_path)
    if resolved:
        try:
            font = ImageFont.truetype(resolved, size=size)
            return font, _has_bidi()
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size), False
    except TypeError:
        return ImageFont.load_default(), False


def shape_rtl_label(hebrew_text: str, ascii_fallback: str, *, rtl_ready: bool) -> str:
    """Return BiDi-shaped Hebrew text when font+python-bidi are available, else safe ASCII."""
    if not rtl_ready or not hebrew_text:
        return ascii_fallback
    try:
        from bidi.algorithm import get_display

        return str(get_display(hebrew_text))
    except Exception:
        return ascii_fallback


def resolve_points(cities: list[str] | None) -> list[tuple[float, float, str, str]]:
    """Resolve city names using extended zones then Phase 44 coords: (lat, lng, ascii_label, raw_name)."""
    out: list[tuple[float, float, str, str]] = []
    seen: set[str] = set()
    for raw in (cities or []):
        name = str(raw or "").strip()
        if not name or name == "*":
            continue
        coords = resolve_zone_coords(name) or resolve_city_coords(name)
        if coords and coords[2] not in seen:
            seen.add(coords[2])
            out.append((coords[0], coords[1], coords[2], name))
    return out


def compute_auto_zoom_bbox(
    points: list[tuple[float, float, str, str]], *, auto_zoom: bool, default_bbox: tuple[float, float, float, float] = DEFAULT_BBOX,
) -> tuple[float, float, float, float]:
    """Compute a padded auto-zoom `(min_lat, max_lat, min_lng, max_lng)` bbox around alert points."""
    if not auto_zoom or not points:
        return default_bbox
    lats = [p[0] for p in points]
    lngs = [p[1] for p in points]
    min_lat, max_lat = min(lats), max(lats)
    min_lng, max_lng = min(lngs), max(lngs)
    lat_span = max(max_lat - min_lat, 0.30)
    lng_span = max(max_lng - min_lng, 0.24)
    lat_pad = max(0.18, lat_span * 0.45)
    lng_pad = max(0.16, lng_span * 0.45)
    # Keep minimum comfortable aspect box so markers are not clipped against borders
    c_lat, c_lng = (min_lat + max_lat) / 2.0, (min_lng + max_lng) / 2.0
    half_lat = max((max_lat - min_lat) / 2.0 + lat_pad, 0.42)
    half_lng = max((max_lng - min_lng) / 2.0 + lng_pad, 0.34)
    return (
        max(29.10, c_lat - half_lat),
        min(33.65, c_lat + half_lat),
        max(33.85, c_lng - half_lng),
        min(36.30, c_lng + half_lng),
    )


def project_coord(
    lat: float, lng: float, bbox: tuple[float, float, float, float],
    width: int, height: int, pad_top: int, pad_bottom: int, pad_side: int,
) -> tuple[float, float]:
    """Project WGS84 (lat, lng) into pixel coordinates inside the given bbox."""
    min_lat, max_lat, min_lng, max_lng = bbox
    draw_w = width - 2 * pad_side
    draw_h = height - pad_top - pad_bottom
    x = pad_side + (lng - min_lng) / max(0.001, (max_lng - min_lng)) * draw_w
    y = pad_top + (max_lat - lat) / max(0.001, (max_lat - min_lat)) * draw_h
    return (x, y)


def resolve_reference_points(ref_cities: tuple[str, ...]) -> list[tuple[float, float, str, str]]:
    """Return `(lat, lng, ascii, hebrew)` tuples for baseline reference cities."""
    return [(CITY_COORDS[r][0], CITY_COORDS[r][1], CITY_COORDS[r][2], r) for r in ref_cities if r in CITY_COORDS]


__all__ = [
    "DEFAULT_BBOX", "compute_auto_zoom_bbox", "find_hebrew_font_path", "hex_to_rgb",
    "load_map_font", "project_coord", "resolve_points", "resolve_reference_points",
    "resolve_threat_style", "shape_rtl_label",
]
