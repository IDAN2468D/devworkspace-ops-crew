"""Phase 32: Telegram `/deals` command handlers and `il.deals.price_drop` alert formatter."""

from __future__ import annotations

import logging
import math
import os
import re
from typing import Any
from urllib.parse import quote

import httpx

from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_deals_il import is_allowed_deal_url

logger = logging.getLogger(__name__)
DEALS_HELP_LINE = "- `/deals [<מוצר> | watch <מוצר> <₪> | list | unwatch <id>]` — השוואת מבצעים והתראות ירידת מחיר"
_WRITE_ROLES = frozenset({"developer", "admin"})
_TAG_RE = re.compile(r"</?\s*untrusted_data[^>]*>", re.I)


def _strip_tags(value: Any) -> str:
    return _TAG_RE.sub("", str(value or "")).strip()


def _safe_url(value: Any) -> str:
    raw = str(value or "").strip()
    return raw if is_allowed_deal_url(raw) else ""


def _deals_service_url() -> tuple[str, float]:
    url = (os.getenv("IL_LIFEOPS_SERVICE_URL") or os.getenv("ISRAEL_LIFEOPS_SERVICE_URL") or getattr(settings, "il_lifeops_service_url", "http://israel-lifeops-service:8013")).strip().rstrip("/")
    return url, max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "8.0")), 15.0))


def _parse_target_ils(raw: str) -> float | None:
    try:
        val = float(raw.strip().replace("₪", "").replace(",", ""))
    except ValueError:
        return None
    return val if math.isfinite(val) and val > 0 else None


def format_deals_search_he(data: dict[str, Any]) -> str:
    """Format a DealsSearchResponse dict into a ranked Hebrew Telegram message in ILS."""
    query = _strip_tags(data.get("query") or "")
    offers = [o for o in (data.get("offers") or []) if isinstance(o, dict) and _safe_url(o.get("url"))]
    fallback_note = " (מצב אופליין)" if data.get("offline_fallback") else ""
    if not offers:
        return f"🛍️ לא נמצאו הצעות מאומתות עבור `{query}`{fallback_note}."
    savings = float(data.get("potential_savings_ils") or 0.0)
    lines = [f"🛍️ **השוואת מחירים עבור `{query}`{fallback_note}** (Read-Only, חיסכון פוטנציאלי: `₪{savings:.2f}`):"]
    for idx, o in enumerate(offers[:7], start=1):
        vat = _strip_tags(o.get("vat_note") or "")
        vat_sfx = f" | ⚠️ {vat}" if vat else ""
        lines.append(f"{idx}. **{_strip_tags(o.get('store') or o.get('domain') or 'חנות')}** — `₪{float(o.get('total_ils') or 0):.2f}`{vat_sfx}\n   {_strip_tags(o.get('title') or '')[:70]}\n   🔗 {_safe_url(o.get('url'))}")
    lines.extend(f"⚠️ {_strip_tags(w)}" for w in (data.get("warnings") or [])[:2])
    return "\n".join(lines)


def format_price_drop_alert_he(payload: dict[str, Any]) -> str:
    """Format an `il.deals.price_drop` Kafka event payload into a Hebrew Telegram alert."""
    vat, url = _strip_tags(payload.get("vat_note") or ""), _safe_url(payload.get("url"))
    lines = [f"📉 **התראת ירידת מחיר — `{_strip_tags(payload.get('query') or '')}`**", f"• חנות: **{_strip_tags(payload.get('store') or 'חנות')}** | מחיר: `₪{float(payload.get('total_ils') or 0):.2f}` (יעד: `₪{float(payload.get('target_ils') or 0):.2f}`)"]
    if vat:
        lines.append(f"• ⚠️ {vat}")
    if url:
        lines.append(f"• 🔗 {url}")
    return "\n".join(lines)


async def _http_json(
    method: str, path: str, *, tenant_id: str, json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None, client: httpx.AsyncClient | None = None,
) -> tuple[int, Any]:
    base_url, timeout = _deals_service_url()
    kwargs: dict[str, Any] = {"json": json_body, "params": params, "headers": {"X-Tenant-ID": tenant_id}, "timeout": timeout}
    if client is not None:
        resp = await client.request(method, f"{base_url}{path}", **kwargs)
    else:
        async with httpx.AsyncClient(timeout=timeout) as http_client:
            resp = await http_client.request(method, f"{base_url}{path}", **kwargs)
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
            await sender(chat_id, f"✅ נוסף מעקב מחיר `{_strip_tags(rec.get('watch_id') or '')}` עבור `{_strip_tags(query)}` — יעד `₪{target:.2f}`.")
            return {"ok": True, "source": "telegram", "type": "deals_watch", "watch": rec}
        if sub == "list":
            _, data = await _http_json("GET", "/api/v1/il/deals/watches", tenant_id=tenant_id, params={"tenant_id": tenant_id}, client=http_client)
            watches = data if isinstance(data, list) else (data.get("watches") or [])
            if not watches:
                await sender(chat_id, "📋 אין מעקבי מחיר פעילים כרגע.")
                return {"ok": True, "source": "telegram", "type": "deals_list", "watches": []}
            lines = [f"📋 **מעקבי מחיר פעילים (`{tenant_id}`, {len(watches)}):**"]
            for w in watches[:15]:
                best = f" | מחיר אחרון: `₪{float(w['last_best_ils']):.2f}`" if w.get("last_best_ils") is not None else ""
                lines.append(f"• `{_strip_tags(w.get('watch_id'))}` — {_strip_tags(w.get('query'))} (יעד: `₪{float(w.get('target_ils') or 0):.2f}`{best})")
            await sender(chat_id, "\n".join(lines))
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
        await sender(chat_id, format_deals_search_he(data if isinstance(data, dict) else {}))
        return {"ok": True, "source": "telegram", "type": "deals_search", "read_only": True, "data": data}
    except Exception as exc:
        logger.warning("Telegram /deals command failed (%s): %s", sub or "search", exc)
        await sender(chat_id, f"⚠️ שירות השוואת המחירים אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד מספר רגעים.")
        return {"ok": False, "source": "telegram", "type": "deals_error", "status_code": 503, "error_code": "UPSTREAM_UNAVAILABLE", "error": str(exc)}
