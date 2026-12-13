"""Phase 11C tests: Travel, Health & Content Read-Only MCP connectors (4 servers)."""

from __future__ import annotations

import json
import logging
import sys
import types
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest

from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.mcp_connectors_lifestyle import (
    airbnb_search_mock,
    read_gmaps_directions_mock,
    read_weather_forecast_mock,
)
from services.ops_agent_service.mcp_connectors_travel_health import (
    FLIGHTS_READ_TOOLS,
    GARMIN_READ_TOOLS,
    RSS_READ_TOOLS,
    STRAVA_READ_TOOLS,
    TRAVEL_HEALTH_ALLOWLISTS,
    TravelHealthMCPBundle,
    build_travel_health_bundle,
    enforce_travel_health_tool_allowlist,
    fetch_rss_feed_mock,
    is_travel_health_tool_allowed,
    read_garmin_health_mock,
    read_strava_activities_mock,
    search_flights_mock,
)


def _extract_untrusted_json(wrapped: str, expected_source: str) -> dict[str, Any]:
    assert wrapped.startswith(f'<untrusted_data source="{expected_source}">\n')
    assert wrapped.endswith("\n</untrusted_data>")
    inner = wrapped.split("\n", 1)[1].rsplit("\n", 1)[0]
    return json.loads(inner)


def test_readonly_allowlists_and_write_tool_rejection() -> None:
    assert FLIGHTS_READ_TOOLS == ["search_flights", "get_cheapest_dates", "search_airports"]
    assert STRAVA_READ_TOOLS == ["get_recent_activities", "get_activity_details", "get_athlete_stats"]
    assert GARMIN_READ_TOOLS == ["get_sleep_summary", "get_daily_steps", "get_hrv_trend"]
    assert RSS_READ_TOOLS == ["fetch_feed", "search_hn_top", "search_arxiv_papers"]
    assert set(TRAVEL_HEALTH_ALLOWLISTS.keys()) == {"flights", "strava", "garmin", "rss"}

    for server, tools in TRAVEL_HEALTH_ALLOWLISTS.items():
        for tool in tools:
            assert is_travel_health_tool_allowed(server, tool) is True
            enforce_travel_health_tool_allowlist(server, tool)

    blocked_cases = [
        ("flights", "book_flight"),
        ("flights", "cancel_booking"),
        ("strava", "create_activity"),
        ("strava", "delete_activity"),
        ("garmin", "update_sleep"),
        ("garmin", "delete_workout"),
        ("rss", "publish_feed"),
        ("unknown_server", "search_flights"),
    ]
    for server, bad_tool in blocked_cases:
        assert is_travel_health_tool_allowed(server, bad_tool) is False
        with pytest.raises(PermissionError):
            enforce_travel_health_tool_allowlist(server, bad_tool)

    with pytest.raises(PermissionError):
        search_flights_mock(tool_name="book_flight")
    with pytest.raises(PermissionError):
        read_strava_activities_mock(tool_name="delete_activity")
    with pytest.raises(PermissionError):
        read_garmin_health_mock(tool_name="update_sleep")
    with pytest.raises(PermissionError):
        fetch_rss_feed_mock(tool_name="publish_feed")


def test_morning_brief_scenario_rss_strava_weather_and_budget() -> None:
    rss_raw = fetch_rss_feed_mock(source_name="hacker_news", query="MCP", limit=2, tool_name="search_hn_top")
    strava_raw = read_strava_activities_mock(limit=2, tool_name="get_recent_activities")
    garmin_raw = read_garmin_health_mock(days=7, tool_name="get_hrv_trend")
    weather_raw = read_weather_forecast_mock("Tel Aviv")

    rss_data = _extract_untrusted_json(rss_raw, "rss")
    strava_data = _extract_untrusted_json(strava_raw, "strava")
    garmin_data = _extract_untrusted_json(garmin_raw, "garmin")
    weather_data = json.loads(weather_raw)

    assert rss_data["mode"] == "in_memory_fallback" and len(rss_data["items"]) == 2
    assert strava_data["mode"] == "in_memory_fallback" and len(strava_data["activities"]) == 2
    assert garmin_data["mode"] == "in_memory_fallback" and garmin_data["sleep_score"] > 0
    assert weather_data["mode"] == "in_memory_fallback" and "temp_c" in weather_data

    huge_feed = "\n".join(f"Item {i}: " + ("headline " * 25) for i in range(90))
    budgeted_rss = fetch_rss_feed_mock(raw_payload=huge_feed)
    assert len(budgeted_rss) <= 4000
    assert "[OUTPUT_BUDGET_APPLIED:" in budgeted_rss
    assert '<untrusted_data source="rss">' in budgeted_rss

    huge_strava = "\n".join(f"Activity {i}: " + ("split_data " * 25) for i in range(90))
    budgeted_strava = read_strava_activities_mock(raw_payload=huge_strava)
    assert len(budgeted_strava) <= 4000
    assert "[OUTPUT_BUDGET_APPLIED:" in budgeted_strava
    assert '<untrusted_data source="strava">' in budgeted_strava


