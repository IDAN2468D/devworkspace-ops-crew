"""Automatic Telegram animation alerts for Pikud HaOref (simulated 3D visual, NOT live radar)."""

from __future__ import annotations

import html
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx

from shared.oref_migun_data import format_migun_label_he
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, mask_chat_id

logger = logging.getLogger(__name__)
SIM_VIDEO_DISCLAIMER = (
    "סימולציה ויזואלית להמחשה בלבד — ה-API של פיקוד העורף אינו מספק כמות טילים או מסלול מכ\"ם בזמן אמת."
)
VIDEO_ELIGIBLE_CATEGORIES: frozenset[str] = frozenset({"rockets", "uav_aircraft"})
_LAST_VIDEO_SENT: dict[str, float] = {}


def reset_video_cooldown() -> None:
    """Clear per-chat video alert cooldown timestamps (tests only)."""
    _LAST_VIDEO_SENT.clear()


def _esc(val: Any, limit: int = 120) -> str:
    return html.escape(str(val or "")[:limit], quote=True)


def is_video_alert_eligible(payload: dict[str, Any], *, enabled: bool = False) -> bool:
    """Return True when a triggered alert should attach the simulated 3D interception MP4."""
    if not enabled:
        return False
    if payload.get("is_pre_alert") or payload.get("is_all_clear"):
        return False
    return str(payload.get("threat_category") or "").strip().lower() in VIDEO_ELIGIBLE_CATEGORIES


def resolve_sim_video_path(settings_obj: Any = None) -> Path | None:
    """Locate the pre-rendered MP4 animation in container assets or local workspace."""
    candidates = [
        str(getattr(settings_obj, "oref_sim_video_path", "") or "").strip(),
        os.getenv("OREF_SIM_VIDEO_PATH", "").strip(),
        "/app/assets/oref_interception_sim.mp4",
        str(Path(__file__).resolve().parents[1] / "assets" / "oref_interception_sim.mp4"),
        str(Path(__file__).resolve().parents[3] / "blender" / "renders" / "oref_interception_sim.mp4"),
    ]
    for raw in candidates:
        if raw and (p := Path(raw)).is_file() and p.stat().st_size > 0:
            return p
    return None


def build_video_alert_caption(
    cities: list[str],
    threat_label_he: str,
    migun_seconds: int | float | None = None,
    *,
    is_drill: bool = False,
    wave_count: int = 1,
) -> str:
    """Build an XSS-safe Telegram HTML caption pairing real alert fields with a clear simulation notice."""
    prefix = "🧪 <b>[תרגיל]</b> " if is_drill else "🚨 "
    cities_txt = ", ".join(_esc(c, 45) for c in (cities or [])[:10]) or "כלל הארץ"
    migun_lbl = format_migun_label_he(int(migun_seconds) if isinstance(migun_seconds, (int, float)) else None)
    wave_line = f"\n• <b>גלים שאוחדו:</b> <code>{int(wave_count)}</code>" if wave_count > 1 else ""
    body = (
        f"{prefix}<b>{_esc(threat_label_he or 'ירי רקטות וטילים', 80)}</b>\n"
        f"• <b>אזורים בהתרעה:</b> {cities_txt}\n"
        f"• <b>זמן הגעה למרחב מוגן:</b> {_esc(migun_lbl, 60)}{wave_line}\n\n"
        f"🎬 <i>{_esc(SIM_VIDEO_DISCLAIMER, 220)}</i>\n"
        f"🛡️ <i>{_esc(SAFETY_DISCLAIMER, 200)}</i>"
    )
    return body[:1024]


