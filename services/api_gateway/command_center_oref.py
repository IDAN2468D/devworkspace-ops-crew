"""Oref Alerts metadata snapshot and SSE event diffing for Command Center v2."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpx

from shared.schemas_phase45_oref import (
    SAFETY_DISCLAIMER,
    classify_threat_category,
    mask_chat_id,
)

OREF_SNAPSHOT_TIMEOUT_MAX_S = 1.5
OREF_RECENT_LIMIT = 10
OREF_MAX_CITIES_PER_EVENT = 20


def _sanitize_cities(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(c).strip() for c in raw if str(c).strip()][:OREF_MAX_CITIES_PER_EVENT]


def _extract_masked_chat(raw: dict[str, Any]) -> str:
    if raw.get("chat_id_masked"):
        val = str(raw["chat_id_masked"]).strip()
        return val if val.startswith("****") else mask_chat_id(val)
    return mask_chat_id(raw.get("chat_id"))


def sanitize_oref_event(raw: dict[str, Any]) -> dict[str, Any]:
    """Convert raw alert/event dict into safe metadata (no secrets, masked chat_id)."""
    classified = classify_threat_category(raw.get("cat"))
    threat_category = str(raw.get("threat_category") or classified["threat_category"])
    migun_raw = raw.get("migun_seconds")
    migun_seconds = int(migun_raw) if isinstance(migun_raw, (int, float)) and not isinstance(migun_raw, bool) else None
    alert_id = str(raw.get("id") or raw.get("alert_id") or raw.get("batch_id") or "").strip()
    occurred_at = str(raw.get("alert_date") or raw.get("occurred_at") or raw.get("flushed_at") or "").strip()
    return {
        "alert_id": alert_id,
        "cat": str(raw.get("cat") or classified["cat"]),
        "threat_category": threat_category,
        "threat_label_he": str(raw.get("threat_label_he") or classified["threat_label_he"]),
        "severity": str(raw.get("severity") or classified["severity"]),
        "map_color_hex": str(raw.get("map_color_hex") or classified["map_color_hex"]),
        "is_pre_alert": bool(raw.get("is_pre_alert", classified["is_pre_alert"])),
        "is_all_clear": bool(raw.get("is_all_clear", classified["is_all_clear"])),
        "is_drill": bool(raw.get("is_drill", False)),
        "source": str(raw.get("source") or "live"),
        "cities": _sanitize_cities(raw.get("cities")),
        "migun_seconds": migun_seconds,
        "chat_id_masked": _extract_masked_chat(raw),
        "occurred_at": occurred_at or None,
    }


def _offline_snapshot(
    *,
    enabled: bool,
    poller_state: str,
    mode: str,
    error_type: str | None = None,
) -> dict[str, Any]:
    snap: dict[str, Any] = {
        "enabled": enabled,
        "online": False,
        "poller_state": poller_state,
        "mode": mode,
        "active_count": 0,
        "categories": {},
        "active_alerts": [],
        "recent_events": [],
        "last_poll_at": None,
        "last_error_code": None,
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }
    if error_type:
        snap["error_type"] = error_type
    return snap


async def _get_json(client: httpx.AsyncClient, url: str) -> dict[str, Any] | None:
    try:
        resp = await client.get(url)
        if resp.status_code >= 400:
            return None
        data = resp.json()
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _count_categories(events: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for ev in events:
        cat = str(ev.get("threat_category") or "unknown")
        counts[cat] = counts.get(cat, 0) + 1
    return counts


async def fetch_oref_snapshot(settings: Any, *, timeout_s: float = OREF_SNAPSHOT_TIMEOUT_MAX_S) -> dict[str, Any]:
    """Fetch metadata-only Oref snapshot with strict timeout<=1.5s; never raises."""
    enabled = bool(getattr(settings, "oref_alerts_enabled", True))
    base_url = str(getattr(settings, "oref_alerts_service_url", "") or "").strip().rstrip("/")
    if not enabled or not base_url:
        return _offline_snapshot(enabled=enabled, poller_state="disabled", mode="disabled")
    timeout = min(max(float(timeout_s), 0.1), OREF_SNAPSHOT_TIMEOUT_MAX_S)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            status_data, active_data, history_data = await asyncio.gather(
                _get_json(client, f"{base_url}/api/v1/oref/status"),
                _get_json(client, f"{base_url}/api/v1/oref/active"),
                _get_json(client, f"{base_url}/api/v1/oref/history?limit={OREF_RECENT_LIMIT}&cached_only=true"),
            )
    except Exception as exc:
        return _offline_snapshot(enabled=True, poller_state="offline", mode="offline", error_type=type(exc).__name__)

    if not status_data or "poller_state" not in status_data:
        return _offline_snapshot(enabled=True, poller_state="offline", mode="offline")

    raw_active = active_data.get("alerts") if active_data and isinstance(active_data.get("alerts"), list) else []
    raw_history = history_data.get("alerts") if history_data and isinstance(history_data.get("alerts"), list) else []
    active_events = [sanitize_oref_event(item) for item in raw_active if isinstance(item, dict)]
    recent_events = [sanitize_oref_event(item) for item in raw_history[:OREF_RECENT_LIMIT] if isinstance(item, dict)]
    if not recent_events and active_events:
        recent_events = list(active_events[:OREF_RECENT_LIMIT])

    active_count = len(active_events) if active_data and isinstance(active_data.get("alerts"), list) else int(status_data.get("active_count") or 0)
    return {
        "enabled": True,
        "online": True,
        "poller_state": str(status_data.get("poller_state") or "idle"),
        "mode": str(status_data.get("mode") or "offline_fallback"),
        "active_count": active_count,
        "categories": _count_categories(active_events),
        "active_alerts": active_events[:OREF_RECENT_LIMIT],
        "recent_events": recent_events,
        "last_poll_at": status_data.get("last_poll_at"),
        "last_error_code": status_data.get("last_error_code"),
        "quietest_hours": list(status_data.get("quietest_hours") or []),
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


def _status_sig(snap: dict[str, Any]) -> tuple[Any, ...]:
    return (snap.get("online"), snap.get("poller_state"), snap.get("mode"), snap.get("active_count"), snap.get("last_error_code"))


def diff_oref_sse_events(
    prev: dict[str, Any] | None,
    curr: dict[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    """Build SSE (event_name, payload) pairs for oref_status, triggered, and cleared transitions."""
    events: list[tuple[str, dict[str, Any]]] = []
    poller_state = str(curr.get("poller_state") or "offline")
    if prev is None or _status_sig(prev) != _status_sig(curr):
        events.append((
            "oref_status",
            {
                "online": bool(curr.get("online")),
                "poller_state": poller_state,
                "mode": str(curr.get("mode") or "offline"),
                "active_count": int(curr.get("active_count") or 0),
                "categories": dict(curr.get("categories") or {}),
                "last_poll_at": curr.get("last_poll_at"),
                "last_error_code": curr.get("last_error_code"),
                "safety_disclaimer": SAFETY_DISCLAIMER,
            },
        ))

    prev_map = {str(a.get("alert_id") or ""): a for a in (prev.get("active_alerts") if prev else []) or [] if a.get("alert_id")}
    curr_map = {str(a.get("alert_id") or ""): a for a in curr.get("active_alerts") or [] if a.get("alert_id")}
    now_iso = datetime.now(UTC).isoformat()

    for aid, ev in curr_map.items():
        if aid in prev_map:
            continue
        if ev.get("is_all_clear"):
            events.append(("oref_alert_cleared", {**ev, "poller_state": poller_state, "cleared_at": ev.get("occurred_at") or now_iso, "safety_disclaimer": SAFETY_DISCLAIMER}))
        else:
            events.append(("oref_alert_triggered", {**ev, "poller_state": poller_state, "safety_disclaimer": SAFETY_DISCLAIMER}))

    for aid, old_ev in prev_map.items():
        if aid not in curr_map and not old_ev.get("is_all_clear"):
            events.append(("oref_alert_cleared", {**old_ev, "poller_state": poller_state, "cleared_at": now_iso, "safety_disclaimer": SAFETY_DISCLAIMER}))
    return events
