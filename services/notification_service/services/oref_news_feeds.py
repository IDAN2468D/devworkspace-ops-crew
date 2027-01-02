"""Read-only HTTPS RSS fetcher, Anti-XXE XML parser, and keyword filter for `/oref news`."""

from __future__ import annotations

import html
import json
import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger(__name__)
MAX_FEED_BYTES = 512 * 1024
FEED_TIMEOUT_SECONDS = 6.0
DEFAULT_MAX_ITEMS = 6
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)

DEFAULT_OREF_NEWS_FEEDS: tuple[dict[str, str], ...] = (
    {"name": "Ynet מבזקים", "url": "https://www.ynet.co.il/Integration/StoryRss1854.xml"},
    {"name": "Ynet חדשות", "url": "https://www.ynet.co.il/Integration/StoryRss2.xml"},
    {"name": "מעריב חדשות", "url": "https://www.maariv.co.il/rss/rsschadashot"},
    {
        "name": "Google News — פיקוד העורף",
        "url": "https://news.google.com/rss/search?q=%D7%A4%D7%99%D7%A7%D7%95%D7%93+%D7%94%D7%A2%D7%95%D7%A8%D7%A3&hl=he&gl=IL&ceid=IL:he",
    },
)
DEFAULT_SECURITY_KEYWORDS: tuple[str, ...] = (
    "פיקוד העורף", "התרע", "אזעק", "צבע אדום", "רקט", "טיל", "כטב\"ם", "כטבם", "יירוט",
    "חץ", "כיפת ברזל", "מרחב מוגן", "מקלט", "מיגון", "איראן", "חיזבאללה", "חמאס",
    "צה\"ל", "צהל", "ירי", "שיגור", "מטח", "חירום", "מלחמה", "בליסטי",
)


def _clean_text(raw: Any, limit: int = 200) -> str:
    return _SPACE_RE.sub(" ", html.unescape(_HTML_TAG_RE.sub(" ", str(raw or "")))).strip()[:limit]


def _safe_https_url(raw: Any) -> str:
    url = str(raw or "").strip()
    parsed = urlparse(url)
    return url if parsed.scheme == "https" and parsed.netloc and not any(c.isspace() for c in url) else ""


def _parse_pub_dt(raw: Any) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    for parser in (parsedate_to_datetime, lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))):
        try:
            dt = parser(text)
            return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
        except Exception:
            continue
    return None


def _fmt_il_time(dt: datetime | None) -> str:
    if dt is None:
        return ""
    try:
        tz: Any = ZoneInfo("Asia/Jerusalem")
    except Exception:
        tz = timezone(timedelta(hours=2))
    return dt.astimezone(tz).strftime("%H:%M")


def parse_feeds_config(raw_json: str = "") -> list[dict[str, str]]:
    """Return validated HTTPS-only feed descriptors from settings JSON or defaults."""
    if not (raw_json or "").strip():
        return [dict(f) for f in DEFAULT_OREF_NEWS_FEEDS]
    try:
        parsed = json.loads(raw_json)
    except ValueError:
        logger.warning("Invalid OREF_NEWS_FEEDS_JSON; using defaults")
        return [dict(f) for f in DEFAULT_OREF_NEWS_FEEDS]
    feeds: list[dict[str, str]] = []
    for entry in parsed if isinstance(parsed, list) else []:
        if isinstance(entry, dict):
            url, name = _safe_https_url(entry.get("url")), _clean_text(entry.get("name"), 48)
            if url and name:
                feeds.append({"name": name, "url": url})
    return feeds


def parse_keywords(raw_keywords: str = "") -> tuple[str, ...]:
    items = tuple(k.strip().lower() for k in (raw_keywords or "").split(",") if k.strip())
    return items or DEFAULT_SECURITY_KEYWORDS


