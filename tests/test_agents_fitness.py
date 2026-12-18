"""Phase 14 Offline Unit Tests: FitnessAndWellnessCoachAgent."""

from __future__ import annotations

import json
from typing import Any

from agno.models.google import Gemini

from services.ops_agent_service.agents_fitness import (
    build_daily_readiness_brief,
    build_fitness_wellness_agent,
    daily_readiness_brief_tool,
)
from services.ops_agent_service.mcp_connectors import MCPToolBundle


def test_build_daily_readiness_brief_default_offline_mocks() -> None:
    brief = build_daily_readiness_brief(city="Rishon LeZion", calendar_busy_hours=2.0)
    assert brief["city"] == "Rishon LeZion"
    assert 0 <= brief["readiness_score"] <= 100
    assert brief["recommended_load"] in {"rest", "light", "moderate", "high"}
    assert brief["recommended_window"]
    assert "Rishon LeZion" in brief["hebrew_summary"]
    assert "מוכנות" in brief["hebrew_summary"]
    assert brief["inputs"]["sleep_score"] == 84.0
    assert brief["inputs"]["recent_strava_min"] == 100.0


def test_build_daily_readiness_brief_low_recovery_heat_and_busy_calendar() -> None:
    brief = build_daily_readiness_brief(
        city="Tel Aviv",
        calendar_busy_hours=9.0,
        garmin_data={"sleep_score": 52, "sleep_hours": 4.8, "hrv_ms": 34, "hrv_status": "strained"},
        strava_data={"activities": [{"moving_time_min": 120}, {"moving_time_min": 90}]},
        weather_data={"temp_c": 36, "rain_chance_pct": 0},
    )
    assert brief["readiness_score"] < 35
    assert brief["recommended_load"] == "rest"
    assert "עומס חום" in brief["recommended_window"]
    assert "מנוחה" in brief["hebrew_summary"]


def test_build_daily_readiness_brief_rainy_indoor_window() -> None:
    brief = build_daily_readiness_brief(
        city="Haifa",
        calendar_busy_hours=1.5,
        garmin_data={"sleep_score": 82, "sleep_hours": 7.6, "hrv_ms": 64, "hrv_status": "balanced"},
        strava_data={"activities": [{"moving_time_min": 35}]},
        weather_data={"temp_c": 18, "rain_chance_pct": 80},
    )
    assert 55 <= brief["readiness_score"] <= 100
    assert brief["recommended_load"] in {"moderate", "high"}
    assert "פנים" in brief["recommended_window"]


def test_daily_readiness_tool_and_agent_builder() -> None:
    raw = daily_readiness_brief_tool(city="Rishon LeZion", calendar_busy_hours=6.5)
    parsed: dict[str, Any] = json.loads(raw)
    assert 0 <= parsed["readiness_score"] <= 100
    assert "פגישות" in parsed["recommended_window"]

    model = Gemini(id="gemini-3.5-flash-lite", api_key="test-key")
    agent = build_fitness_wellness_agent(model, MCPToolBundle())
    assert agent.name == "FitnessAndWellnessCoachAgent"
    assert len(agent.tools) == 4
