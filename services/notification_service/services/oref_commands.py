"""Phase 44/45: Telegram `/oref` command handler with XSS-safe HTML cards and inline buttons."""

from __future__ import annotations

import html
import inspect
import logging
import os
from typing import Any
from urllib.parse import quote

import httpx

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.oref_drill import handle_drill_command
from services.notification_service.services.oref_profiles import handle_profile_command
from services.notification_service.services.oref_stats import handle_stats_command
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)
from shared.oref_migun_data import format_migun_label_he
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, mask_chat_id

logger = logging.getLogger(__name__)
OREF_COMMANDS: frozenset[str] = frozenset({"/oref"})
OREF_HELP_LINE = (
    "- `/oref [status | active | map | history | news | cities | add <עיר> | remove <עיר> | "
    "stats | profile | test <עיר> | policy | kit | intel | family | continuity | federate | state | drill | route]` — התראות פיקוד העורף ומוכנות"
)
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})


def _esc(val: Any, limit: int = 120) -> str: return html.escape(str(val or "")[:limit], quote=True)  # noqa: E704
def _oref_base_url() -> str: return os.getenv("OREF_ALERTS_SERVICE_URL", "http://oref-alerts-service:8017").strip().rstrip("/")  # noqa: E704


def _build_oref_markup() -> dict[str, Any]:
    return {"inline_keyboard": [
        [{"text": "🔄 רענן", "callback_data": "oref_cmd:status"}, {"text": "🚨 פעילות", "callback_data": "oref_cmd:active"}, {"text": "🗺️ מפה", "callback_data": "oref_cmd:map"}],
        [{"text": "📜 היסטוריה", "callback_data": "oref_cmd:history"}, {"text": "📊 סטטיסטיקה", "callback_data": "oref_cmd:stats"}, {"text": "👤 פרופילים", "callback_data": "oref_prof:list"}],
        [{"text": "🏠 מקלט קרוב", "callback_data": "oref_shelter:"}, {"text": "📍 יישובים", "callback_data": "oref_cmd:cities"}, {"text": "🧪 בדיקה", "callback_data": "oref_cmd:test"}],
        [{"text": "📰 חדשות פיקוד העורף", "callback_data": "oref_cmd:news"}, {"text": "🎬 סרטון הדמיה", "callback_data": "oref_cmd:video"}],
    ]}


def format_oref_html_card(sub: str, data: dict[str, Any]) -> str:
    """Render an XSS-safe Telegram HTML card for `/oref`."""
    state = _esc(data.get("poller_state") or "unknown", 24)
    mode = _esc(data.get("mode") or "offline_fallback", 24)
    icon = "🟢" if state in ("running", "offline_fallback") else "🔴"
    lines = [f"🚨 <b>פיקוד העורף — {icon} {_esc(sub, 20)}</b>"]
    if sub == "status":
        cities = ", ".join(_esc(c, 40) for c in (data.get("target_cities") or ["*"])[:12])
        lines.extend([
            f"• <b>מצב דוגם:</b> <code>{state}</code> · <code>{mode}</code>",
            f"• <b>דגימה חיה:</b> <code>{'כן' if data.get('live_enabled') else 'לא'}</code> · <b>פעילות:</b> <code>{int(data.get('active_count') or 0)}</code>",
            f"• <b>מטמון סינון כפילויות:</b> <code>{int(data.get('dedup_cache_size') or 0)}</code>",
            f"• <b>יישובים מנויים:</b> {cities}",
        ])
        if data.get("last_poll_at"):
            lines.append(f"• <b>דגימה אחרונה:</b> <code>{_esc(data['last_poll_at'], 32)}</code>")
        if data.get("last_error_code"):
            lines.append(f"• <b>שגיאה אחרונה:</b> <code>{_esc(data['last_error_code'], 40)}</code>")
    elif sub in ("active", "history"):
        alerts = [a for a in (data.get("alerts") or []) if isinstance(a, dict)][:5]
        if not alerts:
            lines.append("• ✅ אין התראות להצגה כרגע.")
        for alert in alerts:
            cities = ", ".join(_esc(c, 40) for c in (alert.get("cities") or [])[:10]) or "כלל הארץ"
            t_lbl = alert.get("threat_label_he")
            prefix = f"[{_esc(t_lbl, 30)}] " if t_lbl else ""
            lines.append(f"• {prefix}<b>{_esc(alert.get('title') or 'צבע אדום', 80)}</b>\n  יישובים: {cities}")
            if alert.get("migun_seconds") is not None:
                lines.append(f"  זמן מיגון: {_esc(format_migun_label_he(int(alert['migun_seconds'])), 32)}")
            if alert.get("alert_date"):
                lines.append(f"  <code>{_esc(alert['alert_date'], 32)}</code>")
    elif sub in ("cities", "add", "remove"):
        subs = [_esc(c, 60) for c in (data.get("subscriptions") or ["*"])]
        lines.append("• <b>יישובים מנויים:</b> " + ", ".join(subs))
    elif sub == "test":
        lines.append("• 🧪 תרגיל בדיקת מערכת — <b>לא אזעקת אמת</b>.")
    lines.append(f"\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 220)}</i>")
    return "\n".join(lines)


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed delivering /oref HTML card to chat=%s", mask_chat_id(chat_id))
        return
    try:
        params = inspect.signature(send_fn).parameters
        any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)}
        await send_fn(chat_id, text, **kw)
    except Exception:
        logger.warning("Custom send_fn failed for /oref response")


