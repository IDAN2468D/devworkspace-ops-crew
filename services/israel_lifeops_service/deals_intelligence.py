"""Phase 33 Shopping Intelligence: A/B compare, 18% VAT import, Link-to-Deals & Hot Deals."""

from __future__ import annotations

import asyncio
import html
import re
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from services.israel_lifeops_service.config import (
    IsraelLifeOpsSettings,
    get_israel_lifeops_settings,
)
from services.israel_lifeops_service.deals_il import search_deals
from shared.schemas_deals_il import (
    ALLOWED_DEAL_DOMAINS,
    IL_VAT_RATE,
    VAT_THRESHOLD_USD,
    DealsSearchRequest,
    wrap_untrusted_deal_text,
)
from shared.schemas_deals_v2 import (
    UNTRUSTED_DEALS_V2_SOURCE,
    DealsCompareRequest,
    DealsCompareResponse,
    DealsCompareSide,
    HotDealItem,
    ImportCostEstimate,
    ImportCostRequest,
    LinkExtractResult,
    is_safe_store_url,
)

_STORE_NAMES = {
    "ksp.co.il": "KSP", "ivory.co.il": "Ivory", "bug.co.il": "Bug", "lastprice.co.il": "LastPrice",
    "zap.co.il": "Zap", "amazon.com": "Amazon", "aliexpress.com": "AliExpress",
}
_HOT_CATEGORIES: dict[str, tuple[str, str]] = {
    "אוזניות": ("אוזניות", "AirPods Pro 2"), "סמארטפונים": ("סמארטפונים", "iPhone 16"),
    "מחשבים": ("מחשבים", "RTX 5080"), "גיימינג": ("גיימינג", "PlayStation 5"), "כללי": ("כללי", "Sony WH-1000XM5"),
}


async def compare_products(req: DealsCompareRequest, cfg: IsraelLifeOpsSettings | None = None) -> DealsCompareResponse:
    """Compare two products head-to-head using live/fallback store prices (Read-Only)."""
    settings = cfg or get_israel_lifeops_settings()
    res_a, res_b = await asyncio.gather(
        search_deals(DealsSearchRequest(query=req.product_a, include_global=req.include_global, tenant_id=req.tenant_id), settings),
        search_deals(DealsSearchRequest(query=req.product_b, include_global=req.include_global, tenant_id=req.tenant_id), settings),
    )

    def _side(q: str, resp) -> DealsCompareSide:
        best = resp.offers[0] if resp.offers else None
        specs = [f"{len(resp.offers)} הצעות בחנויות מאומתות"] if resp.offers else ["אין הצעות זמינות כרגע"]
        pros, cons = [], []
        if best:
            specs.append(f"מקור: {'מחירים חיים' if resp.mode == 'live_scrape' else 'הערכה'}")
            pros.append(f"הכי זול ב-{best.store} (₪{best.total_ils:.0f})")
            if best.vat_estimated_ils > 0:
                cons.append(f"כולל הערכת מע״מ 18% (₪{best.vat_estimated_ils:.0f})")
            if best.is_global:
                cons.append("זמן משלוח בינלאומי ארוך יותר")
        return DealsCompareSide(
            query=q, best_ils=best.total_ils if best else None, best_store=best.store if best else None,
            best_url=best.url if best and is_safe_store_url(best.url) else None, offer_count=len(resp.offers),
            mode=resp.mode, specs=specs, pros=pros, cons=cons,
        )

    side_a, side_b = _side(req.product_a, res_a), _side(req.product_b, res_b)
    if side_a.best_ils is None or side_b.best_ils is None:
        winner, diff, rec = "tie", 0.0, "לא נמצאו מספיק מחירים לשני המוצרים להשוואה מלאה."
    elif side_a.best_ils < side_b.best_ils:
        diff = round(side_b.best_ils - side_a.best_ils, 2)
        winner, rec = "a", f"משתלם יותר לבחור ב-{req.product_a} — חיסכון של ₪{diff:.0f} ({side_a.best_store})."
    elif side_b.best_ils < side_a.best_ils:
        diff = round(side_a.best_ils - side_b.best_ils, 2)
        winner, rec = "b", f"משתלם יותר לבחור ב-{req.product_b} — חיסכון של ₪{diff:.0f} ({side_b.best_store})."
    else:
        winner, diff, rec = "tie", 0.0, "שני המוצרים במחיר זהה — כדאי לבחור לפי מפרט ואחריות."
    return DealsCompareResponse(side_a=side_a, side_b=side_b, price_diff_ils=diff, winner=winner, recommendation_he=rec)


