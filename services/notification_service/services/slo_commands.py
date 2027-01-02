"""Phase 46: Telegram `/slo` command handler for Incident SLO & Postmortem Ops."""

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

from services.mcp_server_service.slo_evidence_guard import redact_slo_text
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import (
    _telegram_api_post,
    _telegram_send_safe,
)
from shared import schemas_phase46_slo as slo

logger = logging.getLogger(__name__)
SLO_COMMANDS: frozenset[str] = frozenset({"/slo"})
SLO_HELP_LINE = "- `/slo [status | burn | timeline | postmortem | action | freeze | resolve]` — ניטור SLO, קצב שריפת error budget ופוסט-מורטם"
_CB_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]")
_RISK_ICON = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🟢"}
_TIER_ICON = {"fast": "🔴", "slow": "🟠", "none": "🟢"}
_ERR_HE = {
    slo.SLO_WINDOW_EXCEEDED: f"חלון הזמן חורג מהמגבלה (MAX_WINDOW_HOURS={slo.MAX_WINDOW_HOURS}).",
    slo.SLO_DOC_TOO_LARGE: f"גודל הראיות חורג מ-{slo.MAX_EVIDENCE_BYTES} בתים (UTF-8).",
    slo.SLO_BUDGET_POLICY_DENIED: "פעולה נדחתה לפי מדיניות ממשל SLO.",
    slo.FORBIDDEN: "אין הרשאה מספקת לביצוע פעולה זו (RBAC).",
    slo.SLO_NOT_FOUND: "השירות או האירוע המבוקשים לא נמצאו עבור הטנאנט.",
}
_SUB_MAP = {"pm": "draft_postmortem", "postmortem": "draft_postmortem", "action": "propose_action_item", "freeze": "propose_freeze_deploys", "resolve": "propose_resolve_incident"}


