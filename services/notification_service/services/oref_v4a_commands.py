"""Phase 48A Telegram `/oref policy | kit | intel` subcommands with XSS-safe HTML cards."""

from __future__ import annotations

import html
import importlib
import inspect
import json
import logging
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)
from shared import schemas_phase48a_oref as s48
from shared.rbac_phase48a_oref import PHASE48A_OREF_WRITE_ROLES

logger = logging.getLogger(__name__)
V4A_SUBCOMMANDS: frozenset[str] = frozenset({"policy", "kit", "intel"})
_CHAT_ID_RE = re.compile(r"^-?[A-Za-z0-9_.:-]{1,64}$")
_POLICY_SUB = {"diff": "diff_policy", "conflicts": "check_calendar_conflicts", "shift": "propose_meeting_shift"}
_KIT_SUB = {"summary": "kit_summary", "expiring": "kit_expiring", "shelters": "find_accessible_shelters", "update": "propose_kit_update", "report": "propose_shelter_report"}
_INTEL_SUB = {"clusters": "barrage_clusters", "recovery": "recovery_stats", "windows": "safe_windows", "safe_windows": "safe_windows", "digest": "weekly_digest", "weekly": "weekly_digest"}
_WRITE_ACTIONS = frozenset({"propose_meeting_shift", "propose_kit_update", "propose_shelter_report"})
_MOD_MAP = {"policy": ("tools_oref_policy", "oref_defense_policy_ops"), "kit": ("tools_oref_readiness", "oref_shelter_readiness_ops"), "intel": ("tools_oref_intel", "oref_incident_intelligence_ops")}
_TITLES = {"policy": "מדיניות התגוננות", "kit": "מוכנות תיק חירום ומקלטים", "intel": "מודיעין התרעות ומטחים"}


def _esc(val: Any, limit: int = 160) -> str: return html.escape(s48.mask_pii_text("" if val is None else str(val))[:limit], quote=True)  # noqa: E704
def _safe_https(raw: Any) -> str:
    url = str(raw or "").strip()
    p = urlparse(url)
    return html.escape(url[:240], quote=True) if p.scheme == "https" and p.netloc else ""


def _as_dict(value: Any) -> dict[str, Any]:
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})
def _footer(data: dict[str, Any]) -> str:
    raw = str(data.get("safety_disclaimer") or s48.OREF_V4_DISCLAIMER)
    raw = raw if s48.OREF_V4_OFFICIAL_URL in raw else f"{raw} | {s48.OREF_V4_OFFICIAL_URL}"
    return f'\n🛡️ <i>{_esc(raw, 260)}</i>\n<a href="{s48.OREF_V4_OFFICIAL_URL}">פורטל פיקוד העורף</a>'


