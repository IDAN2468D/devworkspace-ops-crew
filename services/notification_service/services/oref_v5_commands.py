"""Phase 49 Telegram `/oref state | drill | route` subcommands with XSS-safe HTML cards."""

from __future__ import annotations

import html
import inspect
import logging
import re
from collections.abc import Callable
from typing import Any

from services.notification_service.services import oref_v5_live as _v5_live
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)
from shared.oref_drill_chaos import (
    CHANNELS,
    DRILL_BANNER,
    get_drill_report,
    list_scenarios,
    run_dry_drill,
)
from shared.oref_route_shield import detect_dead_zones
from shared.oref_state_machine import COLOR_EMOJI
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, mask_chat_id

logger = logging.getLogger(__name__)
V5_SUBCOMMANDS: frozenset[str] = frozenset({"state", "drill", "route"})
_CHAT_ID_RE = re.compile(r"^-?[A-Za-z0-9_.:-]{1,64}$")
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
_TITLES = {"state": "מצב צבעים (Yellow / Red / Green)", "drill": "תרגול יבש ו-Chaos SLA", "route": "מגן מסלול נהיגה"}
_DEFAULT_KB = {"inline_keyboard": [[{"text": "🚦 מצב צבע", "callback_data": "oref_cmd:state"}, {"text": "🧪 תרגול", "callback_data": "oref_cmd:drill"}, {"text": "🚗 מגן מסלול", "callback_data": "oref_cmd:route"}]]}


def _esc(val: Any, limit: int = 160) -> str: return html.escape("" if val is None else str(val)[:limit], quote=True)  # noqa: E704
def _footer(data: dict[str, Any]) -> str: return f"\n🛡️ <i>{_esc(data.get('safety_disclaimer') or SAFETY_DISCLAIMER, 240)}</i>"  # noqa: E704


def _format_state_body(d: dict[str, Any]) -> list[str]:
    color = str(d.get("color") or "idle").lower()
    emoji = COLOR_EMOJI.get(color, "⚪")  # type: ignore[arg-type]
    lines = [
        f"• <b>מצב נוכחי:</b> {emoji} <code>{_esc(color, 16)}</code> · אזור: <code>{_esc(d.get('zone') or 'default', 40)}</code>"
        + (f" · מקור: <code>{_esc(d['source_mode'], 20)}</code>" if d.get("source_mode") else ""),
        f"• <b>פרופיל צליל:</b> <code>{_esc(d.get('sound_profile') or 'none', 32)}</code> · צבע: <code>{_esc(d.get('severity_hex') or '#64748B', 16)}</code>",
    ]
    if d.get("action_hint_he"):
        lines.append(f"• <b>הנחיה:</b> {_esc(d['action_hint_he'], 140)}")
    dups, stale = int(d.get("ignored_duplicate_count") or 0), int(d.get("ignored_stale_count") or 0)
    if dups or stale:
        lines.append(f"• <b>סינון:</b> כפילויות <code>{dups}</code> · אירועים ישנים שנחסמו <code>{stale}</code>")
    feed = [e for e in (d.get("recent_feed") or d.get("feed") or []) if isinstance(e, dict)][-5:]
    if feed:
        lines.append("• <b>פיד כרונולוגי:</b>")
        for entry in feed:
            ec = str(entry.get("color") or "idle").lower()
            ee = COLOR_EMOJI.get(ec, "⚪")  # type: ignore[arg-type]
            hint = f" — {_esc(entry['action_hint_he'], 80)}" if entry.get("action_hint_he") else ""
            lines.append(f"  {ee} <code>{_esc(entry.get('sound_profile') or ec, 28)}</code> · <code>{_esc(entry.get('time_il') or entry.get('timestamp') or entry.get('event_ts'), 32)}</code>{hint}")
    return lines


def _format_drill_body(d: dict[str, Any]) -> list[str]:
    lines = [f"⚠️ <b>{_esc(d.get('drill_banner') or DRILL_BANNER, 120)}</b>"]
    lines.append(f"• <b>is_drill:</b> <code>true</code> · <b>אזעקת אמת הופעלה:</b> <code>{_esc(str(bool(d.get('executed_live_alert', False))).lower(), 8)}</code>")
    if d.get("hitl_action_type") or d.get("message") == "pending_hitl":
        lines.append(f"• <b>HITL v2:</b> <code>{_esc(d.get('hitl_action_type') or 'oref_live_drill', 32)}</code> · סיכון <code>{_esc(d.get('risk_level') or 'HIGH', 16)}</code> · auto_approve=<code>false</code>")
        return lines
    if scenarios := d.get("scenarios"):
        items = [s for s in scenarios if isinstance(s, dict)][:6] if isinstance(scenarios, list) else []
        for sc in items:
            lines.append(f"• <code>{_esc(sc.get('id') or sc.get('name'), 32)}</code> — {_esc(sc.get('description_he') or sc.get('title') or sc.get('description'), 96)}")
        return lines
    if d.get("scenario"):
        sla_ok = bool(d.get("sla_passed"))
        lines.append(f"• <b>תרחיש:</b> <code>{_esc(d.get('scenario'), 40)}</code> · SLA: {'✅ עבר' if sla_ok else '⚠️ חרג'} (<code>{_esc(d.get('total_latency_ms'), 16)}ms / {_esc(d.get('sla_ms'), 16)}ms</code>)")
    lat = d.get("latency_ms") if isinstance(d.get("latency_ms"), dict) else {}
    ch_parts = [f"{_esc(ch.removesuffix('_ms'), 16)}=<code>{_esc(d.get(ch, lat.get(ch)), 12)}ms</code>" for ch in CHANNELS if d.get(ch, lat.get(ch)) is not None]
    if ch_parts:
        lines.append("• <b>זמני תגובה:</b> " + " · ".join(ch_parts))
    if d.get("report_id"):
        lines.append(f"• <b>דוח:</b> <code>{_esc(d['report_id'], 40)}</code>")
    return lines


