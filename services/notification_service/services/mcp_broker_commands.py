"""Phase 41: Telegram `/mcp` command handler with XSS-safe HTML cards and inline buttons."""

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

logger = logging.getLogger(__name__)
MCP_COMMANDS: frozenset[str] = frozenset({"/mcp"})
MCP_HELP_LINE = "- `/mcp [list | health [server] | discover <server> | call <server> <tool> [json_args] | register <server> <url> <vault_ref> | remove <server>]` — פדרציית שרתי MCP חיצוניים (`Read-Only` + HITL v2)"
_CB_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]")
_SECRET_RE = re.compile(r"(?:Bearer\s+[A-Za-z0-9._~+/=-]{8,}|\b(?:sk-|ghp_|github_pat_|xox[baprs]-|AIza|AKIA)[A-Za-z0-9_-]{6,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|(?:api[_-]?key|token|secret)\s*[=:]\s*['\"]?[A-Za-z0-9._~+/=-]{6,}['\"]?)", re.I)
_STATUS_BADGE = {"active": "🟢 active", "quarantined": "🟠 quarantined", "disabled": "⚪ disabled"}
_RISK_ICON = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🟢"}


def _esc(val: Any, limit: int = 120) -> str: return html.escape(_SECRET_RE.sub("[REDACTED]", str(val or ""))[:limit], quote=True)
def _as_dict(value: Any) -> dict[str, Any]: return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})
def _mcp_base_url() -> str: return (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVER_SERVICE_URL") or os.getenv("CUSTOM_MCP_URL") or "").strip().rstrip("/")


def _build_mcp_markup(server_id: str = "") -> dict[str, Any]:
    sid = _CB_SAFE_RE.sub("", (server_id or "context7").lower())[:28] or "context7"
    return {"inline_keyboard": [[
        {"text": "🔍 גלה כלים", "callback_data": f"mcp_discover:{sid}"[:64]},
        {"text": "🩺 בדיקת בריאות", "callback_data": f"mcp_health:{sid}"[:64]},
    ]]}


def format_mcp_card_html(result: dict[str, Any]) -> str:
    """Render an XSS-escaped, secret-scrubbed HTML MCP federation card (`parse_mode='HTML'`)."""
    data = _as_dict(result)
    action = str(data.get("action") or "list_servers")
    is_hitl = data.get("status") == "pending_hitl" or action.startswith("propose_") or bool(data.get("dry_run_preview"))
    risk = str(data.get("risk_level") or "HIGH").upper()
    badge = f"HITL {_esc(risk, 16)} {_RISK_ICON.get(risk, '🟠')}" if is_hitl else "Read-Only 🟢"
    lines = [f"🔌 <b>MCP Meta-Broker</b> · <i>{badge}</i>", f"• <b>{_esc(action, 32)}</b> · <code>{_esc(data.get('tenant_id') or 'default', 40)}</code>"]
    if srv_id := data.get("server_id"):
        lines.append(f"• <b>שרת:</b> <code>{_esc(srv_id, 48)}</code>")
    if is_hitl:
        if (ttl := data.get("ttl_seconds")) is not None:
            lines.append(f"• <b>TTL:</b> <code>{int(ttl)}s</code> · <b>Auto-Approve:</b> <code>{bool(data.get('allow_auto_approve', False))}</code>")
        if prev := data.get("dry_run_preview"):
            lines.append(f"\n<pre>{_esc(json.dumps(prev, ensure_ascii=False) if isinstance(prev, dict) else prev, 320)}</pre>")
        rcpt = data.get("ledger_receipt") if isinstance(data.get("ledger_receipt"), dict) else {}
        if sig := str(data.get("ledger_signature") or rcpt.get("jws_signature") or rcpt.get("signature") or ""):
            lines.append(f"🔐 <b>Signature:</b> <code>{_esc(sig[:24], 24)}…</code>")
        lines.append("\n🛡️ <i>פעולה רגישה ממתינה לאישור HITL v2.</i>")
        return "\n".join(lines)
    if servers := [s for s in (data.get("servers") or []) if isinstance(s, dict)][:10]:
        lines.append("\n<b>שרתים רשומים:</b>")
        for s in servers:
            st = _STATUS_BADGE.get(str(s.get("status") or "").lower(), _esc(s.get("status") or "unknown", 20))
            pin = str(s.get("pinned_schema_hash") or "")[:12]
            lines.append(f"• <code>{_esc(s.get('server_id'), 32)}</code> [{st}]{f' · hash:<code>{_esc(pin, 12)}</code>' if pin else ''} · ref:<code>{_esc(s.get('vault_secret_ref'), 40)}</code>")
    if tools := [t for t in (data.get("tools") or []) if isinstance(t, dict)][:12]:
        lines.append("\n<b>כלים שהתגלו:</b>")
        for t in tools:
            ro = "RO 🟢" if t.get("read_only") else f"RW {_RISK_ICON.get(str(t.get('risk_level') or 'HIGH').upper(), '🟠')}"
            lines.append(f"• <code>{_esc(t.get('namespaced_name') or t.get('raw_name'), 64)}</code> ({ro})")
            if desc := str(t.get("description") or "").strip():
                lines.append(f"  <i>{_esc(desc, 120)}</i>")
    if (payload := data.get("data")) is not None:
        lines.append(f"\n<pre>{_esc(json.dumps(payload, ensure_ascii=False) if isinstance(payload, (dict, list)) else payload, 420)}</pre>")
    if masked := data.get("masked_entities"):
        lines.append(f"🧹 <i>הוסרו {len(masked)} פריטי מידע רגיש.</i>")
    if msg := str(data.get("message") or "").strip():
        lines.append(f"ℹ️ {_esc(msg, 180)}")
    lines.append("\n🛡️ <i>Zero-Trust Federation · executed_write=False</i>")
    return "\n".join(lines)


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed to deliver /mcp HTML card to chat_id=%s", chat_id)
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)}
    await send_fn(chat_id, text, **kw)