async def handle_oref_command(
    chat_id: str, raw_args: str, *, user_role: str = "viewer", tenant_id: str = "default",
    send_fn: Any | None = None, transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/oref [status|active|map|history|cities|add|remove|stats|profile|test]`."""
    parts = (raw_args or "").strip().split(maxsplit=1)
    sub = parts[0].lower() if parts else "status"
    arg = parts[1].strip() if len(parts) > 1 else ""
    markup = _build_oref_markup()
    base = _oref_base_url()

    if sub == "test": return await handle_drill_command(chat_id, arg, user_role=user_role, send_fn=send_fn, reply_markup=markup, base_url=base, transport=transport)  # noqa: E701
    if sub == "stats": return await handle_stats_command(chat_id, arg, send_fn=send_fn, reply_markup=markup, base_url=base, transport=transport)  # noqa: E701
    if sub in ("profile", "profiles"): return await handle_profile_command(chat_id, arg, user_role=user_role, tenant_id=tenant_id, send_fn=send_fn, base_url=base, transport=transport)  # noqa: E701
    from services.notification_service.services import oref_v3_commands as _v3
    from services.notification_service.services import oref_v4a_commands as _v4a
    from services.notification_service.services import oref_v4b_commands as _v4b
    from services.notification_service.services import oref_v5_commands as _v5
    if sub in _v3.V3_SUBCOMMANDS: return await _v3.handle_oref_v3_command(chat_id, sub, arg, user_role=user_role, tenant_id=tenant_id, base_url=base, send_fn=send_fn, reply_markup=markup, transport=transport)  # noqa: E701
    if sub in _v4a.V4A_SUBCOMMANDS: return await _v4a.handle_oref_v4a_command(chat_id, sub, arg, user_role=user_role, tenant_id=tenant_id, send_fn=send_fn, reply_markup=markup)  # noqa: E701
    if sub in ("video", "sim"):
        from services.notification_service.services.oref_video_alert import (
            handle_oref_video_command,
        )
        return await handle_oref_video_command(chat_id, arg, send_fn=send_fn, reply_markup=markup)
    if sub == "news":
        from services.notification_service.services.oref_news import handle_oref_news_command
        return await handle_oref_news_command(chat_id, arg, user_role=user_role, send_fn=send_fn, reply_markup=markup, transport=transport)
    if sub in _v4b.V4B_SUBCOMMANDS: return await _v4b.handle_oref_v4b_command(chat_id, sub, arg, user_role=user_role, tenant_id=tenant_id, send_fn=send_fn, reply_markup=markup)  # noqa: E701
    if sub in _v5.V5_SUBCOMMANDS: return await _v5.handle_oref_v5_command(chat_id, sub, arg, user_role=user_role, tenant_id=tenant_id, send_fn=send_fn, reply_markup=markup)  # noqa: E701

    role = (user_role or "viewer").strip().lower()
    if sub in ("add", "remove"):
        if role not in _WRITE_ROLES:
            await _send_html(chat_id, "⛔ <b>אין הרשאה:</b> עדכון יישובים מנויים דורש תפקיד <code>operator</code> או <code>admin</code>.", send_fn=send_fn)
            return {"ok": False, "source": "telegram", "type": "oref_forbidden", "status_code": 403}
        if not arg:
            await _send_html(chat_id, f"⚠️ <b>שימוש:</b> <code>/oref {sub} &lt;שם יישוב או *&gt;</code>", send_fn=send_fn)
            return {"ok": False, "source": "telegram", "type": "oref_missing_city", "status_code": 400}

    try:
        async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
            if sub == "status":
                resp = await client.get(f"{base}/api/v1/oref/status")
            elif sub == "active":
                resp = await client.get(f"{base}/api/v1/oref/active")
            elif sub == "map":
                r_act = await client.get(f"{base}/api/v1/oref/active")
                r_sub = await client.get(f"{base}/api/v1/oref/subscriptions")
                r_act.raise_for_status()
                r_sub.raise_for_status()
                act_data, sub_data = r_act.json(), r_sub.json()
                alerts = [a for a in (act_data.get("alerts") or []) if isinstance(a, dict)]
                alert_cities = [c for a in alerts for c in (a.get("cities") or [])]
                sub_cities = list(sub_data.get("subscriptions") or ["*"])
                first_cat = alerts[0].get("threat_category") if alerts else None
                from services.notification_service.services.dispatcher import settings
                from services.notification_service.services.oref_map import (
                    render_oref_map_png,
                    send_telegram_oref_map,
                )

                cap = (
                    f"🗺️ <b>מפת אזורי התרעה — פיקוד העורף</b>\n"
                    f"• מצב: <code>{_esc(act_data.get('mode') or 'live', 16)}</code> · התראות פעילות: <b>{len(alert_cities)}</b>\n"
                    f"• מנויים: {', '.join(_esc(c, 32) for c in sub_cities[:8])}"
                )
                if transport is None and (send_fn is None or send_fn is _telegram_send_safe):
                    mres = await send_telegram_oref_map(chat_id, settings, alert_cities=alert_cities, subscribed_cities=sub_cities, caption=cap, reply_markup=markup, mode=str(act_data.get("mode") or "LIVE"), threat_category=first_cat)
                else:
                    mres = {"ok": True, "mode": "dry_run", "bytes": len(render_oref_map_png(alert_cities=alert_cities, subscribed_cities=sub_cities, threat_category=first_cat))}
                    await _send_html(chat_id, cap, send_fn=send_fn, reply_markup=markup)
                return {"ok": bool(mres.get("ok")), "source": "telegram", "type": "oref_map", "status_code": 200, "map": mres}
            elif sub == "history":
                resp = await client.get(f"{base}/api/v1/oref/history", params={"limit": 5})
            elif sub == "cities":
                resp = await client.get(f"{base}/api/v1/oref/subscriptions")
            elif sub == "add":
                resp = await client.post(f"{base}/api/v1/oref/subscriptions", json={"city": arg})
            elif sub == "remove":
                resp = await client.delete(f"{base}/api/v1/oref/subscriptions/{quote(arg, safe='')}")
            else:
                await _send_html(chat_id, f"ℹ️ <b>שימוש:</b>\n{_esc(OREF_HELP_LINE, 200)}", send_fn=send_fn, reply_markup=markup)
                return {"ok": False, "source": "telegram", "type": "oref_unknown", "status_code": 400}
            resp.raise_for_status()
            payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        await _send_html(chat_id, f"⚠️ שירות <code>oref-alerts-service</code> אינו זמין כרגע: <code>{_esc(exc, 160)}</code>", send_fn=send_fn)
        return {"ok": False, "source": "telegram", "type": "oref_error", "status_code": 503}

    await _send_html(chat_id, format_oref_html_card(sub, payload), send_fn=send_fn, reply_markup=markup)
    return {"ok": True, "source": "telegram", "type": f"oref_{sub}", "status_code": 200, "data": payload}


__all__ = ["OREF_COMMANDS", "OREF_HELP_LINE", "format_oref_html_card", "handle_oref_command"]
