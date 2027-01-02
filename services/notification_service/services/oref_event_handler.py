"""Kafka event consumer handler for Phase 45 Pikud HaOref Alerts v2 topics."""

from __future__ import annotations

import html
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from services.notification_service.services.oref_ha_webhook import dispatch_oref_ha_webhook
from services.notification_service.services.oref_shelter_macro import (
    execute_shelter_routine,
    is_shelter_macro_eligible,
    restore_shelter_routine,
)
from shared.events_topics_phase45_oref import (
    TOPIC_OREF_ALERT_CLEARED,
    TOPIC_OREF_ALERT_TRIGGERED,
    TOPIC_OREF_POLLER_DEGRADED,
)
from shared.oref_migun_data import format_migun_label_he
from shared.schemas_phase45_oref import (
    DEFAULT_QUIET_OVERRIDE_CATEGORIES,
    SAFETY_DISCLAIMER,
    THREAT_CATEGORY_MAP,
    classify_threat_category,
    mask_chat_id,
)

logger = logging.getLogger(__name__)
AsyncFn = Callable[..., Awaitable[Any]]
_CAT_BY_NAME: dict[str, str] = {meta[0]: code for code, meta in THREAT_CATEGORY_MAP.items()}


def _esc(val: Any, limit: int = 160) -> str: return html.escape(str(val or "")[:limit], quote=True)  # noqa: E704
def _classify_payload(payload: dict[str, Any]) -> dict[str, Any]:
    raw_cat = payload.get("cat")
    if raw_cat not in (None, ""): return classify_threat_category(raw_cat)  # noqa: E701
    return classify_threat_category(_CAT_BY_NAME.get(tc_name := str(payload.get("threat_category") or "").strip(), tc_name))
def _extract_envelope(event: Any) -> tuple[dict[str, Any], str, str]:
    if isinstance(event, dict):
        inner = event.get("payload") if isinstance(event.get("payload"), dict) else event
        return dict(inner), str(event.get("event_id") or ""), str(event.get("occurred_at") or "")
    p = getattr(event, "payload", None)
    return (dict(p) if isinstance(p, dict) else {}), str(getattr(event, "event_id", "") or ""), str(getattr(event, "occurred_at", "") or "")


def is_in_quiet_hours(profile: dict[str, Any], now_utc: datetime | None = None) -> bool:
    """Evaluate whether a profile's quiet_hours window is active in its configured timezone."""
    qh = profile.get("quiet_hours") if isinstance(profile.get("quiet_hours"), dict) else {}
    if not qh.get("enabled"):
        return False
    try:
        sh, sm = (int(x) for x in str(qh.get("start") or "23:00").split(":", 1))
        eh, em = (int(x) for x in str(qh.get("end") or "07:00").split(":", 1))
    except ValueError:
        return False
    try:
        tz: Any = ZoneInfo(str(qh.get("timezone") or "Asia/Jerusalem"))
    except Exception:
        tz = timezone(timedelta(hours=2))
    local_now = (now_utc or datetime.now(UTC)).astimezone(tz)
    cur_m, start_m, end_m = local_now.hour * 60 + local_now.minute, sh * 60 + sm, eh * 60 + em
    return (cur_m >= start_m or cur_m < end_m) if start_m > end_m else (start_m <= cur_m < end_m)


