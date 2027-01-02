"""Phase 48B Telegram `/oref family | continuity | federate` subcommands with XSS-safe HTML."""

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
from shared import oref_federation_presets as fed
from shared import schemas_phase48b_oref as s48b
from shared.rbac_phase48b_oref import PHASE48B_OREF_WRITE_ROLES

logger = logging.getLogger(__name__)
V4B_SUBCOMMANDS: frozenset[str] = frozenset({"family", "continuity", "federate"})
_CHAT_ID_RE = re.compile(r"^-?[A-Za-z0-9_.:-]{1,64}$")
_FAM_SUB = {"status": "escalation_status", "escalation": "escalation_status", "fallback": "fallback_plan", "plan": "fallback_plan", "broadcast": "propose_calm_broadcast", "calm": "propose_calm_broadcast", "escalate": "propose_escalation"}
_CONT_SUB = {"status": "continuity_status", "power": "pc_power_status", "ups": "pc_power_status", "freeze": "propose_k8s_freeze", "slo": "propose_slo_tag", "tag": "propose_slo_tag", "autoresponder": "propose_autoresponder", "auto": "propose_autoresponder"}
_WRITE_ACTIONS = frozenset({"propose_calm_broadcast", "propose_escalation", "propose_k8s_freeze", "propose_slo_tag", "propose_autoresponder"})
_TITLES = {"family": "הסלמה והרגעה משפחתית", "continuity": "רציפות תשתיתית ו-DevOps", "federate": "פדרציית שרתי MCP (Read-Only)"}
_DEFAULT_KB = {"inline_keyboard": [[{"text": "👨‍👩‍👧 משפחה", "callback_data": "oref_cmd:family"}, {"text": "🛠️ רציפות", "callback_data": "oref_cmd:continuity"}, {"text": "🔌 פדרציה", "callback_data": "oref_cmd:federate"}]]}


def _esc(val: Any, limit: int = 160) -> str: return html.escape(s48b.mask_pii_text("" if val is None else str(val))[:limit], quote=True)  # noqa: E704
def _as_dict(value: Any) -> dict[str, Any]: return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})  # noqa: E704
def _safe_https(raw: Any) -> str:
    p = urlparse(url := str(raw or "").strip())
    return html.escape(url[:240], quote=True) if p.scheme == "https" and p.netloc and not (p.username or p.password) else ""


def _footer(data: dict[str, Any]) -> str:
    raw = str(data.get("safety_disclaimer") or s48b.OREF_V4_DISCLAIMER)
    raw = raw if s48b.OREF_V4_OFFICIAL_URL in raw else f"{raw} | {s48b.OREF_V4_OFFICIAL_URL}"
    return f'\n🛡️ <i>{_esc(raw, 260)}</i>\n<a href="{s48b.OREF_V4_OFFICIAL_URL}">פורטל פיקוד העורף</a>'


