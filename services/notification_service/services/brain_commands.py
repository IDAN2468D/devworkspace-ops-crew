"""Phase 43: Telegram `/brain` command handler for Second Brain & Knowledge Graph."""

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
from shared import schemas_phase43_second_brain as sb
from shared.brain_guard import sanitize_and_redact_brain_text

logger = logging.getLogger(__name__)
BRAIN_COMMANDS: frozenset[str] = frozenset({"/brain"})
BRAIN_HELP_LINE = "- `/brain [query <q> | path <src> <dst> [depth] | ingest <https_url> [text] | contradictions | digest [days] | merge <n1> <n2> | prune <node_id>]` — המוח השני וגרף הידע המקומי"
_CB_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]")
_SECRET_RE = re.compile(r"(?:Bearer\s{1,4}[A-Za-z0-9._~+/=-]{4,}|\b(?:sk-|ghp_|github_pat_|xox[baprs]-|AIza|AKIA)[A-Za-z0-9_-]{6,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|(?:api[_-]?key|token|secret|password)\s{0,4}[=:]\s{0,4}['\"]?[A-Za-z0-9._~+/=-]{4,}['\"]?)", re.I)
_RISK_ICON = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🟢"}
_ERR_HE = {sb.BRAIN_SOURCE_DENIED: "מקור נדחה לפי מדיניות אבטחה (נדרש HTTPS ציבורי ללא כתובות פנימיות/SSRF).", sb.BRAIN_DEPTH_EXCEEDED: f"עומק החיפוש חורג מהמגבלה המותרת (MAX_DEPTH={sb.MAX_DEPTH}).", sb.FORBIDDEN: "אין לך הרשאה לביצוע פעולה זו (בדיקת RBAC נכשלה).", sb.BRAIN_NOT_FOUND: "הצומת או הישות המבוקשים לא נמצאו בגרף של הטנאנט."}


def _scrub(val: Any) -> str: return sanitize_and_redact_brain_text(_SECRET_RE.sub("[REDACTED]", "" if val is None else str(val)))[0]
def _esc(val: Any, limit: int = 160) -> str: return html.escape(_scrub(val)[:limit], quote=True)
def _safe_status(val: Any, default: int = 400) -> int:
    if isinstance(val, bool) or val is None: return default  # noqa: E701
    try: return int(val)  # noqa: E701
    except (TypeError, ValueError): return default  # noqa: E701
def _fmt_ttl(ttl: Any) -> str:
    if isinstance(ttl, bool): return _esc(ttl, 16)  # noqa: E701
    try: return f"{int(ttl)}s"  # noqa: E701
    except (TypeError, ValueError): return _esc(ttl, 16)  # noqa: E701