def test_trip_planning_scenario_flights_airbnb_maps_and_budget() -> None:
    flights_raw = search_flights_mock("TLV", "ATH", "2026-12-20", tool_name="get_cheapest_dates")
    airbnb_raw = airbnb_search_mock("Athens", max_price=850.0)
    maps_raw = read_gmaps_directions_mock("Athens Airport", "Syntagma Square")

    flights_data = _extract_untrusted_json(flights_raw, "flights")
    airbnb_data = json.loads(airbnb_raw)
    maps_data = json.loads(maps_raw)

    assert flights_data["mode"] == "in_memory_fallback" and flights_data["origin"] == "TLV"
    assert len(flights_data["offers"]) >= 2
    assert airbnb_data["mode"] == "in_memory_fallback" and len(airbnb_data["listings"]) >= 2
    assert maps_data["mode"] == "in_memory_fallback" and maps_data["duration_minutes"] > 0

    huge_offers = "\n".join(f"Offer {i}: " + ("itinerary " * 25) for i in range(90))
    budgeted_flights = search_flights_mock(raw_payload=huge_offers)
    assert len(budgeted_flights) <= 4000
    assert "[OUTPUT_BUDGET_APPLIED:" in budgeted_flights
    assert '<untrusted_data source="flights">' in budgeted_flights

    huge_garmin = "\n".join(f"SleepEpoch {i}: " + ("hrv_sample " * 25) for i in range(90))
    budgeted_garmin = read_garmin_health_mock(raw_payload=huge_garmin)
    assert len(budgeted_garmin) <= 4000
    assert "[OUTPUT_BUDGET_APPLIED:" in budgeted_garmin


@pytest.mark.asyncio
async def test_travel_health_bundle_offline_loading_and_connection_fallback(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    for env_key in (
        "MCP_FLIGHTS_CMD",
        "AMADEUS_API_KEY",
        "AMADEUS_API_SECRET",
        "MCP_STRAVA_CMD",
        "STRAVA_CLIENT_ID",
        "STRAVA_CLIENT_SECRET",
        "MCP_GARMIN_CMD",
        "MCP_RSS_CMD",
    ):
        monkeypatch.delenv(env_key, raising=False)

    bundle = build_travel_health_bundle()
    assert isinstance(bundle, TravelHealthMCPBundle)
    assert bundle.active_servers() == []

    async with AsyncExitStack() as stack:
        await bundle.connect(stack, OpsAgentSettings(_env_file=None, use_real_mcp=False))
    assert bundle.flights is None and bundle.strava is None and bundle.garmin is None and bundle.rss is None
    assert bundle.active_servers() == []

    class _FailingMCPTools:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> Any:
            raise RuntimeError("simulated stdio MCP crash")

        async def __aexit__(self, *_args: Any) -> None:
            return None

    fake_mcp_mod = types.ModuleType("agno.tools.mcp")
    fake_mcp_mod.MCPTools = _FailingMCPTools  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agno.tools.mcp", fake_mcp_mod)
    monkeypatch.setenv("MCP_FLIGHTS_CMD", "npx -y fake-flights-mcp")
    monkeypatch.setenv("AMADEUS_API_KEY", "test-key")
    monkeypatch.setenv("AMADEUS_API_SECRET", "test-secret")
    monkeypatch.setenv("MCP_RSS_CMD", "npx -y fake-rss-mcp")

    with caplog.at_level(logging.WARNING):
        async with AsyncExitStack() as stack:
            await bundle.connect(stack, OpsAgentSettings(_env_file=None, use_real_mcp=True))

    assert bundle.flights is None and bundle.rss is None
    assert bundle.active_servers() == []
    assert "flights MCP unavailable" in caplog.text
    assert "rss MCP unavailable" in caplog.text


def test_module_respects_200_line_ceiling() -> None:
    module_path = Path("services/ops_agent_service/mcp_connectors_travel_health.py")
    line_count = len(module_path.read_text(encoding="utf-8").splitlines())
    assert line_count <= 200, f"Expected <= 200 LOC, got {line_count}"