def _esc(val: Any, limit: int = 160) -> str: return html.escape(redact_slo_text("" if val is None else str(val))[0][:limit], quote=True)
def _as_dict(value: Any) -> dict[str, Any]: return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})
def _mcp_base_url() -> str: return (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVER_SERVICE_URL") or os.getenv("CUSTOM_MCP_URL") or "").strip().rstrip("/")
def _safe_int(val: Any, default: int = 400) -> int:
    try: return default if isinstance(val, bool) or val is None else int(val)  # noqa: E701
    except (TypeError, ValueError): return default  # noqa: E701
def _error_card(code: str, status: Any, detail: str = "") -> str:
    return f"⛔ {_esc(_ERR_HE.get(code, 'הפעולה נדחתה.'), 180)}\n• <b>קוד:</b> <code>{_esc(code, 40)}</code> · <b>HTTP {_safe_int(status, 400)}</b>" + (f"\nℹ️ {_esc(detail, 180)}" if detail else "") + f"\n<i>{_esc(slo.POSTMORTEM_DISCLAIMER, 120)}</i>"
def _build_slo_markup(service: str = "", incident_id: str = "") -> dict[str, Any]:
    svc, inc = _CB_SAFE_RE.sub("", (service or "all").lower())[:28] or "all", _CB_SAFE_RE.sub("", (incident_id or "inc-101").lower())[:28] or "inc-101"
    return {"inline_keyboard": [[{"text": t, "callback_data": cb[:64]} for t, cb in (("🔥 Burn", f"slo_burn:{svc}"), ("🕒 Timeline", f"slo_timeline:{inc}"), ("📝 Postmortem", f"slo_pm:{inc}"))]]}


def format_slo_card_html(result: dict[str, Any]) -> str:
    """Render an XSS-escaped, PII-redacted Hebrew HTML card for Phase 46 SLO & Postmortem ops."""
    data = _as_dict(result)
    action = str(data.get("action") or "status")
    is_hitl = action in slo.SLO_WRITE_ACTIONS or data.get("message") == "pending_hitl" or bool(data.get("hitl_action_type"))
    risk = str(data.get("risk_level") or ("CRITICAL" if "resolve" in action else ("HIGH" if "freeze" in action else "MEDIUM"))).upper()
    badge = f"HITL {_esc(risk, 16)} {_RISK_ICON.get(risk, '🟡')}" if is_hitl else "Read-Only 🟢"
    lines = [f"📊 <b>Incident SLO &amp; Postmortem Ops</b> · <i>{badge}</i>", f"• <b>{_esc(action, 28)}</b> · <code>{_esc(data.get('tenant_id') or 'default', 40)}</code>"]
    if is_hitl:
        ttl, auto_ok = data.get("ttl_seconds"), bool(data.get("allow_auto_approve", False))
        lines.append((f"• <b>TTL:</b> <code>{_safe_int(ttl, 0)}s</code> · " if ttl is not None else "• ") + f"<b>Auto-Approve:</b> <code>{auto_ok}</code>")
        if h_type := data.get("hitl_action_type"): lines.append(f"• <b>HITL Action:</b> <code>{_esc(h_type, 40)}</code>")  # noqa: E701
        if prev := data.get("dry_run_preview"): lines.append(f"\n<pre>{_esc(json.dumps(prev, ensure_ascii=False) if isinstance(prev, dict) else prev, 300)}</pre>")  # noqa: E701
        rcpt = data.get("ledger_receipt") if isinstance(data.get("ledger_receipt"), dict) else {}
        if sig := str(rcpt.get("jws_signature") or rcpt.get("signature") or ""): lines.append(f"🔐 <b>Signature:</b> <code>{_esc(sig[:24], 24)}…</code>")  # noqa: E701
    snaps = [b for b in (data.get("burn_snapshots") or ([data["burn_snapshot"]] if data.get("burn_snapshot") else [])) if isinstance(b, dict)][:5]
    if snaps:
        lines.extend(["\n<b>מצב תקציב שגיאות (Error Budget):</b>", *(f"• {_TIER_ICON.get(str(b.get('alert_tier') or 'none'), '🟢')} <b>{_esc(b.get('service'), 32)}</b>: budget=<code>{_esc(b.get('error_budget_remaining_pct'), 10)}%</code> · burn=<code>{_esc(b.get('burn_rate'), 10)}x</code> (<code>{_esc(b.get('alert_tier') or 'none', 8)}</code>)" for b in snaps)])
    if incs := [i for i in (data.get("incidents") or []) if isinstance(i, dict)][:5]:
        lines.extend(["\n<b>אירועים פתוחים:</b>", *(f"• <code>{_esc(i.get('incident_id'), 28)}</code> [{_esc(i.get('severity'), 8)}] — {_esc(i.get('title') or i.get('summary'), 96)}" for i in incs)])
    if evs := [e for e in (data.get("timeline_events") or []) if isinstance(e, dict)][:6]:
        lines.extend([f"\n<b>ציר זמן ({len(evs)}):</b>", *(f"• <code>{_esc(e.get('ts'), 24)}</code> [{_esc(e.get('kind'), 14)}] {_esc(e.get('summary'), 100)}" for e in evs)])
    if isinstance(pm := data.get("postmortem"), dict) and pm:
        lines.append(f"\n<b>טיוטת Postmortem:</b> <code>{_esc(pm.get('postmortem_id'), 28)}</code>\n• {_esc(pm.get('summary'), 160)}\n• <b>Root Cause:</b> {_esc(pm.get('root_cause_hypothesis'), 140)}")
    if masked := data.get("masked_entities"): lines.append(f"🧹 <i>צונזרו {len(masked)} פריטי PII/סודות.</i>")  # noqa: E701
    lines.append(f"\n📝 <i>{_esc(data.get('disclaimer') or slo.POSTMORTEM_DISCLAIMER, 120)}</i>")
    return "\n".join(lines)


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None: payload["reply_markup"] = reply_markup  # noqa: E701
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload): logger.warning("Failed to deliver /slo HTML card to chat_id=%s", chat_id)  # noqa: E701
        return
    params = inspect.signature(send_fn).parameters
    any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    await send_fn(chat_id, text, **{k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)})


