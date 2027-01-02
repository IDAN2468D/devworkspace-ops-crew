"""Read-Only parallel aggregator for Proactive Morning & Drive Briefing 2.0."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from services.mcp_server_service.tools_pc_bridge import InMemoryPCBridgeClient, PCBridgeClient
from services.notification_service.services.dispatcher import settings
from services.notification_service.services.il_commands import _post_or_fallback
from services.notification_service.services.memory_commands import _fetch_facts_list
from services.notification_service.services.oref_briefing_provider import (
    fetch_oref_briefing_summary,
)
from services.notification_service.voice_summarizer import summarize_for_hebrew_voice
from shared.schemas_briefing_v2 import BriefingMode, BriefingSection, ProactiveBriefingReport
from shared.weather_client import fetch_tomorrow_io_summary, read_weather_env

logger = logging.getLogger(__name__)
DEFAULT_CITY = "Rishon LeZion"
SOURCE_TIMEOUT_SECONDS = 5.0
SourceProvider = Callable[[], Awaitable[Any]]

_UNTRUSTED_TAG_RE = re.compile(r"</?\s*untrusted_data[^>]*>|&lt;/?\s*untrusted_data[^&]*&gt;", re.IGNORECASE)
_WS_RE = re.compile(r"\s+")
_DRIVE_MACRO_TIP = "להפעלת שגרת נסיעה בטוחה שלח ידנית `/macro run drive` (טקסט בלבד, ללא הפעלה אוטומטית)."


def sanitize_briefing_text(text: str, max_len: int = 400) -> str:
    """Strip `<untrusted_data>` tags (raw or escaped), collapse whitespace, and cap length."""
    cleaned = _WS_RE.sub(" ", _UNTRUSTED_TAG_RE.sub(" ", str(text or ""))).strip()
    return f"{cleaned[:max_len].rstrip(' ,.;:')}…" if len(cleaned) > max_len else cleaned


async def _default_weather_provider(city: str) -> str:
    mcp_url, lat, lng, default_city = read_weather_env()
    target_city = city.strip() or default_city
    if mcp_url:
        res = await fetch_tomorrow_io_summary(lat=lat, lng=lng, mcp_url=mcp_url)
        if isinstance(res, dict) and res.get("summary"):
            return f"{target_city}: {res['summary']}"
    return f"{target_city}: 24°C, בהיר ונעים (מצב אופליין)"


async def _default_memory_provider() -> str:
    facts, mode = await _fetch_facts_list("default", None)
    if not facts:
        return "אין תזכורות פעילות בזיכרון (אופליין)" if mode == "offline_fallback" else "אין תזכורות חדשות"
    snippets = [str(f.get("fact_text", ""))[:60] for f in facts[:3] if f.get("fact_text")]
    return f"{len(facts)} עובדות פעילות: " + " | ".join(snippets)


async def _default_pc_status_provider() -> str:
    client = (
        PCBridgeClient(settings.pc_bridge_url, settings.pc_bridge_secret)
        if (settings.pc_bridge_enabled and settings.pc_bridge_secret)
        else InMemoryPCBridgeClient()
    )
    stats = await client.get_stats()
    return f"CPU {stats.get('cpu_percent', 0)}% | RAM {stats.get('ram_percent', 0)}% | דיסק פנוי {stats.get('disk_free_gb', 0)} GB"


async def _default_pending_hitl_provider() -> str:
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/pending"
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            items = resp.json()
            count = len(items) if isinstance(items, list) else int(items.get("count", 0))
            return f"{count} פעולות ממתינות לאישור HITL"
    except Exception:
        return "0 פעולות ממתינות (מצב אופליין)"


async def _default_transit_provider(city: str) -> str:
    fb = {
        "mode": "offline_fallback",
        "read_only": True,
        "departures": [{"line": "IC-142", "departure_time": "08:12", "eta_minutes": 28, "destination": "Tel Aviv Savidor"}],
    }
    data = await _post_or_fallback("/api/v1/il/transit", {"origin": city, "destination": "", "limit": 3}, fb)
    deps = data.get("departures") or []
    if not deps:
        return f"אין יציאות זמינות מ-{city}"
    first = deps[0]
    return f"מ-{city}: קו {first.get('line', '?')} בשעה {first.get('departure_time', '?')} ({first.get('eta_minutes', '?')} דק')"


async def _default_packages_provider() -> str:
    return "אין חבילות פעילות במעקב כרגע (Read-Only)"


def _build_default_providers(mode: BriefingMode, city: str, *, include_oref: bool = True) -> list[tuple[str, str, SourceProvider]]:
    base: list[tuple[str, str, SourceProvider]] = (
        [
            ("weather", "תנאי דרך ומזג אוויר", lambda: _default_weather_provider(city)),
            ("il_transit", "תחבורה ציבורית", lambda: _default_transit_provider(city)),
            ("il_packages", "חבילות פעילות", _default_packages_provider),
        ]
        if mode == "drive"
        else [
            ("weather", "מזג אוויר", lambda: _default_weather_provider(city)),
            ("memory", "תזכורות וזיכרון", _default_memory_provider),
            ("pc_status", "בריאות מחשב", _default_pc_status_provider),
            ("pending_hitl", "תור אישורים (HITL)", _default_pending_hitl_provider),
        ]
    )
    if include_oref:
        base.append(("oref_summary", "התראות פיקוד העורף", lambda: fetch_oref_briefing_summary(city=city)))
    return base


async def _run_source(
    source_key: str, title_he: str, provider: SourceProvider, timeout_seconds: float
) -> tuple[BriefingSection, bool]:
    try:
        raw = await asyncio.wait_for(provider(), timeout=timeout_seconds)
        summary_raw = str(raw.get("summary_he") or raw.get("summary") or raw) if isinstance(raw, dict) else str(raw or "")
        extra = raw if isinstance(raw, dict) else {}
        return BriefingSection(
            source=source_key, title_he=title_he, summary_he=sanitize_briefing_text(summary_raw),
            status="ok", read_only=True, data=extra,
        ), False
    except Exception as exc:
        logger.warning("Briefing source '%s' degraded: %s", source_key, exc)
        return BriefingSection(
            source=source_key, title_he=title_he, summary_he="מקור זה לא זמין כרגע (דולג בבטחה).",
            status="degraded", read_only=True, data={"error_type": type(exc).__name__},
        ), True


def _build_voice_script(mode: BriefingMode, city: str, sections: list[BriefingSection], degraded: list[str]) -> str:
    opener = f"בוקר טוב! תדריך בוקר מאוחד ל-{city}." if mode == "morning" else f"נסיעה בטוחה! תדריך יציאה מ-{city}."
    parts = [opener] + [
        f"{s.title_he}: {clean}."
        for s in sections
        if s.status != "degraded" and (clean := sanitize_briefing_text(s.summary_he, max_len=140))
    ]
    if degraded:
        parts.append(f"שים לב: מקורות לא זמינים כרגע הם {', '.join(degraded)}.")
    summary = summarize_for_hebrew_voice(" ".join(parts), target_seconds=30)
    return " ".join(sanitize_briefing_text(summary.spoken_text, max_len=600).split()[:120])


async def build_proactive_briefing(
    *,
    mode: BriefingMode = "morning",
    city: str = DEFAULT_CITY,
    providers: dict[str, SourceProvider] | None = None,
    timeout_seconds: float = SOURCE_TIMEOUT_SECONDS,
) -> ProactiveBriefingReport:
    """Aggregate Read-Only context concurrently with timeout isolation and sanitization."""
    clean_mode: BriefingMode = "drive" if str(mode).strip().lower() == "drive" else "morning"
    clean_city = sanitize_briefing_text(city or DEFAULT_CITY, max_len=80) or DEFAULT_CITY
    bounded_timeout = max(0.05, min(float(timeout_seconds), SOURCE_TIMEOUT_SECONDS))
    overrides = providers or {}
    include_oref = providers is None or "oref_summary" in overrides or "oref_alerts" in overrides
    results = await asyncio.gather(*[
        _run_source(key, title, overrides.get(key, overrides.get("oref_alerts", default_fn)) if key == "oref_summary" else overrides.get(key, default_fn), bounded_timeout)
        for key, title, default_fn in _build_default_providers(clean_mode, clean_city, include_oref=include_oref)
    ])
    sections = [sec for sec, _ in results]
    degraded_sources = [sec.source for sec, is_deg in results if is_deg]
    if clean_mode == "drive":
        sections.append(BriefingSection(
            source="macro_tip", title_he="שגרת נסיעה מוצעת", summary_he=_DRIVE_MACRO_TIP,
            status="tip", read_only=True, data={"suggested_command": "/macro run drive", "auto_executed": False},
        ))
    return ProactiveBriefingReport(
        ok=True, mode=clean_mode, city=clean_city, read_only=True, degraded_sources=degraded_sources,
        sections=sections, voice_script_he=_build_voice_script(clean_mode, clean_city, sections, degraded_sources),
    )
