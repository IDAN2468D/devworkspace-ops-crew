"""Phase 42: Telegram `/bills` command handler for Israeli gov bills & appeals."""

from __future__ import annotations

import html
import inspect
import json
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
from shared.il_bills_guard import is_forbidden_payment, sanitize_and_redact_il_bill
from shared.schemas_phase42_il_bills import (
    IL_BILL_DOC_TOO_LARGE,
    IL_BILL_PAYMENT_FORBIDDEN,
    MAX_DOC_BYTES,
)

logger = logging.getLogger(__name__)
IL_BILLS_COMMANDS: frozenset[str] = frozenset({"/bills"})
IL_BILLS_HELP_LINE = "- `/bills [summary | parse | anomalies | renewals | appeal | save | send]` — חשבונות ישראליים, חריגות, חידושים וטיוטות ערעור (`radar`/`urgent` נתמכים; תשלום אוטומטי חסום)"
NON_LEGAL_ADVICE_NOTICE = "הבהרה: מסמך זה אינו מהווה ייעוץ משפטי ומהווה טיוטה אוטומטית לבדיקתך בלבד."
_CB_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]")
_SECRET_RE = re.compile(r"(?:Bearer\s+[A-Za-z0-9._~+/=-]{8,}|\b(?:sk-|ghp_|github_pat_|xox[baprs]-|AIza|AKIA)[A-Za-z0-9_-]{6,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|(?:api[_-]?key|token|secret)\s*[=:]\s*['\"]?[A-Za-z0-9._~+/=-]{6,}['\"]?)", re.I)
_RISK_ICON = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🟢"}
_RENEWAL_ICON = {"ok": "🟢", "upcoming_30d": "🟡", "warning_14d": "🟠", "critical_3d": "🔴", "overdue": "⛔"}
_SAVE_KEYS = {"bill_id", "provider", "category", "amount", "currency", "due_date", "reference_number", "doc_text"}


def _scrub(val: Any) -> str: return sanitize_and_redact_il_bill(_SECRET_RE.sub("[REDACTED]", "" if val is None else str(val)))[0]
def _esc(val: Any, limit: int = 160) -> str: return html.escape(_scrub(val)[:limit], quote=True)
def _fmt_ttl(ttl: Any) -> str:
    try:
        return f"{int(ttl)}s"
    except (TypeError, ValueError):
        return _esc(ttl, 16)
