"""Phase 39: Telegram `/k8s` command handler with XSS-safe HTML cards and inline buttons."""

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
K8S_COMMANDS: frozenset[str] = frozenset({"/k8s"})
K8S_HELP_LINE = "- `/k8s [status | pods [ns] | logs <pod> [ns] | events [ns] | restart <deploy> [ns] | scale <deploy> <n> [ns]]` — תפעול `k3s` (`Read-Only` + HITL לכתיבה)"
_DEFAULT_NS = "devworkspace-ops-crew"
_UNHEALTHY_REASONS = ("crashloop", "imagepull", "errimagepull", "oomkilled", "error", "failed", "pending", "createcontainer")
_CB_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]")
def _esc(val: Any, limit: int = 120) -> str: return html.escape(str(val or "")[:limit], quote=True)
def _as_dict(value: Any) -> dict[str, Any]: return value.model_dump(mode="json") if hasattr(value, "model_dump") else (dict(value) if isinstance(value, dict) else {})


def _pod_tier(pod: dict[str, Any]) -> int:
    if pod.get("healthy") is False or pod.get("ready") is False or any(t in f"{pod.get('phase') or ''} {pod.get('reason') or ''}".lower() for t in _UNHEALTHY_REASONS):
        return 0
    return 1 if int(pod.get("restarts") or 0) >= 3 else 2
def _is_pod_unhealthy(pod: dict[str, Any]) -> bool: return _pod_tier(pod) == 0
def _build_k8s_markup(action: str, namespace: str, deployment_name: str = "") -> dict[str, Any]:
    act, ns, dep = (_CB_SAFE_RE.sub("", action or "status")[:12] or "status"), (_CB_SAFE_RE.sub("", namespace or _DEFAULT_NS)[:24] or "default"), (_CB_SAFE_RE.sub("", deployment_name or "notification-service")[:28] or "app")
    return {"inline_keyboard": [[{"text": "🔄 רענן", "callback_data": f"k8s_refresh:{act}:{ns}"[:64]}, {"text": "♻️ הצע Restart", "callback_data": f"k8s_restart:{dep}:{ns}"[:64]}]]}


def format_k8s_html_card(result: dict[str, Any]) -> str:
    """Render a zero-XSS escaped HTML card for Telegram (`parse_mode='HTML'`)."""
    data = _as_dict(result)
    action, ns = str(data.get("action") or ("proposal" if data.get("status") == "pending_hitl" else "status")), _esc(data.get("namespace") or _DEFAULT_NS, 64)
    is_hitl = data.get("status") == "pending_hitl"
    risk = _esc(data.get("risk_level") or "HIGH", 16)
    badge = f"HITL {risk} {'🔴' if risk == 'CRITICAL' else '🟠'}" if is_hitl else "Read-Only 🟢"
    lines = [f"☸️ <b>אשכול Kubernetes (k3s)</b> · <i>{badge}</i>"]
    meta = [f"<code>{ns}</code>", f"<b>{_esc(action, 24)}</b>"] + ([_esc(data["mode"], 16)] if data.get("mode") else []) + ([f"{data['duration_ms']}ms"] if isinstance(data.get("duration_ms"), int) and not isinstance(data.get("duration_ms"), bool) and data["duration_ms"] > 0 else [])
    lines.append("• " + " · ".join(meta))

    if is_hitl:
        dep = _esc(data.get("deployment_name") or "", 64)
        lines.append(f"• <b>Proposal:</b> <code>{_esc(data.get('hitl_approval_id') or data.get('proposal_id') or '', 40)}</code> · <b>{dep}</b>")
        if data.get("replicas") is not None:
            lines.append(f"• <b>Replicas:</b> <code>{_esc(data.get('replicas'), 8)}</code> · <b>TTL:</b> <code>{_esc(data.get('ttl_seconds'), 8)}s</code>")
        if prev := data.get("dry_run_preview"):
            lines.append(f"\n<pre>{_esc(prev, 320)}</pre>")
        if sig := str(data.get("ledger_signature") or ""):
            lines.append(f"🔐 <b>Signature:</b> <code>{_esc(sig[:24], 24)}…</code>")
        lines.append("\n🛡️ <i>פעולת כתיבה ממתינה לאישור HITL חתום (allow_auto_approve=false).</i>")
        return "\n".join(lines)

    if data.get("pod_count") or data.get("unhealthy_count"):
        lines.append(f"• <b>פודים:</b> {int(data.get('pod_count') or 0)} | תקינים: {int(data.get('healthy_count') or 0)} ✅ | לא תקינים: <b>{int(data.get('unhealthy_count') or 0)}</b> {'🔴' if data.get('unhealthy_count') else '🟢'} | Restarts: {int(data.get('total_restarts') or 0)}")
    raw_pods = [p for p in (data.get("pods") or data.get("unhealthy_pods") or []) if isinstance(p, dict)]
    if raw_pods:
        ordered = sorted(raw_pods, key=lambda p: (_pod_tier(p), -int(p.get("restarts") or 0)))[:10]
        lines.append("\n<b>פודים:</b>")
        for p in ordered:
            tier = _pod_tier(p)
            icon, state = ("🔴", "🟡", "🟢")[tier], _esc((p.get("reason") or p.get("phase") or "Unhealthy") if tier == 0 else (p.get("phase") or "Running"), 32 if tier == 0 else 24)
            lines.append(f"{icon} {'<b>' + _esc(p.get('name'), 64) + '</b>' if tier == 0 else _esc(p.get('name'), 64)} · {state} · restarts: <code>{int(p.get('restarts') or 0)}</code>")
    if events := [e for e in (data.get("events") or []) if isinstance(e, dict)][:8]:
        lines.append("\n<b>אירועים אחרונים:</b>")
        for e in events:
            ic = "⚠️" if str(e.get("type") or "").lower() == "warning" else "ℹ️"
            lines.append(f"{ic} <b>{_esc(e.get('reason'), 32)}</b> ({_esc(e.get('object_name'), 48)}): {_esc(e.get('message'), 140)}")
    if deps := [d for d in (data.get("deployments") or []) if isinstance(d, dict)][:8]:
        lines.append("\n<b>Deployments:</b>")
        for d in deps:
            lines.append(f"• <code>{_esc(d.get('name'), 48)}</code> · ready {int(d.get('ready', d.get('ready_replicas', 0)) or 0)}/{int(d.get('replicas') or 0)}")
    if logs := str(data.get("logs_text") or "").strip():
        lines.append(f"\n<b>לוגים (מסוננים):</b>\n<pre><code>{_esc(logs, 1200)}</code></pre>")
    elif (summary := str(data.get("summary_text") or "").strip()) and not raw_pods and not events and not deps:
        lines.append(f"\n{_esc(summary, 500)}")
    lines.append("\n🛡️ <i>קריאה בלבד — ללא גישה ל-secrets או kube-system.</i>")
    return "\n".join(lines)


