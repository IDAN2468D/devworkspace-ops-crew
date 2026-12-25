"""Phase 38: Telegram `/browse` command handler with escaped HTML comparison cards."""
from __future__ import annotations

import html
import inspect
import logging
import re
from collections.abc import Callable
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)

logger = logging.getLogger(__name__)
BROWSE_COMMANDS: frozenset[str] = frozenset({"/browse"})
BROWSE_HELP_LINE = "- `/browse [compare <מוצר> | <משימה> | status <run_id>]` — סוכן דפדפן אוטונומי (`Read-Only` + כרטיס HTML)"
_URL_RE = re.compile(r"(?:https?|file)://[^\s<>]+|javascript:[^\s<>]+", re.I)
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f\s]")


def _safe_https_url(raw: Any) -> str | None:
    url = str(raw or "").strip()
    return url if url.lower().startswith("https://") and not _CTRL_RE.search(url) else None


def _as_dict(value: Any) -> dict[str, Any]:
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})


def _build_handoff_markup(run_id: str) -> dict[str, Any]:
    cb = f"autopilot_handoff:{re.sub(r'[^A-Za-z0-9_-]', '', run_id or 'latest')[:40]}"
    return {"inline_keyboard": [[{"text": "💻 שמור ב-Notepad (/autopilot)", "callback_data": cb}]]}


def format_browse_html_card(result: dict[str, Any]) -> str:
    """Render a zero-XSS escaped HTML comparison card for Telegram (`parse_mode='HTML'`)."""
    data = _as_dict(result)
    run_id, query = html.escape(str(data.get("run_id") or "")[:64]), html.escape(str(data.get("query") or "")[:160])
    domains = [html.escape(str(d)[:64]) for d in (data.get("domains_visited") or [])[:3]]
    dur = int(data.get("duration_ms") or 0) if str(data.get("duration_ms") or "").isdigit() else 0
    lines = ["🌐 <b>סוכן דפדפן אוטונומי</b> · <i>Read-Only 🟢</i>"]
    if query:
        lines.append(f"• <b>חיפוש:</b> {query}")
    meta = ([f"<code>{run_id}</code>"] if run_id else []) + ([f"{len(domains)} אתרים ({', '.join(domains)})"] if domains else []) + ([f"{dur}ms"] if dur else [])
    if meta:
        lines.append("• " + " · ".join(meta))
    offers = [o for o in (data.get("offers") or []) if isinstance(o, dict)][:6]
    if offers:
        lines.append("\n<b>הצעות מדורגות:</b>")
        for idx, o in enumerate(offers, start=1):
            site, title = html.escape(str(o.get("site") or "Site")[:40]), html.escape(str(o.get("title") or "")[:90])
            pr = o.get("price")
            p_str = f"{float(pr):,.2f}" if isinstance(pr, (int, float)) and not isinstance(pr, bool) else html.escape(str(pr or "—"))
            cur, stock = html.escape(str(o.get("currency") or "ILS")[:8]), "✅" if o.get("in_stock", True) else "⚠️"
            lbl = f"{site} — {title}" if title else site
            item = f'<a href="{html.escape(u, quote=True)}">{lbl}</a>' if (u := _safe_https_url(o.get("url"))) else f"<b>{lbl}</b>"
            lines.append(f"{idx}. {item} · <b>{p_str} {cur}</b> {stock}")
    elif summary := str(data.get("summary_text") or "").strip():
        lines.append(f"\n{html.escape(summary[:600])}")
    lines.append("\n🛡️ <i>קריאה בלבד — ללא שליחת טפסים או שינוי מצב.</i>")
    return "\n".join(lines)


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed to deliver /browse HTML card to chat_id=%s", chat_id)
        return
    try:
        params = inspect.signature(send_fn).parameters
        any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)}
        await send_fn(chat_id, text, **kw)
    except Exception:
        logger.warning("Custom send_fn failed for /browse response")


async def _invoke_mcp(action: str, *, mcp_caller: Callable[..., Any] | None, **kwargs: Any) -> dict[str, Any]:
    if (fn := mcp_caller) is None:
        from services.mcp_server_service.tools_browser_use import autonomous_browser_use
        fn = autonomous_browser_use
    res = fn(action=action, **kwargs)
    return _as_dict(await res if inspect.isawaitable(res) else res)