def calculate_import_cost(
    req: ImportCostRequest | None = None, *, price_usd: float | None = None, shipping_usd: float = 0.0,
    fx_rate: float | None = None, local_best_ils: float | None = None, query: str = "",
    cfg: IsraelLifeOpsSettings | None = None,
) -> ImportCostEstimate:
    """Compute landed ILS import cost with 18% Israel VAT strictly above $75 USD."""
    settings = cfg or get_israel_lifeops_settings()
    if req is None:
        req = ImportCostRequest(query=query, price_usd=float(price_usd or 0.0), shipping_usd=shipping_usd, fx_rate=fx_rate, local_best_ils=local_best_ils)
    fx = float(req.fx_rate) if req.fx_rate is not None else float(settings.il_fx_usd_to_ils)
    base_ils, ship_ils = round(req.price_usd * fx, 2), round(req.shipping_usd * fx, 2)
    vat_applied = req.price_usd > VAT_THRESHOLD_USD
    vat_rate = IL_VAT_RATE if vat_applied else 0.0
    vat_ils = round(base_ils * IL_VAT_RATE, 2) if vat_applied else 0.0
    landed = round(base_ils + ship_ils + vat_ils, 2)
    local_v, savings, rec = req.local_best_ils, 0.0, "tie"
    if local_v is not None and local_v > 0:
        savings = round(abs(local_v - landed), 2)
        rec = "import" if landed < local_v else "buy_local" if local_v < landed else "tie"
    pct = int(round(IL_VAT_RATE * 100))
    vat_txt = f"כולל מע״מ {pct}% (+₪{vat_ils:.2f})" if vat_applied else f"פטור ממע״מ (עד ${VAT_THRESHOLD_USD:.0f})"
    if rec == "import":
        note = f"עדיף לייבא מחו״ל — {vat_txt}, חיסכון של ₪{savings:.2f} מול הארץ."
    elif rec == "buy_local":
        note = f"עדיף לקנות בארץ — יבוא ({vat_txt}) יקר ב-₪{savings:.2f}."
    else:
        note = f"עלות סופית עד הבית: ₪{landed:.2f} ({vat_txt})."
    return ImportCostEstimate(
        query=req.query, price_usd=round(req.price_usd, 2), shipping_usd=round(req.shipping_usd, 2),
        fx_rate=round(fx, 4), vat_applied=vat_applied, vat_rate=vat_rate, base_ils=base_ils,
        shipping_ils=ship_ils, vat_ils=vat_ils, landed_ils=landed,
        local_best_ils=round(local_v, 2) if local_v is not None else None,
        savings_ils=savings, recommendation=rec, note_he=note,
    )


async def calculate_import_cost_async(req: ImportCostRequest, cfg: IsraelLifeOpsSettings | None = None) -> ImportCostEstimate:
    """Async import cost calculator that fetches best local ILS price when omitted."""
    local_v = req.local_best_ils
    if local_v is None and req.query.strip():
        res = await search_deals(DealsSearchRequest(query=req.query.strip(), include_global=False, tenant_id=req.tenant_id), cfg)
        local_v = res.offers[0].total_ils if res.offers else None
    return calculate_import_cost(req.model_copy(update={"local_best_ils": local_v}), cfg=cfg)


