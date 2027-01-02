"""Phase 45: Telegram `/oref profile` CRUD UI, quiet hours (Asia/Jerusalem), and override rules."""

from __future__ import annotations

import html
import inspect
import logging
import os
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)
from shared.schemas_phase45_oref import (
    DEFAULT_QUIET_OVERRIDE_CATEGORIES,
    OREF_PROFILE_NOT_FOUND,
    SAFETY_DISCLAIMER,
    QuietHoursConfig,
    SubscriptionProfile,
    mask_chat_id,
)

logger = logging.getLogger(__name__)
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
_DEFAULT_TZ = "Asia/Jerusalem"


def _esc(val: Any, limit: int = 120) -> str:
    return html.escape(str(val or "")[:limit], quote=True)


def _oref_base_url(base_url: str | None = None) -> str:
    return (base_url or os.getenv("OREF_ALERTS_SERVICE_URL", "http://oref-alerts-service:8017")).strip().rstrip("/")


def _parse_hhmm(raw: str) -> int | None:
    parts = (raw or "").strip().split(":")
    if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        return None
    h, m = int(parts[0]), int(parts[1])
    return h * 60 + m if 0 <= h <= 23 and 0 <= m <= 59 else None


def is_within_quiet_hours(quiet_hours: QuietHoursConfig | dict[str, Any] | None, now: datetime | None = None) -> bool:
    """Return True if `now` falls inside the quiet hours window in its timezone."""
    if not quiet_hours:
        return False
    cfg = quiet_hours.model_dump() if isinstance(quiet_hours, QuietHoursConfig) else dict(quiet_hours)
    if not cfg.get("enabled"):
        return False
    start_m, end_m = _parse_hhmm(str(cfg.get("start") or "23:00")), _parse_hhmm(str(cfg.get("end") or "07:00"))
    if start_m is None or end_m is None or start_m == end_m:
        return False
    tz_name = str(cfg.get("timezone") or _DEFAULT_TZ).strip() or _DEFAULT_TZ
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo(_DEFAULT_TZ)
    dt = now or datetime.now(UTC)
    local_dt = (dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)).astimezone(tz)
    cur_m = local_dt.hour * 60 + local_dt.minute
    return (start_m <= cur_m < end_m) if start_m < end_m else (cur_m >= start_m or cur_m < end_m)


def should_suppress_for_profile(
    profile: SubscriptionProfile | dict[str, Any], threat_category: str, now: datetime | None = None,
) -> bool:
    """Return True when quiet hours suppress a non-override threat category for this profile."""
    data = profile.model_dump() if isinstance(profile, SubscriptionProfile) else dict(profile)
    if not data.get("enabled", True):
        return True
    if not is_within_quiet_hours(data.get("quiet_hours"), now=now):
        return False
    raw_ovr = data.get("quiet_override_categories")
    overrides = set(raw_ovr) if raw_ovr is not None else set(DEFAULT_QUIET_OVERRIDE_CATEGORIES)
    return str(threat_category or "unknown").strip().lower() not in overrides


