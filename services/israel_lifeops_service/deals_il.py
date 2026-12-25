"""Read-Only Israeli & global retail deal hunter with FX, VAT, allowlist & fallback."""

from __future__ import annotations

import hashlib
import logging
from typing import Any
from urllib.parse import urlsplit

import httpx

from services.israel_lifeops_service.config import (
    MAX_HTTP_TIMEOUT_SECONDS,
    IsraelLifeOpsSettings,
    get_israel_lifeops_settings,
)
from services.israel_lifeops_service.deals_history import record_price_snapshot
from services.israel_lifeops_service.deals_live_scraper import ACCESSORY_TERMS as _ACCESSORY_TERMS
from services.israel_lifeops_service.deals_live_scraper import (
    build_external_check_links,
    build_store_search_url,
    scrape_live_deals,
)
from shared.schemas_deals_il import (
    ALLOWED_DEAL_DOMAINS,
    IL_VAT_RATE,
    VAT_THRESHOLD_USD,
    DealOffer,
    DealsSearchRequest,
    DealsSearchResponse,
    is_allowed_deal_url,
    wrap_untrusted_deal_text,
)

logger = logging.getLogger(__name__)
_STORE_META: dict[str, tuple[str, bool]] = {
    "ksp.co.il": ("KSP", False), "ivory.co.il": ("Ivory", False), "bug.co.il": ("Bug", False),
    "lastprice.co.il": ("LastPrice", False), "zap.co.il": ("Zap", False),
    "amazon.com": ("Amazon", True), "aliexpress.com": ("AliExpress", True),
}
_CATALOG: dict[str, list[tuple[str, str, float, str, float]]] = {
    "airpods pro 2": [
        ("zap.co.il", "Apple AirPods Pro 2 USB-C", 939.0, "ILS", 0.0), ("ksp.co.il", "Apple AirPods Pro 2nd Gen", 949.0, "ILS", 0.0),
        ("lastprice.co.il", "AirPods Pro 2 MagSafe", 959.0, "ILS", 19.0), ("ivory.co.il", "Apple AirPods Pro 2", 969.0, "ILS", 0.0),
        ("bug.co.il", "Apple AirPods Pro (2nd Gen)", 999.0, "ILS", 0.0), ("amazon.com", "Apple AirPods Pro (2nd Gen) USB-C", 199.0, "USD", 18.0),
        ("aliexpress.com", "AirPods Pro 2 Global Box", 189.0, "USD", 0.0),
    ],
    "rtx 5080": [
        ("zap.co.il", "GeForce RTX 5080 16GB GDDR7", 4690.0, "ILS", 0.0), ("lastprice.co.il", "RTX 5080 Gaming OC 16GB", 4790.0, "ILS", 39.0),
        ("ksp.co.il", "NVIDIA RTX 5080 16GB", 4890.0, "ILS", 0.0), ("ivory.co.il", "RTX 5080 Ventus 3X 16GB", 4950.0, "ILS", 0.0),
        ("bug.co.il", "ASUS RTX 5080 TUF 16GB", 5120.0, "ILS", 0.0), ("amazon.com", "GeForce RTX 5080 16GB Founders", 1099.0, "USD", 45.0),
        ("aliexpress.com", "RTX 5080 16GB Triple Fan", 1149.0, "USD", 25.0),
    ],
}


def _fx_rates(cfg: IsraelLifeOpsSettings | None = None) -> dict[str, float]:
    s = cfg or get_israel_lifeops_settings()
    return {"ILS": 1.0, "USD": round(float(s.il_fx_usd_to_ils), 4), "EUR": round(float(s.il_fx_eur_to_ils), 4)}


