"""Phase 47 Telegram `/oref` v3 subcommands: shelter, checkin, geo, corridor, playbook."""

from __future__ import annotations

import html
import inspect
import os
from typing import Any

import httpx

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)
from shared.oref_playbooks_data import OFFICIAL_OREF_PORTAL_URL, get_playbook
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, mask_chat_id

_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
V3_SUBCOMMANDS: frozenset[str] = frozenset({"shelter", "checkin", "geo", "corridor", "playbook"})


def _esc(val: Any, limit: int = 120) -> str:
    return html.escape(str(val or "")[:limit], quote=True)


def _lifeops_url() -> str:
    return os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "http://israel-lifeops-service:8016").strip().rstrip("/")


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload)
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)}
    await send_fn(chat_id, text, **kw)


def _build_nav_links(lat: float, lng: float) -> tuple[str, str]:
    gmaps = f"https://www.google.com/maps/dir/?api=1&destination={lat:.5f},{lng:.5f}"
    waze = f"https://waze.com/ul?ll={lat:.5f},{lng:.5f}&navigate=yes"
    return gmaps, waze


def format_shelters_html(data: dict[str, Any], city: str) -> str:
    items = [s for s in (data.get("shelters") or []) if isinstance(s, dict)][:3]
    lines = [f"🏠 <b>מקלטים ציבוריים סמוכים — {_esc(city or 'ישראל', 40)}</b>"]
    if not items:
        lines.append(f"• לא נמצאו מקלטים זמינים. עקבו אחר <a href=\"{OFFICIAL_OREF_PORTAL_URL}\">פורטל פיקוד העורף</a>.")
    for s in items:
        dist = f" ({int(s['distance_m'])} מ')" if isinstance(s.get("distance_m"), (int, float)) else ""
        acc = " · ♿ נגיש" if s.get("accessible") else ""
        lines.append(f"• <b>{_esc(s.get('name'), 60)}</b>{_esc(dist)}{acc}\n  {_esc(s.get('address'), 80)}")
        if isinstance(s.get("lat"), (int, float)) and isinstance(s.get("lng"), (int, float)):
            gmaps, waze = _build_nav_links(float(s["lat"]), float(s["lng"]))
            lines.append(f"  <a href=\"{gmaps}\">Google Maps</a> · <a href=\"{waze}\">Waze</a>")
    lines.append(f"\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 180)}</i>")
    return "\n".join(lines)


def build_checkin_markup(session_id: str) -> dict[str, Any]:
    return {"inline_keyboard": [[
        {"text": "✅ אני בטוח", "callback_data": f"oref_chk:{session_id}:safe"},
        {"text": "🏠 אני בממ\"ד", "callback_data": f"oref_chk:{session_id}:in_shelter"},
        {"text": "🆘 זקוק לעזרה", "callback_data": f"oref_chk:{session_id}:need_help"},
    ]]}