def _as_dict(value: Any) -> dict[str, Any]: return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})
def _mcp_base_url() -> str: return (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVER_SERVICE_URL") or os.getenv("CUSTOM_MCP_URL") or "").strip().rstrip("/")
def _error_card(code: str, status: Any, detail: str = "") -> str: return f"⛔ {_esc(_ERR_HE.get(code, 'הפעולה נדחתה.'), 180)}\n• <b>קוד:</b> <code>{_esc(code, 40)}</code> · <b>HTTP {_safe_status(status, 400)}</b>" + (f"\nℹ️ {_esc(detail, 180)}" if detail else "")
def _build_brain_markup(query_hint: str = "") -> dict[str, Any]:
    tok = _CB_SAFE_RE.sub("", (query_hint or "all").lower())[:28] or "all"
    return {"inline_keyboard": [[{"text": t, "callback_data": cb[:64]} for t, cb in (("🧠 סיכום", "brain_digest:7"), ("⚠️ סתירות", "brain_contra:all"), ("🔍 שאילתה", f"brain_query:{tok}"))]]}


def _format_brain_digest(digest: dict[str, Any]) -> list[str]:
    days, nodes_n = _esc(digest.get("days", 7), 8), _esc(digest.get("node_count", 0), 8)
    edges_n, contras_n = _esc(digest.get("edge_count", 0), 8), _esc(digest.get("contradictions_count", 0), 8)
    out = ["\n<b>סיכום תקופתי:</b>", f"• טווח: <code>{days}</code> ימים · צמתים: <code>{nodes_n}</code> · קשרים: <code>{edges_n}</code> · סתירות: <code>{contras_n}</code>"]
    if hubs := [h for h in (digest.get("top_hubs") or [])][:3]:
        out.append("• <b>צמתים מרכזיים:</b> " + ", ".join(_esc(h.get("label") or h.get("node_id") if isinstance(h, dict) else h, 28) for h in hubs))
    if recent := [r for r in (digest.get("recent_additions") or [])][:3]:
        out.append("• <b>תוספות אחרונות:</b> " + ", ".join(_esc(r.get("label") or r.get("node_id") if isinstance(r, dict) else r, 28) for r in recent))
    if digest.get("truncated"): out.append("• <i>תוצאות חלקיות — הוצגו הפריטים הראשונים.</i>")  # noqa: E701
    if not digest.get("node_count") and not digest.get("edge_count"):
        out.append("• <i>הגרף ריק עדיין — הוסף מקור עם <code>/brain ingest &lt;https_url&gt; [טקסט]</code></i>")
    return out


def format_brain_card_html(result: dict[str, Any]) -> str:
    """Render an XSS-escaped, PII-redacted Hebrew HTML card for Phase 43 Second Brain ops."""
    data = _as_dict(result)
    action = str(data.get("action") or "digest")
    is_hitl = action in sb.BRAIN_WRITE_ACTIONS or data.get("status") == "pending_hitl" or bool(data.get("hitl_action_type"))
    risk = str(data.get("risk_level") or ("CRITICAL" if action == "prune" else ("HIGH" if action == "merge" else "MEDIUM"))).upper()
    badge = f"HITL {_esc(risk, 16)} {_RISK_ICON.get(risk, '🟡')}" if is_hitl else "Read-Only 🟢"
    lines = [f"🧠 <b>המוח השני וגרף הידע</b> · <i>{badge}</i>", f"• <b>{_esc(action, 24)}</b> · <code>{_esc(data.get('tenant_id') or 'default', 40)}</code>"]
    if is_hitl:
        ttl, auto_ok = data.get("ttl_seconds"), bool(data.get("allow_auto_approve", False))
        lines.append((f"• <b>TTL:</b> <code>{_fmt_ttl(ttl)}</code> · " if ttl is not None else "• ") + f"<b>Auto-Approve:</b> <code>{auto_ok}</code>")
        if hitl_type := data.get("hitl_action_type"): lines.append(f"• <b>HITL Action:</b> <code>{_esc(hitl_type, 40)}</code>")  # noqa: E701
        if prev := data.get("dry_run_preview"): lines.append(f"\n<pre>{_esc(json.dumps(prev, ensure_ascii=False) if isinstance(prev, dict) else prev, 320)}</pre>")  # noqa: E701
        rcpt = data.get("ledger_receipt") if isinstance(data.get("ledger_receipt"), dict) else {}
        if sig := str(rcpt.get("jws_signature") or rcpt.get("signature") or ""): lines.append(f"🔐 <b>Signature:</b> <code>{_esc(sig[:24], 24)}…</code>")  # noqa: E701
    if isinstance(path := data.get("path"), dict) and path:
        chain = " → ".join(_esc(n, 24) for n in (path.get("node_ids") or [])[:8]) or "אין מסלול"
        lines.append(f"\n<b>מסלול בגרף ({'נמצא ✅' if path.get('found') else 'לא נמצא ❌'}):</b> עומק <code>{_esc(path.get('depth', 0), 6)}</code> · ביקורים <code>{_esc(path.get('visited_count', 0), 6)}</code>\n• {chain}")
    if nodes := [n for n in (data.get("nodes") or []) if isinstance(n, dict)][:8]:
        lines.extend(["\n<b>צמתים שנמצאו:</b>", *(f"• <b>{_esc(n.get('label') or n.get('node_id'), 44)}</b> (<code>{_esc(n.get('node_id'), 28)}</code> · {_esc(n.get('node_type') or 'concept', 20)})" for n in nodes)])
    if (edges := [e for e in (data.get("edges") or []) if isinstance(e, dict)][:6]) and not path:
        lines.extend(["\n<b>קשרים:</b>", *(f"• <code>{_esc(e.get('source_node_id'), 24)}</code> —[{_esc(e.get('relation'), 24)}]→ <code>{_esc(e.get('target_node_id'), 24)}</code>" for e in edges)])
    if contras := list(data.get("contradictions") or [])[:8]:
        lines.extend([f"\n<b>סתירות בגרף ({len(contras)}):</b>", *(f"• ⚠️ {_esc(json.dumps(c, ensure_ascii=False) if isinstance(c, dict) else c, 140)}" for c in contras)])
    elif action == "contradictions" and not is_hitl: lines.append("\n✅ <i>לא נמצאו סתירות בגרף.</i>")  # noqa: E701
    if isinstance(digest := data.get("digest"), dict) and digest: lines.extend(_format_brain_digest(digest))  # noqa: E701
    elif action == "query" and not is_hitl and not (nodes or edges or path):
        lines.append("\n<i>לא נמצאו צמתים או קשרים תואמים — נסה <code>/brain ingest &lt;https_url&gt; [טקסט]</code>.</i>")
    if untrusted := str(data.get("untrusted_data") or "").strip(): lines.append(f"\n<pre>{_esc(untrusted, 240)}</pre>")  # noqa: E701
    if masked := data.get("masked_entities"): lines.append(f"🧹 <i>צונזרו {len(masked)} פריטי PII/סודות.</i>")  # noqa: E701
    if msg := str(data.get("message") or "").strip(): lines.append(f"ℹ️ {_esc(msg, 180)}")  # noqa: E701
    lines.append(f"\n🔒 <i>HTTPS ציבורי בלבד · MAX_DEPTH={sb.MAX_DEPTH} · גרף SQLite מקומי</i>")
    return "\n".join(lines)


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None: payload["reply_markup"] = reply_markup  # noqa: E701
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload): logger.warning("Failed to deliver /brain HTML card to chat_id=%s", chat_id)  # noqa: E701
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    await send_fn(chat_id, text, **{k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)})


