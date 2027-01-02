"""Render dark-mode PNG alert maps of Israel with RTL, threat colors, and auto-zoom."""

from __future__ import annotations

import io
import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from services.notification_service.services.oref_map_render import (
    DEFAULT_BBOX,
    compute_auto_zoom_bbox,
    load_map_font,
    project_coord,
    resolve_points,
    resolve_reference_points,
    resolve_threat_style,
    shape_rtl_label,
)
from shared.oref_map_coords import (
    BASE_REFERENCE_CITIES,
    DEAD_SEA_POLYGON,
    ISRAEL_POLYGON,
    KINNERET_POLYGON,
)
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, mask_chat_id

logger = logging.getLogger(__name__)

_WIDTH, _HEIGHT = 640, 1024
_PAD_TOP, _PAD_BOTTOM, _PAD_SIDE = 112, 86, 36


def _resolve_font_path(explicit: str | None = None) -> str | None:
    if explicit:
        return explicit
    try:
        from services.notification_service.services.dispatcher import settings

        return str(getattr(settings, "oref_map_font_path", "") or "").strip() or None
    except Exception:
        return None


def render_oref_map_png(
    alert_cities: list[str] | None = None,
    subscribed_cities: list[str] | None = None,
    *,
    title: str = "PIKUD HAOREF ALERT MAP",
    mode: str = "LIVE",
    threat_category: str | None = None,
    cat: str | int | None = None,
    auto_zoom: bool | None = None,
    font_path: str | None = None,
) -> bytes:
    """Render a crisp 640x1024 dark-mode Israel alert map as PNG bytes."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (_WIDTH, _HEIGHT), (11, 22, 40, 255))
    draw = ImageDraw.Draw(img, "RGBA")

    sub_points = resolve_points(subscribed_cities)
    alert_points = resolve_points(alert_cities)
    seen_subs = {p[2] for p in sub_points}
    seen_alerts = {p[2] for p in alert_points}
    should_zoom = bool(alert_points) if auto_zoom is None else bool(auto_zoom)
    bbox = compute_auto_zoom_bbox(alert_points, auto_zoom=should_zoom, default_bbox=DEFAULT_BBOX)
    min_lat, max_lat, min_lng, max_lng = bbox

    def _proj(lat: float, lng: float) -> tuple[float, float]:
        return project_coord(lat, lng, bbox, _WIDTH, _HEIGHT, _PAD_TOP, _PAD_BOTTOM, _PAD_SIDE)

    # Subtle lat/lng graticule grid
    lat_step = 0.5 if (max_lat - min_lat) <= 2.2 else 1.0
    lat_g = round(min_lat * 2) / 2
    while lat_g <= max_lat:
        y = _proj(lat_g, min_lng)[1]
        if _PAD_TOP <= y <= _HEIGHT - _PAD_BOTTOM:
            draw.line((_PAD_SIDE, y, _WIDTH - _PAD_SIDE, y), fill=(35, 58, 92, 120), width=1)
        lat_g += lat_step
    lng_step = 0.25 if (max_lng - min_lng) <= 1.2 else 0.5
    lng_g = round(min_lng * 4) / 4
    while lng_g <= max_lng:
        x = _proj(min_lat, lng_g)[0]
        if _PAD_SIDE <= x <= _WIDTH - _PAD_SIDE:
            draw.line((x, _PAD_TOP, x, _HEIGHT - _PAD_BOTTOM), fill=(35, 58, 92, 120), width=1)
        lng_g += lng_step

    # Landmass & inland waters
    draw.polygon([_proj(lat, lng) for lat, lng in ISRAEL_POLYGON], fill=(24, 44, 72, 255), outline=(88, 136, 194, 255), width=2)
    draw.polygon([_proj(lat, lng) for lat, lng in KINNERET_POLYGON], fill=(28, 92, 152, 255), outline=(92, 166, 228, 255))
    draw.polygon([_proj(lat, lng) for lat, lng in DEAD_SEA_POLYGON], fill=(28, 92, 152, 255), outline=(92, 166, 228, 255))

    resolved_fp = _resolve_font_path(font_path)
    font_title, rtl_ready = load_map_font(22, resolved_fp)
    font_sub, _ = load_map_font(15, resolved_fp)
    font_lbl, _ = load_map_font(13, resolved_fp)

    style = resolve_threat_style(cat=cat, threat_category=threat_category)
    tr, tg, tb = style["rgb"]
    is_alert = len(alert_cities or []) > 0
    mid_lng = (min_lng + max_lng) / 2.0

    # Layer 1: marker circles
    ref_points = resolve_reference_points(BASE_REFERENCE_CITIES)
    for lat, lng, _asc, _he in ref_points:
        rx, ry = _proj(lat, lng)
        if _PAD_SIDE <= rx <= _WIDTH - _PAD_SIDE and _PAD_TOP <= ry <= _HEIGHT - _PAD_BOTTOM:
            draw.ellipse((rx - 3, ry - 3, rx + 3, ry + 3), fill=(150, 178, 210, 210))
    for lat, lng, _asc, _he in sub_points:
        sx, sy = _proj(lat, lng)
        if _PAD_SIDE <= sx <= _WIDTH - _PAD_SIDE and _PAD_TOP <= sy <= _HEIGHT - _PAD_BOTTOM:
            draw.ellipse((sx - 12, sy - 12, sx + 12, sy + 12), fill=(56, 189, 248, 55), outline=(56, 189, 248, 225), width=2)
            draw.ellipse((sx - 4, sy - 4, sx + 4, sy + 4), fill=(125, 211, 252, 255))
    for lat, lng, _asc, _he in alert_points:
        ax, ay = _proj(lat, lng)
        draw.ellipse((ax - 24, ay - 24, ax + 24, ay + 24), fill=(tr, tg, tb, 55))
        draw.ellipse((ax - 14, ay - 14, ax + 14, ay + 14), fill=(tr, tg, tb, 115), outline=(min(255, tr + 35), min(255, tg + 60), min(255, tb + 30), 235), width=2)
        draw.ellipse((ax - 6, ay - 6, ax + 6, ay + 6), fill=(248, 250, 252, 255), outline=(tr, tg, tb, 255), width=2)

    # Layer 2: outlined labels with RTL Hebrew when TTF+bidi available, else safe ASCII
    for lat, lng, asc, he in ref_points:
        if asc in seen_alerts:
            continue
        rx, ry = _proj(lat, lng)
        if _PAD_SIDE <= rx <= _WIDTH - _PAD_SIDE and _PAD_TOP <= ry <= _HEIGHT - _PAD_BOTTOM:
            off = 16 if asc in seen_subs else 8
            lbl = shape_rtl_label(he, asc, rtl_ready=rtl_ready)
            draw.text((rx + off, ry - 7), lbl, fill=(185, 210, 236, 235), font=font_lbl, stroke_width=2, stroke_fill=(11, 22, 40, 240))
    for lat, lng, asc, he in alert_points:
        ax, ay = _proj(lat, lng)
        txt = shape_rtl_label(he, asc.upper(), rtl_ready=rtl_ready)
        if lng < mid_lng:
            tbox = draw.textbbox((0, 0), txt, font=font_sub)
            tw = tbox[2] - tbox[0]
            draw.text((ax - tw - 18, ay - 8), txt, fill=(254, 242, 242, 255), font=font_sub, stroke_width=3, stroke_fill=(11, 22, 40, 255))
        else:
            draw.text((ax + 18, ay - 8), txt, fill=(254, 242, 242, 255), font=font_sub, stroke_width=3, stroke_fill=(11, 22, 40, 255))

    # Header & threat-colored status bar
    bar_color = (max(0, tr - 45), max(0, tg - 15), max(0, tb - 15), 240) if is_alert else (15, 62, 92, 240)
    draw.rectangle((0, 0, _WIDTH, 88), fill=bar_color)
    draw.text((24, 18), title[:32], fill=(248, 250, 252, 255), font=font_title)
    subs = [c for c in (subscribed_cities or []) if c and c.strip() != "*"]
    sub_scope = "ALL ISRAEL (*)" if (subscribed_cities and "*" in subscribed_cities) else f"SUBS: {len(subs)}"
    cat_tag = str(style["threat_category"]).upper() if (cat is not None or threat_category) else mode.upper()
    zoom_tag = "  |  ZOOM" if should_zoom else ""
    draw.text((24, 52), f"ACTIVE: {len(alert_cities or [])}  |  {sub_scope}  |  {cat_tag}{zoom_tag}", fill=(226, 232, 240, 240), font=font_sub)

    # Footer legend
    draw.rectangle((0, _HEIGHT - 68, _WIDTH, _HEIGHT), fill=(8, 16, 30, 245))
    draw.ellipse((24, _HEIGHT - 46, 38, _HEIGHT - 32), fill=(tr, tg, tb, 255))
    draw.text((46, _HEIGHT - 48), f"Active ({style['threat_label_en'][:18]})" if (cat is not None or threat_category) else "Active Alert Zone", fill=(226, 232, 240, 235), font=font_lbl)
    draw.ellipse((250, _HEIGHT - 46, 264, _HEIGHT - 32), fill=(56, 189, 248, 255))
    draw.text((272, _HEIGHT - 48), "Subscribed City", fill=(226, 232, 240, 235), font=font_lbl)
    draw.text((_WIDTH - 135, _HEIGHT - 48), datetime.now(UTC).strftime("%H:%M:%S UTC"), fill=(148, 163, 184, 235), font=font_lbl)
    draw.text((24, _HEIGHT - 24), "Unofficial feed - rely on official Home Front Command app", fill=(148, 163, 184, 210), font=font_lbl)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


async def send_telegram_oref_map(
    chat_id: str, settings: Any, *, alert_cities: list[str] | None = None,
    subscribed_cities: list[str] | None = None, caption: str = "",
    reply_markup: dict[str, Any] | None = None, mode: str = "LIVE",
    threat_category: str | None = None, cat: str | int | None = None,
    auto_zoom: bool | None = None,
) -> dict[str, Any]:
    """Generate an Israel alert map PNG and send it to Telegram via sendPhoto."""
    bot_token = str(getattr(settings, "telegram_bot_token", "") or "").strip()
    fp = str(getattr(settings, "oref_map_font_path", "") or "").strip() or None
    png_bytes = render_oref_map_png(
        alert_cities=alert_cities, subscribed_cities=subscribed_cities, mode=mode,
        threat_category=threat_category, cat=cat, auto_zoom=auto_zoom, font_path=fp,
    )
    if not chat_id or not bot_token:
        return {"ok": True, "mode": "dry_run", "bytes": len(png_bytes)}
    full_caption = (caption or "🗺️ מפת אזורי התרעה — פיקוד העורף") + f"\n\n{SAFETY_DISCLAIMER}"
    data: dict[str, str] = {"chat_id": chat_id, "caption": full_caption[:1024], "parse_mode": "HTML"}
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, data=data, files={"photo": ("oref_map.png", png_bytes, "image/png")})
            resp.raise_for_status()
            return {"ok": True, "mode": "live", "chat_id": mask_chat_id(chat_id), "bytes": len(png_bytes)}
    except Exception as exc:
        logger.warning("Telegram sendPhoto failed for chat=%s: %s", mask_chat_id(chat_id), type(exc).__name__)
        return {"ok": False, "mode": "live", "chat_id": mask_chat_id(chat_id), "error": type(exc).__name__}
