"""Phase 33: Telegram `/deals history|compare|import|hot`, Link-to-Deals & Photo-to-Deals."""

from __future__ import annotations

import base64
import logging
import math
import os
import re
from typing import Any

import httpx

from services.notification_service.services.deals_ui import (
    build_deals_inline_keyboard,
    format_deals_search_he,
    strip_deal_tags,
)
from services.notification_service.services.deals_v2_ui import (
    format_compare_he,
    format_hot_deals_he,
    format_import_cost_he,
    format_price_history_he,
)
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.telegram_client import (
    _telegram_send_photo,
    _telegram_send_safe,
)
from shared.schemas_deals_v2 import is_safe_store_url

logger = logging.getLogger(__name__)
DEALS_V2_SUBCOMMANDS = frozenset({"history", "compare", "import", "hot"})
_COMPARE_SPLIT_RE = re.compile(r"\s+(?:vs\.?|מול|נגד)\s+", re.I)


def _service_url() -> tuple[str, float]:
    url = (os.getenv("IL_LIFEOPS_SERVICE_URL") or os.getenv("ISRAEL_LIFEOPS_SERVICE_URL") or getattr(settings, "il_lifeops_service_url", "http://israel-lifeops-service:8013")).strip().rstrip("/")
    return url, max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "10.0")), 20.0))


async def _http_req(
    method: str, path: str, *, tenant_id: str, json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None, client: httpx.AsyncClient | None = None,
) -> httpx.Response:
    base_url, timeout = _service_url()
    kw: dict[str, Any] = {"json": json_body, "params": params, "headers": {"X-Tenant-ID": tenant_id}, "timeout": timeout}
    if client is not None:
        return await client.request(method, f"{base_url}{path}", **kw)
    async with httpx.AsyncClient(timeout=timeout) as hc:
        return await hc.request(method, f"{base_url}{path}", **kw)


async def _http_json(
    method: str, path: str, *, tenant_id: str, json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None, client: httpx.AsyncClient | None = None,
) -> tuple[int, Any]:
    resp = await _http_req(method, path, tenant_id=tenant_id, json_body=json_body, params=params, client=client)
    is_json = bool(resp.content) and "json" in resp.headers.get("content-type", "")
    return resp.status_code, (resp.json() if is_json else {})


async def _fetch_chart_bytes(data: dict[str, Any], query: str, tenant_id: str, client: httpx.AsyncClient | None) -> bytes | None:
    if b64 := data.get("chart_png_base64"):
        try:
            return base64.b64decode(b64)
        except Exception:
            pass
    try:
        resp = await _http_req("GET", "/api/v1/il/deals/history/chart", tenant_id=tenant_id, params={"query": query, "days": 30}, client=client)
        return resp.content if resp.status_code == 200 and resp.content.startswith(b"\x89PNG") else None
    except Exception:
        return None


def _parse_usd(raw: str) -> float | None:
    try:
        val = float(raw.strip().lstrip("$").replace(",", ""))
    except ValueError:
        return None
    return val if math.isfinite(val) and val > 0 else None