def _canonical_domain(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return next((d for d in ALLOWED_DEAL_DOMAINS if host == d or host.endswith(f".{d}")), "")


def _is_noise_accessory(title: str, query: str) -> bool:
    q_low, t_low = query.lower(), title.lower()
    return not any(t in q_low for t in _ACCESSORY_TERMS) and any(t in t_low for t in _ACCESSORY_TERMS)


def _amount_in_usd(amount: float, currency: str, fx: dict[str, float]) -> float:
    return amount if currency == "USD" else amount * (fx["EUR"] / fx["USD"]) if currency == "EUR" else amount / fx["USD"]


def _normalize_single(item: dict[str, Any], req: DealsSearchRequest, fx: dict[str, float]) -> DealOffer | None:
    url = str(item.get("url") or "").strip()
    domain = _canonical_domain(url)
    store_default, dom_global = _STORE_META.get(domain, (domain, False))
    is_global = bool(item.get("is_global", dom_global)) or dom_global
    if is_global and not req.include_global:
        return None
    title = str(item.get("title") or req.query).strip()[:300]
    currency = str(item.get("currency") or "ILS").upper()
    if _is_noise_accessory(title, req.query) or currency not in fx:
        return None
    price_orig = float(item["price_original"])
    if price_orig < 0:
        return None
    ship_raw = item.get("shipping_ils")
    ship_orig = float(item.get("shipping_original", 0.0))
    shipping_ils = round(float(ship_raw), 2) if ship_raw is not None else round(ship_orig * fx[currency], 2)
    base_ils = round(price_orig * fx[currency], 2)
    vat_ils, vat_note = 0.0, None
    if is_global or currency != "ILS":
        if _amount_in_usd(price_orig, currency, fx) > VAT_THRESHOLD_USD:
            vat_ils = round(base_ils * IL_VAT_RATE, 2)
            vat_note = f"Estimated {int(round(IL_VAT_RATE * 100))}% Israel VAT (+{vat_ils:.2f} ILS) — exceeds ${VAT_THRESHOLD_USD:.0f}"
        else:
            vat_note = f"VAT exempt (<= ${VAT_THRESHOLD_USD:.0f})"
    snippet = str(item.get("snippet") or item.get("description") or title)[:850]
    return DealOffer(
        store=str(item.get("store") or store_default)[:64], domain=domain, title=title, url=url,
        price_original=round(price_orig, 2), currency=currency, shipping_ils=shipping_ils,  # type: ignore[arg-type]
        vat_estimated_ils=vat_ils, total_ils=round(base_ils + shipping_ils + vat_ils, 2),
        vat_note=vat_note, in_stock=bool(item.get("in_stock", True)),
        is_global=is_global, untrusted_snippet=wrap_untrusted_deal_text(snippet),
    )


def filter_and_normalize_offers(
    raw_offers: list[dict[str, Any]], req: DealsSearchRequest, *, fx_rates: dict[str, float] | None = None
) -> tuple[list[DealOffer], list[str]]:
    """Apply strict domain allowlist, accessory filter, FX conversion, VAT & untrusted wrapping."""
    fx, offers, warnings, dropped = fx_rates or _fx_rates(), [], [], 0
    for item in raw_offers:
        if not isinstance(item, dict):
            continue
        if not is_allowed_deal_url(str(item.get("url") or "").strip()):
            dropped += 1
            continue
        try:
            offer = _normalize_single(item, req, fx)
            if offer is not None:
                offers.append(offer)
        except (KeyError, ValueError, TypeError):
            continue
    if dropped:
        warnings.append(f"Dropped {dropped} offer(s) failing strict HTTPS store domain allowlist.")
    offers.sort(key=lambda o: (o.total_ils, o.store))
    return offers[: req.max_results], warnings


def _build_fallback_offers(req: DealsSearchRequest, fx: dict[str, float]) -> list[dict[str, Any]]:
    q, q_low = req.query.strip(), req.query.strip().lower()
    entries = next((rows for key, rows in _CATALOG.items() if key in q_low), None)
    if entries is None:
        base = round(140.0 + (int(hashlib.sha256(q_low.encode("utf-8")).hexdigest()[:6], 16) % 1100), 0)
        entries = [
            ("zap.co.il", f"{q} — Best Local Match", round(base * 0.96, 2), "ILS", 0.0),
            ("ksp.co.il", f"{q} (Official Warranty)", round(base * 0.99, 2), "ILS", 0.0),
            ("lastprice.co.il", f"{q} Retail Edition", round(base * 1.01, 2), "ILS", 25.0),
            ("ivory.co.il", f"{q} Standard Pack", round(base * 1.03, 2), "ILS", 0.0),
            ("bug.co.il", f"{q} Retail Box", round(base * 1.07, 2), "ILS", 0.0),
            ("amazon.com", f"{q} (Amazon US)", round((base * 0.78) / fx["USD"], 2), "USD", 19.0),
            ("aliexpress.com", f"{q} (Global EU)", round((base * 0.74) / fx["EUR"], 2), "EUR", 0.0),
        ]
    return [{
        "store": _STORE_META[d][0], "domain": d, "title": t, "currency": c, "shipping_original": sh,
        "url": build_store_search_url(d, q), "price_original": p,
        "is_global": _STORE_META[d][1], "in_stock": True, "snippet": f"{t} ({p:.2f} {c})",
    } for d, t, p, c, sh in entries]


async def search_deals(req: DealsSearchRequest, cfg: IsraelLifeOpsSettings | None = None) -> DealsSearchResponse:
    """Compare deals across allowlisted stores (Read-Only, zero auto-purchase, live scrape or fallback)."""
    settings, fx, used_fallback, mode, raw_offers = cfg or get_israel_lifeops_settings(), _fx_rates(cfg), True, "offline_fallback", []
    timeout = min(max(0.5, float(settings.il_http_timeout_seconds)), MAX_HTTP_TIMEOUT_SECONDS)
    if not settings.il_lifeops_offline_fallback and settings.il_deals_api_url:
        headers = {"Authorization": f"Bearer {settings.il_deals_api_key}"} if settings.il_deals_api_key else {}
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(f"{settings.il_deals_api_url.rstrip('/')}/search", json=req.model_dump(mode="json"), headers=headers)
            if resp.status_code == 200 and isinstance(body := resp.json(), dict):
                raw_offers = body.get("offers", []) if isinstance(body.get("offers"), list) else []
                used_fallback, mode = False, "live_api"
        except Exception as exc:
            logger.warning("Live deals API failed (%s); falling back", exc)
    if used_fallback and settings.il_deals_live_scrape_enabled:
        live = await scrape_live_deals(req, timeout=min(timeout, 4.5))
        if live:
            _record_best(req, live)
            savings = round(max(0.0, live[-1].total_ils - live[0].total_ils), 2) if len(live) >= 2 else 0.0
            return DealsSearchResponse(
                query=req.query, offers=live, currency="ILS", potential_savings_ils=savings,
                read_only=True, auto_purchase=False, offline_fallback=False, fx_rates_used=fx,
                mode="live_scrape", external_check_links=build_external_check_links(req.query),
            )
    if used_fallback:
        raw_offers = _build_fallback_offers(req, fx)
    offers, warnings = filter_and_normalize_offers(raw_offers, req, fx_rates=fx)
    if mode == "live_api" and offers:
        _record_best(req, offers)
    savings = round(max(0.0, offers[-1].total_ils - offers[0].total_ils), 2) if len(offers) >= 2 else 0.0
    return DealsSearchResponse(
        query=req.query, offers=offers, currency="ILS", potential_savings_ils=savings,
        read_only=True, auto_purchase=False, offline_fallback=used_fallback,
        fx_rates_used=fx, warnings=warnings, mode=mode,  # type: ignore[arg-type]
    )


def _record_best(req: DealsSearchRequest, offers: list[DealOffer]) -> None:
    try:
        record_price_snapshot(req.query, offers[0].store, offers[0].domain, offers[0].url, offers[0].total_ils, tenant_id=req.tenant_id)
    except Exception as exc:
        logger.debug("History snapshot skipped: %s", exc)
