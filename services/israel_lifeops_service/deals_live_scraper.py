"""Free real-time HTML/JSON-LD scraper for Zap, Ivory, Bug & LastPrice (Phase 32)."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import time
from typing import Any
from urllib.parse import quote, quote_plus, urljoin, urlsplit

import httpx

from shared.schemas_deals_il import (
    ALLOWED_DEAL_DOMAINS,
    EXTERNAL_CHECK_DOMAINS,
    UNTRUSTED_DEALS_LIVE_SOURCE,
    DealOffer,
    DealsSearchRequest,
    is_allowed_deal_url,
    wrap_untrusted_deal_text,
)

logger = logging.getLogger(__name__)
CACHE_TTL_SECONDS, DEFAULT_SCRAPE_TIMEOUT = 900.0, 4.5
LIVE_SCRAPE_STORES: tuple[str, ...] = ("zap.co.il", "ivory.co.il", "bug.co.il", "lastprice.co.il")
STORE_SEARCH_URLS: dict[str, str] = {
    "ksp.co.il": "https://ksp.co.il/web/cat/?search={slug}",
    "ivory.co.il": "https://www.ivory.co.il/catalog.php?act=cat&q={slug}",
    "bug.co.il": "https://www.bug.co.il/search?q={slug}",
    "lastprice.co.il": "https://www.lastprice.co.il/category.asp?q={slug}",
    "zap.co.il": "https://www.zap.co.il/search.aspx?keyword={slug}",
    "amazon.com": "https://www.amazon.com/s?k={slug}",
    "aliexpress.com": "https://www.aliexpress.com/w/wholesale-{dash}.html",
}
_NAMES = {
    "ksp.co.il": "KSP", "ivory.co.il": "Ivory", "bug.co.il": "Bug", "lastprice.co.il": "LastPrice",
    "zap.co.il": "Zap", "amazon.com": "Amazon", "aliexpress.com": "AliExpress",
}
_HDRS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "he-IL,he;q=0.9,en-US;q=0.8,en;q=0.7",
}
ACCESSORY_TERMS: tuple[str, ...] = (
    "case", "cable", "protector", "cover", "screen guard", "strap", "adapter", "sleeve",
    "silicone", "pouch", "charger", "ear tip", "eartip", "wallet", "ארנק", "מגן", "מגני",
    "כיסוי", "כיסויי", "חיפוי", "כבל", "כבלי", "רצועה", "מתאם", "מתאמי", "מדבקה", "זכוכית",
    "נרתיק", "סיליקון", "מטען", "משטח טעינה",
)
_CACHE: dict[tuple[str, int], tuple[float, list[DealOffer]]] = {}


def build_store_search_url(domain: str, query: str) -> str:
    """Return the verified public HTTPS search URL template for an allowlisted store."""
    q = (query or "").strip()
    tmpl = STORE_SEARCH_URLS.get(domain, "")
    dash = quote(re.sub(r"[\s/]+", "-", q).strip("-") or "deals", safe="-")
    return tmpl.format(slug=quote_plus(q), dash=dash) if tmpl else ""


def build_external_check_links(query: str) -> list[dict[str, str]]:
    """Build verified search links (without invented prices) for non-scraped stores."""
    links = [{"store": _NAMES.get(d, d), "domain": d, "url": build_store_search_url(d, query)} for d in EXTERNAL_CHECK_DOMAINS]
    return [row for row in links if is_allowed_deal_url(row["url"])]


def clear_live_scrape_cache() -> None:
    """Clear the in-memory 15-minute live scrape TTL cache."""
    _CACHE.clear()


def _clean(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def _price(raw: Any) -> float | None:
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d{1,2})?)", str(raw or ""))
    val = float(m.group(1).replace(",", "")) if m else 0.0
    return round(val, 2) if val > 0 else None


def _is_relevant(title: str, query: str) -> bool:
    t_low, q_low = title.lower(), query.lower()
    if not any(n in q_low for n in ACCESSORY_TERMS) and any(n in t_low for n in ACCESSORY_TERMS):
        return False
    tokens = [tok for tok in re.findall(r"[a-z0-9\u0590-\u05ff]+", q_low) if len(tok) >= 2]
    if not tokens:
        return True
    if not re.search(rf"(?<![a-z0-9]){re.escape(tokens[0])}(?![a-z0-9])", t_low):
        return False
    return sum(tok in t_low for tok in tokens) >= max(1, (len(tokens) + 1) // 2)


def _walk_ld(node: Any, base_url: str, out: list[dict[str, Any]]) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_ld(item, base_url, out)
        return
    if not isinstance(node, dict):
        return
    if str(node.get("@type") or "").lower() == "product" and node.get("name"):
        offers = node.get("offers")
        offer = offers[0] if isinstance(offers, list) and offers else (offers if isinstance(offers, dict) else {})
        price, url = _price(offer.get("price") or offer.get("lowPrice")), urljoin(base_url, str(offer.get("url") or node.get("url") or "").strip())
        if price and url:
            out.append({"title": _clean(str(node["name"])), "price": price, "url": url,
                        "in_stock": "outofstock" not in str(offer.get("availability") or "").lower()})
    for key in ("itemListElement", "item", "@graph"):
        if key in node:
            _walk_ld(node[key], base_url, out)


def _extract_cards(domain: str, text: str, base_url: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if domain == "zap.co.il":
        for card in text.split('class="model-row-v2')[1:25]:
            lm = re.search(r'<a[^>]*href="([^"]*model\.aspx\?modelid=\d+[^"]*)"[^>]*>([^<]+)</a>', card, re.I)
            pm = re.search(r'class="card-v2__price-amount"[^>]*>\s*([\d,]+(?:\.\d{1,2})?)', card, re.I)
            if lm and pm and (price := _price(pm.group(1))):
                items.append({"title": _clean(lm.group(2)), "price": price, "url": urljoin(base_url, html.unescape(lm.group(1)))})
    elif domain == "bug.co.il":
        for card in text.split("product-cube pc-gaee")[1:25]:
            tm = re.search(r'data-fullName="([^"]+)"', card, re.I)
            lm = re.search(r'href="((?:https://www\.bug\.co\.il)?/(?:brand|product)/[^"]+)"', card, re.I)
            pm = re.search(r'class="price">\s*<span>\s*([\d,]+(?:\.\d{1,2})?)', card, re.I)
            if tm and lm and pm and (price := _price(pm.group(1))):
                items.append({"title": _clean(tm.group(1)), "price": price, "url": urljoin(base_url, html.unescape(lm.group(1)))})
    elif domain == "lastprice.co.il":
        for card in text.split("infinite-item")[1:25]:
            lm = re.search(r'<a[^>]*title="([^"]+)"[^>]*class="prodLink"[^>]*href="([^"]+)"', card, re.I)
            pm = re.search(r'class="lprice[^"]*"[^>]*>\s*₪?\s*([\d,]+(?:\.\d{1,2})?)', card, re.I)
            if lm and pm and (price := _price(pm.group(1))):
                items.append({"title": _clean(lm.group(1)), "price": price, "url": urljoin(base_url, html.unescape(lm.group(2)))})
    return items


def parse_store_html(domain: str, html_text: str, query: str) -> list[DealOffer]:
    """Parse JSON-LD (priority) or store HTML cards into validated, untrusted-wrapped DealOffers."""
    base_url, raw = f"https://www.{domain}/", []
    for block in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html_text, re.I | re.S):
        try:
            _walk_ld(json.loads(block.strip()), base_url, raw)
        except Exception:
            continue
    raw = raw or _extract_cards(domain, html_text, base_url)
    seen, out = set(), []
    for item in raw:
        url, title, price = str(item.get("url") or "").strip(), str(item.get("title") or "").strip()[:300], item.get("price")
        host = (urlsplit(url).hostname or "").lower()
        if not url or not title or not price or url in seen or not is_allowed_deal_url(url):
            continue
        if not any(host == d or host.endswith(f".{d}") for d in ALLOWED_DEAL_DOMAINS) or not _is_relevant(title, query):
            continue
        seen.add(url)
        try:
            out.append(DealOffer(
                store=_NAMES.get(domain, domain), domain=domain, title=title, url=url,
                price_original=price, currency="ILS", total_ils=price, in_stock=bool(item.get("in_stock", True)),
                untrusted_snippet=wrap_untrusted_deal_text(title[:850], source=UNTRUSTED_DEALS_LIVE_SOURCE),
            ))
        except Exception:
            continue
    return out


async def _fetch_one(client: httpx.AsyncClient, domain: str, query: str, timeout: float) -> list[DealOffer]:
    resp = await client.get(build_store_search_url(domain, query), headers=_HDRS, follow_redirects=True, timeout=timeout)
    return parse_store_html(domain, resp.text, query) if resp.status_code == 200 else []


async def scrape_live_deals(
    req: DealsSearchRequest, *, client: httpx.AsyncClient | None = None,
    timeout: float = DEFAULT_SCRAPE_TIMEOUT, use_cache: bool = True,
) -> list[DealOffer]:
    """Fetch Zap, Ivory, Bug & LastPrice concurrently with 15-min TTL cache (strictly Read-Only)."""
    key, now = (req.query.strip().lower(), req.max_results), time.monotonic()
    if use_cache and (hit := _CACHE.get(key)) and hit[0] > now:
        return list(hit[1])
    if client is not None:
        results = await asyncio.gather(*(_fetch_one(client, d, req.query, timeout) for d in LIVE_SCRAPE_STORES), return_exceptions=True)
    else:
        async with httpx.AsyncClient(headers=_HDRS, follow_redirects=True, timeout=timeout) as owned:
            results = await asyncio.gather(*(_fetch_one(owned, d, req.query, timeout) for d in LIVE_SCRAPE_STORES), return_exceptions=True)
    offers: list[DealOffer] = []
    for dom, res in zip(LIVE_SCRAPE_STORES, results, strict=True):
        if isinstance(res, Exception):
            logger.warning("Live scrape failed for %s: %s", dom, res)
        else:
            offers.extend(res)
    offers.sort(key=lambda o: (o.total_ils, o.store))
    trimmed = offers[: req.max_results]
    if use_cache and trimmed:
        _CACHE[key] = (now + CACHE_TTL_SECONDS, list(trimmed))
    return trimmed