def _as_dict(value: Any) -> dict[str, Any]: return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})
def _mcp_base_url() -> str: return (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVER_SERVICE_URL") or os.getenv("CUSTOM_MCP_URL") or "").strip().rstrip("/")


def _build_il_bills_markup(bill_id: str = "") -> dict[str, Any]:
    bid = _CB_SAFE_RE.sub("", (bill_id or "all").lower())[:28] or "all"
    return {"inline_keyboard": [[{"text": t, "callback_data": f"{p}:{bid}"[:64]} for t, p in (("🚨 חריגות", "bills_anomalies"), ("📅 חידושים", "bills_renewals"), ("📝 ערעור", "bills_appeal"))]]}


def _format_bills_summary(summary: dict[str, Any]) -> list[str]:
    parts: list[str] = []
    if (rec := summary.get("total_records", summary.get("records_count"))) is not None: parts.append(f"חשבונות: <code>{_esc(rec, 8)}</code>")  # noqa: E701
    if (chk := summary.get("checked")) is not None: parts.append(f"נבדקו: <code>{_esc(chk, 8)}</code>")  # noqa: E701
    if (anom := summary.get("anomalies_count")) is not None: parts.append(f"חריגות: <code>{_esc(anom, 8)}</code>")  # noqa: E701
    if (dup := summary.get("duplicates_count")) is not None: parts.append(f"כפילויות: <code>{_esc(dup, 8)}</code>")  # noqa: E701
    if (ren := summary.get("total_renewals", summary.get("renewals_count", summary.get("total")))) is not None: parts.append(f"חידושים: <code>{_esc(ren, 8)}</code>")  # noqa: E701
    if (urg := summary.get("urgent_renewals_count", summary.get("urgent_count"))) is not None: parts.append(f"דחופים: <code>{_esc(urg, 8)}</code>")  # noqa: E701
    return ["\n<b>סיכום:</b>", "• " + " · ".join(parts)] if parts else [f"\n<pre>{_esc(json.dumps(summary, ensure_ascii=False), 320)}</pre>"]


def format_il_bills_card_html(result: dict[str, Any]) -> str:
    """Render an XSS-escaped, PII-redacted Hebrew HTML card for Phase 42 bills ops."""
    data = _as_dict(result)
    action = str(data.get("action") or "summary")
    is_hitl = action in ("save", "send") or data.get("status") == "pending_hitl" or bool(data.get("hitl_action_type"))
    risk = str(data.get("risk_level") or ("CRITICAL" if action == "send" else "MEDIUM")).upper()
    badge = f"HITL {_esc(risk, 16)} {_RISK_ICON.get(risk, '🟡')}" if is_hitl else "Read-Only 🟢"
    lines = [f"🧾 <b>חשבונות וביורוקרטיה (IL)</b> · <i>{badge}</i>", f"• <b>{_esc(action, 24)}</b> · <code>{_esc(data.get('tenant_id') or 'default', 40)}</code>"]
    if is_hitl:
        if (ttl := data.get("ttl_seconds")) is not None: lines.append(f"• <b>TTL:</b> <code>{_fmt_ttl(ttl)}</code> · <b>Auto-Approve:</b> <code>{bool(data.get('allow_auto_approve', False))}</code>")  # noqa: E701
        if hitl_type := data.get("hitl_action_type"): lines.append(f"• <b>HITL Action:</b> <code>{_esc(hitl_type, 40)}</code>")  # noqa: E701
        if prev := data.get("dry_run_preview"): lines.append(f"\n<pre>{_esc(json.dumps(prev, ensure_ascii=False) if isinstance(prev, dict) else prev, 320)}</pre>")  # noqa: E701
        rcpt = data.get("ledger_receipt") if isinstance(data.get("ledger_receipt"), dict) else {}
        if sig := str(rcpt.get("jws_signature") or rcpt.get("signature") or ""): lines.append(f"🔐 <b>Signature:</b> <code>{_esc(sig[:24], 24)}…</code>")  # noqa: E701
    if isinstance(pb := data.get("parsed_bill"), dict) and pb:
        amt = f"{pb.get('amount')} {pb.get('currency') or 'ILS'}" if pb.get("amount") is not None else "לא זוהה"
        lines.append(f"\n<b>חשבון שנותח:</b> {_esc(pb.get('provider') or 'לא ידוע', 48)} (<code>{_esc(pb.get('category'), 24)}</code>)\n• סכום: <code>{_esc(amt, 28)}</code> · תאריך יעד: <code>{_esc(pb.get('due_date') or '—', 20)}</code>")
        if pb.get("untrusted_data"): lines.append(f"<pre>{_esc(pb.get('untrusted_data'), 220)}</pre>")  # noqa: E701
    if anoms := [a for a in (data.get("anomalies") or []) if isinstance(a, dict) and a.get("is_anomaly")][:8]:
        lines.append("\n<b>חריגות שזוהו:</b>")
        lines.extend(f"• 🚨 <b>{_esc(a.get('provider') or a.get('category'), 40)}</b>: <code>{_esc(a.get('amount'), 16)} {_esc(a.get('currency') or 'ILS', 6)}</code> (+{_esc(a.get('spike_pct'), 10)}%{' · כפילות' if a.get('is_duplicate') else ''})" for a in anoms)
    elif action == "anomalies" and not is_hitl: lines.append("\n✅ <i>לא נמצאו חריגות או כפילויות חיוב.</i>")  # noqa: E701
    if rens := [r for r in (data.get("renewals") or []) if isinstance(r, dict)][:8]:
        lines.append("\n<b>חידושים קרובים:</b>")
        lines.extend(f"• {_RENEWAL_ICON.get(str(r.get('severity') or 'ok'), '🟡')} <b>{_esc(r.get('category'), 24)}</b> — {_esc(r.get('provider'), 36)}: <code>{_esc(r.get('due_date'), 20)}</code> ({_esc(r.get('days_remaining'), 6)} ימים)" for r in rens)
    if isinstance(summary := data.get("summary"), dict) and summary and (action == "summary" or not (anoms or rens)):
        lines.extend(_format_bills_summary(summary))
        if summary.get("total_records", summary.get("records_count")) == 0 and not (anoms or rens):
            lines.append("• <i>אין חשבונות שמורים עדיין — שלח <code>/bills parse &lt;טקסט חשבון&gt;</code>.</i>")
    if draft := data.get("appeal_draft"):
        txt = draft.get("letter") or draft.get("letter_he") or draft.get("text") or json.dumps(draft, ensure_ascii=False) if isinstance(draft, dict) else str(draft)
        lines.append(f"\n<b>טיוטת ערעור (מצונזרת):</b>\n<pre>{_esc(txt, 500)}</pre>")
    if masked := data.get("masked_entities"): lines.append(f"🧹 <i>צונזרו {len(masked)} פריטי PII רגישים.</i>")  # noqa: E701
    if msg := str(data.get("message") or "").strip(): lines.append(f"ℹ️ {_esc(msg, 180)}")  # noqa: E701
    if action in ("appeal", "send") or bool(draft): lines.append(f"\n⚖️ <i>{_esc(NON_LEGAL_ADVICE_NOTICE, 180)}</i>")  # noqa: E701
    lines.append("\n🛡️ <i>תשלום אוטומטי מושבת (403 IL_BILL_PAYMENT_FORBIDDEN)</i>")
    return "\n".join(lines)


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None: payload["reply_markup"] = reply_markup  # noqa: E701
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload): logger.warning("Failed to deliver /bills HTML card to chat_id=%s", chat_id)  # noqa: E701
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    await send_fn(chat_id, text, **{k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)})


