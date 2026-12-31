"""Live zero-dependency httpx webpage fetcher and live Deals Hunter bridge for Phase 38."""

from __future__ import annotations

import html as html_lib
import logging
import os
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

from services.local_pc_bridge.gui_guard import check_hard_deny_window
from shared.schemas_phase38_browser import (
    MAX_BROWSER_DOMAINS,
    MAX_BROWSER_TIMEOUT_SECONDS,
    BrowserOfferItem,
)

logger = logging.getLogger(__name__)
_SCRIPT_STYLE_RE = re.compile(r"<(?:script|style|noscript)[^>]*>.*?</(?:script|style|noscript)>", re.I | re.S)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DEFAULT_IL_HOST = "israel-lifeops-service:8013"
_UA = "Mozilla/5.0 (compatible; DevWorkspaceOpsBot/1.0)"


def _html_to_text(raw_html: str) -> tuple[str, str]:
    tm = _TITLE_RE.search(raw_html or "")
    title = _WS_RE.sub(" ", html_lib.unescape(tm.group(1))).strip()[:160] if tm else ""
    cleaned = _SCRIPT_STYLE_RE.sub(" ", raw_html or "")
    text = _WS_RE.sub(" ", html_lib.unescape(_TAG_RE.sub(" ", cleaned))).strip()
    return title, text


def fetch_live_pages_httpx(
    urls: list[str],
    timeout_s: float,
    validate_url_fn: Callable[[str], str],
) -> tuple[str, list[str]]:
    """Fetch public HTTPS pages via httpx (fallback when Playwright Chromium is unavailable)."""
    per_req = max(2.0, min(float(timeout_s or 10.0), float(MAX_BROWSER_TIMEOUT_SECONDS), 12.0))
    texts: list[str] = []
    visited: list[str] = []
    with httpx.Client(timeout=per_req, follow_redirects=True, headers={"User-Agent": _UA}) as client:
        for target in urls[:MAX_BROWSER_DOMAINS]:
            resp = client.get(target)
            resp.raise_for_status()
            final_url = validate_url_fn(str(resp.url))
            title, body = _html_to_text(resp.text[:150_000])
            if title and (denied := check_hard_deny_window(title)):
                raise PermissionError(f"BROWSER_URL_DENIED: page title blocked ({denied})")
            visited.append(urlsplit(final_url).hostname or final_url)
            texts.append(f"[{title or visited[-1]}] {body[:4000]}")
    return "\n---\n".join(texts), visited


def fetch_live_compare_offers(
    query: str,
    tenant_id: str,
    timeout_s: float,
    validate_url_fn: Callable[[str], str],
) -> tuple[list[BrowserOfferItem], list[str], str] | None:
    """Query live israel-lifeops-service `/api/v1/il/deals/search` for real store offers."""
    base = (
        os.getenv("IL_LIFEOPS_SERVICE_URL")
        or os.getenv("ISRAEL_LIFEOPS_SERVICE_URL")
        or f"http://{_DEFAULT_IL_HOST}"
    ).strip().rstrip("/")
    req_timeout = max(2.0, min(float(timeout_s or 10.0), 12.0))
    try:
        with httpx.Client(timeout=req_timeout) as client:
            resp = client.post(
                f"{base}/api/v1/il/deals/search",
                headers={"X-Tenant-ID": tenant_id or "default"},
                json={"query": query, "include_global": True, "max_results": 6, "tenant_id": tenant_id or "default"},
            )
            resp.raise_for_status()
            payload: dict[str, Any] = resp.json() if resp.content else {}
    except Exception as exc:
        logger.warning("Live deals search unavailable for /browse compare: %s", exc)
        return None

    raw_offers = [o for o in (payload.get("offers") or []) if isinstance(o, dict)]
    items: list[BrowserOfferItem] = []
    for o in raw_offers[:6]:
        raw_url = str(o.get("url") or "").strip()
        try:
            safe_url = validate_url_fn(raw_url)
        except Exception:
            continue
        price_val = o.get("total_ils") or o.get("price_ils") or o.get("price") or 0
        try:
            price = float(price_val)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        site = str(o.get("store") or o.get("merchant") or urlsplit(safe_url).hostname or "Store")[:40]
        title = str(o.get("title") or query)[:120]
        notes = str(o.get("vat_note") or payload.get("mode") or "live")[:120]
        items.append(BrowserOfferItem(site=site, title=title, price=price, currency="ILS", url=safe_url, in_stock=bool(o.get("in_stock", True)), notes=notes))
    if not items:
        return None
    items.sort(key=lambda it: it.price)
    domains = sorted({urlsplit(it.url).hostname or it.site.lower() for it in items})[:MAX_BROWSER_DOMAINS]
    raw_dom = "\n".join(f"{it.site}: {it.title} - {it.price:.0f} {it.currency} ({it.url})" for it in items)
    return items, domains, raw_dom


__all__ = ["fetch_live_compare_offers", "fetch_live_pages_httpx"]
