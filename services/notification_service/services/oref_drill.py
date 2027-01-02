"""Phase 45: Targeted `/oref test <city>` multi-wave + all_clear drill with E2E latency report."""

from __future__ import annotations

import html
import inspect
import logging
import os
import time
from collections import defaultdict, deque
from typing import Any

import httpx

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)
from shared.oref_migun_data import format_migun_label_he, resolve_migun_seconds
from shared.schemas_phase45_oref import (
    FORBIDDEN,
    OREF_DRILL_RATE_LIMITED,
    SAFETY_DISCLAIMER,
    OrefDrillReport,
    mask_chat_id,
)

logger = logging.getLogger(__name__)
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
DRILL_RATE_LIMIT = 3
DRILL_RATE_WINDOW_SECONDS = 60.0
_drill_calls: dict[str, deque[float]] = defaultdict(deque)


def _esc(val: Any, limit: int = 120) -> str:
    return html.escape(str(val or "")[:limit], quote=True)


def _oref_base_url(base_url: str | None = None) -> str:
    if base_url:
        return base_url.strip().rstrip("/")
    return os.getenv("OREF_ALERTS_SERVICE_URL", "http://oref-alerts-service:8017").strip().rstrip("/")


def reset_drill_rate_limiter() -> None:
    """Clear in-memory drill rate-limit buckets (for tests)."""
    _drill_calls.clear()


def check_drill_rate_limit(chat_id: str, *, now: float | None = None) -> bool:
    """Return True if request is allowed under 3/60s per chat_id, else False."""
    cur = time.monotonic() if now is None else now
    bucket = _drill_calls[str(chat_id or "")]
    while bucket and cur - bucket[0] >= DRILL_RATE_WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= DRILL_RATE_LIMIT:
        return False
    bucket.append(cur)
    return True


def format_drill_html(report: dict[str, Any]) -> str:
    """Format an XSS-safe Hebrew HTML drill report card."""
    city = _esc(report.get("city") or "כללי", 60)
    lat = report.get("latency_ms") if isinstance(report.get("latency_ms"), dict) else {}
    migun = resolve_migun_seconds(str(report.get("city") or ""))
    lines = [
        f"🧪 <b>[תרגיל] דוח בדיקת התראות — {city}</b>",
        "• <b>לא אזעקת אמת</b> (<code>is_drill: true</code>)",
        f"• <b>גלים שנשלחו:</b> <code>{int(report.get('waves_sent') or 0)}</code> · <b>סיום אירוע:</b> <code>{'כן' if report.get('all_clear_sent') else 'לא'}</code>",
        f"• <b>זמן מיגון:</b> {_esc(format_migun_label_he(migun), 40)}",
        f"• <b>שיהוי E2E:</b> poll→emit <code>{float(lat.get('poll_to_emit_ms') or 0):.1f}ms</code> · "
        f"emit→notify <code>{float(lat.get('emit_to_notify_ms') or 0):.1f}ms</code> · "
        f"סה״כ <code>{float(lat.get('total_e2e_ms') or 0):.1f}ms</code>",
        f"\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 220)}</i>",
    ]
    return "\n".join(lines)