async def _invoke_il_bills(action: str, *, mcp_caller: Callable[..., Any] | None, **kwargs: Any) -> dict[str, Any]:
    if mcp_caller is not None:
        res = mcp_caller(action=action, **kwargs)
        return _as_dict(await res if inspect.isawaitable(res) else res)
    if base_url := _mcp_base_url():
        hdrs = {"X-Tenant-ID": str(kwargs.get("tenant_id") or "default"), "X-User-Role": str(kwargs.get("caller_role") or "viewer"), "X-MCP-Caller": "notification-service"}
        if tok := os.getenv("MCP_BEARER_TOKEN", "").strip(): hdrs["Authorization"] = f"Bearer {tok}"  # noqa: E701
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(f"{base_url}/api/v1/mcp-server/tools/il_gov_bills_ops", json={"action": action, **kwargs}, headers=hdrs)
        if resp.status_code >= 400:
            body = resp.json() if "json" in resp.headers.get("content-type", "") else {}
            return {"ok": False, "status_code": resp.status_code, "error_code": str(body.get("error_code") or "MCP_UPSTREAM_ERROR"), "message": str(body.get("detail") or body.get("message") or "")[:200]}
        data = resp.json()
        return _as_dict(data["result"] if isinstance(data, dict) and isinstance(data.get("result"), dict) else data)
    from services.mcp_server_service.tools_il_bills import il_gov_bills_ops
    res = il_gov_bills_ops(action=action, **kwargs)
    return _as_dict(await res if inspect.isawaitable(res) else res)


async def _fail(chat_id: str, send_fn: Any | None, msg: str, sub: str, code: int, err: str) -> dict[str, Any]:
    await _send_html(chat_id, msg, send_fn=send_fn)
    return {"ok": False, "status_code": code, "source": "telegram", "type": f"bills_{sub}", "error_code": err, "parse_mode": "HTML"}