def _format_route_body(d: dict[str, Any]) -> list[str]:
    mode = _esc(d.get("mode") or "offline_cached", 24)
    lines = [f"• <b>מצב נתונים:</b> <code>{mode}</code> (ללא נתוני תנועה חיים)"]
    if d.get("voice_cue_he"):
        lines.append(f"• <b>הנחיה קולית:</b> <b>{_esc(d['voice_cue_he'], 120)}</b>")
    if d.get("heading_deg") is not None:
        rad = f" · רדיוס: <code>{int(d['max_distance_m'])}m</code>" if d.get("max_distance_m") else ""
        lines.append(f"• <b>כיוון נסיעה:</b> <code>{_esc(d.get('heading_deg'), 12)}°</code>{rad} · קדימה: <code>{int(d.get('ahead_count') or 0)}</code> · הוסרו מאחור: <code>{int(d.get('excluded_behind_count') or 0)}</code>")
    if isinstance(d.get("origin"), dict):
        o_lbl = f" — {_esc(d['origin_label'], 32)}" if d.get("origin_label") else ""
        lines.append(f"• <i>מוצא{o_lbl}: <code>{d['origin'].get('lat')},{d['origin'].get('lng')}</code> (לשינוי: <code>/oref route ראשון לציון 180</code>)</i>")
    for sh in [x for x in (d.get("shelters") or []) if isinstance(x, dict)][:5]:
        acc = " · ♿" if sh.get("accessible") is True else ""
        lines.append(f"• <b>{_esc(sh.get('name'), 48)}</b> ({_esc(sh.get('city'), 24)}) — <code>{_esc(sh.get('distance_m'), 12)}m</code> · <code>{_esc(sh.get('direction') or 'ahead', 12)}</code>{acc}")
    zones = [z for z in (d.get("dead_zones") or []) if isinstance(z, dict)][:4]
    if d.get("dead_zone_count") is not None or zones:
        lines.append(f"• <b>מקטעים ללא מחסה (dead_zone):</b> <code>{int(d.get('dead_zone_count', len(zones)))}</code>")
        for z in zones:
            dist = next((v for v in (z.get("min_shelter_distance_m"), z.get("gap_m"), z.get("nearest_shelter_m")) if v is not None), None)
            seg = f" · מקטע <code>{_esc(z['segment_length_m'], 12)}m</code>" if z.get("segment_length_m") is not None else ""
            lines.append(f"  ⚠️ מרחק למחסה <code>{_esc(dist, 12)}m</code>{seg} (סף <code>{_esc(d.get('max_gap_m'), 10)}m</code>)")
    return lines


def format_oref_v5_html_card(sub: str, data: dict[str, Any]) -> str:
    """Render an XSS-safe Telegram HTML card for `/oref state | drill | route`."""
    d = dict(data) if isinstance(data, dict) else {}
    key = str(sub or "state").strip().lower()
    chat_line = [f"• <b>צ'אט:</b> <code>{_esc(mask_chat_id(d.get('chat_id')), 20)}</code>"] if d.get("chat_id") else []
    if d.get("ok") is False:
        banner = [f"⚠️ <b>{_esc(d.get('drill_banner') or DRILL_BANNER, 120)}</b>"] if key == "drill" else []
        return "\n".join([f"⛔ <b>פיקוד העורף ({_esc(key, 16)})</b>", *banner, *chat_line, f"• <b>קוד:</b> <code>{_esc(d.get('error_code') or 'ERROR', 40)}</code> · {_esc(d.get('message') or d.get('error') or 'הבקשה נדחתה.', 180)}", _footer(d)])
    body = _format_state_body(d) if key == "state" else (_format_drill_body(d) if key == "drill" else _format_route_body(d))
    return "\n".join([f"🛡️ <b>פיקוד העורף — {_esc(_TITLES.get(key, key), 48)}</b>", *chat_line, *body, _footer(d)])


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed sending /oref v5 card to chat=%s", mask_chat_id(chat_id))
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    await send_fn(chat_id, text, **{k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)})