def _format_body(key: str, d: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if d.get("hitl_action_type") or d.get("message") == "pending_hitl":
        out.append(f"• <b>HITL v2:</b> <code>{_esc(d.get('hitl_action_type'), 40)}</code> · סיכון <code>{_esc(d.get('risk_level') or 'MEDIUM', 16)}</code> · <code>pending_hitl</code>")
        out.append(f"• <b>Auto-Approve:</b> <code>{bool(d.get('allow_auto_approve', False))}</code> · <b>כתיבה בוצעה:</b> <code>{bool(d.get('executed_write', False))}</code>")
        if prev := d.get("dry_run_preview"):
            out.append(f"<pre>{_esc(json.dumps(prev, ensure_ascii=False) if isinstance(prev, dict) else prev, 320)}</pre>")
    elif key == "policy":
        gl = d.get("guidelines") if isinstance(d.get("guidelines"), dict) else {}
        out.append(f"• <b>אזור:</b> {_esc(d.get('district') or 'ישראל', 60)} · <b>רמה:</b> <code>{_esc(d.get('activity_level') or 'unknown', 20)}</code>")
        out.extend(f"• <b>{lbl}:</b> {_esc(gl[f], 120)}" for lbl, f in (("חינוך", "education"), ("עבודה", "workplace"), ("התקהלויות", "gatherings")) if gl.get(f))
        if isinstance(d.get("diff"), dict) and d["diff"]:
            out.append(f"• <b>שינוי מדיניות:</b> <code>{_esc(json.dumps(d['diff'], ensure_ascii=False), 200)}</code>")
        if cf := [c for c in (d.get("conflicts") or []) if isinstance(c, dict)][:4]:
            out.append("• <b>התנגשויות יומן:</b> " + ", ".join(_esc(c.get("title") or c.get("meeting_id"), 48) for c in cf))
    elif key == "kit":
        if d.get("readiness_score") is not None:
            out.append(f"• <b>ציון מוכנות:</b> <code>{int(d['readiness_score'])}/100</code>")
        if isinstance(exp := d.get("expiring"), dict):
            out.append(f"• <b>תפוגות:</b> 3 ימים <b>{len(exp.get('urgent_3d') or [])}</b> · 14 יום <b>{len(exp.get('soon_14d') or [])}</b> · 30 יום <b>{len(exp.get('upcoming_30d') or [])}</b>")
        for it in [x for x in (d.get("items") or []) if isinstance(x, dict)][:5]:
            out.append(f"• {_esc(it.get('name'), 48)} ×<code>{int(it.get('quantity') or 0)}</code>" + (f" (עד <code>{_esc(it.get('expires_on'), 16)}</code>)" if it.get("expires_on") else ""))
        for sh in [x for x in (d.get("shelters") or []) if isinstance(x, dict)][:4]:
            acc, cap = (" · ♿ נגיש" if sh.get("accessible") else ""), (f" · קיבולת {int(sh['capacity'])}" if isinstance(sh.get("capacity"), (int, float)) else "")
            ext = f" ({_esc(sh.get('shelter_type'), 24)}, קומה {_esc(sh.get('deepest_floor'), 12)})" if sh.get("shelter_type") or sh.get("deepest_floor") is not None else ""
            out.append(f"• <b>{_esc(sh.get('name'), 56)}</b>{ext}{cap}{acc}")
            navs = sh.get("navigation_urls") if isinstance(sh.get("navigation_urls"), dict) else {}
            links = [f'<a href="{u}">{lbl}</a>' for lbl, raw in (("Google Maps", navs.get("google_maps") or sh.get("navigation_url") or sh.get("maps_url")), ("Waze", navs.get("waze"))) if (u := _safe_https(raw))]
            if links:
                out.append("  " + " · ".join(links))
    elif key == "intel":
        if cl := [c for c in (d.get("clusters") or []) if isinstance(c, dict)][:5]:
            out.append(f"• <b>מטחים שזוהו:</b> <code>{len(cl)}</code> · ממוצע למטח <code>{_esc(d.get('avg_alerts_per_barrage') or 0, 10)}</code>")
        if isinstance(rec := d.get("recovery_stats"), dict) and rec:
            out.append(f"• <b>משך ממוצע עד חזרה לשגרה:</b> <code>{_esc(rec.get('avg_recovery_seconds') or rec.get('avg_seconds') or 0, 16)}s</code>")
        if wins := [w for w in (d.get("safe_windows") or []) if isinstance(w, dict)][:3]:
            out.append("• <b>חלונות שקט מומלצים:</b> " + ", ".join(_esc(w.get("label") or f"{w.get('start_hour', 0):02d}:00-{w.get('end_hour', 0):02d}:00", 24) for w in wins))
        if isinstance(dig := d.get("weekly_digest"), dict) and dig:
            out.append(f"• <b>סיכום שבועי:</b> <code>{_esc(dig.get('total_alerts') or 0, 12)}</code> התרעות")
    return out


def format_oref_v4a_html_card(sub: str, data: dict[str, Any]) -> str:
    """Render an XSS-safe, PII-masked Telegram HTML card for `/oref policy|kit|intel`."""
    d, key = _as_dict(data), str(sub or "policy").strip().lower()
    if d.get("ok") is False:
        return f"⛔ <b>פיקוד העורף ({_esc(key, 16)})</b>\n• <b>קוד:</b> <code>{_esc(d.get('error_code') or 'ERROR', 48)}</code> · {_esc(d.get('message') or 'הבקשה נדחתה או נכשלה.', 180)}{_footer(d)}"
    chat_line = [f"• <b>צ'אט:</b> <code>{_esc(s48.mask_chat_id(d.get('chat_id')), 20)}</code>"] if d.get("chat_id") else []
    return "\n".join([f"🛡️ <b>פיקוד העורף — {_esc(_TITLES.get(key, key), 48)}</b>", *chat_line, *_format_body(key, d), _footer(d)])


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed sending /oref v4a card to chat=%s", s48.mask_chat_id(chat_id))
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    await send_fn(chat_id, text, **{k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)})