async def _invoke_broker(action: str, *, mcp_caller: Callable[..., Any] | None, **kwargs: Any) -> dict[str, Any]:
    if mcp_caller is not None:
        res = mcp_caller(action=action, **kwargs)
        return _as_dict(await res if inspect.isawaitable(res) else res)
    if base_url := _mcp_base_url():
        hdrs = {"X-Tenant-ID": str(kwargs.get("tenant_id") or "default"), "X-User-Role": str(kwargs.get("caller_role") or "viewer"), "X-MCP-Caller": "notification-service"}
        if tok := os.getenv("MCP_BEARER_TOKEN", "").strip():
            hdrs["Authorization"] = f"Bearer {tok}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(f"{base_url}/api/v1/mcp-server/tools/mcp_meta_broker", json={"action": action, **kwargs}, headers=hdrs)
        if resp.status_code >= 400:
            body = resp.json() if "json" in resp.headers.get("content-type", "") else {}
            return {"ok": False, "status_code": resp.status_code, "error_code": str(body.get("error_code") or "MCP_UPSTREAM_ERROR"), "message": str(body.get("detail") or body.get("message") or "")[:200]}
        data = resp.json()
        return _as_dict(data["result"] if isinstance(data, dict) and isinstance(data.get("result"), dict) else data)
    from services.mcp_server_service.tools_mcp_broker import mcp_meta_broker

    res = mcp_meta_broker(action=action, **kwargs)
    return _as_dict(await res if inspect.isawaitable(res) else res)


async def _fail(chat_id: str, send_fn: Any | None, msg: str, sub: str, code: int, err: str) -> dict[str, Any]:
    await _send_html(chat_id, msg, send_fn=send_fn)
    return {"ok": False, "status_code": code, "source": "telegram", "type": f"mcp_{sub}", "error_code": err, "parse_mode": "HTML"}