async def handle_deals_v2_subcommand(
    sub: str, tail: str, chat_id: str, *, tenant_id: str = "default",
    send_fn: Any | None = None, photo_fn: Any | None = None, http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Dispatch `/deals history|compare|import|hot` with full error handling."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    send_photo = photo_fn or resolve_hook("_telegram_send_photo", _telegram_send_photo)
    try:
        if sub == "history":
            if len(tail) < 2:
                await sender(chat_id, "⚠️ שימוש: `/deals history <מוצר>`")
                return {"ok": False, "source": "telegram", "type": "deals_history_invalid", "status_code": 400}
            status, data = await _http_json("GET", "/api/v1/il/deals/history", tenant_id=tenant_id, params={"query": tail, "days": 30, "include_chart": "true"}, client=http_client)
            if status >= 400:
                await sender(chat_id, "⚠️ לא ניתן לטעון היסטוריית מחירים כרגע.")
                return {"ok": False, "source": "telegram", "type": "deals_history_error", "status_code": status}
            caption = format_price_history_he(data if isinstance(data, dict) else {})
            png = await _fetch_chart_bytes(data if isinstance(data, dict) else {}, tail, tenant_id, http_client)
            sent_photo = bool(png and await send_photo(chat_id, png, caption=caption, filename="price_history.png", content_type="image/png"))
            if not sent_photo:
                await sender(chat_id, caption)
            return {"ok": True, "source": "telegram", "type": "deals_history", "sent_photo": sent_photo, "data": data}
        if sub == "compare":
            parts = _COMPARE_SPLIT_RE.split(tail, maxsplit=1)
            if len(parts) != 2 or min(len(parts[0].strip()), len(parts[1].strip())) < 2:
                await sender(chat_id, "⚠️ שימוש: `/deals compare <מוצר א> vs <מוצר ב>`")
                return {"ok": False, "source": "telegram", "type": "deals_compare_invalid", "status_code": 400}
            status, data = await _http_json("POST", "/api/v1/il/deals/compare", tenant_id=tenant_id, json_body={"product_a": parts[0].strip(), "product_b": parts[1].strip(), "tenant_id": tenant_id, "include_global": True}, client=http_client)
            if status >= 400:
                await sender(chat_id, "⚠️ לא ניתן לבצע השוואה כרגע.")
                return {"ok": False, "source": "telegram", "type": "deals_compare_error", "status_code": status}
            await sender(chat_id, format_compare_he(data if isinstance(data, dict) else {}))
            return {"ok": True, "source": "telegram", "type": "deals_compare", "read_only": True, "data": data}
        if sub == "import":
            tokens = tail.split()
            price_usd = _parse_usd(tokens[-1]) if tokens else None
            if price_usd is None:
                await sender(chat_id, "⚠️ שימוש: `/deals import <מוצר> <מחיר_בדולר>` (למשל `/deals import AirPods 180`)")
                return {"ok": False, "source": "telegram", "type": "deals_import_invalid", "status_code": 400}
            status, data = await _http_json("POST", "/api/v1/il/deals/import", tenant_id=tenant_id, json_body={"query": " ".join(tokens[:-1]).strip(), "price_usd": price_usd, "shipping_usd": 0.0, "tenant_id": tenant_id}, client=http_client)
            if status >= 400:
                await sender(chat_id, "⚠️ לא ניתן לחשב עלות ייבוא כרגע.")
                return {"ok": False, "source": "telegram", "type": "deals_import_error", "status_code": status}
            await sender(chat_id, format_import_cost_he(data if isinstance(data, dict) else {}))
            return {"ok": True, "source": "telegram", "type": "deals_import", "read_only": True, "data": data}
        if sub == "hot":
            status, data = await _http_json("GET", "/api/v1/il/deals/hot", tenant_id=tenant_id, params={"category": tail, "limit": 5}, client=http_client)
            if status >= 400:
                await sender(chat_id, "⚠️ לא ניתן לטעון מבצעים חמים כרגע.")
                return {"ok": False, "source": "telegram", "type": "deals_hot_error", "status_code": status}
            await sender(chat_id, format_hot_deals_he(data if isinstance(data, (list, dict)) else [], category=tail))
            return {"ok": True, "source": "telegram", "type": "deals_hot", "read_only": True, "data": data}
        return {"ok": False, "source": "telegram", "type": "deals_unknown_v2", "status_code": 400}
    except Exception as exc:
        logger.warning("Telegram /deals %s failed: %s", sub, exc)
        await sender(chat_id, f"⚠️ שירות מודיעין המחירים אינו זמין כרגע (`{type(exc).__name__}`).")
        return {"ok": False, "source": "telegram", "type": "deals_v2_error", "status_code": 503, "error_code": "UPSTREAM_UNAVAILABLE"}


async def _search_and_send(chat_id: str, query: str, tenant_id: str, sender: Any, http_client: httpx.AsyncClient | None, *, reply_type: str) -> dict[str, Any]:
    _, data = await _http_json("POST", "/api/v1/il/deals/search", tenant_id=tenant_id, json_body={"query": query, "include_global": True, "max_results": 10, "tenant_id": tenant_id}, client=http_client)
    payload = data if isinstance(data, dict) else {}
    kb = build_deals_inline_keyboard(payload)
    try:
        await (sender(chat_id, format_deals_search_he(payload), reply_markup=kb) if kb else sender(chat_id, format_deals_search_he(payload)))
    except TypeError:
        await sender(chat_id, format_deals_search_he(payload))
    return {"ok": True, "source": "telegram", "type": reply_type, "query": query, "read_only": True, "data": data}


async def handle_deals_link_auto(chat_id: str, url: str, *, tenant_id: str = "default", send_fn: Any | None = None, http_client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Extract product query from an allowlisted store URL and search deals."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    clean_url = (url or "").strip()
    if not is_safe_store_url(clean_url):
        await sender(chat_id, "⛔ קישור לא מורשה — נתמכות רק חנויות מאושרות ב-HTTPS.")
        return {"ok": False, "source": "telegram", "type": "deals_link_blocked", "status_code": 400, "error_code": "INVALID_STORE_URL"}
    try:
        status, extracted = await _http_json("POST", "/api/v1/il/deals/from-url", tenant_id=tenant_id, json_body={"url": clean_url}, client=http_client)
        query = strip_deal_tags((extracted or {}).get("extracted_query") or "")
        if status >= 400 or len(query) < 2:
            await sender(chat_id, "⚠️ לא הצלחתי לחלץ את שם המוצר מהקישור.")
            return {"ok": False, "source": "telegram", "type": "deals_link_failed", "status_code": max(400, status)}
        return await _search_and_send(chat_id, query, tenant_id, sender, http_client, reply_type="deals_link_auto")
    except Exception as exc:
        logger.warning("Link-to-deals failed: %s", exc)
        await sender(chat_id, f"⚠️ שגיאה בבדיקת הקישור (`{type(exc).__name__}`).")
        return {"ok": False, "source": "telegram", "type": "deals_link_error", "status_code": 503}


async def maybe_handle_store_link(chat_id: str, text: str, *, tenant_id: str = "default", send_fn: Any | None = None, http_client: httpx.AsyncClient | None = None) -> dict[str, Any] | None:
    """Trigger Link-to-Deals only when the entire message is one allowlisted store URL."""
    stripped = (text or "").strip()
    if not stripped or " " in stripped or "\n" in stripped or not is_safe_store_url(stripped):
        return None
    return await handle_deals_link_auto(chat_id, stripped, tenant_id=tenant_id, send_fn=send_fn, http_client=http_client)


async def handle_deals_photo_query(chat_id: str, extracted_label: str, *, tenant_id: str = "default", send_fn: Any | None = None, http_client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Sanitize a vision/OCR product label and run cross-store deal comparison."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    query = strip_deal_tags(extracted_label)[:120].strip()
    if len(query) < 2:
        await sender(chat_id, "⚠️ לא זוהה שם מוצר ברור בתמונה.")
        return {"ok": False, "source": "telegram", "type": "deals_photo_empty", "status_code": 400}
    try:
        return await _search_and_send(chat_id, query, tenant_id, sender, http_client, reply_type="deals_photo_auto")
    except Exception as exc:
        logger.warning("Photo-to-deals failed: %s", exc)
        await sender(chat_id, f"⚠️ שגיאה בהשוואת המוצר מהתמונה (`{type(exc).__name__}`).")
        return {"ok": False, "source": "telegram", "type": "deals_photo_error", "status_code": 503}