def _parse_args(sub: str, arg: str, *, tenant_id: str, role: str) -> tuple[str, dict[str, Any]]:
    parts = (arg or "").strip().split(maxsplit=1)
    head, rest = (parts[0].lower() if parts else ""), (parts[1].strip() if len(parts) > 1 else "")
    kw: dict[str, Any] = {"tenant_id": tenant_id} if sub == "intel" else {"tenant_id": tenant_id, "caller_role": role}
    if sub == "policy":
        action, toks = _POLICY_SUB.get(head, "get_policy"), rest.split(maxsplit=1)
        kw.update({"meeting_id": toks[0] if toks else "", "district": toks[1] if len(toks) > 1 else "תל אביב"} if action == "propose_meeting_shift" else {"district": (rest if head in _POLICY_SUB else arg.strip()) or "ראשון לציון"})
        return action, kw
    if sub == "kit":
        action = _KIT_SUB.get(head, "kit_summary")
        if action == "find_accessible_shelters":
            kw.update({"city": rest or "ראשון לציון", "accessible_only": True})
        elif action == "propose_kit_update":
            toks = rest.rsplit(maxsplit=1)
            kw.update({"item_name": toks[0] if toks and not toks[0].isdigit() else rest, "quantity": int(toks[1]) if len(toks) == 2 and toks[1].isdigit() else 1})
        elif action == "propose_shelter_report":
            toks = rest.split(maxsplit=1)
            kw.update({"shelter_id": toks[0] if toks else "", "status": toks[1] if len(toks) > 1 else "operational"})
        return action, kw
    action, day_tok = _INTEL_SUB.get(head, "barrage_clusters"), (rest if head in _INTEL_SUB else head)
    if day_tok.isdigit():
        kw["days"] = int(day_tok)
    return action, kw


async def handle_oref_v4a_command(
    chat_id: str, sub: str, arg: str = "", *, user_role: str = "viewer", tenant_id: str = "default",
    send_fn: Any | None = None, reply_markup: dict[str, Any] | None = None, mcp_caller: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/oref policy | kit | intel` with validation, RBAC, and XSS-safe HTML."""
    clean_chat = str(chat_id or "").strip()
    if not _CHAT_ID_RE.match(clean_chat):
        return {"ok": False, "source": "telegram", "type": "oref_v4a_invalid_chat", "error_code": s48.OREF_V4_INVALID_INPUT, "status_code": 400, "executed_write": False}
    key, role = str(sub or "").strip().lower(), str(getattr(user_role, "value", user_role) or "viewer").strip().lower()
    if key not in V4A_SUBCOMMANDS:
        err = {"ok": False, "error_code": s48.OREF_V4_INVALID_INPUT, "message": "תת-פקודה לא תקינה.", "safety_disclaimer": s48.OREF_V4_DISCLAIMER}
        card = format_oref_v4a_html_card(key, err)
        await _send_html(clean_chat, card, send_fn=send_fn, reply_markup=reply_markup)
        return {**err, "source": "telegram", "type": "oref_v4a_unknown", "status_code": 400, "html": card}
    action, kw = _parse_args(key, arg, tenant_id=tenant_id, role=role)
    if action in _WRITE_ACTIONS and role not in PHASE48A_OREF_WRITE_ROLES:
        err = {"ok": False, "error_code": s48.FORBIDDEN, "message": "פעולה זו דורשת תפקיד operator ומעלה.", "executed_write": False, "safety_disclaimer": s48.OREF_V4_DISCLAIMER}
        card = format_oref_v4a_html_card(key, err)
        await _send_html(clean_chat, card, send_fn=send_fn, reply_markup=reply_markup)
        return {**err, "source": "telegram", "type": f"oref_{key}_forbidden", "status_code": 403, "html": card}
    try:
        mod_name, fn_name = _MOD_MAP[key]
        raw_res = mcp_caller(sub=key, action=action, **kw) if mcp_caller else getattr(importlib.import_module(f"services.mcp_server_service.{mod_name}"), fn_name)(action=action, **kw)
        res = _as_dict(await raw_res if inspect.isawaitable(raw_res) else raw_res)
    except Exception:
        logger.warning("oref v4a %s/%s failed for chat=%s", key, action, s48.mask_chat_id(clean_chat))
        res = {"ok": False, "status_code": 503, "error_code": s48.OREF_V4_UPSTREAM_UNAVAILABLE, "message": "השירות אינו זמין כרגע.", "safety_disclaimer": s48.OREF_V4_DISCLAIMER}
    card = format_oref_v4a_html_card(key, res)
    await _send_html(clean_chat, card, send_fn=send_fn, reply_markup=reply_markup)
    status = int(res.get("status_code") or (200 if res.get("ok", True) else 400))
    return {"ok": bool(res.get("ok", True)), "source": "telegram", "type": f"oref_{key}", "action": action, "status_code": status, "parse_mode": "HTML", "executed_write": bool(res.get("executed_write", False)), "html": card, "data": res}


__all__ = ["V4A_SUBCOMMANDS", "format_oref_v4a_html_card", "handle_oref_v4a_command"]