def parse_rss_xml(xml_bytes: bytes, source_name: str) -> list[dict[str, Any]]:
    """Safely parse RSS XML bytes into normalized dicts (Anti-XXE enforced)."""
    if not xml_bytes or len(xml_bytes) > MAX_FEED_BYTES or _UNSAFE_XML_RE.search(xml_bytes):
        raise ValueError("unsafe_or_oversized_rss")
    root = ET.fromstring(xml_bytes)
    items: list[dict[str, Any]] = []
    for node in root.findall(".//item")[:40]:
        title, link, dt = _clean_text(node.findtext("title"), 180), _safe_https_url(node.findtext("link")), _parse_pub_dt(node.findtext("pubDate"))
        if title and link:
            items.append({
                "title": title, "link": link, "source": _clean_text(source_name, 48),
                "pub_dt": dt, "time_il": _fmt_il_time(dt),
                "id": f"{link.split('?', 1)[0].rstrip('/').lower()}|{title.lower()[:80]}",
            })
    return items


def deduplicate_and_filter(
    items: list[dict[str, Any]], *, mode: str = "security", query: str = "",
    keywords: tuple[str, ...] = DEFAULT_SECURITY_KEYWORDS, max_items: int = DEFAULT_MAX_ITEMS,
) -> list[dict[str, Any]]:
    """Filter by security keywords or query, deduplicate, and sort newest-first."""
    q_low, seen_urls, seen_titles, out = (query or "").strip().lower(), set(), set(), []
    for item in sorted(items, key=lambda x: x.get("pub_dt") or datetime.min.replace(tzinfo=UTC), reverse=True):
        title_low = str(item.get("title") or "").lower()
        norm_url = str(item.get("link") or "").split("?", 1)[0].rstrip("/").lower()
        if norm_url in seen_urls or title_low in seen_titles:
            continue
        if (mode == "query" and q_low and q_low not in title_low) or (mode == "security" and not any(kw.lower() in title_low for kw in keywords)):
            continue
        seen_urls.add(norm_url)
        seen_titles.add(title_low)
        out.append(item)
        if len(out) >= max(1, min(int(max_items), 15)):
            break
    return out


async def fetch_news_digest(
    *, settings_obj: Any = None, mode: str = "security", query: str = "",
    max_items: int | None = None, transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch configured HTTPS RSS feeds with bounded timeout and per-source fault isolation."""
    feeds = parse_feeds_config(str(getattr(settings_obj, "oref_news_feeds_json", "") or ""))
    keywords = parse_keywords(str(getattr(settings_obj, "oref_news_keywords", "") or ""))
    limit = max_items or int(getattr(settings_obj, "oref_news_max_items", DEFAULT_MAX_ITEMS) or DEFAULT_MAX_ITEMS)
    collected: list[dict[str, Any]] = []
    sources_ok, sources_failed = 0, 0
    headers = {"User-Agent": "devworkspace-ops-crew/1.0 (read-only RSS)"}
    async with httpx.AsyncClient(timeout=FEED_TIMEOUT_SECONDS, follow_redirects=False, transport=transport) as client:
        for feed in feeds:
            url = _safe_https_url(feed["url"])
            if not url:
                sources_failed += 1
                continue
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code != 200 or len(resp.content) > MAX_FEED_BYTES:
                    sources_failed += 1
                    continue
                collected.extend(parse_rss_xml(resp.content, feed["name"]))
                sources_ok += 1
            except Exception as exc:
                logger.warning("RSS feed '%s' skipped: %s", feed["name"], type(exc).__name__)
                sources_failed += 1
    items = deduplicate_and_filter(collected, mode=mode, query=query, keywords=keywords, max_items=limit)
    return {"items": items, "sources_ok": sources_ok, "sources_failed": sources_failed, "sources_total": len(feeds), "mode": mode, "query": query}


__all__ = [
    "DEFAULT_MAX_ITEMS", "DEFAULT_OREF_NEWS_FEEDS", "DEFAULT_SECURITY_KEYWORDS", "FEED_TIMEOUT_SECONDS",
    "MAX_FEED_BYTES", "_safe_https_url", "deduplicate_and_filter", "fetch_news_digest",
    "parse_feeds_config", "parse_keywords", "parse_rss_xml",
]