async def _send_html(chat_id: str, text: str, *, send_fn: Any | None, reply_markup: dict[str, Any] | None = None) -> None:
    if send_fn is None or send_fn is _telegram_send_safe:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if not await resolve_hook("_telegram_api_post", _telegram_api_post)("sendMessage", payload):
            logger.warning("Failed to deliver /k8s HTML card to chat_id=%s", chat_id)
        return
    try:
        params = inspect.signature(send_fn).parameters
        any_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        kw = {k: v for k, v in (("parse_mode", "HTML"), ("reply_markup", reply_markup)) if v is not None and (any_kw or k in params)}
        await send_fn(chat_id, text, **kw)
    except Exception:
        logger.warning("Custom send_fn failed for /k8s response")


def _mcp_base_url() -> str: return (os.getenv("MCP_SERVER_URL") or os.getenv("MCP_SERVER_SERVICE_URL") or os.getenv("CUSTOM_MCP_URL") or "").strip().rstrip("/")
async def _invoke_mcp(action: str, *, mcp_caller: Callable[..., Any] | None, **kwargs: Any) -> dict[str, Any]:
    if mcp_caller is not None:
        res = mcp_caller(action=action, **kwargs)
        return _as_dict(await res if inspect.isawaitable(res) else res)
    if base_url := _mcp_base_url():
        hdrs = {"X-Tenant-ID": str(kwargs.get("tenant_id") or "default"), "X-User-Role": str(kwargs.get("caller_role") or "viewer"), "X-MCP-Caller": "notification-service"}
        if tok := os.getenv("MCP_BEARER_TOKEN", "").strip(): hdrs["Authorization"] = f"Bearer {tok}"  # noqa: E701
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(f"{base_url}/api/v1/mcp-server/tools/k8s_cluster_ops", json={"action": action, **kwargs}, headers=hdrs)
        if resp.status_code >= 400:
            body = resp.json() if "json" in resp.headers.get("content-type", "") else {}
            return {"ok": False, "status_code": resp.status_code, "error_code": str(body.get("error_code") or ("FORBIDDEN" if resp.status_code == 403 else "K8S_ERROR")), "error": str(body.get("detail") or body.get("error") or "")[:200]}
        data = resp.json()
        return _as_dict(data["result"] if isinstance(data, dict) and isinstance(data.get("result"), dict) else data)
    from services.mcp_server_service.tools_k8s_ops import k8s_cluster_ops
    res = k8s_cluster_ops(action=action, **kwargs)
    return _as_dict(await res if inspect.isawaitable(res) else res)


async def _fail(chat_id: str, send_fn: Any | None, msg: str, sub: str, code: int, err: str) -> dict[str, Any]:
    await _send_html(chat_id, msg, send_fn=send_fn)
    return {"ok": False, "status_code": code, "source": "telegram", "type": f"k8s_{sub}", "error_code": err, "parse_mode": "HTML"}


async def handle_k8s_command(
    chat_id: str, raw_args: str = "", *, user_role: str = "viewer", user_id: int | str | None = None,
    tenant_id: str = "default", mcp_caller: Callable[..., Any] | None = None, send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch Telegram `/k8s [status|pods|logs|events|restart|scale]`."""
    del user_id
    parts = (raw_args or "").strip().split()
    sub, role = (parts[0].lower() if parts else "status"), str(getattr(user_role, "value", user_role) or "viewer")
    kwargs: dict[str, Any] = {"tenant_id": tenant_id, "caller_role": role}
    if sub in ("status", "pods", "events", "deployments"):
        action, ns, dep = sub, (parts[1] if len(parts) > 1 else _DEFAULT_NS), ""
    elif sub == "logs":
        if len(parts) < 2: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/k8s logs &lt;pod&gt; [ns]</code>", sub, 400, "MISSING_POD_NAME")  # noqa: E701
        action, kwargs["pod_name"], ns, dep = "logs", parts[1], (parts[2] if len(parts) > 2 else _DEFAULT_NS), ""
    elif sub == "restart":
        if len(parts) < 2: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/k8s restart &lt;deploy&gt; [ns]</code>", sub, 400, "MISSING_DEPLOYMENT_NAME")  # noqa: E701
        action, kwargs["deployment_name"], ns, dep = "propose_restart", parts[1], (parts[2] if len(parts) > 2 else _DEFAULT_NS), parts[1]
    elif sub == "scale":
        if len(parts) < 3: return await _fail(chat_id, send_fn, "⚠️ <b>שימוש:</b> <code>/k8s scale &lt;deploy&gt; &lt;n&gt; [ns]</code>", sub, 400, "MISSING_SCALE_ARGS")  # noqa: E701
        try: replicas = int(parts[2])  # noqa: E701
        except ValueError: return await _fail(chat_id, send_fn, "⚠️ מספר רפליקות חייב להיות שלם (1–5).", sub, 400, "K8S_SCALE_OUT_OF_BOUNDS")  # noqa: E701
        action, kwargs["deployment_name"], kwargs["replicas"], ns, dep = "propose_scale", parts[1], replicas, (parts[3] if len(parts) > 3 else _DEFAULT_NS), parts[1]
    else:
        return await _fail(chat_id, send_fn, "ℹ️ <b>שימוש:</b> <code>/k8s [status | pods [ns] | logs &lt;pod&gt; [ns] | events [ns] | restart &lt;deploy&gt; [ns] | scale &lt;deploy&gt; &lt;n&gt; [ns]]</code>", "help", 400, "UNKNOWN_SUBCOMMAND")

    try:
        res = await _invoke_mcp(action, mcp_caller=mcp_caller, namespace=ns, **kwargs)
    except Exception:
        logger.warning("k8s_cluster_ops call failed")
        return await _fail(chat_id, send_fn, "⚠️ שירות ה-Kubernetes MCP אינו זמין כרגע. נסה שוב בעוד רגע.", sub, 502, "UPSTREAM_ERROR")
    if res.get("ok") is False:
        code, err = int(res.get("status_code") or 400), str(res.get("error_code") or "K8S_ERROR")
        msg = "⛔ הגישה נחסמה ע\"י מדיניות Zero-Trust / RBAC." if code == 403 else "⚠️ ערך חורג ממגבלות האשכול (לוגים ≤100, רפליקות 1–5)." if err in ("K8S_LIMIT_EXCEEDED", "K8S_SCALE_OUT_OF_BOUNDS") else f"⚠️ פעולת K8s נכשלה ({_esc(err, 40)})."
        return await _fail(chat_id, send_fn, msg, sub, code, err)
    card = format_k8s_html_card({**res, "action": res.get("action") or action, "namespace": res.get("namespace") or ns})
    first_bad = next((str(p.get("name") or "") for p in (res.get("unhealthy_pods") or res.get("pods") or []) if isinstance(p, dict) and _pod_tier(p) == 0), "")
    inferred_dep = re.sub(r"-[a-z0-9]{5,10}-[a-z0-9]{5}$", "", first_bad) if first_bad else ""
    kb = _build_k8s_markup(sub, ns, dep or inferred_dep or "notification-service")
    await _send_html(chat_id, card, send_fn=send_fn, reply_markup=kb)
    return {"ok": True, "status_code": 200, "source": "telegram", "type": f"k8s_{sub}", "parse_mode": "HTML", "executed_write": bool(res.get("executed_write", False)), "html": card, "reply_markup": kb, "result": res}


__all__ = ["K8S_COMMANDS", "K8S_HELP_LINE", "format_k8s_html_card", "handle_k8s_command"]