async def _fail(chat_id: str, send_fn: Any | None, msg: str, sub: str, code: int, err: str) -> dict[str, Any]:
    await _send_html(chat_id, msg, send_fn=send_fn)
    return {"ok": False, "status_code": code, "source": "telegram", "type": f"browse_{sub}", "error_code": err, "parse_mode": "HTML"}


async def handle_browse_command(
    chat_id: str, raw_args: str = "", *, user_role: str = "viewer", user_id: int | str | None = None,
    tenant_id: str = "default", mcp_caller: Callable[..., Any] | None = None, send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/browse [compare <product> | <task> | status <run_id>]`."""
    del user_id
    stripped = (raw_args or "").strip()
    if not stripped:
        return await _fail(chat_id, send_fn, "ℹ️ <b>שימוש:</b> <code>/browse [compare &lt;מוצר&gt; | &lt;משימה&gt; | status &lt;run_id&gt;]</code>", "help", 400, "MISSING_TASK")
    sub_tok, _, tail = stripped.partition(" ")
    sub, role = sub_tok.lower(), str(getattr(user_role, "value", user_role) or "viewer")

    if sub == "status":
        run_id = tail.strip().split()[0] if tail.strip() else ""
        if not run_id:
            return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/browse status &lt;run_id&gt;</code>", "status", 400, "MISSING_RUN_ID")
        try:
            res = await _invoke_mcp("status", mcp_caller=mcp_caller, run_id=run_id, tenant_id=tenant_id, caller_role=role)
        except Exception:
            logger.warning("Browse status call failed")
            return await _fail(chat_id, send_fn, "⚠️ לא ניתן לשלוף את סטטוס הריצה כרגע. נסה שוב בעוד רגע.", "status", 502, "UPSTREAM_ERROR")
        if res.get("ok") is False or not res:
            return await _fail(chat_id, send_fn, f"ℹ️ לא נמצאה ריצת דפדפן <code>{html.escape(run_id[:64])}</code>.", "status", int(res.get("status_code") or 404), str(res.get("error_code") or "RUN_NOT_FOUND"))
        card = format_browse_html_card(res)
        await _send_html(chat_id, card, send_fn=send_fn)
        return {"ok": True, "status_code": 200, "source": "telegram", "type": "browse_status", "run_id": str(res.get("run_id") or run_id), "parse_mode": "HTML", "html": card, "result": res}

    urls = _URL_RE.findall(stripped)
    action, query = ("compare" if sub == "compare" or not urls else "browse"), (tail.strip() if sub == "compare" else stripped)
    if sub == "compare" and not query:
        return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/browse compare &lt;מוצר&gt;</code>", "compare", 400, "MISSING_QUERY")
    try:
        res = await _invoke_mcp(action, mcp_caller=mcp_caller, query=query, goal=stripped, target_urls=urls or None, tenant_id=tenant_id, caller_role=role)
    except Exception:
        logger.warning("Browse command execution failed")
        return await _fail(chat_id, send_fn, "⚠️ שירות הדפדפן האוטונומי אינו זמין כרגע. נסה שוב בעוד רגע.", action, 502, "UPSTREAM_ERROR")
    if res.get("ok") is False:
        code, err = int(res.get("status_code") or 400), str(res.get("error_code") or "BROWSER_ERROR")
        msg = "⛔ כתובת היעד נחסמה ע\"י מדיניות הבטיחות של הדפדפן." if code == 403 else "⚠️ מגבלת תוכנית הדפדפן חרגה (עד 8 צעדים, 3 אתרים, 30 שניות)." if err == "BROWSER_PLAN_LIMIT_EXCEEDED" else "⚠️ הבקשה לדפדפן נכשלה."
        return await _fail(chat_id, send_fn, msg, action, code, err)
    run_id = str(res.get("run_id") or "")
    card, kb = format_browse_html_card(res), _build_handoff_markup(run_id)
    await _send_html(chat_id, card, send_fn=send_fn, reply_markup=kb)
    return {"ok": True, "status_code": 200, "source": "telegram", "type": f"browse_{action}", "run_id": run_id, "parse_mode": "HTML", "executed_write": False, "html": card, "reply_markup": kb, "result": res}


__all__ = ["BROWSE_COMMANDS", "BROWSE_HELP_LINE", "format_browse_html_card", "handle_browse_command"]
