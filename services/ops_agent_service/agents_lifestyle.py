"""Phase 8 Lifestyle Agents: LocalConciergeAndCommute, VacationAndStayPlanner, FocusAndMood."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.mcp_connectors_lifeops import homeassistant_states_mock
from services.ops_agent_service.mcp_connectors_lifestyle import (
    airbnb_search_mock,
    read_airtable_records_mock,
    read_gmaps_directions_mock,
    read_spotify_playlists_mock,
    read_weather_forecast_mock,
)
from services.ops_agent_service.mcp_connectors_travel_health import search_flights_mock
from services.ops_agent_service.output_budget import apply_output_budget
from shared.schemas_phase8 import SmartHomeActionProposal, StayOptionComparison

settings = get_ops_settings()


def _enqueue_hitl(agent_name: str, action_type: str, summary: str, payload: dict[str, Any]) -> dict[str, Any]:
    body = {"agent_name": agent_name, "action_type": action_type, "summary": summary, "payload": payload}
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=body, timeout=4.0)
        resp.raise_for_status()
        return {"status": "pending_hitl", "action_type": action_type, "action_id": resp.json().get("action_id")}
    except Exception:
        return {"status": "pending_hitl", "action_type": action_type, "action_id": f"hitl_local_{uuid4().hex[:10]}", "backend": "memory_fallback"}


class LocalConciergeAndCommuteAgent:
    """Read-Only concierge computing departure times, traffic, and weather alerts for physical meetings."""

    def check_commute(self, origin: str, destination: str, *, buffer_minutes: int = 10) -> dict[str, Any]:
        directions = json.loads(read_gmaps_directions_mock(origin, destination))
        weather = json.loads(read_weather_forecast_mock(destination))
        total_minutes = int(directions.get("duration_minutes", 25)) + buffer_minutes
        return {
            "origin": origin,
            "destination": destination,
            "leave_before_minutes": total_minutes,
            "distance_km": directions.get("distance_km"),
            "traffic": directions.get("traffic"),
            "weather": f"{weather.get('temp_c')}C, {weather.get('condition')} (rain {weather.get('rain_chance_pct')}%)",
            "read_only": True,
        }


class VacationAndStayPlannerAgent:
    """Compares Airbnb stays (budgeted <=4,000 chars) with Maps distance & Weather, stages save via HITL LOW."""

    def compare_stays(
        self, location: str, *, max_price: float = 900.0, save_to: str = "airtable", queue_hitl: bool = True
    ) -> tuple[list[StayOptionComparison], dict[str, Any] | None]:
        raw = apply_output_budget(airbnb_search_mock(location, max_price=max_price), max_chars=4000)
        weather = json.loads(read_weather_forecast_mock(location))
        outlook = f"{weather.get('temp_c')}C {weather.get('condition')}"
        listings = json.loads(raw).get("listings", [])
        options = [
            StayOptionComparison(
                listing_name=str(item.get("name", "Listing")),
                nightly_price=float(item.get("nightly_price", max_price)),
                currency=str(item.get("currency", "ILS")),
                distance_to_center_km=item.get("distance_to_center_km"),
                weather_outlook=outlook,
                listing_url=str(item.get("url", "https://airbnb.com")),
            )
            for item in listings
            if float(item.get("nightly_price", 0.0)) <= max_price
        ]
        hitl = None
        if queue_hitl and options:
            action_type = "airtable_record_create" if save_to == "airtable" else "notion_page_create"
            hitl = _enqueue_hitl(
                "VacationAndStayPlannerAgent",
                action_type,
                f"Save {len(options)} stay options in {location}",
                {"location": location, "options": [o.model_dump() for o in options]},
            )
        return options, hitl


class FocusAndMoodEnvironmentAgent:
    """Activates Deep Work environment: Spotify focus playlist + safe Home Assistant lighting scene (HITL LOW)."""

    def activate_deep_work(self, *, room: str = "office", queue_hitl: bool = True) -> dict[str, Any]:
        playlists = json.loads(read_spotify_playlists_mock("deep_work")).get("playlists", [])
        chosen = playlists[0] if playlists else {"id": "sp_focus_01", "name": "Deep Focus Instrumental"}
        scene = SmartHomeActionProposal(
            entity_id=f"light.{room}",
            action="turn_on",
            is_sensitive=False,
            reason="Deep Work focus lighting",
            params={"brightness_pct": 65, "color_temp": 4000},
        )
        hitl_actions: list[dict[str, Any]] = []
        if queue_hitl:
            hitl_actions.append(_enqueue_hitl("FocusAndMoodEnvironmentAgent", "spotify_playback_control", f"Play {chosen['name']}", chosen))
            hitl_actions.append(_enqueue_hitl("FocusAndMoodEnvironmentAgent", "ha_scene_safe", f"Set Deep Work lighting in {room}", scene.model_dump()))
        return {"playlist": chosen, "scene": scene.model_dump(), "hitl_actions": hitl_actions}


def build_lifestyle_agents(model: Any, mcp_bundle: MCPToolBundle) -> list[Agent]:
    """Build the 3 Phase 8 Lifestyle Agno agents for OpsSupervisor."""
    lo, ls, th = mcp_bundle.lifeops, mcp_bundle.lifestyle, mcp_bundle.travel_health
    weather_rule = (
        f"לכלי מזג האוויר (Tomorrow.io MCP) המר תמיד שם עיר ל-latitude/longitude עם units='metric'; "
        f"ללא עיר השתמש בברירת המחדל ראשון לציון ({settings.default_weather_city}: {settings.default_weather_lat:.4f}, {settings.default_weather_lng:.4f}). "
        "הדגש בראש ההודעה בעברית התראות פעולה: גשם >= 40%, עומס חום/קור, AQI חריג או אבקנים."
    )
    return [
        Agent(
            name="LocalConciergeAndCommuteAgent",
            role="קונסיירז' מקומי וניווט (Read-Only): מחשב זמני יציאה ב-Google Maps ומזג אוויר ב-Weather MCP",
            model=model,
            tools=[ls.gmaps or read_gmaps_directions_mock, ls.weather or read_weather_forecast_mock],
            instructions=[
                "חשב זמני יציאה, עומסי תנועה והתראות מזג אוויר (Read-Only ללא פעולות כתיבה).",
                weather_rule,
            ],
        ),
        Agent(
            name="VacationAndStayPlannerAgent",
            role="מתכנן חופשות: משווה טיסות (Flights MCP) ודירות ב-Airbnb MCP (מתוקצב ל-4,000 תווים) עם מרחק ומזג אוויר ושומר ב-Airtable/Notion",
            model=model,
            tools=[
                th.flights or search_flights_mock,
                ls.airbnb or airbnb_search_mock,
                ls.gmaps or read_gmaps_directions_mock,
                ls.weather or read_weather_forecast_mock,
                ls.airtable or read_airtable_records_mock,
            ],
            instructions=[
                "השווה דירות לפי תקציב, מרחק ותחזית; לעולם אל תזמין ישירות — הפקד טבלת השוואה דרך HITL.",
                weather_rule,
            ],
        ),
        Agent(
            name="FocusAndMoodEnvironmentAgent",
            role="סביבת ריכוז (Deep Work): מעדיף YouTube לפלייליסטים חינמיים (או Spotify MCP אם התבקש) ותאורת Home Assistant בטוחה (LOW HITL)",
            model=model,
            tools=[ls.spotify or read_spotify_playlists_mock, lo.homeassistant or homeassistant_states_mock],
            instructions=[
                "בכל בקשת פלייליסט או שיר, החזר כברירת מחדל קישורי YouTube חינמיים (והשתמש ב-Spotify רק אם המשתמש ביקש Spotify במפורש).",
                "הפעל פלייליסט ריכוז ותאורה דרך spotify_playback_control ו-ha_scene_safe בלבד.",
            ],
        ),
    ]
