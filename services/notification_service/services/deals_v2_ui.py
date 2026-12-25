"""Modern RTL-friendly Telegram cards for Phase 33 `/deals` v2 subcommands."""

from __future__ import annotations

from typing import Any

from services.notification_service.services.deals_ui import (
    DIVIDER,
    RANK_BADGES,
    safe_deal_url,
    strip_deal_tags,
)

_VERDICT_BADGE = {
    "historic_low": "🔥 שפל היסטורי (30 יום)",
    "good_deal": "✅ מחיר מצוין מתחת לממוצע",
    "normal": "ℹ️ מחיר רגיל ביחס לשוק",
    "inflated": "⚠️ מחיר מנופח — לא מבצע אמיתי",
}


def format_price_history_he(data: dict[str, Any]) -> str:
    """Format a PriceHistorySummary dict into an RTL Hebrew Telegram card."""
    query = strip_deal_tags(data.get("query") or "")
    verdict = str(data.get("verdict") or "normal")
    badge = _VERDICT_BADGE.get(verdict, _VERDICT_BADGE["normal"])
    lines = [f"📊 **היסטוריית מחירים ({int(data.get('days') or 30)} ימים) — {query}**", DIVIDER, badge]
    if (cur := data.get("current_best_ils")) is not None:
        pct = float(data.get("pct_vs_avg") or 0.0)
        sign = "+" if pct > 0 else ""
        lines.append(f"💰 **הכי זול היום:** **₪{float(cur):,.2f}** (`{sign}{pct:.1f}%` מול הממוצע)")
    if (mn := data.get("min_30d_ils")) is not None and (mx := data.get("max_30d_ils")) is not None:
        avg = float(data.get("avg_30d_ils") or 0.0)
        lines.append(f"📉 מינ׳: `₪{float(mn):,.0f}`  |  ממוצע: `₪{avg:,.0f}`  |  📈 מקס׳: `₪{float(mx):,.0f}`")
    if note := strip_deal_tags(data.get("verdict_note_he") or ""):
        lines.append(f"📝 {note}")
    return "\n".join(lines)


def _format_compare_side(label: str, side: dict[str, Any], *, is_winner: bool) -> list[str]:
    crown = "🏆 " if is_winner else ""
    name = strip_deal_tags(side.get("query") or label)
    price = side.get("best_ils")
    price_txt = f"**₪{float(price):,.2f}**" if price is not None else "לא נמצא מחיר"
    store = strip_deal_tags(side.get("best_store") or "")
    out = [f"{crown}**{name}** — {price_txt}" + (f" ({store})" if store else "")]
    if specs := [strip_deal_tags(s) for s in (side.get("specs") or [])[:3] if strip_deal_tags(s)]:
        out.append("   ⚙️ " + " • ".join(specs))
    if pros := [strip_deal_tags(p) for p in (side.get("pros") or [])[:2] if strip_deal_tags(p)]:
        out.append("   ✅ " + " | ".join(pros))
    if cons := [strip_deal_tags(c) for c in (side.get("cons") or [])[:2] if strip_deal_tags(c)]:
        out.append("   ⚠️ " + " | ".join(cons))
    if url := safe_deal_url(side.get("best_url")):
        out.append(f"   🔗 [פתח הצעה ב-{store or 'חנות'}]({url})")
    return out


def format_compare_he(data: dict[str, Any]) -> str:
    """Format a DealsCompareResponse dict into a head-to-head Hebrew comparison card."""
    side_a = data.get("side_a") if isinstance(data.get("side_a"), dict) else {}
    side_b = data.get("side_b") if isinstance(data.get("side_b"), dict) else {}
    winner = str(data.get("winner") or "tie")
    diff = abs(float(data.get("price_diff_ils") or 0.0))
    lines = ["⚖️ **השוואה ראש-בראש**", DIVIDER]
    lines.extend(_format_compare_side("A", side_a, is_winner=(winner == "a")))
    lines.append("")
    lines.extend(_format_compare_side("B", side_b, is_winner=(winner == "b")))
    lines.append(DIVIDER)
    if diff > 0:
        lines.append(f"💵 **פער מחיר:** `₪{diff:,.2f}`")
    if rec := strip_deal_tags(data.get("recommendation_he") or ""):
        lines.append(f"💡 {rec}")
    return "\n".join(lines)


def format_import_cost_he(data: dict[str, Any]) -> str:
    """Format an ImportCostEstimate dict with 18% Israel VAT breakdown."""
    query = strip_deal_tags(data.get("query") or "מוצר מחו\"ל")
    vat_applied = bool(data.get("vat_applied"))
    vat_pct = round(float(data.get("vat_rate") or 0.18) * 100)
    vat_lbl = f"כולל מע״מ {vat_pct}% (`₪{float(data.get('vat_ils') or 0):,.2f}`)" if vat_applied else "פטור ממע״מ (עד $75)"
    lines = [
        f"🌍 **מחשבון ייבוא אמת — {query}**",
        DIVIDER,
        f"💵 מחיר: `${float(data.get('price_usd') or 0):,.2f}` + משלוח `${float(data.get('shipping_usd') or 0):,.2f}` (שער `{float(data.get('fx_rate') or 0):.2f}`)",
        f"• מוצר בשקלים: `₪{float(data.get('base_ils') or 0):,.2f}`  |  משלוח: `₪{float(data.get('shipping_ils') or 0):,.2f}`",
        f"• מע״מ: {vat_lbl}",
        f"🏁 **עלות סופית עד הבית:** **₪{float(data.get('landed_ils') or 0):,.2f}**",
    ]
    if (local := data.get("local_best_ils")) is not None:
        lines.append(f"🇮🇱 **הכי זול בארץ:** `₪{float(local):,.2f}`  |  חיסכון: `₪{abs(float(data.get('savings_ils') or 0)):,.2f}`")
    if note := strip_deal_tags(data.get("note_he") or ""):
        lines.extend([DIVIDER, f"💡 {note}"])
    return "\n".join(lines)


def format_hot_deals_he(payload: list[dict[str, Any]] | dict[str, Any], category: str = "") -> str:
    """Format curated Hot Deals list or Kafka `il.deals.hot.digest` payload."""
    if isinstance(payload, dict):
        items = payload.get("items") or payload.get("deals") or []
        cat = category or strip_deal_tags(payload.get("category") or "")
    else:
        items, cat = payload, strip_deal_tags(category)
    valid = [i for i in items if isinstance(i, dict) and safe_deal_url(i.get("url"))]
    title = f"🔥 **מבצעים חמים — {cat}**" if cat else "🔥 **מבצעים חמים והזדמנויות היום**"
    if not valid:
        return f"{title}\n{DIVIDER}\nאין מבצעים חמים מאומתים כרגע."
    lines = [title, DIVIDER]
    for idx, item in enumerate(valid[:7]):
        badge = RANK_BADGES[idx] if idx < len(RANK_BADGES) else f"{idx + 1}."
        store = strip_deal_tags(item.get("store") or item.get("domain") or "חנות").replace("[", "").replace("]", "")
        disc = float(item.get("discount_pct") or 0.0)
        extra = ("  •  🔄 **חזר למלאי!**" if item.get("back_in_stock") else "") + (f"  •  `-{disc:.0f}%`" if disc > 0 else "")
        lines.append(f"{badge} **{store}** — **₪{float(item.get('total_ils') or 0):,.2f}**{extra}")
        lines.append(f"   {strip_deal_tags(item.get('title') or '')[:68]}")
        lines.append(f"   🔗 [פתח מבצע ב-{store}]({safe_deal_url(item.get('url'))})")
    return "\n".join(lines)
