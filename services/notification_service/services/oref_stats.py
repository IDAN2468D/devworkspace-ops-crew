"""Phase 45: `/oref stats` analytics (peak hours, weekly_delta_pct) and Pillow-only PNG chart."""

from __future__ import annotations

import base64
import html
import inspect
import io
import logging
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_photo,
    _telegram_send_safe,
)
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, THREAT_CATEGORY_MAP, mask_chat_id

logger = logging.getLogger(__name__)
_CHART_W, _CHART_H = 640, 400


def _esc(val: Any, limit: int = 120) -> str:
    return html.escape(str(val or "")[:limit], quote=True)


def _oref_base_url(base_url: str | None = None) -> str:
    return (base_url or os.getenv("OREF_ALERTS_SERVICE_URL", "http://oref-alerts-service:8017")).strip().rstrip("/")


def _parse_iso(raw: Any) -> datetime | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def compute_stats_summary(
    alerts: list[dict[str, Any]], *, window_days: int = 7, include_drills: bool = False, now: datetime | None = None,
) -> dict[str, Any]:
    """Compute peak_hours, top_cities, by_category, and weekly_delta_pct from alert dicts."""
    days = max(1, min(int(window_days), 90))
    ref = now or datetime.now(UTC)
    ref = ref if ref.tzinfo is not None else ref.replace(tzinfo=UTC)
    cur_start, prev_start = ref - timedelta(days=days), ref - timedelta(days=days * 2)
    cur_count, prev_count = 0, 0
    hour_counts: Counter[int] = Counter()
    city_counts: Counter[str] = Counter()
    cat_counts: Counter[str] = Counter()
    for alert in alerts:
        if not isinstance(alert, dict) or (not include_drills and alert.get("is_drill")):
            continue
        dt = _parse_iso(alert.get("alert_date") or alert.get("occurred_at") or alert.get("created_at"))
        if dt is None:
            continue
        if dt >= cur_start:
            cur_count += 1
            hour_counts[dt.hour] += 1
            cat_counts[str(alert.get("threat_category") or "unknown")] += 1
            city_counts.update(str(c).strip() for c in (alert.get("cities") or []) if str(c).strip())
        elif dt >= prev_start:
            prev_count += 1
    delta_pct = (100.0 if cur_count > 0 else 0.0) if prev_count == 0 else round(((cur_count - prev_count) / prev_count) * 100.0, 1)
    peak_hours = [{"hour": h, "count": c} for h, c in sorted(hour_counts.items(), key=lambda x: (-x[1], x[0]))[:5]]
    top_cities = [{"city": city, "count": c} for city, c in city_counts.most_common(5)]
    return {
        "ok": True, "window_days": days, "total_alerts": cur_count, "previous_window_alerts": prev_count,
        "weekly_delta_pct": delta_pct, "peak_hours": peak_hours, "top_cities": top_cities,
        "by_category": dict(cat_counts), "read_only": True, "query_limit_applied": 500, "safety_disclaimer": SAFETY_DISCLAIMER,
    }


def _cat_color(cat_name: str) -> tuple[int, int, int]:
    for entry in THREAT_CATEGORY_MAP.values():
        if entry[0] == cat_name:
            raw = entry[4].lstrip("#")
            return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    return (148, 163, 184)