def _format_body(key: str, d: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if d.get("hitl_action_type") or d.get("message") == "pending_hitl":
        out.append(f"• <b>HITL v2:</b> <code>{_esc(d.get('hitl_action_type'), 40)}</code> · סיכון <code>{_esc(d.get('risk_level') or 'MEDIUM', 16)}</code> · TTL <code>{int(d.get('ttl_seconds') or 600)}s</code>")
        out.append(f"• <b>Auto-Approve:</b> <code>{bool(d.get('allow_auto_approve', False))}</code> · <b>כתיבה בוצעה:</b> <code>{bool(d.get('executed_write', False))}</code>")
        if prev := d.get("dry_run_preview"):
            out.append(f"<pre>{_esc(json.dumps(prev, ensure_ascii=False) if isinstance(prev, dict) else prev, 320)}</pre>")
    elif key == "family":
        out.append(f"• <b>הסלמה נדרשת:</b> <code>{'כן' if d.get('escalation_due') else 'לא'}</code>" + (f" · סשן <code>{_esc(d.get('session_id'), 32)}</code>" if d.get("session_id") else ""))
        for m in [x for x in (d.get("pending_members") or []) if isinstance(x, dict)][:5]:
            mid = m.get("member_masked") or s48b.mask_identifier_tail(m.get("user_id") or m.get("id"))
            out.append(f"• ממתין: <code>{_esc(mid, 24)}</code> ({_esc(m.get('channel') or 'telegram_dm', 20)}, {float(m.get('elapsed_minutes') or 0):.0f}m)")
        if fb := d.get("recommended_fallback"):
            out.append("• <b>ערוצי גיבוי:</b> " + ", ".join(f"<code>{_esc(c, 24)}</code>" for c in fb[:4]))
    elif key == "continuity":
        chk = d.get("checks") if isinstance(d.get("checks"), dict) else {}
        batt = chk.get("battery_percent")
        batt_str = f" · <b>סוללה:</b> <code>{batt}%</code>" if isinstance(batt, (int, float)) else ""
        out.append(f"• <b>מצב:</b> <code>{_esc(d.get('mode') or 'offline_fallback', 24)}</code>" + (f" · <b>UPS:</b> <code>{_esc(d.get('ups_status'), 20)}</code>" if d.get("ups_status") else "") + batt_str)
        if d.get("recommended_action"):
            out.append(f"• <b>פעולה מומלצת:</b> <code>{_esc(d.get('recommended_action'), 40)}</code>")
        flags = [lbl for k, lbl in (("k8s_guard_active", "K8s Guard"), ("slo_tagging_ready", "SLO"), ("autoresponder_ready", "מענה אוטומטי")) if chk.get(k) is True]
        if flags:
            out.append("• <b>בדיקות מוכנות:</b> " + " · ".join(f"✅ {f}" for f in flags))
    elif key == "federate":
        for p in [x for x in (d.get("presets") or ([d["preset"]] if isinstance(d.get("preset"), dict) else [])) if isinstance(x, dict)][:5]:
            out.append(f"• <b>{_esc(p.get('name') or p.get('preset_id'), 48)}</b> (<code>{_esc(p.get('preset_id'), 32)}</code>) · {'🔒 Read-Only' if p.get('read_only', True) else 'Write'}")
            if p.get("summary_he"):
                out.append(f"  {_esc(p.get('summary_he'), 140)}")
            if repo := _safe_https(p.get("repo_url")):
                out.append(f'  <a href="{repo}">GitHub</a>')
    return out


def format_oref_v4b_html_card(sub: str, data: dict[str, Any]) -> str:
    """Render an XSS-safe, PII-masked Telegram HTML card for `/oref family|continuity|federate`."""
    d, key = _as_dict(data), str(sub or "family").strip().lower()
    if d.get("ok") is False:
        return f"⛔ <b>פיקוד העורף ({_esc(key, 16)})</b>\n• <b>קוד:</b> <code>{_esc(d.get('error_code') or 'ERROR', 48)}</code> · {_esc(d.get('message') or 'הבקשה נדחתה או נכשלה.', 180)}{_footer(d)}"
    chat_line = [f"• <b>צ'אט:</b> <code>{_esc(s48b.mask_chat_id(d.get('chat_id')), 20)}</code>"] if d.get("chat_id") else []
    return "\n".join([f"🛡️ <b>פיקוד העורף — {_esc(_TITLES.get(key, key), 48)}</b>", *chat_line, *_format_body(key, d), _footer(d)])


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed sending /oref v4b card to chat=%s", s48b.mask_chat_id(chat_id))
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    await send_fn(chat_id, text, **{k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)})


def _parse_args(sub: str, arg: str, *, tenant_id: str, role: str) -> tuple[str, dict[str, Any]]:
    parts = (arg or "").strip().split(maxsplit=1)
    head, rest = (parts[0].lower() if parts else ""), (parts[1].strip() if len(parts) > 1 else "")
    kw: dict[str, Any] = {"tenant_id": tenant_id, "caller_role": role}
    if sub == "family":
        action = _FAM_SUB.get(head, "escalation_status")
        kw.update({"message_text": rest} if action == "propose_calm_broadcast" else {"session_id": (rest if head in _FAM_SUB else arg.strip())})
        return action, kw
    if sub == "continuity":
        action, toks = _CONT_SUB.get(head, "continuity_status"), rest.split(maxsplit=1)
        if action == "propose_k8s_freeze":
            kw.update({"namespace": toks[0] if toks else "default", "deployment": toks[1] if len(toks) > 1 else ""})
        elif action == "propose_slo_tag":
            kw.update({"service": toks[0] if toks else "", "incident_id": toks[1] if len(toks) > 1 else ""})
        elif action == "propose_autoresponder":
            kw["reason"] = rest
        return action, kw
    if not head or head == "list":
        return "list_presets", kw
    if head in ("register", "propose"):
        toks = rest.split(maxsplit=1)
        return "register_preset", {**kw, "preset_id": toks[0] if toks else "", "endpoint_url": toks[1] if len(toks) > 1 else None}
    return "get_preset", {**kw, "preset_id": head}


