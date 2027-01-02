"""Corridor & Ben-Gurion airport risk evaluation, voice status, and replay scenarios (Phase 47)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from shared.oref_migun_data import format_migun_label_he, resolve_migun_seconds
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, OrefAlertV2, wrap_untrusted_oref
from shared.schemas_phase47_oref import (
    AIRPORT_ZONES,
    CorridorReport,
    CorridorRisk,
    ReplayScenario,
    VoiceStatusResponse,
)


def _parse_utc(raw: str | None) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _matches_any(city_name: str, targets: list[str] | tuple[str, ...]) -> bool:
    c_low = city_name.strip().lower()
    if not c_low:
        return False
    return any(t.strip().lower() in c_low or c_low in t.strip().lower() for t in targets if t and t.strip())


def evaluate_corridor_alerts(
    alerts: list[dict[str, Any]],
    *,
    route_cities: list[str],
    window_minutes: int = 60,
    include_airport: bool = True,
    now_utc: datetime | None = None,
) -> CorridorReport:
    """Assess route & Ben-Gurion Airport alert exposure within the last window_minutes (excludes drills)."""
    now = now_utc or datetime.now(UTC)
    bounded_win = max(5, min(int(window_minutes), 360))
    cutoff = now - timedelta(minutes=bounded_win)
    matched_route: set[str] = set()
    matched_airport: set[str] = set()
    recent_cutoff = now - timedelta(minutes=15)
    route_active = False
    airport_active = False

    for item in alerts:
        if not isinstance(item, dict) or item.get("is_drill") or item.get("is_all_clear"):
            continue
        if str(item.get("threat_category") or "") == "all_clear":
            continue
        dt = _parse_utc(item.get("alert_date") or item.get("occurred_at"))
        if dt is not None and dt < cutoff:
            continue
        is_recent = dt is None or dt >= recent_cutoff
        for c in (item.get("cities") or []):
            cs = str(c).strip()
            if not cs:
                continue
            if route_cities and _matches_any(cs, route_cities):
                matched_route.add(cs)
                if is_recent:
                    route_active = True
            if include_airport and _matches_any(cs, AIRPORT_ZONES):
                matched_airport.add(cs)
                if is_recent:
                    airport_active = True

    airport_status: CorridorRisk = "active" if airport_active else ("elevated" if matched_airport else "clear")
    if route_active or airport_active:
        risk: CorridorRisk = "active"
        guidance = "זוהו התראות פעילות/טריות בנתיב הנסיעה או באזור נתב\"ג — שקלו דחיית יציאה ועקבו אחר הנחיות פיקוד העורף."
    elif matched_route or matched_airport:
        risk = "elevated"
        guidance = f"נרשמו התראות ב-{bounded_win} הדקות האחרונות באזור הנסיעה — מומלץ להיערך לעצירה בטוחה בדרך."
    else:
        risk = "clear"
        guidance = f"לא נרשמו התראות לאורך המסלול ב-{bounded_win} הדקות האחרונות."
    return CorridorReport(
        ok=True,
        corridor_risk=risk,
        window_minutes=bounded_win,
        include_airport=include_airport,
        airport_status=airport_status,
        matched_route_cities=sorted(matched_route),
        matched_airport_cities=sorted(matched_airport),
        guidance_he=guidance,
        untrusted_data=wrap_untrusted_oref(guidance),
        safety_disclaimer=SAFETY_DISCLAIMER,
    )


def build_voice_status(
    active_alerts: list[OrefAlertV2],
    *,
    city: str | None = None,
    remaining_seconds: int | None = None,
) -> VoiceStatusResponse:
    """Build concise Hebrew TTS status payload for web/voice-pwa."""
    filtered = active_alerts
    clean_city = (city or "").strip() or None
    if clean_city and clean_city != "*":
        filtered = [a for a in active_alerts if any(clean_city in c or c in clean_city for c in a.cities)]
    real_alerts = [a for a in filtered if not a.is_all_clear]
    if not real_alerts:
        txt = f"אין התראות פעילות כרגע{f' ב{clean_city}' if clean_city else ''}. שגרה."
        return VoiceStatusResponse(
            active=False, city=clean_city, threat_category="all_clear",
            threat_label_he="שגרה", migun_seconds=None, remaining_seconds=0,
            speech_text=txt, untrusted_data=wrap_untrusted_oref(txt), safety_disclaimer=SAFETY_DISCLAIMER,
        )
    top = real_alerts[0]
    cities_txt = ", ".join(top.cities[:3]) or (clean_city or "אזורך")
    migun = top.migun_seconds
    if migun is None and clean_city:
        migun = resolve_migun_seconds([clean_city])[0]
    migun_part = f" זמן התגוננות: {format_migun_label_he(migun)}." if migun is not None else ""
    rem_val = remaining_seconds if remaining_seconds is not None else (600 if not top.is_pre_alert else None)
    rem_part = f" נותרו {rem_val // 60} דקות ו-{rem_val % 60} שניות." if (rem_val is not None and rem_val > 0) else ""
    txt = f"התרעת {top.threat_label_he} ב{cities_txt}.{migun_part}{rem_part} היכנסו למרחב המוגן."
    return VoiceStatusResponse(
        active=True, city=clean_city or (top.cities[0] if top.cities else None),
        threat_category=top.threat_category, threat_label_he=top.threat_label_he,
        migun_seconds=migun, remaining_seconds=rem_val,
        speech_text=txt, untrusted_data=wrap_untrusted_oref(txt), safety_disclaimer=SAFETY_DISCLAIMER,
    )


def build_replay_events(scenario: ReplayScenario, city: str) -> list[dict[str, Any]]:
    """Return deterministic drill-tagged event specs for Control Plane replay mode."""
    target = city.strip() or "תל אביב - מרכז העיר"
    scenarios: dict[str, list[tuple[str, str, str]]] = {
        "rockets_wave": [
            ("1", "[תרגיל Replay] ירי רקטות וטילים — גל 1", target),
            ("1", "[תרגיל Replay] ירי רקטות וטילים — גל 2", target),
            ("10", "[תרגיל Replay] סיום אירוע", target),
        ],
        "uav_north": [
            ("2", "[תרגיל Replay] חדירת כלי טיס עוין", target),
            ("10", "[תרגיל Replay] סיום אירוע", target),
        ],
        "earthquake": [
            ("3", "[תרגיל Replay] רעידת אדמה", target),
        ],
        "pre_alert_to_all_clear": [
            ("13", "[תרגיל Replay] התרעה מקדימה", target),
            ("1", "[תרגיל Replay] ירי רקטות וטילים", target),
            ("10", "[תרגיל Replay] סיום אירוע", target),
        ],
    }
    return [{"cat": cat, "title": title, "cities": [c]} for cat, title, c in scenarios.get(scenario, scenarios["rockets_wave"])]


__all__ = ["build_replay_events", "build_voice_status", "evaluate_corridor_alerts"]
