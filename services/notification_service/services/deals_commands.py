"""Phase 32: Telegram `/deals` command handlers and `il.deals.price_drop` alert formatter."""

from __future__ import annotations

import inspect
import logging
import math
import os
from typing import Any
from urllib.parse import quote

import httpx

from services.notification_service.services.deals_ui import (
    build_deals_inline_keyboard,
    format_deals_search_he,
    format_price_drop_alert_he,
    format_watchlist_he,
    safe_deal_url,
    strip_deal_tags,
)
from services.notification_service.services.deals_v2_commands import (
    DEALS_V2_SUBCOMMANDS,
    handle_deals_v2_subcommand,
)
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.telegram_client import _telegram_send_safe

logger = logging.getLogger(__name__)
DEALS_HELP_LINE = "- `/deals [<מוצר> | watch|list|unwatch | history|compare|import|hot]` — השוואת מבצעים, היסטוריה, ייבוא ומבצעים חמים"
_WRITE_ROLES = frozenset({"developer", "admin"})
_strip_tags = strip_deal_tags
_safe_url = safe_deal_url

__all__ = [
    "DEALS_HELP_LINE",
    "build_deals_inline_keyboard",
    "format_deals_search_he",
    "format_price_drop_alert_he",
    "handle_deals_command",
]


def _deals_service_url() -> tuple[str, float]:
    url = (os.getenv("IL_LIFEOPS_SERVICE_URL") or os.getenv("ISRAEL_LIFEOPS_SERVICE_URL") or getattr(settings, "il_lifeops_service_url", "http://israel-lifeops-service:8013")).strip().rstrip("/")
    return url, max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "8.0")), 15.0))


def _parse_target_ils(raw: str) -> float | None:
    try:
        val = float(raw.strip().replace("₪", "").replace(",", ""))
    except ValueError:
        return None
    return val if math.isfinite(val) and val > 0 else None


async def _send_reply(sender: Any, chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    if reply_markup is not None:
        params = inspect.signature(sender).parameters
        if "reply_markup" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            await sender(chat_id, text, reply_markup=reply_markup)
            return
    await sender(chat_id, text)


async def _http_json(
    method: str, path: str, *, tenant_id: str, json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None, client: httpx.AsyncClient | None = None,
) -> tuple[int, Any]:
    base_url, timeout = _deals_service_url()
    kw: dict[str, Any] = {"json": json_body, "params": params, "headers": {"X-Tenant-ID": tenant_id}, "timeout": timeout}
    if client is not None:
        resp = await client.request(method, f"{base_url}{path}", **kw)
    else:
        async with httpx.AsyncClient(timeout=timeout) as hc:
            resp = await hc.request(method, f"{base_url}{path}", **kw)
    if resp.status_code == 404:
        return 404, None
    resp.raise_for_status()
    return resp.status_code, resp.json() if resp.content else {}


async def handle_deals_command(
    chat_id: str, raw_args: str = "", *, tenant_id: str = "default", user_role: str = "viewer",
    send_fn: Any | None = None, http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Dispatch `/deals`, `/deals <query>`, `/deals watch`, `/deals list`, `/deals unwatch`."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role, text = (user_role or "viewer").strip().lower(), (raw_args or "").strip()
    if not text:
        await sender(chat_id, f"ℹ️ שימוש:\n{DEALS_HELP_LINE}")
        return {"ok": True, "source": "telegram", "type": "deals_help", "read_only": True}

    sub_tok, _, rest = text.partition(" ")
    sub, tail = sub_tok.lower(), rest.strip()
    if sub in DEALS_V2_SUBCOMMANDS:
        return await handle_deals_v2_subcommand(sub, tail, chat_id, tenant_id=tenant_id, send_fn=sender, http_client=http_client)
    try:
        if sub == "watch":
            if role not in _WRITE_ROLES:
                await sender(chat_id, "⛔ הוספת מעקב מחיר מחייבת הרשאת developer או admin.")
                return {"ok": False, "source": "telegram", "type": "deals_forbidden", "status_code": 403, "error_code": "FORBIDDEN"}
            tokens = tail.split()
            target = _parse_target_ils(tokens[-1]) if len(tokens) >= 2 else None
            query = " ".join(tokens[:-1]).strip() if len(tokens) >= 2 else ""
            if target is None or len(query) < 2:
                await sender(chat_id, "⚠️ שימוש: `/deals watch <מוצר> <מחיר_יעד_חיובי_ב₪>`")
                return {"ok": False, "source": "telegram", "type": "deals_watch_invalid", "status_code": 400, "error_code": "INVALID_ARGS"}
            _, data = await _http_json("POST", "/api/v1/il/deals/watches", tenant_id=tenant_id, json_body={"query": query, "target_ils": target, "tenant_id": tenant_id, "chat_id": str(chat_id)}, client=http_client)
            rec = data["watch"] if isinstance(data, dict) and isinstance(data.get("watch"), dict) else (data or {})
            await sender(chat_id, f"✅ נוסף מעקב מחיר `{_strip_tags(rec.get('watch_id') or '')}` עבור **{_strip_tags(query)}** — יעד `₪{target:.2f}`.")
            return {"ok": True, "source": "telegram", "type": "deals_watch", "watch": rec}
        if sub == "list":
            _, data = await _http_json("GET", "/api/v1/il/deals/watches", tenant_id=tenant_id, params={"tenant_id": tenant_id}, client=http_client)
            watches = data if isinstance(data, list) else (data.get("watches") or [])
            await sender(chat_id, format_watchlist_he(tenant_id, watches))
            return {"ok": True, "source": "telegram", "type": "deals_list", "watches": watches}
        if sub == "unwatch":
            if role not in _WRITE_ROLES:
                await sender(chat_id, "⛔ הסרת מעקב מחיר מחייבת הרשאת developer או admin.")
                return {"ok": False, "source": "telegram", "type": "deals_forbidden", "status_code": 403, "error_code": "FORBIDDEN"}
            wid = tail.split()[0] if tail else ""
            if not wid:
                await sender(chat_id, "⚠️ שימוש: `/deals unwatch <watch_id>`")
                return {"ok": False, "source": "telegram", "type": "deals_unwatch_invalid", "status_code": 400, "error_code": "INVALID_ARGS"}
            status, _ = await _http_json("DELETE", f"/api/v1/il/deals/watches/{quote(wid, safe='')}", tenant_id=tenant_id, params={"tenant_id": tenant_id}, client=http_client)
            if status == 404:
                await sender(chat_id, f"⚠️ לא נמצא מעקב מחיר `{_strip_tags(wid)}`.")
                return {"ok": False, "source": "telegram", "type": "deals_unwatch_not_found", "status_code": 404, "error_code": "NOT_FOUND"}
            await sender(chat_id, f"🗑️ מעקב המחיר `{_strip_tags(wid)}` הוסר.")
            return {"ok": True, "source": "telegram", "type": "deals_unwatch", "watch_id": wid}
        _, data = await _http_json("POST", "/api/v1/il/deals/search", tenant_id=tenant_id, json_body={"query": text, "include_global": True, "max_results": 10, "tenant_id": tenant_id}, client=http_client)
        payload = data if isinstance(data, dict) else {}
        await _send_reply(sender, chat_id, format_deals_search_he(payload), build_deals_inline_keyboard(payload))
        return {"ok": True, "source": "telegram", "type": "deals_search", "read_only": True, "data": data}
    except Exception as exc:
        logger.warning("Telegram /deals command failed (%s): %s", sub or "search", exc)
        await sender(chat_id, f"⚠️ שירות השוואת המחירים אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד מספר רגעים.")
        return {"ok": False, "source": "telegram", "type": "deals_error", "status_code": 503, "error_code": "UPSTREAM_UNAVAILABLE", "error": str(exc)}