async def _invoke(key: str, action: str, kw: dict[str, Any], mcp_caller: Callable[..., Any] | None) -> dict[str, Any]:
    if mcp_caller is not None:
        raw = mcp_caller(sub=key, action=action, **kw)
        return _as_dict(await raw if inspect.isawaitable(raw) else raw)
    if key == "federate":
        if action == "list_presets":
            return {"ok": True, "read_only": True, "executed_write": False, "presets": fed.list_federation_presets(), "safety_disclaimer": s48b.OREF_V4_DISCLAIMER}
        if action == "get_preset":
            return {"ok": True, "read_only": True, "executed_write": False, "preset": fed.get_federation_preset(str(kw.get("preset_id") or "")), "safety_disclaimer": s48b.OREF_V4_DISCLAIMER}
        return fed.build_preset_registration_proposal(str(kw.get("preset_id") or ""), endpoint_url=kw.get("endpoint_url"), caller_role=str(kw.get("caller_role") or "viewer"), tenant_id=str(kw.get("tenant_id") or "default"))
    mod_name, fn_name = ("tools_oref_family", "oref_family_comm_ops") if key == "family" else ("tools_oref_continuity", "oref_continuity_ops")
    raw = getattr(importlib.import_module(f"services.mcp_server_service.{mod_name}"), fn_name)(action=action, **kw)
    return _as_dict(await raw if inspect.isawaitable(raw) else raw)


async def handle_oref_v4b_command(
    chat_id: str, sub: str, arg: str = "", *, user_role: str = "viewer", tenant_id: str = "default",
    send_fn: Any | None = None, reply_markup: dict[str, Any] | None = None, mcp_caller: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/oref family | continuity | federate` with validation, RBAC, and XSS-safe HTML."""
    clean_chat = str(chat_id or "").strip()
    if not _CHAT_ID_RE.match(clean_chat):
        return {"ok": False, "source": "telegram", "type": "oref_v4b_invalid_chat", "error_code": s48b.OREF_V4_INVALID_INPUT, "status_code": 400, "executed_write": False}
    key, role, kb = str(sub or "").strip().lower(), str(getattr(user_role, "value", user_role) or "viewer").strip().lower(), (reply_markup if reply_markup is not None else _DEFAULT_KB)
    if key not in V4B_SUBCOMMANDS:
        err = {"ok": False, "error_code": s48b.OREF_V4_INVALID_INPUT, "message": "תת-פקודה לא תקינה.", "safety_disclaimer": s48b.OREF_V4_DISCLAIMER}
        card = format_oref_v4b_html_card(key, err)
        await _send_html(clean_chat, card, send_fn=send_fn, reply_markup=kb)
        return {**err, "source": "telegram", "type": "oref_v4b_unknown", "status_code": 400, "html": card}
    action, kw = _parse_args(key, arg, tenant_id=tenant_id, role=role)
    if (action in _WRITE_ACTIONS and role not in PHASE48B_OREF_WRITE_ROLES) or (action == "register_preset" and role != "admin"):
        err = {"ok": False, "error_code": s48b.FORBIDDEN, "message": "אין הרשאה מספקת לפעולה זו.", "executed_write": False, "safety_disclaimer": s48b.OREF_V4_DISCLAIMER}
        card = format_oref_v4b_html_card(key, err)
        await _send_html(clean_chat, card, send_fn=send_fn, reply_markup=kb)
        return {**err, "source": "telegram", "type": f"oref_{key}_forbidden", "status_code": 403, "html": card}
    try:
        res = await _invoke(key, action, kw, mcp_caller)
    except s48b.OrefV4Error as exc:
        res = {"ok": False, "status_code": exc.status_code, "error_code": exc.code, "message": str(exc), "executed_write": False, "safety_disclaimer": s48b.OREF_V4_DISCLAIMER}
    except Exception:
        logger.warning("oref v4b %s/%s failed for chat=%s", key, action, s48b.mask_chat_id(clean_chat))
        res = {"ok": False, "status_code": 503, "error_code": s48b.OREF_V4_UPSTREAM_UNAVAILABLE, "message": "השירות אינו זמין כרגע.", "safety_disclaimer": s48b.OREF_V4_DISCLAIMER}
    card = format_oref_v4b_html_card(key, res)
    await _send_html(clean_chat, card, send_fn=send_fn, reply_markup=kb)
    status = int(res.get("status_code") or (200 if res.get("ok", True) else 400))
    return {"ok": bool(res.get("ok", True)), "source": "telegram", "type": f"oref_{key}", "action": action, "status_code": status, "parse_mode": "HTML", "executed_write": bool(res.get("executed_write", False)), "html": card, "reply_markup": kb, "data": res}


__all__ = ["V4B_SUBCOMMANDS", "format_oref_v4b_html_card", "handle_oref_v4b_command"]
