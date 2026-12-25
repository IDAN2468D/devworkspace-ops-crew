"""Modern RTL-friendly Telegram cards and inline buttons for Phase 32 `/deals`."""

from __future__ import annotations

import re
from typing import Any

from shared.schemas_deals_il import is_allowed_deal_url

DIVIDER = "━━━━━━━━━━━━━━━"
_GLOBAL_DOMAINS = ("amazon.com", "aliexpress.com")
RANK_BADGES = ("🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣")
_TAG_RE = re.compile(r"</?\s*untrusted_data[^>]*>", re.I)
_VAT_ILS_RE = re.compile(r"\+?(\d+(?:\.\d+)?)\s*(?:ILS|₪)", re.I)
_VAT_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def strip_deal_tags(value: Any) -> str:
    """Strip any stray `<untrusted_data>` wrapper tags from external text."""
    return _TAG_RE.sub("", str(value or "")).strip()


def safe_deal_url(value: Any) -> str:
    """Return URL only if it passes the strict Phase 32 HTTPS allowlist."""
    raw = str(value or "").strip()
    return raw if is_allowed_deal_url(raw) else ""


def _clean_label(value: Any) -> str:
    return strip_deal_tags(value).replace("[", "").replace("]", "")


def _store_flag(offer: dict[str, Any]) -> str:
    domain = str(offer.get("domain") or offer.get("url") or "").lower()
    return "🌍" if offer.get("is_global") or any(g in domain for g in _GLOBAL_DOMAINS) else "🇮🇱"


def format_vat_badge_he(raw_note: Any) -> str:
    """Translate English VAT notes into crisp Hebrew Telegram badges."""
    note = strip_deal_tags(raw_note)
    if not note:
        return ""
    low = note.lower()
    if "exempt" in low or "פטור" in note:
        return "✅ פטור ממע״מ (עד $75)"
    if "vat" in low or "17%" in low or "18%" in low or 'מע"מ' in note or "מע״מ" in note:
        pct_match = _VAT_PCT_RE.search(note)
        pct = f"{pct_match.group(1)}%" if pct_match else "18%"
        match = _VAT_ILS_RE.search(note)
        return f"⚠️ כולל הערכת מע״מ {pct} (+₪{round(float(match.group(1)))})" if match else f"⚠️ כולל הערכת מע״מ {pct} (מעל $75)"
    return f"⚠️ {note}"


def verified_offers(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for o in (data.get("offers") or []) if isinstance(o, dict) and safe_deal_url(o.get("url"))]


def _mode_badge(data: dict[str, Any]) -> str:
    mode = str(data.get("mode") or "")
    if mode == "live_scrape":
        return "🟢 **מחירים חיים בזמן אמת**"
    if mode == "live_api":
        return "🟢 **מחירים חיים**"
    if data.get("offline_fallback") or mode == "offline_fallback":
        return "🧪 מצב הדגמה (אופליין) — המחירים להמחשה; הקישורים מובילים לחיפוש חי בחנויות"
    return ""


def _verified_external_links(data: dict[str, Any]) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    for item in data.get("external_check_links") or []:
        if not isinstance(item, dict):
            continue
        url = safe_deal_url(item.get("url"))
        if url:
            links.append((_clean_label(item.get("store") or item.get("domain") or "חנות"), url))
    return links


def build_deals_inline_keyboard(data: dict[str, Any], max_buttons: int = 3) -> dict[str, Any] | None:
    """Build full-width inline URL buttons for top verified deals plus external check row."""
    rows: list[list[dict[str, str]]] = []
    for idx, offer in enumerate(verified_offers(data)[:max_buttons]):
        url = safe_deal_url(offer.get("url"))
        store = _clean_label(offer.get("store") or offer.get("domain") or "חנות")
        price = float(offer.get("total_ils") or 0.0)
        rows.append([{"text": f"{RANK_BADGES[idx]} {store} · ₪{price:,.0f}", "url": url}])
    ext_links = _verified_external_links(data)
    if ext_links:
        rows.append([{"text": f"🔎 {store}", "url": url} for store, url in ext_links[:3]])
    return {"inline_keyboard": rows} if rows else None


