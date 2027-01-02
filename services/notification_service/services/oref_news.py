"""Telegram `/oref news` HTML formatter and command handler."""

from __future__ import annotations

import html
from typing import Any

import httpx

from services.notification_service.services.oref_news_feeds import (
    DEFAULT_OREF_NEWS_FEEDS,
    DEFAULT_SECURITY_KEYWORDS,
    MAX_FEED_BYTES,
    _safe_https_url,
    deduplicate_and_filter,
    fetch_news_digest,
    parse_feeds_config,
    parse_rss_xml,
)
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER

_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
NEWS_DISCLAIMER = (
    "כותרות מאתרי חדשות ציבוריים — אינן התרעת אמת או תחליף להנחיות פיקוד העורף הרשמיות (oref.org.il)."
)


def _esc(val: Any, limit: int = 160) -> str:
    return html.escape(str(val or "")[:limit], quote=True)


def format_news_html_card(digest: dict[str, Any], *, heading: str = "") -> str:
    """Render an XSS-safe Telegram HTML card for Hebrew RSS news items."""
    mode = str(digest.get("mode") or "security")
    title = heading or (
        "📰 <b>מבזקי חדשות כלליים</b>"
        if mode == "all"
        else (f"📰 <b>חדשות — חיפוש: {_esc(digest.get('query'), 40)}</b>" if mode == "query" else "📰 <b>חדשות פיקוד העורף והמצב הביטחוני</b>")
    )
    items = digest.get("items") or []
    lines = [title]
    if not items:
        lines.append("• לא נמצאו כרגע כותרות תואמות במקורות הפעילים.")
    for item in items:
        t_part = f"<code>{_esc(item.get('time_il'), 10)}</code> · " if item.get("time_il") else ""
        src = _esc(item.get("source"), 40)
        safe_url = _safe_https_url(item.get("link"))
        t_txt = _esc(item.get("title"), 160)
        linked = f'<a href="{_esc(safe_url, 400)}">{t_txt}</a>' if safe_url else t_txt
        lines.append(f"• {t_part}<b>{src}:</b> {linked}")
    lines.append(f"\n<i>מקורות פעילים: {int(digest.get('sources_ok') or 0)}/{int(digest.get('sources_total') or 0)} · {_esc(NEWS_DISCLAIMER, 180)}</i>")
    lines.append(f"🛡️ <i>{_esc(SAFETY_DISCLAIMER, 160)}</i>")
    return "\n".join(lines)[:4000]


async def handle_oref_news_command(
    chat_id: str,
    arg: str = "",
    *,
    user_role: str = "viewer",
    send_fn: Any | None = None,
    reply_markup: dict[str, Any] | None = None,
    settings_obj: Any = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Handle `/oref news [all | <query> | status | on | off]`."""
    from services.notification_service.services import oref_news_poller as poller
    from services.notification_service.services.dispatcher import settings as default_settings
    from services.notification_service.services.oref_commands import _send_html

    cfg = settings_obj or default_settings
    token = (arg or "").strip()
    low = token.lower()
    if low == "status":
        st = poller.get_news_poller_status(cfg)
        card = (
            "📰 <b>מצב חדשות פיקוד העורף (RSS)</b>\n"
            f"• <b>עדכונים אוטומטיים:</b> <code>{'פעיל' if st['enabled'] else 'כבוי'}</code>\n"
            f"• <b>מרווח סריקה:</b> <code>{st['interval_seconds']}s</code> · <b>מקורות:</b> <code>{st['sources_count']}</code>\n"
            f"• <b>כותרות במטמון:</b> <code>{st['seen_count']}</code>"
        )
        await _send_html(chat_id, card, send_fn=send_fn, reply_markup=reply_markup)
        return {"ok": True, "source": "telegram", "type": "oref_news", "status_code": 200, "mode": "status", "items_count": 0, "sources_ok": st["sources_count"], "sources_failed": 0}
    if low in ("on", "off"):
        if (user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            await _send_html(chat_id, "⛔ <b>אין הרשאה:</b> שינוי מצב מבזקים אוטומטיים דורש תפקיד <code>operator</code> או <code>admin</code>.", send_fn=send_fn)
            return {"ok": False, "source": "telegram", "type": "oref_news_forbidden", "status_code": 403}
        enabled = low == "on"
        poller.set_news_auto_enabled(enabled, cfg)
        await _send_html(chat_id, f"📰 <b>חדשות אוטומטיות:</b> {'🟢 הופעלו' if enabled else '🔴 כובו'} (כל <code>{poller.get_news_poller_status(cfg)['interval_seconds']}s</code>).", send_fn=send_fn, reply_markup=reply_markup)
        return {"ok": True, "source": "telegram", "type": "oref_news", "status_code": 200, "mode": low, "items_count": 0, "sources_ok": 0, "sources_failed": 0}
    mode, query = ("all", "") if low == "all" else (("query", token) if token else ("security", ""))
    digest = await fetch_news_digest(settings_obj=cfg, mode=mode, query=query, transport=transport)
    await _send_html(chat_id, format_news_html_card(digest), send_fn=send_fn, reply_markup=reply_markup)
    ok = digest["sources_ok"] > 0 or digest["sources_total"] == 0
    return {"ok": ok, "source": "telegram", "type": "oref_news", "status_code": 200 if ok else 503, "mode": mode, "items_count": len(digest["items"]), "sources_ok": digest["sources_ok"], "sources_failed": digest["sources_failed"]}


__all__ = [
    "DEFAULT_OREF_NEWS_FEEDS",
    "DEFAULT_SECURITY_KEYWORDS",
    "MAX_FEED_BYTES",
    "NEWS_DISCLAIMER",
    "deduplicate_and_filter",
    "fetch_news_digest",
    "format_news_html_card",
    "handle_oref_news_command",
    "parse_feeds_config",
    "parse_rss_xml",
]
