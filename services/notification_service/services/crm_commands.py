"""Phase 40: Telegram `/crm` command handler with XSS-safe HTML Pipeline cards and inline buttons."""

from __future__ import annotations

import html
import inspect
import logging
import os
import re
from collections.abc import Callable
from typing import Any

import httpx

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)

logger = logging.getLogger(__name__)
CRM_COMMANDS: frozenset[str] = frozenset({"/crm"})
CRM_HELP_LINE = "- `/crm [pipeline | leads | deal <id> | add <name> | stage <deal_id> <stage>]` — ניהול CRM Pipeline (`Read-Only` + HITL לכתיבה)"
_STAGES = ("new", "qualified", "proposal", "negotiation", "won")
_STAGE_ICON = {"new": "🆕", "qualified": "🎯", "proposal": "📄", "negotiation": "🤝", "won": "🏆", "lost": "❌"}
_CB_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]")
def _esc(val: Any, limit: int = 120) -> str: return html.escape(str(val or "")[:limit], quote=True)
def _as_dict(value: Any) -> dict[str, Any]: return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})
def _mcp_base_url() -> str: return (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVER_SERVICE_URL") or os.getenv("CUSTOM_MCP_URL") or "").strip().rstrip("/")


def _next_stage(stage: str) -> str:
    cur = str(stage or "new").strip().lower()
    if cur in _STAGES and cur != "won":
        return _STAGES[_STAGES.index(cur) + 1]
    return "qualified" if cur != "won" else "won"


def _build_crm_markup(deal_id: str = "", stage: str = "new") -> dict[str, Any]:
    dep = _CB_SAFE_RE.sub("", deal_id or "deal_101")[:24] or "deal_101"
    nxt = _next_stage(stage)
    return {"inline_keyboard": [[
        {"text": "🔄 רענן Pipeline", "callback_data": "crm_refresh:pipeline"},
        {"text": "➡️ קדם שלב", "callback_data": f"crm_advance:{dep}:{nxt}"[:64]},
    ]]}


def format_crm_html_card(result: dict[str, Any]) -> str:
    """Render a zero-XSS escaped HTML CRM card for Telegram (`parse_mode='HTML'`)."""
    data = _as_dict(result)
    action = str(data.get("action") or ("proposal" if data.get("status") == "pending_hitl" else "pipeline"))
    is_hitl = data.get("status") == "pending_hitl"
    risk = _esc(data.get("risk_level") or "MEDIUM", 16)
    badge = f"HITL {risk} {'🔴' if risk == 'CRITICAL' else '🟠' if risk == 'HIGH' else '🟡'}" if is_hitl else "Read-Only 🟢"
    lines = [f"💼 <b>CRM Pipeline</b> · <i>{badge}</i>"]
    lines.append(f"• <b>{_esc(action, 24)}</b> · <code>{_esc(data.get('tenant_id') or 'default', 40)}</code>")

    if is_hitl:
        pid = _esc(data.get("hitl_approval_id") or data.get("proposal_id") or "", 40)
        lines.append(f"• <b>Proposal:</b> <code>{pid}</code>")
        if dep := data.get("deal_id"):
            lines.append(f"• <b>Deal:</b> <code>{_esc(dep, 40)}</code> → <b>{_esc(data.get('stage') or data.get('to_stage') or '', 24)}</b>")
        if prev := data.get("dry_run_preview"):
            lines.append(f"\n<pre>{_esc(prev, 320)}</pre>")
        if sig := str(data.get("ledger_signature") or ""):
            lines.append(f"🔐 <b>Signature:</b> <code>{_esc(sig[:24], 24)}…</code>")
        lines.append("\n🛡️ <i>פעולת כתיבה ממתינה לאישור HITL.</i>")
        return "\n".join(lines)

    stages = data.get("stages")
    if isinstance(stages, dict) and stages:
        cur = _esc(data.get("currency") or "ILS", 8)
        lines.append(f"• <b>סה״כ עסקאות:</b> {int(data.get('total_deals') or 0)} · <b>שווי:</b> <b>{float(data.get('total_value') or 0):,.0f} {cur}</b>")
        lines.append("\n<b>שלבי Pipeline:</b>")
        for st_name, st_info in list(stages.items())[:8]:
            info = st_info if isinstance(st_info, dict) else {}
            cnt, val = int(info.get("count") or 0), float(info.get("total_value") or info.get("value") or 0)
            lines.append(f"{_STAGE_ICON.get(str(st_name).lower(), '•')} <b>{_esc(st_name, 20)}</b>: {cnt} עסקאות · <code>{val:,.0f} {cur}</code>")
    if deals := [d for d in (data.get("deals") or []) if isinstance(d, dict)][:6]:
        lines.append("\n<b>עסקאות פתוחות:</b>")
        for d in deals:
            lines.append(f"• <code>{_esc(d.get('deal_id'), 24)}</code> <b>{_esc(d.get('title'), 56)}</b> · {_esc(d.get('stage'), 16)} · {float(d.get('value') or 0):,.0f} {_esc(d.get('currency') or 'ILS', 6)}")
    if isinstance(single := data.get("deal"), dict) and single:
        lines.append(f"\n<b>{_esc(single.get('title'), 80)}</b> (<code>{_esc(single.get('deal_id'), 32)}</code>)")
        lines.append(f"• חברה: {_esc(single.get('company_name') or '—', 60)} · שלב: <b>{_esc(single.get('stage'), 16)}</b> · שווי: <code>{float(single.get('value') or 0):,.0f} {_esc(single.get('currency') or 'ILS', 6)}</code>")
        if note := str(single.get("notes") or "").strip():
            lines.append(f"• הערות:\n<pre>{_esc(note, 300)}</pre>")
    if leads := [ld for ld in (data.get("leads") or []) if isinstance(ld, dict)][:8]:
        lines.append("\n<b>לידים:</b>")
        for ld in leads:
            lines.append(f"• <code>{_esc(ld.get('lead_id'), 24)}</code> <b>{_esc(ld.get('name'), 48)}</b> ({_esc(ld.get('company_name') or '—', 40)}) · {_esc(ld.get('status') or 'open', 16)}")
    lines.append("\n🛡️ <i>קריאה בלבד — בידוד tenant_id מלא.</i>")
    return "\n".join(lines)


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed to deliver /crm HTML card to chat_id=%s", chat_id)
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)}
    await send_fn(chat_id, text, **kw)