def format_deals_search_he(data: dict[str, Any]) -> str:
    """Format a DealsSearchResponse dict into a polished RTL-friendly Hebrew card in ILS."""
    query = strip_deal_tags(data.get("query") or "")
    offers = verified_offers(data)
    badge_line = _mode_badge(data)
    ext_links = _verified_external_links(data)
    ext_line = f"🔎 **בדוק מחיר חי באתר:** {'  •  '.join(f'[{s}]({u})' for s, u in ext_links)}" if ext_links else ""
    if not offers:
        empty = [f"🛍️ **השוואת מחירים — {query}**", DIVIDER, "לא נמצאו הצעות מאומתות כרגע."]
        if badge_line:
            empty.append(badge_line)
        if ext_line:
            empty.append(ext_line)
        return "\n".join(empty)
    totals = [float(o.get("total_ils") or 0.0) for o in offers]
    lo, hi = min(totals), max(totals)
    savings = float(data.get("potential_savings_ils") or max(0.0, hi - lo))
    range_txt = f"₪{lo:,.0f} – ₪{hi:,.0f}" if hi > lo else f"₪{lo:,.0f}"
    stats = f"🏷️ טווח: {range_txt}" + (f"  |  💰 חיסכון עד ₪{savings:,.0f}" if savings > 0 else "")
    lines = [f"🛍️ **השוואת מחירים — {query}**", stats]
    if badge_line:
        lines.append(badge_line)
    lines.append(DIVIDER)
    limit = min(len(offers), 7)
    for idx, offer in enumerate(offers[:limit]):
        badge = RANK_BADGES[idx] if idx < len(RANK_BADGES) else f"{idx + 1}."
        store = _clean_label(offer.get("store") or offer.get("domain") or "חנות")
        total = float(offer.get("total_ils") or 0.0)
        title = strip_deal_tags(offer.get("title") or "")[:68]
        vat_line = format_vat_badge_he(offer.get("vat_note"))
        lines.append(f"{badge} {_store_flag(offer)} **{store}**  •  **₪{total:.2f}**")
        if title:
            lines.append(f"   {title}")
        if vat_line:
            lines.append(f"   {vat_line}")
        lines.append(f"   🔗 [פתח חיפוש ב-{store}]({safe_deal_url(offer.get('url'))})")
        if idx < limit - 1:
            lines.append("")
    lines.extend(f"⚠️ {strip_deal_tags(w)}" for w in (data.get("warnings") or [])[:2])
    lines.append(DIVIDER)
    if ext_line:
        lines.append(ext_line)
    lines.append(f"💡 למעקב ירידת מחיר: `/deals watch {query} <₪>`")
    return "\n".join(lines)


def format_price_drop_alert_he(payload: dict[str, Any]) -> str:
    """Format an `il.deals.price_drop` Kafka event payload into a polished Hebrew alert."""
    store = _clean_label(payload.get("store") or "חנות")
    vat_line, url = format_vat_badge_he(payload.get("vat_note")), safe_deal_url(payload.get("url"))
    lines = [
        f"📉 **התראת ירידת מחיר — {strip_deal_tags(payload.get('query') or '')}**",
        DIVIDER,
        f"🏪 **חנות:** {store}",
        f"💰 **מחיר נוכחי:** **₪{float(payload.get('total_ils') or 0):.2f}** (יעד: `₪{float(payload.get('target_ils') or 0):.2f}`)",
    ]
    if vat_line:
        lines.append(vat_line)
    if url:
        lines.append(f"🔗 [פתח דיל ב-{store}]({url})")
    return "\n".join(lines)


def format_watchlist_he(tenant_id: str, watches: list[dict[str, Any]]) -> str:
    """Format active price watches using the same visual card language."""
    if not watches:
        return f"📋 **מעקבי מחיר פעילים**\n{DIVIDER}\nאין מעקבי מחיר פעילים כרגע."
    lines = [f"📋 **מעקבי מחיר פעילים** (`{tenant_id}` • {len(watches)})", DIVIDER]
    for idx, watch in enumerate(watches[:15]):
        badge = RANK_BADGES[idx] if idx < len(RANK_BADGES) else f"{idx + 1}."
        best = f"  |  מחיר אחרון: `₪{float(watch['last_best_ils']):.2f}`" if watch.get("last_best_ils") is not None else ""
        lines.append(
            f"{badge} **{strip_deal_tags(watch.get('query'))}**  •  🎯 יעד: `₪{float(watch.get('target_ils') or 0):.2f}`\n"
            f"   🆔 `{strip_deal_tags(watch.get('watch_id'))}`{best}"
        )
    return "\n".join(lines)


from services.notification_service.services.deals_v2_ui import (  # noqa: E402, F401
    format_compare_he,
    format_hot_deals_he,
    format_import_cost_he,
    format_price_history_he,
)
