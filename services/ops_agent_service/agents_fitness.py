"""Phase 14 FitnessAndWellnessCoachAgent: readiness brief combining Garmin, Strava, Weather & Calendar."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from agno.agent import Agent

from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.mcp_connectors_lifestyle import read_weather_forecast_mock
from services.ops_agent_service.mcp_connectors_travel_health import (
    read_garmin_health_mock,
    read_strava_activities_mock,
)
from services.ops_agent_service.output_budget import budget_tool_output

RecommendedLoad = Literal["rest", "light", "moderate", "high"]
_UNTRUSTED_RE = re.compile(r"<untrusted_data[^>]*>(.*?)</untrusted_data>", re.DOTALL)
_LOAD_HE: dict[RecommendedLoad, str] = {
    "rest": "מנוחה והתאוששות",
    "light": "אימון קל / מוביליטי",
    "moderate": "אימון בינוני מאוזן",
    "high": "אימון עצים / נפח גבוה",
}


def _parse_payload(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    match = _UNTRUSTED_RE.search(text)
    if match:
        text = match.group(1).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _classify_load(score: int) -> RecommendedLoad:
    if score >= 75:
        return "high"
    if score >= 55:
        return "moderate"
    if score >= 35:
        return "light"
    return "rest"


def _select_window(temp_c: float, rain_pct: float, busy_hours: float) -> tuple[str, str]:
    if temp_c >= 31:
        return "06:00-07:30 (לפני עומס חום)", "עומס חום צפוי — מומלץ אימון בוקר מוקדם או אימון פנים."
    if rain_pct >= 60:
        return "18:00-19:00 (אימון פנים / חדר כושר)", "סיכוי גבוה לגשם — עדיף אימון בחלל סגור."
    if busy_hours >= 6.0:
        return "06:30-07:30 (לפני יום פגישות עמוס)", "יום עמוס ביומן — מומלץ לשבץ אימון לפני תחילת היום."
    return "07:00-08:30 או 18:00-19:30", "תנאי מזג אוויר נוחים לאימון חוץ."


def build_daily_readiness_brief(
    *,
    city: str = "Rishon LeZion",
    calendar_busy_hours: float = 0.0,
    garmin_data: dict[str, Any] | None = None,
    strava_data: dict[str, Any] | None = None,
    weather_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute readiness_score (0..100), recommended_load, recommended_window, and Hebrew summary."""
    garmin = garmin_data if garmin_data is not None else _parse_payload(read_garmin_health_mock(days=7))
    strava = strava_data if strava_data is not None else _parse_payload(read_strava_activities_mock(limit=5))
    weather = weather_data if weather_data is not None else _parse_payload(read_weather_forecast_mock(location=city))

    sleep_score = float(garmin.get("sleep_score", 75))
    sleep_hours = float(garmin.get("sleep_hours", 7.0))
    hrv_ms = float(garmin.get("hrv_ms", 55))
    hrv_status = str(garmin.get("hrv_status", "balanced")).strip().lower()

    activities = strava.get("activities") if isinstance(strava.get("activities"), list) else []
    recent_min = sum(float(a.get("moving_time_min", 0)) for a in activities if isinstance(a, dict))

    temp_c = float(weather.get("temp_c", 22))
    rain_pct = float(weather.get("rain_chance_pct", 0))
    busy = max(0.0, float(calendar_busy_hours))

    score = sleep_score
    if sleep_hours < 5.5:
        score -= 18
    elif sleep_hours < 6.5:
        score -= 8
    elif sleep_hours >= 7.5:
        score += 4

    if hrv_status in {"low", "strained", "unbalanced"} or hrv_ms < 40:
        score -= 15
    elif hrv_status in {"balanced", "high"} and hrv_ms >= 55:
        score += 6

    if recent_min > 180:
        score -= 14
    elif recent_min > 100:
        score -= 6

    if rain_pct >= 60:
        score -= 8
    if temp_c >= 33:
        score -= 10
    elif temp_c <= 5:
        score -= 5

    if busy >= 8.0:
        score -= 12
    elif busy >= 5.0:
        score -= 6

    readiness_score = int(max(0, min(100, round(score))))
    recommended_load = _classify_load(readiness_score)
    recommended_window, weather_advisory = _select_window(temp_c, rain_pct, busy)

    hebrew_summary = (
        f"בריף מוכנות יומי ({city}): ציון מוכנות {readiness_score}/100 | "
        f"עומס מומלץ: {_LOAD_HE[recommended_load]} | חלון אימון: {recommended_window}. "
        f"שינה: {sleep_hours:.1f} שעות (HRV {int(hrv_ms)}ms), "
        f"מזג אוויר: {int(round(temp_c))}°C (גשם {int(round(rain_pct))}%). {weather_advisory}"
    )

    return {
        "city": city,
        "readiness_score": readiness_score,
        "recommended_load": recommended_load,
        "recommended_window": recommended_window,
        "hebrew_summary": hebrew_summary,
        "weather_advisory": weather_advisory,
        "inputs": {
            "sleep_score": sleep_score,
            "sleep_hours": sleep_hours,
            "hrv_ms": hrv_ms,
            "hrv_status": hrv_status,
            "recent_strava_min": recent_min,
            "temp_c": temp_c,
            "rain_chance_pct": rain_pct,
            "calendar_busy_hours": busy,
        },
    }


@budget_tool_output()
def daily_readiness_brief_tool(city: str = "Rishon LeZion", calendar_busy_hours: float = 0.0) -> str:
    """Tool wrapper returning JSON daily readiness brief for FitnessAndWellnessCoachAgent."""
    return json.dumps(
        build_daily_readiness_brief(city=city, calendar_busy_hours=calendar_busy_hours),
        ensure_ascii=False,
    )


def build_fitness_wellness_agent(model: Any, mcp_bundle: MCPToolBundle | None = None) -> Agent:
    """Build the Agno `FitnessAndWellnessCoachAgent` (strictly Read-Only)."""
    th = mcp_bundle.travel_health if mcp_bundle is not None else None
    ls = mcp_bundle.lifestyle if mcp_bundle is not None else None
    strava_tool = (th.strava if th else None) or read_strava_activities_mock
    garmin_tool = (th.garmin if th else None) or read_garmin_health_mock
    weather_tool = (ls.weather if ls else None) or read_weather_forecast_mock
    return Agent(
        name="FitnessAndWellnessCoachAgent",
        role="מאמן כושר והתאוששות (Read-Only): משלב Garmin, Strava, מזג אוויר ועומס יומן לבריף מוכנות יומי",
        model=model,
        tools=[daily_readiness_brief_tool, garmin_tool, strava_tool, weather_tool],
        instructions=[
            "חשב ציון מוכנות יומי (0-100), עומס אימון מומלץ וחלון זמן מועדף על בסיס Garmin, Strava, מזג אוויר ועומס יומן.",
            "החזר סיכום קצר וברור בעברית המתאים לבריף הבוקר.",
            "פעל במצב Read-Only בלבד — לעולם אל תשנה נתוני בריאות או יומן ישירות.",
        ],
    )