async def handle_oref_v3_command(
    chat_id: str, sub: str, arg: str, *, user_role: str = "viewer", tenant_id: str = "default",
    base_url: str = "", send_fn: Any | None = None, reply_markup: dict[str, Any] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Handle `/oref shelter|checkin|geo|corridor|playbook` commands."""
    role = (user_role or "viewer").strip().lower()
    base = (base_url or os.getenv("OREF_ALERTS_SERVICE_URL", "http://oref-alerts-service:8017")).strip().rstrip("/")

    if sub == "playbook":
        card = get_playbook(arg or "rockets")
        steps = "\n".join(f"• {_esc(st, 160)}" for st in card["steps_he"])
        text = f"📘 <b>הנחיות התגוננות — {_esc(card['title_he'], 60)}</b>\n{steps}\n• <a href=\"{OFFICIAL_OREF_PORTAL_URL}\">פורטל פיקוד העורף</a>\n\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 180)}</i>"
        await _send_html(chat_id, text, send_fn=send_fn, reply_markup=reply_markup)
        return {"ok": True, "source": "telegram", "type": "oref_playbook", "status_code": 200, "data": card}

    if sub == "shelter":
        city = arg.strip() or "תל אביב"
        try:
            async with httpx.AsyncClient(timeout=4.0, transport=transport) as client:
                resp = await client.get(f"{_lifeops_url()}/api/v1/lifeops/shelters", params={"city": city, "limit": 3})
                resp.raise_for_status()
                data = resp.json()
        except (httpx.HTTPError, ValueError):
            msg = f"⚠️ שירות המקלטים אינו זמין כרגע. פנו ל-<a href=\"{OFFICIAL_OREF_PORTAL_URL}\">פורטל פיקוד העורף</a>.\n\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 180)}</i>"
            await _send_html(chat_id, msg, send_fn=send_fn, reply_markup=reply_markup)
            return {"ok": False, "source": "telegram", "type": "oref_shelter_unavailable", "status_code": 503}
        await _send_html(chat_id, format_shelters_html(data, city), send_fn=send_fn, reply_markup=reply_markup)
        return {"ok": True, "source": "telegram", "type": "oref_shelter", "status_code": 200, "data": data}

    if sub == "corridor":
        try:
            async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
                resp = await client.get(f"{base}/api/v1/oref/corridor", params={"cities": arg, "include_airport": True})
                resp.raise_for_status()
                data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            await _send_html(chat_id, f"⚠️ בדיקת מסדרון נכשלה: <code>{_esc(exc, 120)}</code>", send_fn=send_fn)
            return {"ok": False, "source": "telegram", "type": "oref_corridor_error", "status_code": 503}
        text = (
            f"🚗 <b>בדיקת מסדרון נסיעה ונתב\"ג</b>\n"
            f"• <b>סיכון:</b> <code>{_esc(data.get('corridor_risk'), 16)}</code> · <b>נתב\"ג:</b> <code>{_esc(data.get('airport_status'), 16)}</code>\n"
            f"• {_esc(data.get('guidance_he'), 200)}\n\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 180)}</i>"
        )
        await _send_html(chat_id, text, send_fn=send_fn, reply_markup=reply_markup)
        return {"ok": True, "source": "telegram", "type": "oref_corridor", "status_code": 200, "data": data}

    if role not in _WRITE_ROLES:
        await _send_html(chat_id, "⛔ <b>אין הרשאה:</b> פעולה זו דורשת תפקיד <code>operator</code> או <code>admin</code>.", send_fn=send_fn)
        return {"ok": False, "source": "telegram", "type": f"oref_{sub}_forbidden", "status_code": 403}

    headers = {"X-Tenant-ID": tenant_id, "X-User-Role": role}
    try:
        async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
            if sub == "checkin":
                resp = await client.post(f"{base}/api/v1/oref/checkins", json={"chat_id": chat_id, "expected_participants": 4}, headers=headers)
                resp.raise_for_status()
                data = resp.json()
                sid = str(data.get("session_id") or "")
                text = f"👨‍👩‍👧‍👦 <b>צ'ק-אין משפחתי פעיל</b> (<code>{_esc(mask_chat_id(chat_id), 16)}</code>)\nסמנו את מצבכם כעת:\n\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 180)}</i>"
                await _send_html(chat_id, text, send_fn=send_fn, reply_markup=build_checkin_markup(sid))
                return {"ok": True, "source": "telegram", "type": "oref_checkin", "status_code": 201, "data": data}
            tokens = arg.strip().rsplit(maxsplit=1)
            city = tokens[0] if tokens else ""
            ttl_h = int(tokens[1]) if (len(tokens) == 2 and tokens[1].isdigit()) else 4
            if not city:
                await _send_html(chat_id, "⚠️ <b>שימוש:</b> <code>/oref geo &lt;עיר&gt; [שעות]</code>", send_fn=send_fn)
                return {"ok": False, "source": "telegram", "type": "oref_geo_missing_city", "status_code": 400}
            resp = await client.post(f"{base}/api/v1/oref/geofence", json={"chat_id": chat_id, "city": city, "ttl_hours": max(1, min(ttl_h, 24))}, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            text = f"📍 <b>Geofence זמני הופעל</b>\n• <b>יישוב:</b> {_esc(data.get('resolved_city'), 60)} · <b>TTL:</b> <code>{int(data.get('ttl_hours') or 4)}h</code>\n\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 180)}</i>"
            await _send_html(chat_id, text, send_fn=send_fn, reply_markup=reply_markup)
            return {"ok": True, "source": "telegram", "type": "oref_geo", "status_code": 201, "data": data}
    except (httpx.HTTPError, ValueError) as exc:
        await _send_html(chat_id, f"⚠️ שגיאת <code>oref-alerts-service</code>: <code>{_esc(exc, 120)}</code>", send_fn=send_fn)
        return {"ok": False, "source": "telegram", "type": f"oref_{sub}_error", "status_code": 503}


async def handle_checkin_callback(
    chat_id: str, session_id: str, status_val: str, *, user_id: str, tenant_id: str = "default",
    base_url: str = "", send_fn: Any | None = None, transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Record a participant's family check-in button response with PII masking."""
    base = (base_url or os.getenv("OREF_ALERTS_SERVICE_URL", "http://oref-alerts-service:8017")).strip().rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
            resp = await client.post(
                f"{base}/api/v1/oref/checkins/{session_id}/respond",
                json={"user_id": user_id, "status": status_val},
                headers={"X-Tenant-ID": tenant_id},
            )
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        await _send_html(chat_id, f"⚠️ עדכון צ'ק-אין נכשל: <code>{_esc(exc, 120)}</code>", send_fn=send_fn)
        return {"ok": False, "source": "telegram", "type": "oref_chk_error", "status_code": 503}
    counts = data.get("counts") or {}
    text = f"✅ <b>צ'ק-אין עודכן</b> ({_esc(mask_chat_id(user_id), 16)}): בטוח <b>{counts.get('safe', 0)}</b> · ממ\"ד <b>{counts.get('in_shelter', 0)}</b> · עזרה <b>{counts.get('need_help', 0)}</b> · ממתינים <b>{counts.get('pending', 0)}</b>"
    await _send_html(chat_id, text, send_fn=send_fn)
    return {"ok": True, "source": "telegram", "type": "oref_chk_ok", "status_code": 200, "data": data}


__all__ = ["V3_SUBCOMMANDS", "build_checkin_markup", "format_shelters_html", "handle_checkin_callback", "handle_oref_v3_command"]