async def _invoke_mcp(action: str, *, mcp_caller: Callable[..., Any] | None, **kwargs: Any) -> dict[str, Any]:
    if mcp_caller is not None:
        res = mcp_caller(action=action, **kwargs)
        return _as_dict(await res if inspect.isawaitable(res) else res)
    if base_url := _mcp_base_url():
        hdrs = {"X-Tenant-ID": str(kwargs.get("tenant_id") or "default"), "X-User-Role": str(kwargs.get("caller_role") or "viewer"), "X-MCP-Caller": "notification-service"}
        if tok := os.getenv("MCP_BEARER_TOKEN", "").strip(): hdrs["Authorization"] = f"Bearer {tok}"  # noqa: E701
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(f"{base_url}/api/v1/mcp-server/tools/crm_core_ops", json={"action": action, **kwargs}, headers=hdrs)
        if resp.status_code >= 400:
            body = resp.json() if "json" in resp.headers.get("content-type", "") else {}
            return {"ok": False, "status_code": resp.status_code, "error_code": str(body.get("error_code") or ("FORBIDDEN" if resp.status_code == 403 else "CRM_ERROR")), "error": str(body.get("detail") or body.get("error") or "")[:200]}
        data = resp.json()
        return _as_dict(data["result"] if isinstance(data, dict) and isinstance(data.get("result"), dict) else data)
    from services.mcp_server_service.tools_crm import crm_core_ops
    res = crm_core_ops(action=action, **kwargs)
    return _as_dict(await res if inspect.isawaitable(res) else res)