def _slug_from_url(url: str) -> str:
    parsed = urlsplit(url)
    qs = parse_qs(parsed.query)
    for key in ("k", "q", "search", "keyword", "SearchText"):
        if qs.get(key) and qs[key][0].strip():
            return unquote(qs[key][0]).replace("+", " ").strip()[:120]
    segs = [unquote(s) for s in parsed.path.split("/") if s and s.lower() not in ("p", "dp", "gp", "product", "brand", "web", "cat", "item", "w")]
    raw = segs[-1] if segs else ""
    cleaned = re.sub(r"\.html?$", "", raw, flags=re.I)
    cleaned = re.sub(r"[-_]+", " ", cleaned).strip()
    return cleaned[:120] if len(cleaned) >= 2 and not cleaned.isdigit() else ""


async def extract_product_from_url(url: str, *, client: httpx.AsyncClient | None = None, live_fetch: bool = False) -> LinkExtractResult:
    """Strict SSRF-guarded store link extractor returning sanitized untrusted-wrapped query."""
    clean_url = (url or "").strip()
    if not is_safe_store_url(clean_url):
        return LinkExtractResult(ok=False, url=clean_url[:512], error_code="INVALID_STORE_URL", status_code=400)
    host = (urlsplit(clean_url).hostname or "").lower()
    domain = next((d for d in ALLOWED_DEAL_DOMAINS if host == d or host.endswith(f".{d}")), host)
    extracted = _slug_from_url(clean_url)
    if client is not None or live_fetch:
        try:
            if client is not None:
                resp = await client.get(clean_url, follow_redirects=False)
            else:
                async with httpx.AsyncClient(timeout=4.0, follow_redirects=False) as c:
                    resp = await c.get(clean_url, follow_redirects=False)
            if resp.status_code == 200:
                og = re.search(r'<meta[^>]*property=["\']og:title["\'][^>]*content=["\']([^"\']+)["\']', resp.text, re.I)
                tt = re.search(r"<title[^>]*>(.*?)</title>", resp.text, re.I | re.S)
                found = html.unescape((og or tt).group(1)).strip()[:140] if (og or tt) else ""
                if found:
                    extracted = re.sub(r"\s+", " ", found)
        except Exception:
            pass
    query_val = extracted or domain
    return LinkExtractResult(
        ok=True, url=clean_url, domain=domain, store=_STORE_NAMES.get(domain, domain),
        extracted_query=query_val[:120],
        untrusted_snippet=wrap_untrusted_deal_text(query_val, source=UNTRUSTED_DEALS_V2_SOURCE),
    )


async def fetch_hot_deals(category: str = "", limit: int = 5, *, cfg: IsraelLifeOpsSettings | None = None) -> list[HotDealItem]:
    """Return curated allowlisted hot deals for a category (Read-Only, zero auto-purchase)."""
    settings = cfg or get_israel_lifeops_settings()
    cat_key = (category or "").strip()
    targets = [_HOT_CATEGORIES[cat_key]] if cat_key in _HOT_CATEGORIES else list(_HOT_CATEGORIES.values())
    results = await asyncio.gather(*(search_deals(DealsSearchRequest(query=q, max_results=3), settings) for _, q in targets))
    items: list[HotDealItem] = []
    for (label, _), resp in zip(targets, results, strict=True):
        if not resp.offers:
            continue
        best, worst = resp.offers[0], resp.offers[-1]
        if not is_safe_store_url(best.url):
            continue
        disc = round(((worst.total_ils - best.total_ils) / worst.total_ils) * 100.0, 1) if worst.total_ils > best.total_ils else 0.0
        items.append(HotDealItem(
            category=label, title=best.title, store=best.store, domain=best.domain, url=best.url,
            total_ils=best.total_ils, discount_pct=disc, in_stock=best.in_stock, back_in_stock=False,
            untrusted_snippet=wrap_untrusted_deal_text(best.title, source=UNTRUSTED_DEALS_V2_SOURCE),
        ))
    items.sort(key=lambda i: (-i.discount_pct, i.total_ils))
    return items[: max(1, min(limit, 20))]