def _execute_v5(key: str, arg: str, *, role: str, tenant_id: str) -> tuple[str, dict[str, Any]]:
    toks = (arg or "").strip().split()
    head = toks[0].lower() if toks else ""
    if key == "drill":
        if head in ("list", "scenarios"):
            return "list_scenarios", list_scenarios()
        if head == "report":
            return "get_drill_report", get_drill_report(toks[1] if len(toks) > 1 else None)
        if head == "live":
            if role not in _WRITE_ROLES:
                return "propose_live_drill", {"ok": False, "status_code": 403, "error_code": "FORBIDDEN", "message": "הצעת תרגיל חי דורשת תפקיד operator ומעלה.", "is_drill": True, "drill_banner": DRILL_BANNER, "executed_live_alert": False, "safety_disclaimer": SAFETY_DISCLAIMER}
            return "propose_live_drill", {"ok": True, "status_code": 200, "is_drill": True, "drill_banner": DRILL_BANNER, "hitl_action_type": "oref_live_drill", "risk_level": "HIGH", "allow_auto_approve": False, "executed_write": False, "executed_live_alert": False, "message": "pending_hitl", "safety_disclaimer": SAFETY_DISCLAIMER}
        scenario = toks[0] if toks else "standard_y_r_g"
        sla_ms = float(toks[1]) if len(toks) > 1 else 1500.0
        return "run_dry_drill", run_dry_drill(scenario=scenario, sla_ms=sla_ms, tenant_id=tenant_id)
    if head in ("dead", "dead_zones", "deadzone", "gaps"):
        max_gap = float(toks[1]) if len(toks) > 1 else 1200.0
        return "detect_dead_zones", detect_dead_zones(_v5_live.DEFAULT_WAYPOINTS, max_gap_m=max_gap)
    return "detect_dead_zones", detect_dead_zones(_v5_live.DEFAULT_WAYPOINTS)


async def handle_oref_v5_command(
    chat_id: str, sub: str, arg: str = "", *, user_role: str = "viewer", tenant_id: str = "default",
    send_fn: Any | None = None, reply_markup: dict[str, Any] | None = None, mcp_caller: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/oref state | drill | route` with chat_id validation and XSS-safe HTML."""
    clean_chat = str(chat_id or "").strip()
    if not _CHAT_ID_RE.match(clean_chat):
        return {"ok": False, "source": "telegram", "type": "oref_v5_invalid_chat", "error_code": "OREF_V5_INVALID_INPUT", "status_code": 400, "executed_write": False}
    key = str(sub or "").strip().lower()
    role = str(getattr(user_role, "value", user_role) or "viewer").strip().lower()
    kb = reply_markup if reply_markup is not None else _DEFAULT_KB
    if key not in V5_SUBCOMMANDS:
        err = {"ok": False, "error_code": "OREF_V5_INVALID_INPUT", "message": "תת-פקודה לא תקינה.", "safety_disclaimer": SAFETY_DISCLAIMER}
        card = format_oref_v5_html_card(key, err)
        await _send_html(clean_chat, card, send_fn=send_fn, reply_markup=kb)
        return {**err, "source": "telegram", "type": "oref_v5_unknown", "status_code": 400, "html": card}
    try:
        if mcp_caller is not None:
            raw = mcp_caller(sub=key, arg=arg, user_role=role, tenant_id=tenant_id)
            res = dict(await raw if inspect.isawaitable(raw) else raw)
            action = str(res.get("action") or key)
        elif key == "state":
            action, res = "get_state", await _v5_live.fetch_live_state_summary(zone=(arg.strip() or "default"))
        elif key == "route" and (not arg.strip() or arg.strip().split()[0].lower() not in ("dead", "dead_zones", "deadzone", "gaps")):
            action, res = "evaluate_route_shields", await _v5_live.fetch_and_eval_route((arg or "").strip().split())
        else:
            action, res = _execute_v5(key, arg, role=role, tenant_id=tenant_id)
    except ValueError as exc:
        logger.warning("Invalid /oref %s args for chat=%s: %s", key, mask_chat_id(clean_chat), exc)
        action, res = key, {"ok": False, "status_code": 400, "error_code": "OREF_V5_INVALID_INPUT", "message": str(exc), "safety_disclaimer": SAFETY_DISCLAIMER, **({"is_drill": True, "drill_banner": DRILL_BANNER, "executed_live_alert": False} if key == "drill" else {})}
    card = format_oref_v5_html_card(key, res)
    if key == "route":
        from services.notification_service.services.oref_v5_location import build_route_nav_markup
        kb = build_route_nav_markup(res, kb)
    await _send_html(clean_chat, card, send_fn=send_fn, reply_markup=kb)
    status = int(res.get("status_code") or (200 if res.get("ok", True) else 400))
    out: dict[str, Any] = {"ok": bool(res.get("ok", True)), "source": "telegram", "type": f"oref_{key}", "action": action, "status_code": status, "parse_mode": "HTML", "executed_write": False, "html": card, "reply_markup": kb, "data": res}
    if key == "drill":
        out.update({"is_drill": True, "executed_live_alert": False})
    return out


__all__ = ["V5_SUBCOMMANDS", "format_oref_v5_html_card", "handle_oref_v5_command"]