async def _fail(chat_id: str, send_fn: Any | None, msg: str, sub: str, code: int, err: str) -> dict[str, Any]:
    await _send_html(chat_id, msg, send_fn=send_fn)
    return {"ok": False, "status_code": code, "source": "telegram", "type": f"crm_{sub}", "error_code": err, "parse_mode": "HTML"}


async def handle_crm_command(
    chat_id: str, raw_args: str = "", *, user_role: str = "viewer", user_id: int | str | None = None,
    tenant_id: str = "default", mcp_caller: Callable[..., Any] | None = None, send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/crm [pipeline|leads|deal <id>|add <name>|stage <deal_id> <stage>]`."""
    del user_id
    parts = (raw_args or "").strip().split()
    sub, role = (parts[0].lower() if parts else "pipeline"), str(getattr(user_role, "value", user_role) or "viewer")
    kwargs: dict[str, Any] = {"tenant_id": tenant_id, "caller_role": role}
    if sub in ("pipeline", "leads"):
        action = sub
    elif sub == "deal":
        if len(parts) < 2: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/crm deal &lt;deal_id&gt;</code>", sub, 400, "MISSING_DEAL_ID")  # noqa: E701
        action, kwargs["deal_id"] = "deal", parts[1]
    elif sub == "add":
        if len(parts) < 2: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/crm add &lt;name&gt;</code>", sub, 400, "MISSING_LEAD_NAME")  # noqa: E701
        action, kwargs["name"] = "propose_create_lead", " ".join(parts[1:])
    elif sub == "stage":
        if len(parts) < 3: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/crm stage &lt;deal_id&gt; &lt;stage&gt;</code>", sub, 400, "MISSING_STAGE_ARGS")  # noqa: E701
        action, kwargs["deal_id"], kwargs["stage"] = "propose_stage_transition", parts[1], parts[2]
    else:
        return await _fail(chat_id, send_fn, "ℹ️ <b>שימוש:</b> <code>/crm [pipeline | leads | deal &lt;id&gt; | add &lt;name&gt; | stage &lt;deal_id&gt; &lt;stage&gt;]</code>", "help", 400, "UNKNOWN_SUBCOMMAND")

    try:
        res = await _invoke_mcp(action, mcp_caller=mcp_caller, **kwargs)
    except Exception:
        logger.warning("crm_core_ops call failed")
        return await _fail(chat_id, send_fn, "⚠️ שירות ה-CRM MCP אינו זמין כרגע. נסה שוב בעוד רגע.", sub, 502, "UPSTREAM_ERROR")
    if res.get("ok") is False:
        code, err = int(res.get("status_code") or 400), str(res.get("error_code") or "CRM_ERROR")
        msg = "⛔ הגישה נחסמה ע\"י מדיניות Zero-Trust / RBAC." if code == 403 else "⚠️ הרשומה לא נמצאה ב-tenant הנוכחי." if code == 404 else f"⚠️ פעולת CRM נכשלה ({_esc(err, 40)})."
        return await _fail(chat_id, send_fn, msg, sub, code, err)
    first_deal = (res.get("deal") if isinstance(res.get("deal"), dict) else None) or next((d for d in (res.get("deals") or []) if isinstance(d, dict) and str(d.get("stage") or "").lower() not in ("won", "lost")), {})
    card = format_crm_html_card({**res, "action": res.get("action") or action, "tenant_id": res.get("tenant_id") or tenant_id})
    kb = _build_crm_markup(str(kwargs.get("deal_id") or first_deal.get("deal_id") or "deal_101"), str(first_deal.get("stage") or "new"))
    await _send_html(chat_id, card, send_fn=send_fn, reply_markup=kb)
    return {"ok": True, "status_code": 200, "source": "telegram", "type": f"crm_{sub}", "parse_mode": "HTML", "executed_write": bool(res.get("executed_write", False)), "html": card, "reply_markup": kb, "result": res}


__all__ = ["CRM_COMMANDS", "CRM_HELP_LINE", "format_crm_html_card", "handle_crm_command"]