async def _invoke_slo_ops(action: str, *, mcp_caller: Callable[..., Any] | None, **kwargs: Any) -> dict[str, Any]:
    if mcp_caller is not None:
        res = mcp_caller(action=action, **kwargs)
        return _as_dict(await res if inspect.isawaitable(res) else res)
    if base_url := _mcp_base_url():
        hdrs = {"X-Tenant-ID": str(kwargs.get("tenant_id") or "default"), "X-User-Role": str(kwargs.get("caller_role") or "viewer"), "X-MCP-Caller": "notification-service"}
        if tok := os.getenv("MCP_BEARER_TOKEN", "").strip(): hdrs["Authorization"] = f"Bearer {tok}"  # noqa: E701
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(f"{base_url}/api/v1/mcp-server/tools/slo_postmortem_ops", json={"action": action, **kwargs}, headers=hdrs)
        if resp.status_code >= 400:
            body = resp.json() if "json" in resp.headers.get("content-type", "") else {}
            return {"ok": False, "status_code": resp.status_code, "error_code": str(body.get("error_code") or "MCP_UPSTREAM_ERROR"), "message": str(body.get("detail") or body.get("message") or "")[:200]}
        data = resp.json()
        return _as_dict(data["result"] if isinstance(data, dict) and isinstance(data.get("result"), dict) else data)
    from services.mcp_server_service.tools_slo_ops import slo_postmortem_ops
    res = slo_postmortem_ops(action=action, **kwargs)
    return _as_dict(await res if inspect.isawaitable(res) else res)


async def _fail(chat_id: str, send_fn: Any | None, msg: str, sub: str, code: int, err: str) -> dict[str, Any]:
    await _send_html(chat_id, msg, send_fn=send_fn)
    return {"ok": False, "status_code": code, "source": "telegram", "type": f"slo_{sub}", "error_code": err, "html": msg, "parse_mode": "HTML"}


def _parse_args(raw: str, parts: list[str], tenant_id: str, role: str) -> tuple[str, dict[str, Any]] | tuple[int, str, str]:
    sub = parts[0].lower() if parts else "status"
    action = _SUB_MAP.get(sub, sub)
    kw: dict[str, Any] = {"tenant_id": tenant_id, "caller_role": role}
    if action in slo.FORBIDDEN_SLO_ACTIONS:
        return 403, slo.SLO_BUDGET_POLICY_DENIED, _error_card(slo.SLO_BUDGET_POLICY_DENIED, 403, f"Action '{action}' is forbidden.")
    if action in ("status", "burn"):
        if len(parts) >= 2: kw["service"] = parts[1]  # noqa: E701
        if len(parts) >= 3:
            if not parts[2].isdigit(): return 400, slo.SLO_INVALID_INPUT, "⚠️ ערך <code>window_hours</code> חייב להיות מספר שלם חיובי."  # noqa: E701
            kw["window_hours"] = int(parts[2])
    elif action == "timeline":
        if len(parts) < 2: return 400, slo.SLO_INVALID_INPUT, "⚠️ <b>שימוש:</b> <code>/slo timeline &lt;incident_id&gt; [window_hours]</code>"  # noqa: E701
        kw["incident_id"] = parts[1]
        if len(parts) >= 3 and parts[2].isdigit(): kw["window_hours"] = int(parts[2])  # noqa: E701
    elif action == "draft_postmortem":
        if len(parts) < 2: return 400, slo.SLO_INVALID_INPUT, "⚠️ <b>שימוש:</b> <code>/slo postmortem &lt;incident_id&gt; [evidence]</code>"  # noqa: E701
        kw["incident_id"] = parts[1]
        ev = raw[len(parts[0]):].strip()[len(parts[1]):].strip()
        if ev: kw["evidence_text"] = ev  # noqa: E701
    elif action == "propose_action_item":
        if len(parts) < 3: return 400, slo.SLO_INVALID_INPUT, "⚠️ <b>שימוש:</b> <code>/slo action &lt;incident_id&gt; &lt;title&gt;</code>"  # noqa: E701
        kw["incident_id"], kw["title"] = parts[1], raw[len(parts[0]):].strip()[len(parts[1]):].strip()
    elif action == "propose_freeze_deploys":
        if len(parts) < 2: return 400, slo.SLO_INVALID_INPUT, "⚠️ <b>שימוש:</b> <code>/slo freeze &lt;service&gt; [reason]</code>"  # noqa: E701
        kw["service"], kw["reason"] = parts[1], raw[len(parts[0]):].strip()[len(parts[1]):].strip()
    elif action == "propose_resolve_incident":
        if len(parts) < 2: return 400, slo.SLO_INVALID_INPUT, "⚠️ <b>שימוש:</b> <code>/slo resolve &lt;incident_id&gt; [reason]</code>"  # noqa: E701
        kw["incident_id"], kw["reason"] = parts[1], raw[len(parts[0]):].strip()[len(parts[1]):].strip()
    else: return 400, slo.SLO_INVALID_INPUT, f"ℹ️ <b>שימוש:</b> <code>{_esc(SLO_HELP_LINE[2:], 220)}</code>"  # noqa: E701
    return action, kw