def build_profile_markup(profiles: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build compact inline keyboard for `/oref profile` actions."""
    rows: list[list[dict[str, str]]] = []
    for prof in (profiles or [])[:4]:
        pid = str(prof.get("profile_id") or "").strip()[:32]
        if pid:
            rows.append([
                {"text": f"👤 {str(prof.get('name') or pid)[:16]}", "callback_data": f"oref_prof:show:{pid}"[:64]},
                {"text": "🌙 שקט", "callback_data": f"oref_prof:quiet:{pid}"[:64]},
            ])
    rows.append([
        {"text": "🔄 רענן פרופילים", "callback_data": "oref_prof:list"},
        {"text": "🚨 סטטוס", "callback_data": "oref_cmd:status"},
    ])
    return {"inline_keyboard": rows}


def format_profiles_html(sub: str, data: dict[str, Any]) -> str:
    """Render an XSS-safe Hebrew HTML card for `/oref profile` results."""
    lines = [f"👤 <b>פרופילי התראות פיקוד העורף — {_esc(sub, 20)}</b>"]
    profiles = data.get("profiles") if isinstance(data.get("profiles"), list) else None
    single = data.get("profile") if isinstance(data.get("profile"), dict) else (data if data.get("profile_id") else None)
    items = profiles if profiles is not None else ([single] if single else [])
    if not items and sub != "delete":
        lines.append("• אין פרופילים מוגדרים עדיין. ליצירה: <code>/oref profile create בית תל אביב,ראשון לציון</code>")
    for p in items[:8]:
        pid, name = _esc(p.get("profile_id") or "", 40), _esc(p.get("name") or "", 40)
        cities = ", ".join(_esc(c, 32) for c in (p.get("cities") or ["*"])[:8])
        qh = p.get("quiet_hours") if isinstance(p.get("quiet_hours"), dict) else {}
        qh_txt = f"{_esc(qh.get('start', '23:00'), 8)}–{_esc(qh.get('end', '07:00'), 8)} ({_esc(qh.get('timezone', _DEFAULT_TZ), 24)})" if qh.get("enabled") else "כבוי"
        ovr = ", ".join(_esc(c, 24) for c in (p.get("quiet_override_categories") or [])[:6]) or "ללא"
        lines.append(f"• <b>{name or pid}</b> (<code>{pid}</code>) · עדיפות: <code>{_esc(p.get('priority', 'critical'), 16)}</code>\n  יישובים: {cities}\n  שעות שקט: {qh_txt}\n  עקיפות שקט: <code>{ovr}</code>")
    if sub == "delete" and data.get("deleted_profile_id"):
        lines.append(f"• ✅ הפרופיל <code>{_esc(data['deleted_profile_id'], 40)}</code> הוסר.")
    lines.append(f"\n🛡️ <i>{_esc(SAFETY_DISCLAIMER, 220)}</i>")
    return "\n".join(lines)


async def _send(chat_id: str, text: str, *, send_fn: Any | None, markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if markup is not None:
            payload["reply_markup"] = markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed delivering /oref profile card to chat=%s", mask_chat_id(chat_id))
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", markup)) if v is not None and (any_kw or k in params)}
    await send_fn(chat_id, text, **kw)


def _parse_quiet_spec(spec: str) -> dict[str, Any] | None:
    tok = (spec or "").strip().lower()
    if tok in ("off", "disable", "false"):
        return {"enabled": False, "start": "23:00", "end": "07:00", "timezone": _DEFAULT_TZ}
    if "-" in tok:
        start, end = (s.strip() for s in tok.split("-", 1))
        if _parse_hhmm(start) is not None and _parse_hhmm(end) is not None:
            return {"enabled": True, "start": start, "end": end, "timezone": _DEFAULT_TZ}
    return None


async def handle_profile_command(
    chat_id: str, raw_args: str, *, user_role: str = "viewer", tenant_id: str = "default",
    send_fn: Any | None = None, base_url: str | None = None, transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Dispatch `/oref profile [list|show|create|quiet|delete] ...` against oref-alerts-service."""
    tokens = (raw_args or "").strip().split()
    action, rest, role = (tokens[0].lower() if tokens else "list"), tokens[1:], (user_role or "viewer").strip().lower()
    if action in ("create", "add", "quiet", "delete", "remove") and role not in _WRITE_ROLES:
        await _send(chat_id, "⛔ <b>אין הרשאה:</b> ניהול פרופילים דורש תפקיד <code>operator</code> או <code>admin</code>.", send_fn=send_fn)
        return {"ok": False, "source": "telegram", "type": "oref_forbidden", "status_code": 403}
    base, headers = _oref_base_url(base_url), {"X-Tenant-ID": tenant_id, "X-User-Role": role}
    try:
        async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
            if action == "list":
                resp = await client.get(f"{base}/api/v1/oref/profiles", params={"tenant_id": tenant_id, "chat_id": chat_id}, headers=headers)
            elif action == "show" and rest:
                resp = await client.get(f"{base}/api/v1/oref/profiles/{quote(rest[0], safe='')}", params={"tenant_id": tenant_id}, headers=headers)
            elif action in ("create", "add") and rest:
                cities = [c.strip() for c in " ".join(rest[1:]).split(",") if c.strip()] or ["*"]
                body = {"tenant_id": tenant_id, "chat_id": chat_id, "name": rest[0], "cities": cities, "quiet_override_categories": list(DEFAULT_QUIET_OVERRIDE_CATEGORIES)}
                resp = await client.post(f"{base}/api/v1/oref/profiles", json=body, headers=headers)
            elif action == "quiet" and len(rest) >= 2:
                qh = _parse_quiet_spec(rest[1])
                if qh is None:
                    await _send(chat_id, "⚠️ <b>שימוש:</b> <code>/oref profile quiet &lt;id&gt; &lt;23:00-07:00|off&gt;</code>", send_fn=send_fn)
                    return {"ok": False, "source": "telegram", "type": "oref_profile_invalid", "status_code": 400}
                resp = await client.put(f"{base}/api/v1/oref/profiles/{quote(rest[0], safe='')}", json={"tenant_id": tenant_id, "quiet_hours": qh}, headers=headers)
            elif action in ("delete", "remove") and rest:
                resp = await client.delete(f"{base}/api/v1/oref/profiles/{quote(rest[0], safe='')}", params={"tenant_id": tenant_id}, headers=headers)
            else:
                await _send(chat_id, "ℹ️ <b>שימוש:</b> <code>/oref profile [list|show &lt;id&gt;|create &lt;שם&gt; &lt;עיר1,עיר2&gt;|quiet &lt;id&gt; &lt;HH:MM-HH:MM|off&gt;|delete &lt;id&gt;]</code>", send_fn=send_fn, markup=build_profile_markup())
                return {"ok": False, "source": "telegram", "type": "oref_profile_usage", "status_code": 400}
            if resp.status_code == 404:
                await _send(chat_id, f"⚠️ פרופיל לא נמצא (<code>{OREF_PROFILE_NOT_FOUND}</code>).", send_fn=send_fn, markup=build_profile_markup())
                return {"ok": False, "source": "telegram", "type": "oref_profile_not_found", "error_code": OREF_PROFILE_NOT_FOUND, "status_code": 404}
            resp.raise_for_status()
            payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        await _send(chat_id, f"⚠️ שגיאה בשליפת פרופילים: <code>{_esc(exc, 140)}</code>", send_fn=send_fn)
        return {"ok": False, "source": "telegram", "type": "oref_profile_error", "status_code": 503}
    profs = payload.get("profiles") if isinstance(payload.get("profiles"), list) else ([payload] if payload.get("profile_id") else [])
    await _send(chat_id, format_profiles_html(action, payload), send_fn=send_fn, markup=build_profile_markup(profs))
    return {"ok": True, "source": "telegram", "type": f"oref_profile_{action}", "status_code": 200, "data": payload}


__all__ = ["build_profile_markup", "format_profiles_html", "handle_profile_command", "is_within_quiet_hours", "should_suppress_for_profile"]