async def send_telegram_oref_video(
    chat_id: str,
    settings_obj: Any,
    *,
    cities: list[str] | None = None,
    threat_label_he: str = "ירי רקטות וטילים",
    migun_seconds: int | float | None = None,
    is_drill: bool = False,
    wave_count: int = 1,
    reply_markup: dict[str, Any] | None = None,
    force: bool = False,
    video_path: Path | None = None,
    post_fn: Any | None = None,
) -> dict[str, Any]:
    """Send the simulated 3D interception MP4 to Telegram via sendAnimation with per-chat cooldown."""
    clean_chat = str(chat_id or "").strip()
    cooldown = max(0, int(getattr(settings_obj, "oref_video_cooldown_seconds", 120) or 120))
    now_m = time.monotonic()
    last_ts = _LAST_VIDEO_SENT.get(clean_chat)
    if not force and clean_chat and last_ts is not None and (now_m - last_ts) < cooldown:
        return {"ok": True, "mode": "suppressed_cooldown", "chat_id": mask_chat_id(clean_chat)}

    target = video_path or resolve_sim_video_path(settings_obj)
    if target is None or not target.is_file():
        return {"ok": False, "mode": "missing_video", "error": "oref_sim_video_not_found"}
    mp4_bytes = target.read_bytes()
    caption = build_video_alert_caption(
        list(cities or []), threat_label_he, migun_seconds, is_drill=is_drill, wave_count=wave_count,
    )
    bot_token = str(getattr(settings_obj, "telegram_bot_token", "") or "").strip()
    if not clean_chat or (not bot_token and post_fn is None):
        return {"ok": True, "mode": "dry_run", "bytes": len(mp4_bytes), "caption": caption}

    data: dict[str, str] = {"chat_id": clean_chat, "caption": caption, "parse_mode": "HTML"}
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    files = {"animation": ("oref_interception_sim.mp4", mp4_bytes, "video/mp4")}
    url = f"https://api.telegram.org/bot{bot_token}/sendAnimation"
    try:
        if post_fn is not None:
            resp = await post_fn(url, data=data, files=files)
        else:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(url, data=data, files=files)
        if hasattr(resp, "raise_for_status"):
            resp.raise_for_status()
        _LAST_VIDEO_SENT[clean_chat] = now_m
        return {"ok": True, "mode": "live", "chat_id": mask_chat_id(clean_chat), "bytes": len(mp4_bytes)}
    except Exception as exc:
        logger.warning("Telegram sendAnimation failed for chat=%s: %s", mask_chat_id(clean_chat), type(exc).__name__)
        return {"ok": False, "mode": "live", "chat_id": mask_chat_id(clean_chat), "error": type(exc).__name__}


async def handle_oref_video_command(
    chat_id: str,
    arg: str = "",
    *,
    send_fn: Any | None = None,
    reply_markup: dict[str, Any] | None = None,
    settings_obj: Any = None,
) -> dict[str, Any]:
    """Handle Telegram `/oref video [עיר]` to preview the simulated 3D interception MP4 on demand."""
    from services.notification_service.services.dispatcher import settings as default_settings

    cfg = settings_obj or default_settings
    cities = [c.strip() for c in (arg or "").split(",") if c.strip()] or ["ראשון לציון"]
    res = await send_telegram_oref_video(
        chat_id, cfg, cities=cities, threat_label_he="הדמיית יירוט חץ 3 (בדיקה)",
        migun_seconds=90, is_drill=True, reply_markup=reply_markup, force=True,
    )
    if not res.get("ok") and send_fn is not None:
        await send_fn(chat_id, "⚠️ קובץ האנימציה `oref_interception_sim.mp4` אינו זמין כרגע בשרת.")
    return {"ok": bool(res.get("ok")), "source": "telegram", "type": "oref_video", "status_code": 200 if res.get("ok") else 503, "video": res}


__all__ = [
    "SIM_VIDEO_DISCLAIMER",
    "VIDEO_ELIGIBLE_CATEGORIES",
    "build_video_alert_caption",
    "handle_oref_video_command",
    "is_video_alert_eligible",
    "reset_video_cooldown",
    "resolve_sim_video_path",
    "send_telegram_oref_video",
]
