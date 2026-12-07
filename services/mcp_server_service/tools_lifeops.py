"""Phase 8 Life-Ops MCP Gateway tools with In-Memory/Mock fallback (<=195 LOC)."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from services.mcp_server_service.weather_client import fetch_tomorrow_io_summary, read_weather_env

_DEFAULT_BRIEF_SECTIONS: list[dict[str, Any]] = [
    {"source": "calendar", "priority": "urgent", "summary": "10:00 Client QBR at Azrieli Tower", "suggested_action": "Leave by 09:15"},
    {"source": "gmail", "priority": "today", "summary": "3 unread client threads awaiting reply", "suggested_action": "Review drafts"},
    {"source": "todoist", "priority": "today", "summary": "2 P1 tasks due before 16:00", "suggested_action": "Block 90m focus"},
]
_DEFAULT_RECEIPTS: list[dict[str, Any]] = [
    {
        "vendor": "CloudHost Pro", "amount": 249.0, "currency": "ILS", "invoice_date": "2026-12-03",
        "source": "stripe", "duplicate_suspected": True, "stripe_charge_id": "ch_dup_101",
        "recommended_hitl_action": "stripe_create_refund",
    },
    {
        "vendor": "Workspace SaaS", "amount": 120.0, "currency": "ILS", "invoice_date": "2026-12-04",
        "source": "gmail", "duplicate_suspected": False, "stripe_charge_id": "ch_ok_202",
        "recommended_hitl_action": None,
    },
]
_DEFAULT_LEADS: list[dict[str, Any]] = [
    {
        "lead_name": "Acme Retail", "source_system": "hubspot", "record_id": "deal_401",
        "channel": "whatsapp", "silent_hours": 96, "days_silent": 4,
        "draft_message": "Hi Acme team, checking in on our Q1 rollout proposal.",
    },
    {
        "lead_name": "BlueSky Logistics", "source_system": "monday", "record_id": "item_305",
        "channel": "gmail", "silent_hours": 80, "days_silent": 3,
        "draft_message": "Following up on the onboarding timeline we shared earlier.",
    },
    {
        "lead_name": "Nova Labs", "source_system": "airtable", "record_id": "rec_108",
        "channel": "slack", "silent_hours": 24, "days_silent": 1,
        "draft_message": "Thanks for the quick update!",
    },
]
_DEFAULT_COMMUTE: dict[str, Any] = {
    "weather_summary": "Tel Aviv: 23C, clear skies, 10% rain chance",
    "eta_minutes": 28,
    "distance_km": 11.4,
    "traffic_level": "moderate",
}

_mock_store: dict[str, Any] = {
    "brief_sections": deepcopy(_DEFAULT_BRIEF_SECTIONS),
    "receipts": deepcopy(_DEFAULT_RECEIPTS),
    "leads": deepcopy(_DEFAULT_LEADS),
    "commute": deepcopy(_DEFAULT_COMMUTE),
}


def set_mock_lifeops_data(
    *,
    brief_sections: list[dict[str, Any]] | None = None,
    receipts: list[dict[str, Any]] | None = None,
    leads: list[dict[str, Any]] | None = None,
    commute: dict[str, Any] | None = None,
) -> None:
    """Override in-memory mock Life-Ops data for deterministic offline tests."""
    if brief_sections is not None:
        _mock_store["brief_sections"] = deepcopy(brief_sections)
    if receipts is not None:
        _mock_store["receipts"] = deepcopy(receipts)
    if leads is not None:
        _mock_store["leads"] = deepcopy(leads)
    if commute is not None:
        _mock_store["commute"] = deepcopy(commute)


def reset_mock_lifeops_store() -> None:
    """Restore default in-memory mock Life-Ops data."""
    _mock_store["brief_sections"] = deepcopy(_DEFAULT_BRIEF_SECTIONS)
    _mock_store["receipts"] = deepcopy(_DEFAULT_RECEIPTS)
    _mock_store["leads"] = deepcopy(_DEFAULT_LEADS)
    _mock_store["commute"] = deepcopy(_DEFAULT_COMMUTE)


async def _resolve_weather(use_mock: bool, fallback: str) -> tuple[str, str]:
    if not use_mock:
        url, lat, lng, city = read_weather_env()
        live = await fetch_tomorrow_io_summary(lat, lng, url) if url else None
        if live and live.get("summary"):
            return f"{city}: {live['summary']}", "live"
    return fallback, "in_memory_fallback"


async def morning_brief_digest(
    include_weather: bool = True,
    include_commute: bool = True,
    voice_reply: bool = True,
    use_mock: bool = True,
) -> dict[str, Any]:
    """Generate a unified morning brief digest across calendar, tasks, weather, and commute."""
    commute_info = _mock_store["commute"]
    weather, mode = await _resolve_weather(use_mock, str(commute_info["weather_summary"])) if include_weather else (None, "in_memory_fallback")
    alerts = [f"Estimated commute: {commute_info['eta_minutes']}m ({commute_info['traffic_level']} traffic)"] if include_commute else []
    sections = deepcopy(_mock_store["brief_sections"])
    return {
        "status": "success",
        "mode": mode,
        "generated_at": datetime.now(UTC).isoformat(),
        "calendar_conflicts": [],
        "weather_summary": weather,
        "commute_alerts": alerts,
        "sections": sections,
        "voice_reply": bool(voice_reply),
        "voice_summary_he": f"בוקר טוב! יש לך {len(sections)} עדכונים לבוקר זה. {weather or ''}".strip(),
    }


async def receipt_audit_summary(
    days: int = 7,
    only_flagged: bool = False,
    use_mock: bool = True,
) -> dict[str, Any]:
    """Summarize recent receipts and Stripe charges, flagging suspected duplicates for HITL review."""
    clamped_days = max(1, min(int(days), 90))
    all_receipts = deepcopy(_mock_store["receipts"])
    flagged = [r for r in all_receipts if r.get("duplicate_suspected")]
    items = flagged if only_flagged else all_receipts
    total_amount = round(sum(float(r.get("amount", 0.0)) for r in items), 2)
    return {
        "status": "success",
        "mode": "mock" if use_mock else "mock_fallback",
        "audited_at": datetime.now(UTC).isoformat(),
        "window_days": clamped_days,
        "total_count": len(items),
        "flagged_count": len(flagged),
        "total_amount": total_amount,
        "currency": "ILS",
        "receipts": items,
    }


async def lead_followup_scan(
    min_silent_hours: int = 72,
    source_system: str | None = None,
    use_mock: bool = True,
) -> dict[str, Any]:
    """Scan CRM leads (monday.com, HubSpot, Airtable) silent longer than `min_silent_hours`."""
    threshold = max(1, int(min_silent_hours))
    src_filter = (source_system or "").strip().lower()
    due = [
        deepcopy(lead)
        for lead in _mock_store["leads"]
        if int(lead.get("silent_hours", 0)) > threshold
        and (not src_filter or str(lead.get("source_system", "")).lower() == src_filter)
    ]
    return {
        "status": "success",
        "mode": "mock" if use_mock else "mock_fallback",
        "scanned_at": datetime.now(UTC).isoformat(),
        "min_silent_hours": threshold,
        "source_system": src_filter or "all",
        "due_count": len(due),
        "leads": due,
    }


async def commute_weather_check(
    destination: str = "Azrieli Tower, Tel Aviv",
    lead_minutes: int = 60,
    use_mock: bool = True,
) -> dict[str, Any]:
    """Check commute ETA and weather outlook before an upcoming physical meeting."""
    dest = (destination or "").strip()
    if not dest:
        raise ValueError("destination cannot be empty")
    info = _mock_store["commute"]
    eta = int(info.get("eta_minutes", 25))
    buffer_min = max(10, int(lead_minutes) - eta)
    weather, mode = await _resolve_weather(use_mock, str(info.get("weather_summary", "Clear")))
    return {
        "status": "success",
        "mode": mode,
        "checked_at": datetime.now(UTC).isoformat(),
        "destination": dest,
        "lead_minutes": int(lead_minutes),
        "eta_minutes": eta,
        "distance_km": float(info.get("distance_km", 10.0)),
        "traffic_level": str(info.get("traffic_level", "moderate")),
        "weather_summary": weather,
        "recommended_departure_in_minutes": buffer_min,
    }