async def handle_il_bills_command(
    chat_id: str, args: str = "", *, user_role: str = "viewer", user_id: int | str | None = None,
    requested_by: str = "telegram_user", tenant_id: str = "default", send_fn: Any | None = None, mcp_caller: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/bills [summary|parse|anomalies|renewals|appeal|save|send]`."""
    del user_id, requested_by
    raw = (args or "").strip()
    parts = raw.split()
    sub, rest = (parts[0].lower() if parts else "summary"), (raw[len(parts[0]):].strip() if parts else "")
    if is_forbidden_payment(sub): return await _fail(chat_id, send_fn, f"⛔ תשלום אוטומטי מושבת לפי מדיניות אבטחה (<code>{IL_BILL_PAYMENT_FORBIDDEN}</code> · HTTP 403).", sub, 403, IL_BILL_PAYMENT_FORBIDDEN)  # noqa: E701
    role = str(getattr(user_role, "value", user_role) or "viewer")
    kwargs: dict[str, Any] = {"tenant_id": tenant_id, "caller_role": role}
    action = {"radar": "summary", "urgent": "renewals"}.get(sub, sub)
    if action == "parse":
        if not rest: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/bills parse &lt;טקסט חשבון&gt;</code>", sub, 400, "MISSING_DOC_TEXT")  # noqa: E701
        if len(rest.encode("utf-8")) > MAX_DOC_BYTES: return await _fail(chat_id, send_fn, f"⛔ המסמך חורג מ-{MAX_DOC_BYTES} בתים (<code>{IL_BILL_DOC_TOO_LARGE}</code>).", sub, 413, IL_BILL_DOC_TOO_LARGE)  # noqa: E701
        kwargs["doc_text"] = rest
    elif action == "appeal":
        if len(parts) >= 2: kwargs["bill_id"] = parts[1]  # noqa: E701
        if len(parts) >= 3: kwargs["appeal_reason"] = " ".join(parts[2:])  # noqa: E701
    elif action == "save":
        if not rest: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/bills save &lt;json | טקסט&gt;</code>", sub, 400, "MISSING_SAVE_PAYLOAD")  # noqa: E701
        try: obj = json.loads(rest) if rest.startswith("{") else None  # noqa: E701
        except json.JSONDecodeError: return await _fail(chat_id, send_fn, "⚠️ JSON לא תקין ב-<code>/bills save</code>.", sub, 400, "INVALID_JSON_ARGS")  # noqa: E701
        if isinstance(obj, dict):
            if is_forbidden_payment(sub, obj): return await _fail(chat_id, send_fn, f"⛔ תשלום אוטומטי מושבת לפי מדיניות אבטחה (<code>{IL_BILL_PAYMENT_FORBIDDEN}</code> · HTTP 403).", sub, 403, IL_BILL_PAYMENT_FORBIDDEN)  # noqa: E701
            kwargs.update({k: v for k, v in obj.items() if k in _SAVE_KEYS})
        else: kwargs["doc_text"] = rest  # noqa: E701
    elif action == "send":
        if len(parts) < 2: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/bills send &lt;bill_id&gt; [סיבה]</code>", sub, 400, "MISSING_BILL_ID")  # noqa: E701
        kwargs["bill_id"] = parts[1]
        if len(parts) >= 3: kwargs["appeal_reason"] = " ".join(parts[2:])  # noqa: E701
    elif action not in ("summary", "anomalies", "renewals"):
        return await _fail(chat_id, send_fn, f"ℹ️ <b>שימוש:</b> <code>{_esc(IL_BILLS_HELP_LINE[2:], 220)}</code>", "help", 400, "UNKNOWN_SUBCOMMAND")
    try: res = await _invoke_il_bills(action, mcp_caller=mcp_caller, **kwargs)  # noqa: E701
    except Exception:
        logger.warning("il_gov_bills_ops invocation failed for action=%s", action)
        return await _fail(chat_id, send_fn, "⚠️ שירות החשבונות והביורוקרטיה אינו זמין כרגע.", sub, 502, "MCP_UPSTREAM_ERROR")
    if res.get("ok") is False:
        code, err = int(res.get("status_code") or 400), str(res.get("error_code") or "MCP_UPSTREAM_ERROR")
        return await _fail(chat_id, send_fn, f"⛔ הפעולה נדחתה (<code>{_esc(err, 40)}</code> · HTTP {code}).", sub, code, err)
    bid = str(kwargs.get("bill_id") or (res.get("parsed_bill") or {}).get("bill_id") or "all") if isinstance(res.get("parsed_bill"), dict) or kwargs.get("bill_id") else "all"
    card = format_il_bills_card_html({**res, "action": res.get("action") or action, "tenant_id": res.get("tenant_id") or tenant_id})
    kb = _build_il_bills_markup(bid)
    await _send_html(chat_id, card, send_fn=send_fn, reply_markup=kb)
    return {"ok": True, "status_code": 200, "source": "telegram", "type": f"bills_{action}", "parse_mode": "HTML", "executed_write": bool(res.get("executed_write", False)), "html": card, "reply_markup": kb, "result": res}


__all__ = ["IL_BILLS_COMMANDS", "IL_BILLS_HELP_LINE", "NON_LEGAL_ADVICE_NOTICE", "format_il_bills_card_html", "handle_il_bills_command"]