def render_stats_chart_png(stats: dict[str, Any]) -> bytes:
    """Render a crisp dark-mode analytics PNG chart using Pillow only."""
    from PIL import Image, ImageDraw, ImageFont

    def _font(sz: int) -> Any:
        try: return ImageFont.load_default(size=sz)  # noqa: E701
        except TypeError: return ImageFont.load_default()  # noqa: E701

    img = Image.new("RGB", (_CHART_W, _CHART_H), (11, 22, 40))
    draw = ImageDraw.Draw(img)
    f_title, f_sub, f_lbl = _font(20), _font(14), _font(12)
    days, total, prev, delta = int(stats.get("window_days") or 7), int(stats.get("total_alerts") or 0), int(stats.get("previous_window_alerts") or 0), float(stats.get("weekly_delta_pct") or 0.0)
    draw.rectangle((0, 0, _CHART_W, 62), fill=(15, 62, 92))
    draw.text((20, 12), f"OREF ALERT ANALYTICS ({days}D)", fill=(248, 250, 252), font=f_title)
    draw.text((20, 38), f"TOTAL: {total}  |  PREV: {prev}  |  DELTA: {delta:+.1f}%", fill=(203, 213, 225), font=f_sub)
    draw.text((24, 80), "PEAK HOURS (IL)", fill=(148, 163, 184), font=f_lbl)
    peaks = [p for p in (stats.get("peak_hours") or []) if isinstance(p, dict)][:6]
    max_p = max([int(p.get("count") or 0) for p in peaks] or [1])
    if not peaks:
        draw.text((32, 180), "No alerts recorded", fill=(100, 116, 139), font=f_sub)
    for idx, item in enumerate(peaks):
        cnt, hr = int(item.get("count") or 0), int(item.get("hour") or 0)
        bh, x1 = max(4, int((cnt / max_p) * 175)), 32 + idx * 52
        draw.rectangle((x1, 290 - bh, x1 + 36, 290), fill=(220, 38, 38), outline=(251, 146, 60))
        draw.text((x1 + 8, 274 - bh), str(cnt), fill=(248, 250, 252), font=f_lbl)
        draw.text((x1 + 6, 296), f"{hr:02d}h", fill=(203, 213, 225), font=f_lbl)
    draw.text((368, 80), "BY CATEGORY", fill=(148, 163, 184), font=f_lbl)
    cats = list((stats.get("by_category") or {}).items())[:6]
    max_c = max([int(v) for _, v in cats] or [1])
    for idx, (cat_name, raw_cnt) in enumerate(cats):
        cnt, y = int(raw_cnt or 0), 112 + idx * 32
        w = max(6, int((cnt / max_c) * 180))
        draw.text((368, y), str(cat_name)[:14], fill=(226, 232, 240), font=f_lbl)
        draw.rectangle((470, y + 2, 470 + w, y + 16), fill=_cat_color(str(cat_name)))
        draw.text((476 + w, y), str(cnt), fill=(248, 250, 252), font=f_lbl)
    draw.rectangle((0, _CHART_H - 36, _CHART_W, _CHART_H), fill=(8, 16, 30))
    draw.text((20, _CHART_H - 24), "Unofficial feed - rely on official Home Front Command app", fill=(148, 163, 184), font=f_lbl)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def format_stats_html(stats: dict[str, Any]) -> str:
    """Format an XSS-safe Hebrew HTML card for `/oref stats`."""
    days, prev, delta = int(stats.get("window_days") or 7), int(stats.get("previous_window_alerts") or 0), float(stats.get("weekly_delta_pct") or 0.0)
    total, by_cat = int(stats.get("total_alerts") or 0), (stats.get("by_category") or {})
    delta_txt = "אין נתונים קודמים להשוואה" if prev == 0 else f"{'📈' if delta > 0 else ('📉' if delta < 0 else '➖')} <code>{delta:+.1f}%</code>"
    clr_cnt = int(by_cat.get("all_clear") or 0)
    lines = [
        f"📊 <b>סטטיסטיקת התראות ({days} ימים)</b>",
        f"• <b>סה״כ התראות אמת:</b> <code>{total}</code> (חלון קודם: <code>{prev}</code>)",
        f"• <b>שינוי שבועי:</b> {delta_txt}",
    ]
    if total == 0 and clr_cnt > 0:
        lines.append(f"• ✅ אין התראות אמת בחלון זה (זוהו <code>{clr_cnt}</code> גלי סיום אירוע)")
    if stats.get("peak_hours"):
        lines.append("• <b>שעות שיא (ישראל):</b> " + ", ".join(f"<code>{int(p.get('hour', 0)):02d}:00</code> ({int(p.get('count', 0))})" for p in stats["peak_hours"][:5]))
    if stats.get("top_cities"):
        lines.append("• <b>יישובים מובילים:</b> " + ", ".join(f"{_esc(c.get('city'), 28)} ({int(c.get('count', 0))})" for c in stats["top_cities"][:5]))
    if by_cat:
        lines.append("• <b>לפי קטגוריה:</b> " + ", ".join(f"<code>{_esc(k, 24)}</code>: {int(v)}" for k, v in list(by_cat.items())[:6]))
    lines.append(f"\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 220)}</i>")
    return "\n".join(lines)


async def handle_stats_command(
    chat_id: str, raw_args: str = "", *, send_fn: Any | None = None,
    reply_markup: dict[str, Any] | None = None, base_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch `/api/v1/oref/stats`, render PNG chart with Pillow, and deliver to Telegram."""
    arg = (raw_args or "").strip().split()[0] if (raw_args or "").strip() else "7"
    days, base = (max(1, min(int(arg), 90)) if arg.isdigit() else 7), _oref_base_url(base_url)
    try:
        async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
            resp = await client.get(f"{base}/api/v1/oref/stats", params={"days": days})
            resp.raise_for_status()
            stats = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        err_txt = f"⚠️ לא ניתן לשלוף סטטיסטיקה כרגע: <code>{_esc(exc, 140)}</code>"
        if send_fn is None or send_fn is _telegram_send_safe:
            await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", {"chat_id": chat_id, "text": err_txt, "parse_mode": "HTML"})
        else:
            await send_fn(chat_id, err_txt)
        return {"ok": False, "source": "telegram", "type": "oref_stats_error", "status_code": 503}

    b64 = stats.get("chart_png_base64")
    try:
        png_bytes = base64.b64decode(b64) if isinstance(b64, str) and b64 else render_stats_chart_png(stats)
    except Exception:
        png_bytes = render_stats_chart_png(stats)
    stats.setdefault("chart_png_base64", base64.b64encode(png_bytes).decode("ascii"))
    card = format_stats_html(stats)
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": card, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed sending /oref stats card to chat=%s", mask_chat_id(chat_id))
        if transport is None:
            await _telegram_send_photo(chat_id, png_bytes, caption=f"📊 תרשים התראות — {days} ימים", filename="oref_stats.png", content_type="image/png")
    else:
        params = inspect.signature(send_fn).parameters
        any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)}
        await send_fn(chat_id, card, **kw)
    return {"ok": True, "source": "telegram", "type": "oref_stats", "status_code": 200, "data": stats, "chart_bytes": len(png_bytes)}


__all__ = ["compute_stats_summary", "format_stats_html", "handle_stats_command", "render_stats_chart_png"]