async def _invoke_second_brain(action: str, *, mcp_caller: Callable[..., Any] | None, **kwargs: Any) -> dict[str, Any]:
    if mcp_caller is not None:
        res = mcp_caller(action=action, **kwargs)
        return _as_dict(await res if inspect.isawaitable(res) else res)
    if base_url := _mcp_base_url():
        hdrs = {"X-Tenant-ID": str(kwargs.get("tenant_id") or "default"), "X-User-Role": str(kwargs.get("caller_role") or "viewer"), "X-MCP-Caller": "notification-service"}
        if tok := os.getenv("MCP_BEARER_TOKEN", "").strip(): hdrs["Authorization"] = f"Bearer {tok}"  # noqa: E701
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(f"{base_url}/api/v1/mcp-server/tools/second_brain_graph_ops", json={"action": action, **kwargs}, headers=hdrs)
        if resp.status_code >= 400:
            body = resp.json() if "json" in resp.headers.get("content-type", "") else {}
            return {"ok": False, "status_code": resp.status_code, "error_code": str(body.get("error_code") or "MCP_UPSTREAM_ERROR"), "message": str(body.get("detail") or body.get("message") or "")[:200]}
        data = resp.json()
        return _as_dict(data["result"] if isinstance(data, dict) and isinstance(data.get("result"), dict) else data)
    from services.mcp_server_service.tools_second_brain import second_brain_graph_ops
    res = second_brain_graph_ops(action=action, **kwargs)
    return _as_dict(await res if inspect.isawaitable(res) else res)


async def _fail(chat_id: str, send_fn: Any | None, msg: str, sub: str, code: int, err: str) -> dict[str, Any]:
    await _send_html(chat_id, msg, send_fn=send_fn)
    return {"ok": False, "status_code": code, "source": "telegram", "type": f"brain_{sub}", "error_code": err, "html": msg, "parse_mode": "HTML"}


def _parse_int(val: str) -> int | None:
    try: return int(val)  # noqa: E701
    except ValueError: return None  # noqa: E701