async def handle_mcp_command(
    chat_id: str, args: str = "", *, user_role: str = "viewer", user_id: int | str | None = None,
    tenant_id: str = "default", send_fn: Any | None = None, mcp_caller: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/mcp [list|health|discover|call|register|remove]`."""
    del user_id
    parts = (args or "").strip().split()
    sub, role = (parts[0].lower() if parts else "list"), str(getattr(user_role, "value", user_role) or "viewer")
    kwargs: dict[str, Any] = {"tenant_id": tenant_id, "caller_role": role}
    if sub == "list":
        action = "list_servers"
    elif sub == "health":
        action = "health"
        if len(parts) >= 2: kwargs["server_id"] = parts[1]  # noqa: E701
    elif sub == "discover":
        if len(parts) < 2: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/mcp discover &lt;server&gt;</code>", sub, 400, "MISSING_SERVER_ID")  # noqa: E701
        action, kwargs["server_id"] = "discover_tools", parts[1]
    elif sub == "call":
        if len(parts) < 3: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/mcp call &lt;server&gt; &lt;tool&gt; [json_args]</code>", sub, 400, "MISSING_CALL_ARGS")  # noqa: E701
        try:
            parsed = json.loads(" ".join(parts[3:])) if len(parts) > 3 else {}
        except json.JSONDecodeError:
            return await _fail(chat_id, send_fn, "⚠️ <b>json_args</b> חייב להיות JSON תקין.", sub, 400, "INVALID_JSON_ARGS")
        if not isinstance(parsed, dict): return await _fail(chat_id, send_fn, "⚠️ <b>json_args</b> חייב להיות אובייקט JSON.", sub, 400, "INVALID_JSON_ARGS")  # noqa: E701
        action, kwargs["server_id"], kwargs["tool_name"], kwargs["arguments"] = "invoke_read", parts[1], parts[2], parsed
    elif sub == "register":
        if len(parts) < 4: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/mcp register &lt;server&gt; &lt;url&gt; &lt;vault_ref&gt;</code>", sub, 400, "MISSING_REGISTER_ARGS")  # noqa: E701
        action, kwargs["server_id"], kwargs["endpoint_url"], kwargs["vault_secret_ref"] = "propose_register_server", parts[1], parts[2], parts[3]
    elif sub == "remove":
        if len(parts) < 2: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/mcp remove &lt;server&gt;</code>", sub, 400, "MISSING_SERVER_ID")  # noqa: E701
        action, kwargs["server_id"] = "propose_remove_server", parts[1]
    else:
        return await _fail(chat_id, send_fn, f"ℹ️ <b>שימוש:</b> <code>{_esc(MCP_HELP_LINE[2:], 220)}</code>", "help", 400, "UNKNOWN_SUBCOMMAND")
    try:
        res = await _invoke_broker(action, mcp_caller=mcp_caller, **kwargs)
    except Exception:
        logger.warning("mcp_meta_broker invocation failed for subcommand=%s", sub)
        return await _fail(chat_id, send_fn, "⚠️ שירות ה-MCP Meta-Broker אינו זמין כרגע.", sub, 502, "MCP_UPSTREAM_ERROR")
    if res.get("ok") is False:
        code, err = int(res.get("status_code") or 400), str(res.get("error_code") or "MCP_UPSTREAM_ERROR")
        return await _fail(chat_id, send_fn, f"⛔ הפעולה נדחתה (<code>{_esc(err, 40)}</code> · HTTP {code}).", sub, code, err)
    first_srv = str(kwargs.get("server_id") or ((res.get("servers") or [{}])[0].get("server_id") if isinstance(res.get("servers"), list) and res.get("servers") else "context7"))
    card = format_mcp_card_html({**res, "action": res.get("action") or action, "tenant_id": res.get("tenant_id") or tenant_id})
    kb = _build_mcp_markup(first_srv)
    await _send_html(chat_id, card, send_fn=send_fn, reply_markup=kb)
    return {"ok": True, "status_code": 200, "source": "telegram", "type": f"mcp_{sub}", "parse_mode": "HTML", "executed_write": bool(res.get("executed_write", False)), "html": card, "reply_markup": kb, "result": res}


__all__ = ["MCP_COMMANDS", "MCP_HELP_LINE", "format_mcp_card_html", "handle_mcp_command"]
