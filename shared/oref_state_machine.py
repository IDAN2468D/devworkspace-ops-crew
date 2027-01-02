"""Deterministic Yellow / Red / Green chronological state machine for Phase 49 Oref alerts."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any, Literal

from shared.schemas_phase45_oref import SAFETY_DISCLAIMER

AlertColor = Literal["idle", "yellow", "red", "green"]

SOUND_PROFILES: dict[AlertColor, str] = {
    "idle": "none",
    "yellow": "oref_early_yellow",
    "red": "oref_siren_red",
    "green": "oref_all_clear_green",
}
SEVERITY_HEX: dict[AlertColor, str] = {
    "idle": "#64748B",
    "yellow": "#F59E0B",
    "red": "#EF4444",
    "green": "#10B981",
}
COLOR_EMOJI: dict[AlertColor, str] = {"idle": "⚪", "yellow": "🟡", "red": "🔴", "green": "🟢"}
ACTION_HINTS_HE: dict[AlertColor, str] = {
    "idle": "שגרה — אין התרעה פעילה",
    "yellow": "התרעה מקדימה — שפר מוכנות והתקרב למרחב מוגן",
    "red": "היכנס מיד למרחב מוגן והמתן 10 דקות",
    "green": "ניתן לצאת מהמרחב המוגן בהתאם להנחיות",
}

_YELLOW_MARKERS = frozenset({"yellow", "early_warning", "pre_alert", "pre_alert_update", "13", "14"})
_GREEN_MARKERS = frozenset({"green", "all_clear", "clear", "10"})
_RED_MARKERS = frozenset({
    "red", "rocket_alert", "rockets", "uav_aircraft", "earthquake", "radiological",
    "hazardous_materials", "tsunami", "terrorist_infiltration", "alert", "siren",
    "1", "2", "3", "4", "5", "6", "7",
})


def resolve_event_color(event: dict[str, Any]) -> AlertColor:
    """Resolve an incoming alert event payload into an AlertColor."""
    for key in ("color", "event_type", "type", "threat_category", "cat"):
        raw = event.get(key)
        if raw is None:
            continue
        token = str(raw).strip().lower()
        if token in _YELLOW_MARKERS:
            return "yellow"
        if token in _RED_MARKERS:
            return "red"
        if token in _GREEN_MARKERS:
            return "green"
        if token in {"idle", "reset"}:
            return "idle"
    return "idle"


def _extract_event_ts(event: dict[str, Any]) -> float:
    for key in ("event_ts", "ts", "t", "timestamp"):
        val = event.get(key)
        if isinstance(val, int | float) and not isinstance(val, bool):
            return float(val)
        if isinstance(val, str):
            raw = val.strip()
            try:
                return float(raw)
            except ValueError:
                try:
                    return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
                except ValueError:
                    continue
    return float(time.time())


def _format_timestamp(event_ts: float) -> str:
    try:
        return datetime.fromtimestamp(event_ts, tz=UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        return datetime.now(UTC).isoformat()


def _append_seen(seen: list[str], event_id: str, max_seen: int) -> list[str]:
    updated = [*seen, event_id]
    return updated[-max_seen:] if max_seen > 0 else []


def new_state(zone: str = "default", *, max_seen: int = 256, max_feed: int = 200) -> dict[str, Any]:
    """Create a fresh JSON-serializable state snapshot for a zone."""
    return {
        "zone": str(zone or "default"),
        "color": "idle",
        "sound_profile": SOUND_PROFILES["idle"],
        "severity_hex": SEVERITY_HEX["idle"],
        "emoji": COLOR_EMOJI["idle"],
        "action_hint_he": ACTION_HINTS_HE["idle"],
        "active_ts": None,
        "active_event_id": None,
        "seq": 0,
        "seen_event_ids": [],
        "feed": [],
        "max_seen": max(1, int(max_seen)),
        "max_feed": max(1, int(max_feed)),
        "ignored_duplicate_count": 0,
        "ignored_stale_count": 0,
        "applied": False,
        "ignored_duplicate": False,
        "ignored_stale": False,
        "previous_color": "idle",
        "reason": "initialized",
    }


def apply_event(state: dict[str, Any] | None, event: dict[str, Any]) -> dict[str, Any]:
    """Apply an alert event with idempotency dedup, stale-event guard, and chronological feed."""
    cur = dict(state) if state is not None else new_state(str(event.get("zone") or "default"))
    seen = list(cur.get("seen_event_ids") or [])
    feed = list(cur.get("feed") or [])
    max_seen = max(1, int(cur.get("max_seen") or 256))
    max_feed = max(1, int(cur.get("max_feed") or 200))
    prev_color: AlertColor = cur.get("color", "idle")
    active_ts = cur.get("active_ts")
    event_ts = _extract_event_ts(event)
    event_id = str(event.get("event_id") or f"{event.get('event_type', 'evt')}:{event_ts}").strip()
    new_color = resolve_event_color(event)
    event_type = str(event.get("event_type") or event.get("type") or new_color).strip()
    cur.update(previous_color=prev_color, applied=False, ignored_duplicate=False, ignored_stale=False)

    if event_id in seen:
        cur["ignored_duplicate"] = True
        cur["ignored_duplicate_count"] = int(cur.get("ignored_duplicate_count") or 0) + 1
        cur["reason"], cur["seen_event_ids"], cur["feed"] = "duplicate_event_id", seen, feed
        return cur

    # Active red alert cannot be overwritten by an older yellow or green event.
    if prev_color == "red" and active_ts is not None and new_color in ("yellow", "green") and event_ts < float(active_ts):
        cur["ignored_stale"] = True
        cur["ignored_stale_count"] = int(cur.get("ignored_stale_count") or 0) + 1
        cur["reason"] = "stale_event_blocked_active_red"
        cur["seen_event_ids"], cur["feed"] = _append_seen(seen, event_id, max_seen), feed
        return cur

    next_seq = int(cur.get("seq") or 0) + 1
    hint_he = str(event.get("action_hint_he") or ACTION_HINTS_HE[new_color]).strip()
    entry: dict[str, Any] = {
        "event_id": event_id,
        "seq": next_seq,
        "event_ts": event_ts,
        "timestamp": _format_timestamp(event_ts),
        "color": new_color,
        "event_type": event_type,
        "sound_profile": SOUND_PROFILES[new_color],
        "severity_hex": SEVERITY_HEX[new_color],
        "emoji": COLOR_EMOJI[new_color],
        "action_hint_he": hint_he,
        "zone": str(event.get("zone") or cur.get("zone") or "default"),
        "cities": [str(c) for c in (event.get("cities") or []) if str(c).strip()],
    }
    feed.append(entry)
    feed.sort(key=lambda item: (float(item.get("event_ts", 0.0)), int(item.get("seq", 0))))
    next_active_ts = max(float(active_ts), event_ts) if (prev_color == "red" and new_color == "red" and active_ts is not None) else event_ts
    cur.update(
        feed=feed[-max_feed:],
        seen_event_ids=_append_seen(seen, event_id, max_seen),
        seq=next_seq,
        color=new_color,
        sound_profile=SOUND_PROFILES[new_color],
        severity_hex=SEVERITY_HEX[new_color],
        emoji=COLOR_EMOJI[new_color],
        action_hint_he=hint_he,
        active_ts=next_active_ts,
        active_event_id=event_id,
        applied=True,
        reason=f"transition:{prev_color}->{new_color}",
        last_entry=entry,
    )
    return cur


def summarize_state(state: dict[str, Any]) -> dict[str, Any]:
    """Return a compact, JSON-safe summary suitable for API, MCP, and Telegram cards."""
    color: AlertColor = state.get("color", "idle")
    feed = list(state.get("feed") or [])
    return {
        "ok": True,
        "zone": str(state.get("zone") or "default"),
        "color": color,
        "emoji": COLOR_EMOJI.get(color, "⚪"),
        "sound_profile": SOUND_PROFILES.get(color, "none"),
        "severity_hex": SEVERITY_HEX.get(color, "#64748B"),
        "action_hint_he": str(state.get("action_hint_he") or ACTION_HINTS_HE.get(color, "")),
        "active_ts": state.get("active_ts"),
        "feed_count": len(feed),
        "recent_feed": feed[-5:],
        "ignored_duplicate_count": int(state.get("ignored_duplicate_count") or 0),
        "ignored_stale_count": int(state.get("ignored_stale_count") or 0),
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }
