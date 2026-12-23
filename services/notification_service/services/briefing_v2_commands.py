"""Telegram `/briefing [morning | drive] [voice]` command handler (Read-Only)."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.briefing_v2_aggregator import (
    DEFAULT_CITY,
    SourceProvider,
    build_proactive_briefing,
)
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.telegram_client import _telegram_send_safe
from services.notification_service.voice_reply import send_telegram_voice_reply
from shared.events_topics import TOPIC_BRIEFING_V2_GENERATED
from shared.schemas_briefing_v2 import BriefingMode, ProactiveBriefingReport

logger = logging.getLogger(__name__)

BRIEFING_HELP_LINE = "- `/briefing [morning | drive] [voice]` — תדריך בוקר או נסיעה מאוחד (Read-Only)"

_STATUS_ICONS = {
    "ok": "✅",
    "degraded": "⚠️",
    "tip": "💡",
}


def parse_briefing_args(raw_args: str) -> tuple[BriefingMode, bool]:
    """Parse `/briefing [morning | drive] [voice]` arguments safely."""
    tokens = {t.strip().lower() for t in (raw_args or "").split() if t.strip()}
    mode: BriefingMode = "drive" if (tokens & {"drive", "car", "נסיעה"}) else "morning"
    with_voice = bool(tokens & {"voice", "audio", "קול", "קולי"})
    return mode, with_voice


def format_briefing_he(report: ProactiveBriefingReport) -> str:
    """Format a ProactiveBriefingReport into a concise Hebrew RTL Telegram message."""
    header = (
        f"🌅 **תדריך בוקר מאוחד 2.0 (`{report.city}`)**"
        if report.mode == "morning"
        else f"🚗 **תדריך יציאה לנסיעה 2.0 (`{report.city}`)**"
    )
    lines = [header, "───────────────"]
    for sec in report.sections:
        icon = _STATUS_ICONS.get(sec.status, "•")
        lines.append(f"{icon} **{sec.title_he}:** {sec.summary_he}")
    if report.degraded_sources:
        joined = ", ".join(f"`{s}`" for s in report.degraded_sources)
        lines.append(f"\n⚠️ מקורות במצב Degradation: {joined}")
    lines.append("\n🔒 מצב `Read-Only` — לא בוצעו שינויים או הפעלות אוטומטיות.")
    return "\n".join(lines)


async def _publish_briefing_event(
    event_bus: Any | None,
    report: ProactiveBriefingReport,
    *,
    tenant_id: str = "default",
) -> bool:
    bus = event_bus
    if bus is None:
        try:
            from services.notification_service import main as notif_main

            bus = getattr(notif_main, "event_bus", None)
        except Exception:
            bus = None
    if bus is None or not hasattr(bus, "publish"):
        return False
    try:
        await bus.publish(
            topic=TOPIC_BRIEFING_V2_GENERATED,
            event_type=TOPIC_BRIEFING_V2_GENERATED,
            key=tenant_id,
            payload=report.model_dump(mode="json"),
        )
        return True
    except Exception as exc:
        logger.warning("Failed publishing %s event: %s", TOPIC_BRIEFING_V2_GENERATED, exc)
        return False


async def handle_briefing_command(
    chat_id: str,
    raw_args: str = "",
    *,
    city: str = DEFAULT_CITY,
    tenant_id: str = "default",
    providers: dict[str, SourceProvider] | None = None,
    event_bus: Any | None = None,
    send_fn: Any | None = None,
    voice_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle `/briefing [morning | drive] [voice]` with RTL text, optional voice, and Kafka event."""
    mode, with_voice = parse_briefing_args(raw_args)
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    report = await build_proactive_briefing(mode=mode, city=city, providers=providers)
    report.event_published = await _publish_briefing_event(event_bus, report, tenant_id=tenant_id)
    await sender(chat_id, format_briefing_he(report))

    voice_result: dict[str, Any] | None = None
    if with_voice:
        v_fn = voice_fn or send_telegram_voice_reply
        voice_result = await v_fn(chat_id, report.voice_script_he, settings)

    return {
        "ok": True,
        "source": "telegram",
        "type": "briefing_v2",
        "mode": report.mode,
        "with_voice": with_voice,
        "read_only": True,
        "event_published": report.event_published,
        "degraded_sources": list(report.degraded_sources),
        "voice_result": voice_result,
        "report": report.model_dump(mode="json"),
    }