def _parse_args(raw: str, parts: list[str], tenant_id: str, role: str) -> tuple[str, dict[str, Any]] | tuple[int, str, str]:
    sub = parts[0].lower() if parts else "digest"
    action, rest = {"contra": "contradictions"}.get(sub, sub), (raw[len(parts[0]):].strip() if parts else "")
    kw: dict[str, Any] = {"tenant_id": tenant_id, "caller_role": role}
    if action == "query" and rest: kw["query"] = rest  # noqa: E701
    elif action == "path":
        if len(parts) < 3: return 400, "MISSING_PATH_NODES", "⚠️ <b>שימוש:</b> <code>/brain path &lt;src&gt; &lt;dst&gt; [depth]</code>"  # noqa: E701
        kw["source_node_id"], kw["target_node_id"] = parts[1], parts[2]
        if len(parts) >= 4:
            if (d := _parse_int(parts[3])) is None or d < 0: return 400, sb.BRAIN_INVALID_INPUT, "⚠️ ערך <code>depth</code> חייב להיות מספר שלם אי-שלילי."  # noqa: E701
            if d > sb.MAX_DEPTH: return 400, sb.BRAIN_DEPTH_EXCEEDED, _error_card(sb.BRAIN_DEPTH_EXCEEDED, 400)  # noqa: E701
            kw["depth"] = d
    elif action == "ingest":
        if len(parts) < 2: return 400, "MISSING_SOURCE_URL", "⚠️ <b>שימוש:</b> <code>/brain ingest &lt;https_url&gt; [text]</code>"  # noqa: E701
        src_text = rest[len(parts[1]):].strip()
        if len(src_text.encode("utf-8")) > sb.MAX_SOURCE_BYTES: return 400, sb.BRAIN_INVALID_INPUT, f"⛔ תוכן המקור חורג מ-{sb.MAX_SOURCE_BYTES} בתים (<code>{sb.BRAIN_INVALID_INPUT}</code>)."  # noqa: E701
        kw["source_url"] = parts[1]
        if src_text: kw["source_text"] = src_text  # noqa: E701
    elif action == "digest" and len(parts) >= 2:
        if (days := _parse_int(parts[1])) is None or not 1 <= days <= 365: return 400, sb.BRAIN_INVALID_INPUT, "⚠️ ערך <code>days</code> חייב להיות בטווח 1–365."  # noqa: E701
        kw["days"] = days
    elif action == "merge":
        if len(parts) < 3: return 400, "MISSING_MERGE_NODES", "⚠️ <b>שימוש:</b> <code>/brain merge &lt;n1&gt; &lt;n2&gt;</code>"  # noqa: E701
        kw["merge_node_ids"] = parts[1:]
    elif action == "prune":
        if len(parts) < 2: return 400, "MISSING_NODE_ID", "⚠️ <b>שימוש:</b> <code>/brain prune &lt;node_id&gt;</code>"  # noqa: E701
        kw["node_id"] = parts[1]
    elif action not in ("query", "contradictions", "digest"):
        return 400, "UNKNOWN_SUBCOMMAND", f"ℹ️ <b>שימוש:</b> <code>{_esc(BRAIN_HELP_LINE[2:], 220)}</code>"
    return action, kw


async def handle_brain_command(
    chat_id: str, args: str = "", *, user_role: str = "viewer", user_id: int | str | None = None,
    requested_by: str = "telegram_user", tenant_id: str = "default", send_fn: Any | None = None, mcp_caller: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/brain [query|path|ingest|contradictions|digest|merge|prune]`."""
    del user_id, requested_by
    raw, role = (args or "").strip(), str(getattr(user_role, "value", user_role) or "viewer")
    parsed = _parse_args(raw, raw.split(), tenant_id, role)
    if len(parsed) == 3: return await _fail(chat_id, send_fn, parsed[2], parsed[1].lower(), parsed[0], parsed[1])  # noqa: E701
    action, kw = parsed
    try: res = await _invoke_second_brain(action, mcp_caller=mcp_caller, **kw)  # noqa: E701
    except sb.SecondBrainError as exc: return await _fail(chat_id, send_fn, _error_card(exc.code, exc.status_code, str(exc)), action, exc.status_code, exc.code)  # noqa: E701
    except Exception:
        logger.warning("second_brain_graph_ops invocation failed for action=%s", action)
        return await _fail(chat_id, send_fn, "⚠️ שירות המוח השני וגרף הידע אינו זמין כרגע.", action, 502, "MCP_UPSTREAM_ERROR")
    if res.get("ok") is False:
        code, err = _safe_status(res.get("status_code"), 400), str(res.get("error_code") or "MCP_UPSTREAM_ERROR")
        return await _fail(chat_id, send_fn, _error_card(err, code, str(res.get("message") or "")), action, code, err)
    card = format_brain_card_html({**res, "action": res.get("action") or action, "tenant_id": res.get("tenant_id") or tenant_id})
    kb = _build_brain_markup(str(kw.get("query") or kw.get("node_id") or "all"))
    await _send_html(chat_id, card, send_fn=send_fn, reply_markup=kb)
    return {"ok": True, "status_code": 200, "source": "telegram", "type": f"brain_{action}", "parse_mode": "HTML", "executed_write": bool(res.get("executed_write", False)), "html": card, "reply_markup": kb, "result": res}


__all__ = ["BRAIN_COMMANDS", "BRAIN_HELP_LINE", "format_brain_card_html", "handle_brain_command"]