def filter_profiles_for_event(
    profiles: list[dict[str, Any]], cities: list[str], threat_category: str, *, now_utc: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split matching enabled profiles into (deliverable, suppressed_by_quiet_hours)."""
    deliverable, suppressed = [], []
    alert_low = [str(c).strip().lower() for c in cities if str(c).strip()]
    for prof in profiles:
        if not isinstance(prof, dict) or not prof.get("enabled", True):
            continue
        p_cities = [str(c).strip() for c in (prof.get("cities") or []) if str(c).strip()]
        if not p_cities or not ("*" in p_cities or any(pc.lower() in ac or ac in pc.lower() for pc in p_cities for ac in alert_low)):
            continue
        overrides = set(prof.get("quiet_override_categories") or DEFAULT_QUIET_OVERRIDE_CATEGORIES)
        if is_in_quiet_hours(prof, now_utc=now_utc) and threat_category not in overrides:
            suppressed.append({**prof, "suppressed_by_quiet_hours": True})
        else:
            deliverable.append(prof)
    return deliverable, suppressed


def _format_card(topic: str, payload: dict[str, Any], info: dict[str, Any]) -> str:
    disc = f"\n\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 220)}</i>"
    cities = ", ".join(_esc(c, 50) for c in (payload.get("cities") or payload.get("merged_cities") or [])[:12]) or "כלל הארץ"
    if topic == TOPIC_OREF_POLLER_DEGRADED:
        dur = int(float(payload.get("degraded_duration_seconds") or 0))
        if payload.get("recovered"):
            return f"🟢 <b>דוגם פיקוד העורף התאושש</b>\n• <b>משך שיבוש:</b> <code>{dur}s</code>{disc}"
        err = _esc(payload.get("error_code") or "OREF_UPSTREAM_UNAVAILABLE", 48)
        cd = int(float(payload.get("cooldown_seconds") or 900))
        return f"🔴 <b>דוגם פיקוד העורף במצב degraded</b>\n• <b>משך:</b> <code>{dur}s</code> · <b>קוד:</b> <code>{err}</code> · <b>cooldown:</b> <code>{cd}s</code>{disc}"
    prefix = "🧪 <b>[תרגיל]</b> " if payload.get("is_drill") else ("✅ " if topic == TOPIC_OREF_ALERT_CLEARED else "🚨 ")
    if topic == TOPIC_OREF_ALERT_CLEARED:
        return f"{prefix}<b>סיום אירוע — חזרה לשגרה</b>\n• <b>יישובים:</b> {cities}{disc}"
    migun_raw = payload.get("migun_seconds")
    migun_lbl = format_migun_label_he(int(migun_raw) if isinstance(migun_raw, (int, float)) else None)
    waves = int(payload.get("wave_count") or 1)
    wave_line = f"\n• <b>גלים שאוחדו:</b> <code>{waves}</code>" if waves > 1 else ""
    return f"{prefix}<b>{_esc(payload.get('threat_label_he') or info['threat_label_he'], 80)}</b>\n• <b>יישובים:</b> {cities}\n• <b>זמן הגעה למרחב מוגן:</b> {_esc(migun_lbl, 60)}{wave_line}{disc}"


def _try_import_countdown(name: str) -> Any | None:
    try:
        from services.notification_service.services import oref_countdown
        return getattr(oref_countdown, name, None)
    except Exception: return None  # noqa: E701


async def _run_nonblocking(label: str, coro: Awaitable[Any]) -> Any:
    try:
        return await coro
    except Exception as exc:
        logger.warning("Oref side-effect '%s' failed: %s", label, type(exc).__name__)
        return {"ok": False, "error": type(exc).__name__}


async def handle_oref_event(
    topic: str, event: Any, *, dispatcher: Any | None = None, settings_obj: Any | None = None,
    profiles: list[dict[str, Any]] | None = None, webhook_fn: AsyncFn | None = None,
    shelter_fn: AsyncFn | None = None, countdown_start_fn: AsyncFn | None = None,
    countdown_cancel_fn: AsyncFn | None = None, map_fn: AsyncFn | None = None,
    video_fn: AsyncFn | None = None, now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Process oref.alert.triggered, oref.alert.cleared, and oref.poller.degraded events."""
    from services.notification_service.services.dispatcher import settings as default_settings

    cfg = settings_obj or default_settings
    payload, event_id, occurred_at = _extract_envelope(event)
    cities = [str(c) for c in (payload.get("cities") or payload.get("merged_cities") or [])]
    info = _classify_payload(payload)
    threat_cat = str(payload.get("threat_category") or info["threat_category"])
    is_pre, is_clr = bool(payload.get("is_pre_alert", info["is_pre_alert"])), bool(payload.get("is_all_clear", info["is_all_clear"]))
    result: dict[str, Any] = {"ok": True, "topic": topic, "event_id": event_id, "dispatched": 0, "suppressed": 0}
    wh_call = webhook_fn or dispatch_oref_ha_webhook
    wh_on = bool(getattr(cfg, "oref_webhook_enabled", False)) or webhook_fn is not None

    if topic == TOPIC_OREF_POLLER_DEGRADED:
        if dispatcher is not None:
            await dispatcher.dispatch(text=_format_card(topic, payload, info), event_type=topic, title="Oref Poller Status", channels=["telegram"])
            result["dispatched"] = 1
        result["recovered"] = bool(payload.get("recovered", False))
        return result
    if topic == TOPIC_OREF_ALERT_CLEARED:
        cancel_fn = countdown_cancel_fn or _try_import_countdown("cancel_countdown")
        chat_target = str(payload.get("chat_id") or getattr(cfg, "telegram_chat_id", ""))
        if cancel_fn is not None and chat_target:
            result["countdown_cancel"] = await _run_nonblocking("countdown_cancel", cancel_fn(chat_id=chat_target, reason="all_clear"))
        if dispatcher is not None:
            await dispatcher.dispatch(text=_format_card(topic, payload, info), event_type=topic, title="Oref All Clear", channels=["telegram"])
            result["dispatched"] = 1
        if wh_on:
            result["webhook"] = await _run_nonblocking("webhook", wh_call(topic, payload, event_id=event_id, occurred_at=occurred_at))
        if bool(getattr(cfg, "oref_shelter_macro_enabled", False)):
            result["shelter_restore"] = await _run_nonblocking("shelter_restore", restore_shelter_routine())
        return result
    if topic != TOPIC_OREF_ALERT_TRIGGERED:
        return {"ok": False, "topic": topic, "error": "unhandled_oref_topic"}

    deliverable, suppressed = filter_profiles_for_event(profiles or [], cities, threat_cat, now_utc=now_utc) if profiles is not None else ([], [])
    result["suppressed"] = len(suppressed)
    for prof in suppressed:
        logger.info("Suppressed Oref %s alert by quiet hours for chat=%s", threat_cat, mask_chat_id(prof.get("chat_id")))
    should_notify = (profiles is None) or bool(deliverable)
    if should_notify and dispatcher is not None:
        await dispatcher.dispatch(text=_format_card(topic, payload, info), event_type=topic, title="Oref Alert", channels=["telegram"])
        result["dispatched"] = len(deliverable) if profiles is not None else 1
    if should_notify and not is_pre and not is_clr:
        start_fn = countdown_start_fn or _try_import_countdown("start_countdown")
        target_chat = str(deliverable[0].get("chat_id") if deliverable else getattr(cfg, "telegram_chat_id", ""))
        if start_fn is not None and target_chat:
            result["countdown"] = await _run_nonblocking("countdown_start", start_fn(chat_id=target_chat, cities=cities, threat_label_he=info["threat_label_he"], migun_seconds=payload.get("migun_seconds")))
        if map_fn is not None:
            result["map"] = await _run_nonblocking("map", map_fn(cities=cities, threat_category=threat_cat, color=info["map_color_hex"]))
        enriched = {**payload, "threat_category": threat_cat, "severity": payload.get("severity") or info["severity"], "is_pre_alert": is_pre, "is_all_clear": is_clr}
        from services.notification_service.services.oref_video_alert import (
            is_video_alert_eligible,
            send_telegram_oref_video,
        )
        if target_chat and is_video_alert_eligible(enriched, enabled=bool(getattr(cfg, "oref_video_alerts_enabled", False)) or video_fn is not None):
            v_call = video_fn or send_telegram_oref_video
            result["video"] = await _run_nonblocking("video", v_call(target_chat, cfg, cities=cities, threat_label_he=info["threat_label_he"], migun_seconds=payload.get("migun_seconds"), is_drill=bool(payload.get("is_drill")), wave_count=int(payload.get("wave_count") or 1)))
        if is_shelter_macro_eligible(enriched, enabled=bool(getattr(cfg, "oref_shelter_macro_enabled", False))):
            result["shelter_macro"] = await _run_nonblocking("shelter_macro", (shelter_fn or execute_shelter_routine)(cities=cities, threat_category=threat_cat, is_drill=bool(payload.get("is_drill"))))
    if should_notify and wh_on:
        result["webhook"] = await _run_nonblocking("webhook", wh_call(topic, payload, event_id=event_id, occurred_at=occurred_at))
    return result


__all__ = ["filter_profiles_for_event", "handle_oref_event", "is_in_quiet_hours"]