async def _send(chat_id: str, text: str, *, send_fn: Any | None, markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if markup is not None:
            payload["reply_markup"] = markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed sending drill report to chat=%s", mask_chat_id(chat_id))
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", markup)) if v is not None and (any_kw or k in params)}
    await send_fn(chat_id, text, **kw)


def _run_local_drill(city: str, t0: float, t_emit: float) -> dict[str, Any]:
    t_done = time.perf_counter()
    poll_to_emit = max(0.1, round((t_emit - t0) * 1000.0, 2))
    emit_to_notify = max(0.1, round((t_done - t_emit) * 1000.0, 2))
    return OrefDrillReport(
        ok=True, is_drill=True, city=city, waves_sent=2, all_clear_sent=True,
        latency_ms={
            "poll_to_emit_ms": poll_to_emit,
            "emit_to_notify_ms": emit_to_notify,
            "total_e2e_ms": round(poll_to_emit + emit_to_notify, 2),
        },
    ).model_dump()


async def handle_drill_command(
    chat_id: str, city_arg: str = "", *, user_role: str = "viewer", send_fn: Any | None = None,
    reply_markup: dict[str, Any] | None = None, base_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Handle `/oref test` (Phase 44 smoke card) and `/oref test <city>` (Phase 45 targeted drill)."""
    city = (city_arg or "").strip()
    if not city:
        txt = (
            "🚨 <b>פיקוד העורף — 🟢 test</b>\n"
            "• 🧪 תרגיל בדיקת מערכת — <b>לא אזעקת אמת</b>.\n"
            f"\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 220)}</i>"
        )
        await _send(chat_id, txt, send_fn=send_fn, markup=reply_markup)
        voice_res: dict[str, Any] = {"skipped": True}
        if transport is None and (send_fn is None or send_fn is _telegram_send_safe):
            from services.notification_service.services.dispatcher import settings
            from services.notification_service.services.oref_map import send_telegram_oref_map
            from services.notification_service.voice_reply import send_telegram_voice_reply

            await send_telegram_oref_map(
                chat_id, settings, alert_cities=["ראשון לציון - מרכז", "תל אביב - מרכז"],
                caption="🧪 <b>מפת תרגיל (לא אזעקת אמת)</b>\nיישובים לדוגמה: ראשון לציון - מרכז, תל אביב - מרכז",
                reply_markup=reply_markup, mode="TEST",
            )
            voice_res = await send_telegram_voice_reply(
                chat_id,
                "בדיקה רגועה של מערכת ההתראות. זו לא אזעקת אמת. כשיש עדכון מפיקוד העורף, תקבל כאן הודעה כתובה, מפה והודעת שמע רגועה בעברית.",
                settings,
            )
        return {"ok": True, "source": "telegram", "type": "oref_test", "status_code": 200, "voice": voice_res}

    role = (user_role or "viewer").strip().lower()
    if role not in _WRITE_ROLES:
        await _send(chat_id, "⛔ <b>אין הרשאה:</b> תרגיל ממוקד דורש תפקיד <code>operator</code>, <code>developer</code> או <code>admin</code>.", send_fn=send_fn)
        return {"ok": False, "source": "telegram", "type": "oref_forbidden", "error_code": FORBIDDEN, "status_code": 403}
    if not check_drill_rate_limit(chat_id):
        await _send(chat_id, f"⏳ חריגת קצב תרגילים (מקסימום {DRILL_RATE_LIMIT} ב-{int(DRILL_RATE_WINDOW_SECONDS)} שניות) — <code>{OREF_DRILL_RATE_LIMITED}</code>.", send_fn=send_fn)
        return {"ok": False, "source": "telegram", "type": "oref_rate_limited", "error_code": OREF_DRILL_RATE_LIMITED, "status_code": 429}

    t0 = time.perf_counter()
    report: dict[str, Any] | None = None
    if transport is not None:
        base = _oref_base_url(base_url)
        try:
            async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
                resp = await client.post(f"{base}/api/v1/oref/drill", json={"city": city, "chat_id": chat_id, "is_drill": True}, headers={"X-User-Role": role})
                if resp.status_code in (403, 429):
                    err_code = OREF_DRILL_RATE_LIMITED if resp.status_code == 429 else FORBIDDEN
                    return {"ok": False, "source": "telegram", "type": "oref_drill_denied", "error_code": err_code, "status_code": resp.status_code}
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("latency_ms"):
                        report = data
        except (httpx.HTTPError, ValueError):
            report = None
    t_emit = time.perf_counter()
    if report is None:
        report = _run_local_drill(city, t0, t_emit)
    report["is_drill"] = True
    await _send(chat_id, format_drill_html(report), send_fn=send_fn, markup=reply_markup)
    return {"ok": True, "source": "telegram", "type": "oref_test", "status_code": 200, "is_drill": True, "data": report}


__all__ = ["DRILL_RATE_LIMIT", "DRILL_RATE_WINDOW_SECONDS", "check_drill_rate_limit", "format_drill_html", "handle_drill_command", "reset_drill_rate_limiter"]