async def handle_slo_command(
    chat_id: str, args: str = "", *, user_role: str = "viewer", user_id: int | str | None = None,
    requested_by: str = "telegram_user", tenant_id: str = "default", send_fn: Any | None = None, mcp_caller: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/slo [status|burn|timeline|postmortem|action|freeze|resolve]`."""
    del user_id, requested_by
    raw, role = (args or "").strip(), str(getattr(user_role, "value", user_role) or "viewer")
    parsed = _parse_args(raw, raw.split(), tenant_id, role)
    if len(parsed) == 3: return await _fail(chat_id, send_fn, parsed[2], parsed[1].lower(), parsed[0], parsed[1])  # noqa: E701
    action, kw = parsed
    try: res = await _invoke_slo_ops(action, mcp_caller=mcp_caller, **kw)  # noqa: E701
    except slo.SLOPostmortemError as exc: return await _fail(chat_id, send_fn, _error_card(exc.code, exc.status_code, str(exc)), action, exc.status_code, exc.code)  # noqa: E701
    except Exception:
        logger.warning("slo_postmortem_ops invocation failed for action=%s", action)
        return await _fail(chat_id, send_fn, "⚠️ שירות Incident SLO &amp; Postmortem אינו זמין כרגע.", action, 502, "MCP_UPSTREAM_ERROR")
    if res.get("ok") is False:
        code, err = _safe_int(res.get("status_code"), 400), str(res.get("error_code") or "MCP_UPSTREAM_ERROR")
        return await _fail(chat_id, send_fn, _error_card(err, code, str(res.get("message") or "")), action, code, err)
    card = format_slo_card_html({**res, "action": res.get("action") or action, "tenant_id": res.get("tenant_id") or tenant_id})
    first_inc = (res.get("incident") or {}).get("incident_id") or ((res.get("incidents") or [{}])[0] or {}).get("incident_id") or ""
    kb = _build_slo_markup(str(kw.get("service") or (res.get("burn_snapshot") or {}).get("service") or "all"), str(kw.get("incident_id") or first_inc or "inc-101"))
    await _send_html(chat_id, card, send_fn=send_fn, reply_markup=kb)
    return {"ok": True, "status_code": 200, "source": "telegram", "type": f"slo_{action}", "parse_mode": "HTML", "executed_write": bool(res.get("executed_write", False)), "html": card, "reply_markup": kb, "result": res}


__all__ = ["SLO_COMMANDS", "SLO_HELP_LINE", "format_slo_card_html", "handle_slo_command"]
